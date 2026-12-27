import hashlib
import json
import tempfile

from fastapi import HTTPException
from sqlalchemy import select, update

from config.db_conf import AsyncSessionLocal
from crud.ownership import lock_user
from models.material import Material, MaterialChunk
from models.note import Note
from models.personal import ModelProfile
from models.study import NoteIndex
from services.jobs import finish
from services.providers import using_profiles
from utils.llm.llm_embedding import embed_texts
from utils.text_splitter import split_text


async def impact(db, uid):
    files = (await db.execute(select(Material.id, Material.chunk_count).where(
        Material.user_id == uid, Material.status == "success").order_by(Material.id))).all()
    notes = list(await db.scalars(select(Note.id).where(Note.user_id == uid).order_by(Note.id)))
    # Material text and notes are immutable. Reject stale previews before sending any data.
    stamp = hashlib.sha256(str((files, notes)).encode()).hexdigest()
    return dict(materials=len(files), chunks=sum(r.chunk_count for r in files), notes=len(notes), stamp=stamp)


async def profile(db, uid, key, kind=None):
    if not key:
        return None
    row = await db.get(ModelProfile, str(key))
    if not row or row.user_id != uid or kind and row.kind != kind:
        raise HTTPException(404, "模型配置不存在")
    return row


async def activate(db, uid, kind, target):
    await db.execute(update(ModelProfile).where(
        ModelProfile.user_id == uid, ModelProfile.kind == kind, ModelProfile.active.is_(True)
    ).values(active=False))
    if target:
        target.active = True


async def stage(uid, output):
    last = 0
    while True:
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(select(MaterialChunk.id, MaterialChunk.content).join(Material).where(
                Material.user_id == uid, Material.status == "success", MaterialChunk.id > last
            ).order_by(MaterialChunk.id).limit(50))).all()
        if not rows:
            break
        vectors = await embed_texts([row.content for row in rows])
        for row, vector in zip(rows, vectors, strict=True):
            output.write(json.dumps(["file", row.id, vector]) + "\n")
        last = rows[-1].id
    async with AsyncSessionLocal() as db:
        notes = (await db.execute(select(Note.id, Note.content_json).where(Note.user_id == uid))).all()
    for note in notes:
        parts = split_text(json.dumps(note.content_json, ensure_ascii=False))
        vectors = await embed_texts(parts)
        output.write(json.dumps(["note", note.id, vectors]) + "\n")


async def rebuild(job):
    uid = job.user_id

    async def verify(db):
        if (await impact(db, uid))["stamp"] != job.payload["stamp"]:
            raise HTTPException(409, "知识库内容有变化，请重新确认重建范围")
        return await profile(db, uid, job.payload["target"], "embedding")

    async with AsyncSessionLocal() as db:
        target = await verify(db)

    # Keep slow provider calls outside the write transaction. Failed jobs leave no partial index.
    with tempfile.TemporaryFile("w+t", encoding="utf8") as output:
        with using_profiles({"embedding": target}):
            await stage(uid, output)

        async def apply(db):
            await lock_user(db, uid)
            current = await verify(db)
            output.seek(0)
            batch = []
            for line in output:
                kind, key, data = json.loads(line)
                if kind == "file":
                    batch.append({"id": key, "embedding": data})
                    if len(batch) == 100:
                        await db.execute(update(MaterialChunk), batch)
                        batch.clear()
                else:
                    await db.merge(NoteIndex(note_id=key, vectors=data))
            if batch:
                await db.execute(update(MaterialChunk), batch)
            await activate(db, uid, "embedding", current)
            return {"active": job.payload["target"]}

        await finish(job, apply)
