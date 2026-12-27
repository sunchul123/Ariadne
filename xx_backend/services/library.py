from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from models.material import Material
from models.note import Note
from models.personal import KnowledgeGroup


class GroupInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    materials: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list, max_length=1000)
    notes: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list, max_length=1000)


class Source(BaseModel):
    kind: Literal["all", "group", "material", "note"]
    id: UUID | Annotated[int, Field(gt=0)] | None = None


async def catalog(db, uid):
    materials = dict((await db.execute(select(Material.id, Material.filename).where(
        Material.user_id == uid, Material.status == "success").order_by(Material.id.desc()))).all())
    notes = dict((await db.execute(select(Note.id, Note.title).where(
        Note.user_id == uid).order_by(Note.id.desc()))).all())
    groups = await db.scalars(select(KnowledgeGroup).where(
        KnowledgeGroup.user_id == uid).order_by(KnowledgeGroup.name))
    return {
        "groups": [dict(id=g.id, name=g.name, materials=[i for i in g.materials if i in materials],
                        notes=[i for i in g.notes if i in notes]) for g in groups],
        "materials": [dict(id=i, name=n) for i, n in materials.items()],
        "notes": [dict(id=i, name=n) for i, n in notes.items()],
    }


async def owned_group(db, uid, group_id):
    group = await db.get(KnowledgeGroup, str(group_id))
    if not group or group.user_id != uid:
        raise HTTPException(404, "分组不存在")
    return group


async def membership(db, uid, material_ids, note_ids):
    materials = list(await db.scalars(select(Material.id).where(
        Material.user_id == uid, Material.status == "success", Material.id.in_(material_ids))))
    notes = list(await db.scalars(select(Note.id).where(Note.user_id == uid, Note.id.in_(note_ids))))
    return sorted(materials), sorted(notes)


async def resolve(db, uid, source):
    if source.kind == "all" and source.id is None:
        return {"kind": "all", "name": "全部知识库"}
    if source.kind == "group" and isinstance(source.id, UUID):
        group = await owned_group(db, uid, source.id)
        materials, notes = await membership(db, uid, group.materials, group.notes)
        if not materials and not notes:
            raise HTTPException(422, "这个分组还没有可用内容")
        name = group.name
    elif source.kind in ("material", "note") and isinstance(source.id, int):
        is_file = source.kind == "material"
        item = await db.get(Material if is_file else Note, source.id)
        if not item or item.user_id != uid or is_file and item.status != "success":
            raise HTTPException(404, "引用内容不可用")
        materials, notes = ([item.id], []) if is_file else ([], [item.id])
        name = item.filename if is_file else item.title
    else:
        raise HTTPException(422, "请选择有效的知识库内容")
    return dict(kind=source.kind, id=str(source.id), name=name, materials=materials, notes=notes)
