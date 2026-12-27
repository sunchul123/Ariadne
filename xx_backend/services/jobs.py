import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from openai import APIStatusError, APIConnectionError, InternalServerError, RateLimitError
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import ProgrammingError, SQLAlchemyError

from config.db_conf import AsyncSessionLocal
from config.time_conf import utc_now
from crud.ownership import lock_user
from migrate import SchemaNotReady, require_current_schema
from models.job import Job
from models.material import Material
from services.providers import active_profiles, using_profiles

logger = logging.getLogger(__name__)
PENDING = ("queued", "running")
JOB_TIMEOUT = max(30, min(900, int(os.getenv("LUMINA_JOB_TIMEOUT", "300"))))
MAX_ATTEMPTS = 3
USER_HOURLY_LIMIT = max(1, int(os.getenv("LUMINA_USER_JOB_HOURLY_LIMIT", "30")))
RESULT_RETENTION_DAYS = max(1, int(os.getenv("LUMINA_JOB_RETENTION_DAYS", "7")))


@dataclass(frozen=True)
class ClaimedJob:
    id: str
    user_id: int
    kind: str
    payload: dict
    token: str
    checkpoint: dict | None = None


class JobInputError(ValueError):
    pass


def new_job_id():
    return str(uuid4())


def worker_key():
    from config.db_conf import async_engine
    return f"lumina:local-worker:{async_engine.url.database}"


async def local_worker_online():
    # Only the Windows split launcher requires a heartbeat. Keep existing
    # embedded / systemd configurations independent of this opt-in check.
    if os.getenv("LUMINA_LOCAL_WORKER_CHECK") != "1":
        return True
    from config.cache_conf import redis_client
    from redis.exceptions import RedisError
    try:
        return bool(await redis_client.get(worker_key()))
    except RedisError:
        return False


async def enqueue(db, user_id, kind, payload, *, scope=None, job_id=None, locked=False):
    if not await local_worker_online():
        raise HTTPException(503, "AI 任务服务未就绪，请检查 Redis 和 start-worker.bat 窗口。普通学习功能仍可使用。")
    if not locked:
        await lock_user(db, user_id)
    if kind in ("qa", "material", "note") and await db.scalar(select(Job.id).where(
            Job.user_id == user_id, Job.kind == "reindex", Job.state.in_(PENDING)).limit(1)):
        raise HTTPException(409, "知识库正在重建，请稍后再试")
    if scope is not None:
        existing = await db.scalar(select(Job).where(
            Job.user_id == user_id, Job.kind == kind, Job.scope == scope, Job.state.in_(PENDING),
        ).order_by(Job.created_at).limit(1))
        if existing:
            if existing.payload != payload:
                raise HTTPException(409, "已有同类任务正在处理")
            return existing.id
    now = utc_now()
    count = await db.scalar(select(func.count(Job.id)).where(
        Job.user_id == user_id, Job.created_at >= now - timedelta(hours=1)
    ))
    if count >= USER_HOURLY_LIMIT:
        raise HTTPException(429, "AI 任务过于频繁，请稍后重试")
    job_id = job_id or new_job_id()
    db.add(Job(id=job_id, user_id=user_id, kind=kind, payload=payload, scope=scope,
               created_at=now, available_at=now))
    return job_id


async def read_job(db, user_id, job_id):
    job = await db.scalar(select(Job).where(Job.id == job_id, Job.user_id == user_id))
    if job is None:
        raise HTTPException(404, "任务不存在")
    waiting = job.state in PENDING and not await local_worker_online()
    # Only expose server-authored labels. Pending results may contain private tool observations.
    progress = (job.result or {}).get("progress") if job.state in PENDING else None
    return {"task_id": job.id, "status": "processing" if job.state in PENDING else job.state,
            "phase": "worker_offline" if waiting else job.state, "attempts": job.attempts,
            "progress": progress, "result": job.result if job.state == "success" else None, "error": job.error}


async def cancel_chat(db, user_id, job_id):
    result = await db.execute(update(Job).where(
        Job.id == job_id, Job.user_id == user_id, Job.kind == "qa", Job.state.in_(PENDING),
    ).values(state="failed", token=None, payload={}, result=None, error="任务已停止", available_at=utc_now()))
    await db.commit()
    if not result.rowcount:
        row = await db.scalar(select(Job.id).where(Job.id == job_id, Job.user_id == user_id, Job.kind == "qa"))
        if not row:
            raise HTTPException(404, "对话任务不存在")
        return await read_job(db, user_id, job_id)
    return {"task_id": job_id, "status": "failed", "error": "任务已停止"}


