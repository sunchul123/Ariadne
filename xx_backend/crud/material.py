import asyncio
import logging
from time import monotonic
from hashlib import sha256
from heapq import nlargest
from math import sqrt
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from config.db_conf import AsyncSessionLocal
from config.path_conf import UPLOAD_DIR, ensure_dirs
from crud.ownership import lock_user
from models.material import Material, MaterialChunk
from services.jobs import JobInputError, enqueue, finish, new_job_id
from utils.file_parser import check_suffix, extract_text
from utils.llm.llm_embedding import embed_texts
from utils.text_splitter import split_text

logger = logging.getLogger(__name__)
MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_CHUNKS = 1000
WRITE_SIZE = 256 * 1024


async def create_material_task(db, user_id, file):
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not filename or len(filename) > 255:
        raise HTTPException(422, "文件名无效")
    try:
        suffix = check_suffix(filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        ensure_dirs()
    except OSError as exc:
        raise HTTPException(503, "资料目录不可用，请检查 DATA_DIR 和服务账户权限") from exc
    job_id = new_job_id()
    path = UPLOAD_DIR / f"{job_id}{suffix}"
    digest = sha256()
    size = 0
    keep_file = False
    try:
        with path.open("xb") as out:
            while chunk := await file.read(WRITE_SIZE):
                size += len(chunk)
                if size > MAX_FILE_SIZE:
                    raise HTTPException(413, "文件超过 20MB 限制")
                digest.update(chunk)
                out.write(chunk)
        if not size:
            raise HTTPException(422, "文件内容为空")
        fingerprint = digest.hexdigest()
        await lock_user(db, user_id)
        existing = await db.scalar(select(Material.id).where(
            Material.user_id == user_id, Material.fingerprint == fingerprint,
            Material.status.in_(("processing", "success")),
        ).limit(1))
        if existing is not None:
            raise HTTPException(409, "此资料已上传或正在处理")
        db.add(Material(
            user_id=user_id, task_id=job_id, filename=filename, file_type=suffix,
            file_path=path.name, file_size=size, chunk_count=0, status="processing", fingerprint=fingerprint,
        ))
        await enqueue(db, user_id, "material", {"suffix": suffix}, job_id=job_id, locked=True)
        await db.commit()
        keep_file = True
    except OSError as exc:
        raise HTTPException(503, "资料写入失败，请检查服务器存储空间和目录权限") from exc
    finally:
        if not keep_file:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("upload_cleanup_failed id=%s", job_id)
    return job_id


async def process_material(job):
    started = monotonic()
    suffix = job.payload["suffix"]
    path = UPLOAD_DIR / f"{job.id}{suffix}"
    try:
        text = await asyncio.to_thread(extract_text, str(path), suffix)
    except ValueError as exc:
        raise JobInputError(str(exc)) from exc
    chunks = split_text(text)
    if not chunks or len(chunks) > MAX_CHUNKS:
        raise JobInputError(f"资料没有可索引的文本或超过 {MAX_CHUNKS} 个片段，请拆分后上传")
    parsed = monotonic()
    logger.info("material_parsed id=%s chunks=%d parse_ms=%d", job.id,len(chunks),(parsed-started)*1000)
    vectors = await embed_texts(chunks)
    logger.info("material_embedded id=%s embedding_ms=%d", job.id,(monotonic()-parsed)*1000)

    async def apply(db):
        material = await db.scalar(select(Material).where(
            Material.task_id == job.id, Material.user_id == job.user_id,
        ))
        if material is None:
            raise JobInputError("资料不存在")
        db.add_all([MaterialChunk(material_id=material.id, chunk_index=index, content=chunk, embedding=vector)
                    for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))])
        material.status = "success"
        material.chunk_count = len(chunks)
        return {"material_id": material.id, "filename": material.filename, "chunk_count": len(chunks)}

    await finish(job, apply)


async def list_materials(db, user_id):
    rows = await db.scalars(select(Material).where(Material.user_id == user_id)
                            .order_by(Material.created_at.desc(), Material.id.desc()))
    return [{key: getattr(row, key) for key in (
        "id", "filename", "file_type", "chunk_count", "status", "created_at", "error",
    )} for row in rows]


async def search_chunks(db, user_id, query_vector, top_k, material_ids=None):
    stmt = select(MaterialChunk, Material.filename).join(Material).where(
        Material.user_id == user_id, Material.status == "success",
    ).execution_options(yield_per=128)
    if material_ids is not None:
        stmt = stmt.where(Material.id.in_(material_ids))
    result = await db.stream(stmt)
    best = []
    async for rows in result.partitions(128):
        batch = await asyncio.to_thread(_score_batch, rows, query_vector)
        best = nlargest(top_k, [*best, *batch], key=lambda item: item["score"])
    return best


def _score_batch(rows, query_vector):
    norm = sqrt(sum(value * value for value in query_vector))
    scored = []
    for chunk, filename in rows:
        if len(chunk.embedding) != len(query_vector):
            continue
        magnitude = sqrt(sum(value * value for value in chunk.embedding)) * norm
        if not magnitude:
            continue
        score = sum(a * b for a, b in zip(query_vector, chunk.embedding)) / magnitude
        scored.append({"material_id": chunk.material_id, "filename": filename,
                       "chunk_index": chunk.chunk_index, "content": chunk.content, "score": round(score, 4)})
    return scored
