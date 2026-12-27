import asyncio
import logging
import os
from contextlib import asynccontextmanager
from time import monotonic
from uuid import uuid4

from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from redis.exceptions import RedisError

from config.cache_conf import redis_client
from config.db_conf import async_engine
from config.path_conf import FRONTEND_DIST, ensure_dirs
from migrate import SchemaNotReady, require_current_schema
from routers import canvas, library, model_settings, auth, checkins, goals, path_node, progress, schedules, tasks, user, study
from services.jobs import worker_loop
from utils.exception_header import register_exception_handlers

logger = logging.getLogger(__name__)
origins = [item.strip() for item in os.getenv(
    "ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",") if item.strip()]


@asynccontextmanager
async def lifespan(app):
    ensure_dirs()
    worker = asyncio.create_task(worker_loop()) if os.getenv("LUMINA_EMBEDDED_WORKER", "1") == "1" else None
    try:
        yield
    finally:
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        await redis_client.aclose()
        await async_engine.dispose()


class UploadLimit:
    """Limit multipart streams even when an intermediary strips Content-Length."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/api/v1/tasks/upload-material":
            return await self.app(scope, receive, send)
        from starlette.datastructures import Headers
        from starlette.formparsers import MultiPartException
        length = Headers(scope=scope).get("content-length")
        limit = 21 * 1024 * 1024
        if length is not None and (not length.isdecimal() or len(length) > 10 or int(length) > limit):
            return await JSONResponse({"message": "文件超过 20MB 限制"}, 413)(scope, receive, send)
        total = 0
        exceeded = False

        async def bounded():
            nonlocal total, exceeded
            event = await receive()
            total += len(event.get("body", b""))
            if total > limit:
                exceeded = True
                # Starlette closes temporary uploads on MultiPartException.
                raise MultiPartException("文件超过 20MB 限制")
            return event

        async def respond(event):
            if exceeded and event["type"] == "http.response.start":
                event["status"] = 413
            await send(event)

        await self.app(scope, bounded, respond)


app = FastAPI(title="Ariadne API", lifespan=lifespan)
app.add_middleware(UploadLimit)
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Validation errors may echo the entire request body, including an API key.
    if request.url.path.startswith("/api/v1/models"):
        return JSONResponse({"message": "请检查模型配置字段"}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.get("/health", include_in_schema=False)
@app.get("/api/health", include_in_schema=False)
async def health():
    return {"status": "ok"}


@app.get("/api/ready", include_in_schema=False)
async def ready():
    checks = {"mysql": "ok", "schema": "ok", "redis": "ok"}
    try:
        await require_current_schema()
    except SchemaNotReady:
        checks["schema"] = "migration_required"
    except SQLAlchemyError:
        checks.update(mysql="unavailable", schema="unchecked")
    try:
        await redis_client.ping()
    except RedisError:
        checks["redis"] = "unavailable"
    ready = all(status == "ok" for status in checks.values())
    return JSONResponse({"status": "ok" if ready else "unavailable", "checks": checks},
                        status_code=200 if ready else 503)


@app.middleware("http")
async def request_policy(request, call_next):
    request_id = uuid4().hex
    request.state.request_id = request_id
    started = monotonic()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    if request.url.path.startswith("/api/") and response.status_code >= 400:
        logger.warning("request_failed id=%s method=%s status=%s duration_ms=%d",
                       request_id, request.method, response.status_code, (monotonic() - started) * 1000)
    return response


from routers import agent

for router in (agent.router, auth.router, user.router, goals.router, path_node.router, path_node.flat_router,
               schedules.router, progress.router, checkins.router, tasks.router, study.router, canvas.router, library.router, model_settings.router, tasks.files):
    app.include_router(router)


if (FRONTEND_DIST / "index.html").is_file():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        root = FRONTEND_DIST.resolve()
        candidate = (root / full_path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(root / "index.html")


register_exception_handlers(app)
