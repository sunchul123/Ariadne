"""Portable workspace manifests. Resource links always resolve against the current account."""
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from models.agent import Workspace
from models.goals import LearningGoals
from models.personal import NotebookPage, KnowledgeGroup
from services.library import catalog


class Entry(BaseModel):
    kind: Literal["folder", "goal", "page", "group", "material", "note"]
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")
    parent: str = Field(default="", max_length=64)
    name: str = Field(default="", max_length=100)


class Manifest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    version: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=100)
    items: list[Entry] = Field(max_length=5000)


class Creation(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["goal", "page", "group"]
    name: str = Field(min_length=1, max_length=100)
    version: int = Field(gt=0)
    parent: str = Field(default="", max_length=64)


def links(space):
    if space.items is not None:
        return space.items
    return [dict(kind="goal", id=str(space.goal_id), parent="", name="")] if space.goal_id else []


async def inventory(db, uid):
    lib = await catalog(db, uid)
    result = [dict(kind=k, id=str(r["id"]), name=r["name"])
              for k in ("group", "material", "note") for r in lib[k+"s"]]
    for kind, model in (("goal", LearningGoals), ("page", NotebookPage)):
        rows = await db.execute(select(model.id, model.title).where(model.user_id == uid))
        result.extend(dict(kind=kind, id=str(i), name=n) for i, n in rows)
    return result


def available(space, resources):
    owned = {(r["kind"], r["id"]) for r in resources}
    return [r for r in links(space) if r["kind"] == "folder" or (r["kind"], r["id"]) in owned]


async def save(db, space, manifest):
    items = [e.model_dump() for e in manifest.items]
    folders = {e.id: e.parent for e in manifest.items if e.kind == "folder"}
    if len({(e.kind, e.id) for e in manifest.items}) != len(items):
        raise HTTPException(422, "资源已在此空间")
    for e in manifest.items:
        if e.kind == "folder" and not e.name.strip():
            raise HTTPException(422, "请输入文件夹名称")
        parent, seen = e.parent, set()
        while parent:
            if parent not in folders or parent in seen:
                raise HTTPException(422, "文件夹路径无效，不能移入自身或子目录")
            seen.add(parent)
            parent = folders[parent]
    owned = {(r["kind"], r["id"]) for r in await inventory(db, space.user_id)}
    if any(e.kind != "folder" and (e.kind, e.id) not in owned for e in manifest.items):
        raise HTTPException(404, "资源已失效，请刷新")
    changed = await db.execute(update(Workspace).where(
        Workspace.id == space.id, Workspace.user_id == space.user_id, Workspace.version == manifest.version
    ).values(items=items, goal_id=None, name=manifest.name, version=manifest.version+1))
    await db.refresh(space)
    if not changed.rowcount:
        raise HTTPException(409, "工作空间已更新，请刷新后重试")


class Transfer(BaseModel):
    resource: Entry
    destination: UUID
    version: int = Field(gt=0)
    destination_version: int = Field(gt=0)


async def transfer(db, source, destination, data):
    if source.id == destination.id or source.user_id != destination.user_id:
        raise HTTPException(422, "请选择其他工作空间")
    resources = await inventory(db, source.user_id)
    rows = available(source, resources)
    root = next((r for r in rows if (r["kind"], r["id"]) == (data.resource.kind, data.resource.id)), None)
    if not root:
        raise HTTPException(409, "资源已移动，请刷新")
    descendants = {root["id"]} if root["kind"] == "folder" else set()
    while True:
        more = {r["id"] for r in rows if r["kind"] == "folder" and r["parent"] in descendants}
        if more <= descendants:
            break
        descendants.update(more)
    moved = [dict(root, parent="")] + [r for r in rows if r["parent"] in descendants]
    retained = [r for r in rows if r is not root and r["parent"] not in descendants]
    combined = available(destination, resources) + moved
    if len(combined) > 5000:
        raise HTTPException(422, "目标空间容量不足")
    await save(db, destination, Manifest(name=destination.name, version=data.destination_version, items=combined))
    await save(db, source, Manifest(name=source.name, version=data.version, items=retained))


async def create_item(db, space, data):
    if len(links(space)) >= 5000:
        raise HTTPException(422, "工作空间容量不足")
    if data.kind == "goal":
        row = LearningGoals(user_id=space.user_id, title=data.name, description="")
    elif data.kind == "page":
        row = NotebookPage(id=str(uuid4()), user_id=space.user_id, title=data.name,
                           blocks=[{"type":"markdown", "source":""}])
    else:
        if len(data.name) > 64:
            raise HTTPException(422, "知识库名称过长")
        row = KnowledgeGroup(id=str(uuid4()), user_id=space.user_id, name=data.name, notes=[], materials=[])
    db.add(row)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "创建失败，请检查名称是否重复") from exc
    entry = Entry(kind=data.kind, id=str(row.id), parent=data.parent)
    items = available(space, await inventory(db, space.user_id))
    await save(db, space, Manifest(name=space.name, version=data.version, items=[*items, entry]))
    return entry.model_dump()


