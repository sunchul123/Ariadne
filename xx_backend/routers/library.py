from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.ownership import lock_user
from models.personal import KnowledgeGroup
from services.library import GroupInput, catalog, membership, owned_group
from utils.response import success_response

router = APIRouter(prefix="/api/v1/library")


@router.get("")
async def sources(user=Depends(get_current_user), db=Depends(get_db)):
    return success_response(data=await catalog(db, user["id"]))


@router.post("/groups")
@router.put("/groups/{group_id}")
async def save(data: GroupInput, group_id: UUID | None = None, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    group = await owned_group(db, uid, group_id) if group_id else KnowledgeGroup(id=str(uuid4()), user_id=uid)
    materials, notes = await membership(db, uid, data.materials, data.notes)
    if len(materials) != len(set(data.materials)) or len(notes) != len(set(data.notes)):
        raise HTTPException(404, "资料或笔记不可用，请刷新后重试")
    group.name, group.materials, group.notes = data.name, materials, notes
    db.add(group)
    await db.commit()
    return success_response(data={"id": group.id})


@router.delete("/groups/{group_id}")
async def remove(group_id: UUID, user=Depends(get_current_user), db=Depends(get_db)):
    await lock_user(db, user["id"])
    await db.delete(await owned_group(db, user["id"], group_id))
    await db.commit()
    return success_response()
