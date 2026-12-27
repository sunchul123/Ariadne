from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from config.path_conf import NOTES_DIR, NOTES_URL_PREFIX
from crud.auth import get_current_user
from crud.material import create_material_task, list_materials, search_chunks
from crud.qa import create_note_task, create_qa_task, get_conversation, list_notes
from models.note import Note
from schemas.tasks import ChatRequest, NoteCreate, QARequest
from services.jobs import cancel_chat, read_job
from services.providers import active_profiles, using_profiles
from crud.ownership import lock_user
from utils.llm.llm_embedding import embed_texts
from utils.rate_limit import enforce_limit
from utils.response import success_response

router = APIRouter(prefix="/api/v1/tasks")
files = APIRouter(prefix=NOTES_URL_PREFIX)


@router.get("/materials")
async def get_materials(current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await list_materials(db, current_user["id"]))


@router.get("/materials/search")
async def search_material(q: str = Query(..., min_length=1, max_length=2000),
                          top_k: int = Query(5, ge=1, le=20), current_user=Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    user_id = current_user["id"]
    await enforce_limit("search", str(user_id), 30, 3600)
    config = await active_profiles(db, user_id)
    with using_profiles(config):
        query_vector = (await embed_texts([q]))[0]
    await lock_user(db, user_id)
    if config.get("embedding") != (await active_profiles(db, user_id)).get("embedding"):
        raise HTTPException(409, "索引已更新，请重新搜索")
    return success_response(data=await search_chunks(db, user_id, query_vector, top_k))


@router.post("/upload-material", status_code=202)
async def upload_material(file: UploadFile = File(...), current_user=Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    task_id = await create_material_task(db, current_user["id"], file)
    return success_response(code=202, data={"task_id": task_id})


@router.post("/chat", status_code=202)
async def chat(data: ChatRequest, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """创建会话任务。轮询结果的 answer 支持 Markdown 与 Mermaid，
    receipt.ui 可包含多道 quiz / practice 题目、diagram、记忆卡、清单和追问。
    """
    task_id, conversation_id = await create_qa_task(db, current_user["id"], data)
    return success_response(code=202, data={"task_id": task_id, "conversation_id": conversation_id})


@router.post("/qa", status_code=202)
async def qa(data: QARequest, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    task_id, conversation_id = await create_qa_task(db, current_user["id"], data)
    return success_response(code=202, data={"task_id": task_id, "conversation_id": conversation_id})


@router.post("/notes", status_code=202)
async def create_note(data: NoteCreate, current_user=Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    task_id = await create_note_task(db, current_user["id"], data.conversation_id)
    return success_response(code=202, data={"task_id": task_id})


@router.get("/notes")
async def get_notes(current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await list_notes(db, current_user["id"]))


@router.delete("/notes/{note_id}")
async def remove_note(note_id: int, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await lock_user(db, current_user["id"])
    note = await db.scalar(select(Note).where(Note.id == note_id, Note.user_id == current_user["id"]))
    if note is None:
        raise HTTPException(404, "笔记不存在")
    path = note.pdf_path
    await db.delete(note)
    await db.commit()
    if path and path.startswith(f"{NOTES_URL_PREFIX}/"):
        try:
            name = f"{UUID(path.rsplit('/', 1)[-1].removesuffix('.pdf'))}.pdf"
            (NOTES_DIR / name).unlink(missing_ok=True)
        except (ValueError, OSError):
            pass
    return success_response()


@router.get("/conversations/{conversation_id}")
async def read_conversation(conversation_id: UUID, current_user=Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    return success_response(data=await get_conversation(db, str(conversation_id), current_user["id"]))


@router.post("/{task_id}/cancel")
async def stop_chat(task_id: UUID, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await cancel_chat(db, current_user["id"], str(task_id)))


@router.get("/{task_id}")
async def task_status(task_id: UUID, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await read_job(db, current_user["id"], str(task_id)))


@files.get("/{file_id}.pdf")
async def download_note(file_id: UUID, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    name = f"{file_id}.pdf"
    note_id = await db.scalar(select(Note.id).where(
        Note.user_id == current_user["id"], Note.pdf_path == f"{NOTES_URL_PREFIX}/{name}",
    ).limit(1))
    path = NOTES_DIR / name
    if note_id is None or not path.is_file():
        raise HTTPException(404, "笔记文件不存在")
    return FileResponse(path, media_type="application/pdf", filename=name,
                        headers={"Cache-Control": "private, no-store"})
