"""OpenAI-compatible endpoints. A job uses the owner's profiles for its entire lifetime."""
import asyncio
import base64
import http.client
import ipaddress
import json
import math
import os
import re
import socket
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException
from sqlalchemy import select

from config.env_conf import get_setting
from models.personal import ModelProfile


class ToolsUnsupported(Exception):
    """Retry a tool-enabled request using the JSON protocol."""


def cipher(user_id):
    root = os.getenv("LUMINA_MODEL_KEY") or get_setting("JWT_SECRET_KEY", "JWT_SECRET_KEY")
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=f"lumina/model-key/v1/{user_id}".encode()).derive(root.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def validate_endpoint(url):
    try:
        target = urlsplit(url)
        host, port = target.hostname, target.port
    except ValueError:
        raise HTTPException(422, "服务地址无效") from None
    if (not host or target.username is not None or target.password is not None or target.query or target.fragment
            or not re.fullmatch(r"[a-zA-Z0-9.\-]+", host) or not re.fullmatch(r"[/a-zA-Z0-9_.~-]*", target.path)
            or ".." in target.path or not url.isascii() or any(ord(c) <= 32 for c in url)):
        raise HTTPException(422, "请填写不含密钥、参数和账号的 API 基础地址")
    if host in {"127.0.0.1", "localhost"}:
        if (os.getenv("LUMINA_LOCAL_MODELS") != "1" or port not in {11434, 1234}
                or target.scheme != "http" or target.path.rstrip("/") != "/v1"):
            raise HTTPException(422, "本机模型需在自托管后端显式启用，支持 11434 或 1234 端口的 /v1")
    elif target.scheme != "https" or port not in (None, 443):
        raise HTTPException(422, "公网服务请使用 HTTPS 默认端口")
    return target


def public_ip(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for item in addresses:
        ip = ipaddress.ip_address(item[4][0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
                or isinstance(ip, ipaddress.IPv6Address) and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                    or ip in ipaddress.ip_network("64:ff9b::/96"))):
            raise HTTPException(422, "仅支持公网服务地址")
    return addresses[0][4][0]


@dataclass(frozen=True)
class Provider:
    endpoint: str
    model: str
    key: str = field(repr=False)
    dimension: int | None = None

    @classmethod
    def saved(cls, row):
        try:
            key = cipher(row.user_id).decrypt(row.secret.encode()).decode() if row.secret else ""
        except InvalidToken:
            raise HTTPException(409, "无法解密模型密钥，请在设置中重新填写") from None
        if not key and validate_endpoint(row.endpoint).scheme == "https":
            raise HTTPException(409, "当前模型缺少 API Key，请前往设置补充或切换模型")
        return cls(row.endpoint, row.model, key, row.dimension)

    def _post(self, path, body, timeout):
        target = validate_endpoint(self.endpoint)
        if target.scheme == "https":
            # Pin the checked IP for this connection while preserving TLS hostname checks.
            address = public_ip(target.hostname)
            conn = http.client.HTTPSConnection(target.hostname, timeout=timeout)
            conn._create_connection = lambda addr, *args: socket.create_connection((address, 443), timeout)
        else:
            conn = http.client.HTTPConnection("127.0.0.1", target.port, timeout=timeout)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        try:
            conn.request("POST", target.path.rstrip("/") + path, json.dumps(dict(model=self.model, **body)).encode(), headers)
            response = conn.getresponse()
            if response.status != 200:
                if body.get("tools") and response.status in {400, 422, 501}:
                    raise ToolsUnsupported()
                reason = {401: "密钥无效", 403: "没有访问权限", 404: "请检查地址和模型 ID",
                          429: "请求过于频繁或额度不足"}.get(response.status, "请检查服务地址和模型参数")
                raise HTTPException(422, f"模型服务返回 {response.status}，{reason}")
            limit = 8 * 1024 * 1024
            raw = response.read(limit + 1)
            if len(raw) > limit:
                raise HTTPException(422, "模型响应过大")
            return json.loads(raw)
        finally:
            conn.close()

    async def call(self, path, body, timeout):
        try:
            return await asyncio.wait_for(asyncio.to_thread(self._post, path, body, timeout), timeout + 1)
        except (OSError, http.client.HTTPException, ValueError, IndexError):
            raise HTTPException(422, "连接模型失败，请检查网络、证书和 API 地址") from None

    async def chat(self, messages, max_tokens, timeout=100, *, tools=None):
        body = dict(messages=messages, max_tokens=max_tokens)
        if tools:
            body["tools"] = tools
        data = await self.call("/chat/completions", body, timeout)
        try:
            message = data["choices"][0]["message"]
            if tools and message.get("tool_calls"):
                return message["tool_calls"]
            content = message["content"]
            if isinstance(content, str) and content.strip():
                return content
        except (KeyError, IndexError, TypeError, AttributeError):
            pass
        raise HTTPException(422, "模型未返回有效的对话内容")

    async def embed(self, texts, timeout=30):
        data = await self.call("/embeddings", dict(input=texts, encoding_format="float"), timeout)
        try:
            rows = sorted(data["data"], key=lambda r: r["index"])
            if [r["index"] for r in rows] != list(range(len(texts))):
                raise ValueError
            vectors = [row["embedding"] for row in rows]
            size = self.dimension or len(vectors[0])
            for v in vectors:
                if (not isinstance(v, list) or len(v) != size or not 1 <= size <= 16384 or not any(v)
                        or not all(type(x) in (float, int) and math.isfinite(x) for x in v)):
                    raise ValueError
            return vectors
        except (TypeError, IndexError, KeyError, OverflowError, ValueError):
            raise HTTPException(422, "向量结果不完整或维度变化，请重新测试模型") from None


profiles = ContextVar("model_profiles", default={})


async def active_profiles(db, uid):
    rows = await db.scalars(select(ModelProfile).where(ModelProfile.user_id == uid, ModelProfile.active.is_(True)))
    return {row.kind: row for row in rows}


@contextmanager
def using_profiles(rows):
    token = profiles.set(rows)
    try:
        yield
    finally:
        profiles.reset(token)
