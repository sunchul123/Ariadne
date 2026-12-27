from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import delete, select, update

from agent import workspaces
from agent.context import grade, memory, owned, resources
from config.db_conf import get_db
from crud.auth import get_current_user
from crud.ownership import lock_user, owned_goal
from crud.qa import load_conversation
from models.agent import Assessment, CoachingProfile, Passage, Skill, Workspace
from utils.response import success_response

router = APIRouter(prefix="/api/v1/agent")


class Profile(BaseModel):
    bio: str = Field(max_length=2000)
    enabled: bool


class SkillDraft(BaseModel):
    id: UUID | None = None
    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=1, max_length=6000)


class SpaceDraft(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    goal_id: int | None = Field(None, gt=0)


class Submission(BaseModel):
    conversation: UUID
    deck: UUID
    answers: list[StrictInt | None] = Field(min_length=1, max_length=30)


class Document(BaseModel):
    filename: str = Field(min_length=1, max_length=512)
    text: str = Field(min_length=1, max_length=500000)


class IndexDraft(BaseModel):
    version: int = Field(ge=1)
    files: list[Document] = Field(min_length=1, max_length=100)


@router.get("/resources")
async def options(compact: bool = False, user=Depends(get_current_user), db=Depends(get_db)):
    data = await resources(db, user["id"])
    if compact:
        for skill in data["skills"]:
            skill.pop("instructions", None)
    return success_response(data=data)


@router.post("/spaces")
async def create_space(data: SpaceDraft, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    if data.goal_id:
        await owned_goal(db, data.goal_id, uid)
    space = Workspace(user_id=uid, **data.model_dump())
    db.add(space)
    await db.commit()
    return success_response(data={"id": space.id})


@router.get("/inventory")
async def inventory(user=Depends(get_current_user), db=Depends(get_db)):
    return success_response(data=await workspaces.inventory(db, user["id"]))


@router.put("/spaces/{key}")
async def save_space(key: UUID, data: workspaces.Manifest, user=Depends(get_current_user), db=Depends(get_db)):
    await lock_user(db, user["id"])
    space = await owned(db, Workspace, user["id"], str(key))
    await workspaces.save(db, space, data)
    await db.commit()
    return success_response(data={"version": data.version+1})


@router.post("/spaces/{key}/transfer")
async def transfer(key: UUID, data: workspaces.Transfer, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    source = await owned(db, Workspace, uid, str(key))
    destination = await owned(db, Workspace, uid, str(data.destination))
    await workspaces.transfer(db, source, destination, data)
    await db.commit()
    return success_response()


@router.post("/spaces/{key}/items")
async def create_item(key: UUID, data: workspaces.Creation, user=Depends(get_current_user), db=Depends(get_db)):
    await lock_user(db, user["id"])
    space = await owned(db, Workspace, user["id"], str(key))
    entry = await workspaces.create_item(db, space, data)
    await db.commit()
    return success_response(data=entry)


@router.get("/spaces/{key}")
async def files(key: UUID, user=Depends(get_current_user), db=Depends(get_db)):
    space = await owned(db, Workspace, user["id"], str(key))
    names = await db.scalars(select(Passage.filename).where(Passage.workspace_id == space.id)
                             .distinct().order_by(Passage.filename))
    resources = await workspaces.inventory(db, user["id"])
    return success_response(data={"files": list(names), "version": space.version, "name": space.name,
                                  "items": workspaces.available(space, resources), "resources": resources})


@router.put("/spaces/{key}/index")
async def index(key: UUID, data: IndexDraft, user=Depends(get_current_user), db=Depends(get_db)):
    if sum(len(f.text) for f in data.files) > 2000000 or len(set(f.filename for f in data.files)) != len(data.files):
        raise HTTPException(422, "每次最多 200 万字，文件相对路径不能重复")
    uid = user["id"]
    await lock_user(db, uid)
    changed = await db.execute(update(Workspace).where(
        Workspace.id == str(key), Workspace.user_id == uid, Workspace.version == data.version
    ).values(version=data.version + 1))
    if not changed.rowcount:
        raise HTTPException(409, "工作空间已更新，请刷新后再试")
    await db.execute(delete(Passage).where(Passage.workspace_id == str(key)))
    for file in data.files:
        db.add_all(Passage(workspace_id=str(key), filename=file.filename, position=i//1500+1,
                           content=file.text[i:i+1600]) for i in range(0, len(file.text), 1500))
    await db.commit()
    return success_response(data={"version": data.version + 1})


@router.post("/skills")
async def save_skill(data: SkillDraft, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    row = await owned(db, Skill, uid, str(data.id)) if data.id else Skill(user_id=uid)
    row.name, row.instructions = data.name, data.instructions
    db.add(row)
    await db.commit()
    return success_response(data={"id": row.id})


async def remove_resource(db, user, model, key):
    await lock_user(db, user["id"])
    row = await owned(db, model, user["id"], str(key))
    await db.delete(row)
    await db.commit()
    return success_response()


@router.delete("/skills/{key}")
async def remove_skill(key: UUID, user=Depends(get_current_user), db=Depends(get_db)):
    return await remove_resource(db, user, Skill, key)


@router.delete("/spaces/{key}")
async def remove_space(key: UUID, version: int | None = None, user=Depends(get_current_user), db=Depends(get_db)):
    await lock_user(db, user["id"])
    row = await owned(db, Workspace, user["id"], str(key))
    if version is not None and version != row.version:
        raise HTTPException(409, "工作空间已更新，请刷新后重试")
    await db.delete(row)
    await db.commit()
    return success_response()


@router.get("/memory")
async def recall(user=Depends(get_current_user), db=Depends(get_db)):
    return success_response(data=await memory(db, user["id"]))


@router.put("/memory")
async def save_profile(data: Profile, user=Depends(get_current_user), db=Depends(get_db)):
    await lock_user(db, user["id"])
    await db.merge(CoachingProfile(user_id=user["id"], **data.model_dump()))
    await db.commit()
    return success_response()


@router.post("/assessments")
async def submit(data: Submission, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    conv = await load_conversation(db, str(data.conversation), uid)
    result = await grade(db, uid, data, conv.messages)
    await db.commit()
    return success_response(data=result)


@router.delete("/assessments")
async def clear(user=Depends(get_current_user), db=Depends(get_db)):
    await lock_user(db, user["id"])
    await db.execute(delete(Assessment).where(Assessment.user_id == user["id"]))
    await db.commit()
    return success_response()
