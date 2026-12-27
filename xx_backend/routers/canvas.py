from dataclasses import dataclass
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, delete, select, update

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.ownership import lock_user, owned_node
from models.personal import CanvasPage, NotebookPage
from models.note import Note
from models.path_node import PathNode
from services.canvas import PageContent, PageChange
from utils.response import success_response

router = APIRouter(prefix="/api/v1", tags=["学习笔记"])
PERSONAL = "/notebook/pages"
NODE = "/nodes/{node_id:int}/pages"


@dataclass
class Book:
    model: type
    owner: dict
    node: PathNode | None
    user_id: int


async def book(request: Request, node_id: int | None = None, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    if request.method != "GET":
        await lock_user(db, uid)
    if "node_id" not in request.path_params:
        return Book(NotebookPage, {"user_id": uid}, None, uid)
    node = await owned_node(db, node_id, uid, include_archived=request.method != "POST")
    return Book(CanvasPage, {"node_id": node_id}, node, uid)


@router.get(PERSONAL)
@router.get(NODE)
async def pages(scope: Book = Depends(book), db=Depends(get_db)):
    page = scope.model
    kind = case((page.blocks[0]["type"].as_string() == "markdown", "markdown"), else_="canvas")
    rows = await db.execute(select(page.id, page.title, page.version, kind.label("kind"))
                            .filter_by(**scope.owner).order_by(page.updated_at.desc(), page.id))
    result = {"pages": [dict(row) for row in rows.mappings()], "notes": [], "archived": []}
    if scope.node is not None:
        notes = await db.execute(select(Note.id, Note.title, Note.content_json).where(
            Note.user_id == scope.user_id, Note.content_json["node_id"].as_integer() == scope.node.id
        ).order_by(Note.created_at.desc()).limit(50))
        archived = await db.execute(select(CanvasPage.id, CanvasPage.title, CanvasPage.node_id)
                                    .join(PathNode).where(PathNode.goal_id == scope.node.goal_id,
                                                          PathNode.archived_at.is_not(None))
                                    .order_by(CanvasPage.updated_at.desc()))
        result.update(notes=[dict(row) for row in notes.mappings()],
                      archived=[dict(row) for row in archived.mappings()])
    return success_response(data=result)


@router.get(PERSONAL + "/{page_id}")
@router.get(NODE + "/{page_id}")
async def page(page_id: UUID, scope: Book = Depends(book), db=Depends(get_db)):
    row = await db.scalar(select(scope.model).filter_by(id=str(page_id), **scope.owner))
    if row is None:
        raise HTTPException(404, "笔记页不存在")
    return success_response(data={"id": row.id, "title": row.title, "version": row.version, "blocks": row.blocks})


@router.post(PERSONAL)
@router.post(NODE)
async def create(data: PageContent, scope: Book = Depends(book), db=Depends(get_db)):
    page_id = str(uuid4())
    db.add(scope.model(id=page_id, **scope.owner, **data.model_dump(exclude_unset=True)))
    await db.commit()
    return success_response(data={"id": page_id, "version": 1})


async def apply_change(db, scope, page_id, version, statement):
    result = await db.execute(statement.filter_by(id=str(page_id), version=version, **scope.owner))
    if result.rowcount != 1:
        raise HTTPException(409, "这页已在别处修改或删除，请将当前内容另存为新页")
    await db.commit()


@router.put(PERSONAL + "/{page_id}")
@router.put(NODE + "/{page_id}")
async def save(page_id: UUID, data: PageChange, scope: Book = Depends(book), db=Depends(get_db)):
    stmt = update(scope.model).values(title=data.title, version=data.version + 1,
                                      blocks=data.model_dump(exclude_unset=True)["blocks"])
    await apply_change(db, scope, page_id, data.version, stmt)
    return success_response(data={"version": data.version + 1})


@router.delete(PERSONAL + "/{page_id}")
@router.delete(NODE + "/{page_id}")
async def remove(page_id: UUID, version: int, scope: Book = Depends(book), db=Depends(get_db)):
    await apply_change(db, scope, page_id, version, delete(scope.model))
    return success_response()
