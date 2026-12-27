"""Local stdio MCP client. Only the Electron bootstrap supplies a configuration directory."""
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError, model_validator

_root = None
VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def configure(folder: Path):
    global _root
    _root = folder


class Server(BaseModel):
    command: str
    args: list[str] = Field(default_factory=list, max_length=32)
    tools: list[str] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def executable(self):
        if not Path(self.command).is_absolute() or not Path(self.command).is_file():
            raise ValueError("使用绝对路径")
        if sys.platform == "win32" and Path(self.command).suffix.lower() != ".exe":
            raise ValueError("使用 exe")
        return self


def config_path(uid):
    if _root is None:
        raise HTTPException(403, "MCP 仅在桌面端可用")
    return _root / f"mcp-{int(uid)}.json"


def servers(uid):
    path = config_path(uid)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))["servers"]
        if not isinstance(raw, dict) or len(raw) > 12 or any(not k or "/" in k for k in raw):
            raise ValueError()
        parsed = {k: Server.model_validate(v) for k, v in raw.items()}
        if any(not tool or len(name)+1+len(tool)>100 for name, srv in parsed.items() for tool in srv.tools):
            raise ValueError()
        return parsed
    except (ValueError, OSError, TypeError, KeyError, ValidationError):
        raise HTTPException(422, "无法读取 MCP 配置，请检查路径、工具白名单与 JSON 格式") from None


def options(uid):
    return [{"id": f"{name}/{tool}", "server": name, "tool": tool}
            for name, srv in servers(uid).items() for tool in srv.tools]


def selected(uid, key):
    match = next((row for row in options(uid) if row["id"] == key), None)
    if not match:
        raise HTTPException(422, "请重新选择 MCP 工具")
    return match


@asynccontextmanager
async def open_tool(uid, key):
    choice = selected(uid, key)
    srv = servers(uid)[choice["server"]]
    env = {k: os.environ[k] for k in ("PATH", "TEMP", "TMP", "SystemRoot", "HOME", "USERPROFILE", "LANG")
           if k in os.environ}
    env["PYTHONUTF8"] = "1"
    proc = await asyncio.create_subprocess_exec(
        srv.command, *srv.args, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=1024*1024,
        **({"creationflags": 0x08000000} if sys.platform == "win32" else {}))
    serial = 0

    async def send(message):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        await proc.stdin.drain()

    async def request(method, params):
        nonlocal serial
        serial += 1
        await send(dict(id=serial, method=method, params=params))
        for _ in range(80):
            response = json.loads(await proc.stdout.readline())
            if not isinstance(response, dict):
                raise ValueError()
            if "method" in response:
                if "id" in response:
                    result = {"result": {}} if response["method"] == "ping" else {
                        "error": {"code": -32601, "message": "Unsupported method"}}
                    await send(dict(id=response["id"], **result))
                continue
            if response.get("id") == serial:
                return response["result"]
        raise ValueError()

    try:
        info = await request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                            "clientInfo": {"name": "Lumina", "version": "2.0"}})
        if info.get("protocolVersion") not in VERSIONS:
            raise ValueError()
        await send({"method": "notifications/initialized"})
        cursor = {}
        for _ in range(10):
            page = await request("tools/list", cursor)
            for item in page["tools"]:
                if item["name"] != choice["tool"]:
                    continue
                if item.get("annotations", {}).get("readOnlyHint") is not True:
                    raise HTTPException(422, "MCP 工具未声明只读，已拒绝调用")
                yield item, request
                return
            if not page.get("nextCursor"):
                break
            cursor = {"cursor": page["nextCursor"]}
        raise HTTPException(422, "MCP 服务没有提供所选工具")
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 1)
        except TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()


async def exchange(uid, key, arguments=None):
    try:
        async with asyncio.timeout(15):
            async with open_tool(uid, key) as (tool, request):
                if arguments is None:
                    schema = tool["inputSchema"]
                    if schema.get("type") != "object" or len(json.dumps(schema)) > 12000:
                        raise ValueError()
                    return {"description": str(tool.get("description", ""))[:500], "parameters": schema}
                result = await request("tools/call", {"name": tool["name"], "arguments": arguments})
                if result.get("isError"):
                    return {"error": "外部工具未成功处理请求"}
                text = "\n".join(item["text"] for item in result.get("content", []) if item["type"] == "text")
                return {"text": (text or json.dumps(result.get("structuredContent"), ensure_ascii=False))[:5000]}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, TimeoutError):
        raise HTTPException(422, "MCP 服务不可用、超时或协议不兼容，请检查本机配置") from None