async def save_checkpoint(job, state, progress):
    async with AsyncSessionLocal.begin() as db:
        changed = await db.execute(update(Job).where(
            Job.id == job.id, Job.user_id == job.user_id, Job.state == "running", Job.token == job.token,
        ).values(result={"checkpoint": state, "progress": progress}))
        if not changed.rowcount:
            raise JobInputError("任务已停止或已由其他工作进程接管")


async def resume_desktop_chats():
    # Electron holds the single-instance lock. Invalidate the old engine's leases on restart.
    async with AsyncSessionLocal.begin() as db:
        await db.execute(update(Job).where(Job.kind == "qa", Job.state == "running").values(
            state="queued", token=None, available_at=utc_now()))


async def claim_job():
    async with AsyncSessionLocal.begin() as db:
        now = utc_now()
        job = await db.scalar(select(Job).where(
            Job.state.in_(PENDING), Job.available_at <= now,
        ).order_by(Job.available_at, Job.created_at).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        # SQLite has no SELECT FOR UPDATE. Stop a cancelled row being claimed from a stale read.
        locked = await db.execute(update(Job).where(
            Job.id == job.id, Job.state.in_(PENDING), Job.available_at <= now, Job.token == job.token,
        ).values(available_at=now + timedelta(seconds=JOB_TIMEOUT + 30)))
        if not locked.rowcount:
            return None
        if job.attempts >= MAX_ATTEMPTS:
            await mark_failed(db, job, "任务中断次数过多，请重新提交")
            return None
        job.state = "running"
        job.token = new_job_id()
        job.attempts += 1
        logger.info("job_claim id=%s kind=%s attempt=%d age_ms=%d", job.id, job.kind,
                    job.attempts, (now - job.created_at).total_seconds() * 1000)
        return ClaimedJob(job.id, job.user_id, job.kind, job.payload, job.token,
                          (job.result or {}).get("checkpoint"))


async def finish(job, apply):
    async with AsyncSessionLocal.begin() as db:
        # SQLite ignores FOR UPDATE. Claim the write transaction before any business mutation.
        if job.kind == "qa":
            locked = await db.execute(update(Job).where(
                Job.id == job.id, Job.user_id == job.user_id, Job.token == job.token, Job.state == "running",
            ).values(result=None))
            if not locked.rowcount:
                return False
        row = await current_claim(db, job)
        if row is None:
            return False
        row.result = await apply(db)
        row.state = "success"
        row.token = None
        row.payload = {}
        row.available_at = utc_now()
        return True


async def current_claim(db, job):
    return await db.scalar(select(Job).where(
        Job.id == job.id, Job.token == job.token, Job.state == "running",
    ).with_for_update())


async def mark_failed(db, row, message):
    if row.kind == "material":
        material = await db.scalar(select(Material).where(
            Material.task_id == row.id, Material.user_id == row.user_id
        ))
        if material is not None:
            material.status = "failed"
            material.error = message
    row.state = "failed"
    row.result = None
    row.error = message
    row.token = None
    row.payload = {}
    row.available_at = utc_now()


async def fail(job, exc):
    retryable = job.kind != "reindex" and isinstance(exc, (TimeoutError, APIConnectionError, InternalServerError, RateLimitError))
    if isinstance(exc, JobInputError) or isinstance(exc, HTTPException) and exc.status_code < 500:
        message = str(exc.detail if isinstance(exc, HTTPException) else exc)[:500]
    elif isinstance(exc, (ImportError, RuntimeError)) and "socksio" in str(exc).lower():
        message = "后端缺少 SOCKS 代理依赖，请安装 requirements.txt 中的 socksio 后重启后端和任务服务"
    elif job.kind == "material" and isinstance(exc, (FileNotFoundError, PermissionError)):
        message = "处理服务无法读取资料，请检查后端与 worker 的 DATA_DIR 是否一致且可读写"
    elif isinstance(exc, APIStatusError):
        service = "向量" if job.kind == "material" else "模型"
        hint = {401: "请检查密钥", 403: "请检查账户权限", 404: "请检查服务地址和模型名",
                429: "请检查额度或稍后重试"}.get(exc.status_code, "请检查服务配置或稍后重试")
        message = f"{service}服务返回 {exc.status_code}，{hint}"
    elif retryable:
        message = "模型连接失败或处理超时，请检查服务连通性或缩小任务范围"
    else:
        message = "任务处理失败，请稍后重试"
    # Record where the failure occurred without logging prompts, API keys or provider responses.
    origin = exc.__traceback__
    while origin and origin.tb_next:
        origin = origin.tb_next
    location = (f"{os.path.basename(origin.tb_frame.f_code.co_filename)}:{origin.tb_lineno}"
                if origin else "unknown")
    logger.warning("job_failed id=%s kind=%s type=%s retryable=%s at=%s", job.id, job.kind,
                   type(exc).__name__, retryable, location)
    async with AsyncSessionLocal.begin() as db:
        row = await current_claim(db, job)
        if row is None:
            return
        if retryable and row.attempts < MAX_ATTEMPTS:
            row.state = "queued"
            row.token = None
            row.available_at = utc_now() + timedelta(seconds=10 * row.attempts)
        else:
            await mark_failed(db, row, message)


async def worker_loop():
    # SQLite has no row-level SKIP LOCKED. Keep a single consumer there.
    from config.db_conf import async_engine
    count = 1 if async_engine.dialect.name == "sqlite" else max(
        1, min(8, int(os.getenv("LUMINA_WORKER_CONCURRENCY", "2"))))
    async with asyncio.TaskGroup() as workers:
        for slot in range(count):
            workers.create_task(_consume(slot))


async def run_chat(job, handler):
    # A cancelled request must not occupy the only local worker for the entire model timeout.
    task = asyncio.create_task(handler(job))
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=1.5)
            if done:
                break
            async with AsyncSessionLocal() as db:
                active = await db.scalar(select(Job.id).where(
                    Job.id == job.id, Job.token == job.token, Job.state == "running"))
            if not active:
                return
        return await task
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def _consume(slot):
    from services.reindex import rebuild
    from services.guide import process_guide
    from crud.material import process_material
    from crud.qa import process_note, process_qa
    from services.planning import generate_path
    from services.scheduling import generate_schedule

    handlers = {"guide": process_guide, "reindex": rebuild, "path": generate_path, "schedule": generate_schedule, "material": process_material,
                "qa": process_qa, "note": process_note}
    cleanup_at = utc_now()
    verified_schema = False
    last_schema_error = None
    while True:
        if not verified_schema:
            try:
                await require_current_schema()
            except (SchemaNotReady, SQLAlchemyError) as exc:
                reason = str(exc) if isinstance(exc, SchemaNotReady) else type(exc).__name__
                if reason != last_schema_error:
                    logger.warning("job_worker_waiting_for_database reason=%s", reason)
                last_schema_error = reason
                await asyncio.sleep(10)
                continue
            verified_schema = True
            if last_schema_error:
                logger.info("job_worker_database_ready")
                last_schema_error = None
        try:
            if slot == 0 and utc_now() >= cleanup_at:
                async with AsyncSessionLocal.begin() as db:
                    await db.execute(delete(Job).where(
                        Job.state.in_(("success", "failed")),
                        Job.available_at < utc_now() - timedelta(days=RESULT_RETENTION_DAYS),
                    ))
                cleanup_at = utc_now() + timedelta(hours=1)
            job = await claim_job()
            if job is None:
                await asyncio.sleep(1)
                continue
            started = utc_now()
            try:
                async with AsyncSessionLocal() as db:
                    config = await active_profiles(db, job.user_id)
                with using_profiles(config):
                    handler = handlers[job.kind]
                    work = run_chat(job, handler) if job.kind == "qa" else handler(job)
                    await asyncio.wait_for(work, timeout=JOB_TIMEOUT)
            except Exception as exc:
                await fail(job, exc)
            else:
                logger.info("job_finished id=%s kind=%s duration_ms=%d", job.id, job.kind,
                            (utc_now() - started).total_seconds() * 1000)
        except ProgrammingError as exc:
            if getattr(exc.orig, "args", ())[:1] == (1146,):
                verified_schema = False
                continue
            logger.error("job_worker_query_failed driver_code=%s", getattr(exc.orig, "args", (None,))[0])
            await asyncio.sleep(5)
        except Exception as exc:
            logger.error("job_worker_error type=%s", type(exc).__name__)
            await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(worker_loop())