async def scope(db, space):
    items = available(space, await inventory(db, space.user_id))
    ids = {kind: [r["id"] for r in items if r["kind"] == kind]
           for kind in ("goal", "page", "group", "material", "note")}
    for group in await db.scalars(select(KnowledgeGroup).where(
            KnowledgeGroup.user_id == space.user_id, KnowledgeGroup.id.in_(ids["group"]))):
        ids["material"].extend(group.materials)
        ids["note"].extend(group.notes)
    return dict(id=space.id, name=space.name, version=space.version, goal_id=space.goal_id,
                goal_ids=list(map(int, ids["goal"])), pages=ids["page"],
                materials=sorted(set(map(int, ids["material"]))), notes=sorted(set(map(int, ids["note"]))))


def goal_scope(payload):
    if payload.get("project_id"):
        return [payload["project_id"]]
    return (payload.get("agent_context", {}).get("workspace") or {}).get("goal_ids")


async def search_links(db, uid, space, args, limit):
    import json
    from sqlalchemy import or_
    from models.material import Material, MaterialChunk
    from models.note import Note

    current = await db.scalar(select(Workspace).where(
        Workspace.id == space["id"], Workspace.user_id == uid, Workspace.version == space["version"]))
    if not current:
        return []
    hits = []
    words = args.query.lower().split()[:5]
    for model, column, key in ((NotebookPage, NotebookPage.blocks, "pages"), (Note, Note.content_json, "notes")):
        stmt = select(model.title, column).where(model.user_id == uid, model.id.in_(space.get(key, [])))
        if args.filename:
            stmt = stmt.where(model.title == args.filename)
        rows = await db.stream(stmt.order_by(model.id))
        try:
            async for name, content in rows:
                if model == NotebookPage:
                    text = "\n".join(b.get("source", b.get("text", "")) for b in content)
                else:
                    text = json.dumps(content, ensure_ascii=False)
                for start in range((args.position-1)*1500, len(text), 1500):
                    part = text[start:start+1600]
                    if not words or any(w in part.lower() for w in words):
                        hits.append(dict(file=name, position=start//1500+1, text=part))
                        if len(hits) == limit:
                            return hits
        finally:
            await rows.close()
    stmt = select(Material.filename, MaterialChunk.chunk_index, MaterialChunk.content).join(MaterialChunk).where(
        Material.user_id == uid, Material.id.in_(space.get("materials", [])), Material.status == "success",
        MaterialChunk.chunk_index >= args.position-1)
    if args.filename:
        stmt = stmt.where(Material.filename == args.filename)
    if words:
        stmt = stmt.where(or_(*(MaterialChunk.content.icontains(w, autoescape=True) for w in words)))
    rows = await db.execute(stmt.order_by(Material.id, MaterialChunk.chunk_index).limit(limit-len(hits)))
    return hits + [dict(file=name, position=i+1, text=part) for name, i, part in rows]
