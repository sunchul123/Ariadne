import os
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, StringConstraints
from sqlalchemy import select

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.ownership import lock_user
from models.job import Job
from models.personal import ModelProfile
from services.jobs import PENDING, enqueue
from services.providers import Provider, cipher, validate_endpoint
from services.reindex import activate, impact, profile
from utils.rate_limit import enforce_limit
from utils.response import success_response

Kind = Literal["chat", "embedding"]


class Draft(BaseModel):
    kind: Kind
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    endpoint: str = Field(min_length=1, max_length=512)
    model: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    api_key: SecretStr = Field(default=SecretStr(""), max_length=2048)
    id: UUID | None = None


class Choice(BaseModel):
    kind: Kind
    id: UUID | None = None
    confirmed_stamp: str | None = None


def secure(request):
    local = request.client and request.client.host in ("127.0.0.1", "::1") and request.url.hostname in (
        "localhost", "127.0.0.1", "::1")
    return bool(local or request.url.scheme == "https")


def protect_changes(request: Request):
    if request.method != "GET" and not secure(request):
        raise HTTPException(403, "请通过 HTTPS 或本机访问模型设置")


router = APIRouter(prefix="/api/v1/models", dependencies=[Depends(protect_changes)])


async def idle(db, uid):
    await lock_user(db, uid)
    if await db.scalar(select(Job.id).where(Job.user_id == uid, Job.state.in_(PENDING)).limit(1)):
        raise HTTPException(409, "有 AI 任务尚未完成，请稍后再修改模型")


async def draft_provider(data, uid, db):
    endpoint = data.endpoint.strip().rstrip("/")
    target = validate_endpoint(endpoint)
    endpoint = target.geturl()
    key = data.api_key.get_secret_value().strip()
    row = await profile(db, uid, data.id, data.kind)
    if row and not key and row.secret:
        if row.endpoint != endpoint:
            raise HTTPException(422, "更换服务地址时请重新输入密钥")
        key = Provider.saved(row).key
    if not key and target.scheme == "https":
        raise HTTPException(422, "请填写 API Key")
    if key and (not key.isascii() or not key.isprintable()):
        raise HTTPException(422, "密钥格式无效")
    return Provider(endpoint, data.model, key), row


async def probe(provider, kind, uid):
    await enforce_limit("model-test", str(uid), 40, 3600)
    if kind == "chat":
        await provider.chat([{"role": "user", "content": "Reply with OK."}], 128, timeout=15)
        return None
    return len((await provider.embed(["Ariadne connection test"], timeout=15))[0])


@router.get("")
async def settings(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    rows = await db.scalars(select(ModelProfile).where(ModelProfile.user_id == uid).order_by(ModelProfile.name))
    last = await db.scalar(select(Job).where(Job.user_id == uid, Job.kind == "reindex")
                           .order_by(Job.created_at.desc()).limit(1))
    return success_response(data={
        "profiles": [dict(id=r.id, kind=r.kind, name=r.name, endpoint=r.endpoint, model=r.model,
                          dimension=r.dimension, active=r.active, has_key=bool(r.secret)) for r in rows],
        "defaults": {"chat": os.getenv("DEEPSEEK_MODEL", "deepseek-flash"), "embedding": "text-embedding-v4"},
        "impact": await impact(db, uid), "secure": secure(request),
        "local": os.getenv("LUMINA_LOCAL_MODELS") == "1",
        "rebuild": dict(id=last.id, state=last.state, error=last.error) if last else None,
    })


@router.post("/test")
async def test(data: Draft, user=Depends(get_current_user), db=Depends(get_db)):
    provider, _ = await draft_provider(data, user["id"], db)
    await db.commit()
    return success_response(data={"dimension": await probe(provider, data.kind, user["id"])})


@router.post("")
async def save(data: Draft, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    provider, row = await draft_provider(data, uid, db)
    if row and row.active and (row.endpoint, row.model) != (provider.endpoint, provider.model):
        raise HTTPException(409, "当前模型只能更新名称和密钥，请新增配置后再切换")
    snapshot = (row.endpoint, row.model, row.secret) if row else None
    await db.commit()
    # Verify the actual payload, including the embedding dimension, even for direct API clients.
    dimension = await probe(provider, data.kind, uid)
    await idle(db, uid)
    if row:
        row = await db.scalar(select(ModelProfile).where(
            ModelProfile.id == str(data.id), ModelProfile.user_id == uid).execution_options(populate_existing=True))
        if row is None or (row.endpoint, row.model, row.secret) != snapshot:
            raise HTTPException(409, "配置已更新，请刷新后重试")
        if row.active and (row.endpoint, row.model, row.dimension) != (provider.endpoint, provider.model, dimension):
            raise HTTPException(409, "当前模型已变化，请新增配置后再切换")
    else:
        row = ModelProfile(user_id=uid, id=str(uuid4()), kind=data.kind)
        db.add(row)
    row.name, row.endpoint, row.model = data.name, provider.endpoint, provider.model
    row.dimension = dimension
    row.secret = cipher(uid).encrypt(provider.key.encode()).decode() if provider.key else None
    await db.commit()
    return success_response(data={"id": row.id})


@router.post("/activate")
async def switch(data: Choice, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await idle(db, uid)
    row = await profile(db, uid, data.id, data.kind)
    if row and not row.secret and row.endpoint.startswith("https://"):
        raise HTTPException(409, "请先填写 API Key")
    if data.kind == "embedding":
        scope = await impact(db, uid)
        if scope["materials"] or scope["notes"]:
            if data.confirmed_stamp != scope["stamp"]:
                raise HTTPException(409, "请刷新后确认重建范围和费用")
            task_id = await enqueue(db, uid, "reindex", dict(target=row.id if row else None, stamp=scope["stamp"]),
                                    scope="embedding", locked=True)
            await db.commit()
            return success_response(202, {"task_id": task_id})
    await activate(db, uid, data.kind, row)
    await db.commit()
    return success_response()


@router.delete("/{profile_id}/key")
async def forget_key(profile_id: UUID, user=Depends(get_current_user), db=Depends(get_db)):
    await idle(db, user["id"])
    row = await profile(db, user["id"], profile_id)
    row.secret = None
    await db.commit()
    return success_response()


@router.delete("/{profile_id}")
async def remove(profile_id: UUID, user=Depends(get_current_user), db=Depends(get_db)):
    await idle(db, user["id"])
    row = await profile(db, user["id"], profile_id)
    if row.active:
        raise HTTPException(409, "请先切换默认模型再删除")
    await db.delete(row)
    await db.commit()
    return success_response()
