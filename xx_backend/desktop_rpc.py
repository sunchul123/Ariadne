"""Private stdio transport for the Electron client. Never listens on a TCP port."""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys
import traceback
from urllib.parse import urlsplit

MAX_BODY = 21 * 1024 * 1024
MAX_LINE = 30 * 1024 * 1024


async def dispatch(client, method, params):
    if method != "api.request":
        raise ValueError("unknown method")
    path = params["path"]
    url = urlsplit(path)
    if (url.netloc or url.scheme or url.fragment or "\\" in path or ".." in url.path.split("/")
            or not path.startswith(("/api/v1/", "/api/notes/", "/api/ready"))):
        raise ValueError("invalid path")
    verb = params["verb"]
    if verb not in ("GET", "POST", "PATCH", "PUT", "DELETE"):
        raise ValueError("invalid verb")
    body = base64.b64decode(params.get("body", ""), validate=True)
    if len(body) > MAX_BODY:
        raise ValueError("payload too large")
    headers = {k: v for k, v in params.get("headers", {}).items()
               if k in ("content-type", "authorization")}
    response = await client.request(verb, path, content=body, headers=headers)
    return dict(status=response.status_code, mime=response.headers.get("content-type", "application/json"),
                body=base64.b64encode(response.content).decode("ascii"))


async def serve(root, reader, writer, configure=None):
    root.mkdir(parents=True, exist_ok=True)
    # Secrets arrive through the inherited pipe, never command line arguments.
    init = json.loads(reader.readline(4096))
    if init["method"] != "initialize" or len(init["params"]["secret"]) != 96:
        raise ValueError("invalid initialization")
    os.environ.update(DATA_DIR=str(root), LUMINA_SQLITE=str(root / "study.db"),
                      JWT_SECRET_KEY=init["params"]["secret"], ALLOWED_ORIGINS="",
                      LUMINA_LOCAL_MODELS="1", LUMINA_EMBEDDED_WORKER="1",
                      LUMINA_WEB=str(root / "no-web"))
    os.environ.pop("LUMINA_MODEL_KEY", None)
    if getattr(sys, "frozen", False):
        os.environ["WEASYPRINT_DLL_DIRECTORIES"] = sys._MEIPASS
    from httpx2 import ASGITransport, AsyncClient
    from migrate import main as migrate
    if await migrate():
        raise RuntimeError("migration failed")
    from main import app, lifespan
    from services.desktop_plan import router
    from agent import mcp
    mcp.configure(root)
    from services.jobs import resume_desktop_chats
    app.include_router(router)
    await resume_desktop_chats()
    if configure:
        configure()

    def send(message):
        writer.write(json.dumps({"jsonrpc": "2.0", **message}, separators=(",", ":")).encode() + b"\n")
        writer.flush()

    async def handle(line):
        rid = None
        try:
            request = json.loads(line)
            rid = request["id"]
            result = await dispatch(client, request["method"], request["params"])
            send({"id": rid, "result": result})
        except Exception:
            send({"id": rid, "error": {"code": -32603, "message": "本地请求失败"}})

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with lifespan(app), AsyncClient(transport=transport, base_url="http://localhost", trust_env=False) as client:
        send({"id": init["id"], "result": True})
        pending = set()
        while line := await asyncio.to_thread(reader.readline, MAX_LINE):
            if not line.endswith(b"\n"):
                raise ValueError("oversize request")
            if len(pending) >= 32:
                await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            task = asyncio.create_task(handle(line))
            pending.add(task)
            task.add_done_callback(pending.discard)
        await asyncio.gather(*pending)


def main(configure=None):
    writer = sys.stdout.buffer
    sys.stdout = sys.stderr  # keep migrations and third-party logs off the RPC pipe
    try:
        service = serve(Path(sys.argv[1]).resolve(), sys.stdin.buffer, writer, configure)
        asyncio.run(service)
    except Exception:
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
