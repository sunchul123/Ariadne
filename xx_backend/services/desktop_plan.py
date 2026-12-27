"""Local document parsing and reading plans, available only through desktop RPC."""
import asyncio
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from config.db_conf import get_db
from config.time_conf import local_now
from crud.auth import get_current_user
from crud.ownership import lock_user
from crud.schedules import overlapping_events
from models.schedules import Schedules
from models.user import UserPreferences
from services.calendar_rules import study_preferences
from utils.file_parser import check_suffix, extract_text
from utils.response import success_response

router = APIRouter(prefix="/api/v1/desktop")


@router.get("/mcp")
async def list_mcp(user=Depends(get_current_user)):
    from agent.mcp import options, config_path
    uid = user["id"]
    return success_response(data={"tools": options(uid), "path": str(config_path(uid))})


@router.get("/mcp/check")
async def check_mcp(key: str, user=Depends(get_current_user)):
    from agent.mcp import exchange
    return success_response(data=await exchange(user["id"], key))


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=190)]


def parse_attachment(content, suffix):
    # The renderer sends selected bytes, never a filesystem path to open.
    with TemporaryDirectory() as folder:
        path = Path(folder) / ("document" + suffix)
        path.write_bytes(content)
        return extract_text(path, suffix)


@router.post("/attachment")
async def attachment(file: UploadFile, user=Depends(get_current_user)):
    try:
        suffix = check_suffix(file.filename or "")
        limit = 20 * 1024 * 1024
        content = await file.read(limit + 1)
        if len(content) > limit:
            raise HTTPException(413, "单份资料不能超过 20 MB")
        text = await asyncio.to_thread(parse_attachment, content, suffix)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return success_response(data={"text": text})


class ReadingPlan(BaseModel):
    names: list[Name] = Field(min_length=1, max_length=30)
    approved_days: list[str] | None = Field(None, max_length=30)


@router.post("/reading-plan")
async def reading_plan(data: ReadingPlan, user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    pref = await db.scalar(select(UserPreferences).where(UserPreferences.user_id == uid))
    _, rest, budget = study_preferences(pref)
    if not budget:
        raise HTTPException(409, "请先在通用设置里增加每日学习时间")
    start = datetime.combine(local_now().date(), time.min)
    end = start + timedelta(days=60)
    rows = (await db.scalars(overlapping_events(uid, start, end).where(
        Schedules.status != "cancelled"))).all()
    # Use the same all-day representation as the existing calendar. Occupied dates
    # are skipped entirely so an accepted plan never displaces a manual event.
    days = []
    for i in range(60):
        day = start + timedelta(days=i)
        if day.weekday() in rest or any(e.start_time < day + timedelta(days=1) and e.end_time > day for e in rows):
            continue
        days.append(day)
        if len(days) == len(data.names):
            break
    if len(days) < len(data.names):
        raise HTTPException(409, "未来 60 天空闲日期不足，请减少文件数量或调整休息日")
    dates = [day.date().isoformat() for day in days]
    if data.approved_days is not None:
        if data.approved_days != dates:
            raise HTTPException(409, "安排已改变，请重新预览后再确认")
        db.add_all([Schedules(user_id=uid, source="manual", title="学习 · " + name,
                              start_time=day, end_time=day + timedelta(days=1))
                    for day, name in zip(days, data.names)])
        await db.commit()
    return success_response(data={"days": dates, "saved": data.approved_days is not None})
