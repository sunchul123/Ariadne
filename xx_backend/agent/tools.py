"""Read-only capabilities. Tool arguments never select an account, path or endpoint."""
from dataclasses import dataclass
from datetime import date
from typing import Awaitable, Callable

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, or_
from agent.workspaces import goal_scope
from models.agent import Passage, Workspace

from config.db_conf import AsyncSessionLocal
from crud.goals import get_goals_list
from crud.ownership import owned_goal
from crud.path_node import PathTree
from crud.progress import get_overview
from crud.schedules import date_bounds, overlapping_events
from models.schedules import Schedules
from models.user import UserPreferences
from schemas.schedules import AIGenerateSchedule
from services.calendar_rules import study_preferences
from services.jobs import JobInputError
from services.scheduling import SchedulePreference, preview_schedule


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Goal(Args):
    goal_id: int = Field(gt=0)


class Window(Args):
    start_date: date
    end_date: date


class Preview(Window, Goal):
    replan: bool = False
    max_daily_tasks: int = Field(default=3, ge=1, le=30)
    skip_dates: list[date] = Field(default_factory=list, max_length=60)


class Document(Args):
    index: int = Field(ge=1, le=5)
    offset: int = Field(default=0, ge=0, le=500000)


class Search(Args):
    query: str = Field(default="", max_length=100)
    filename: str = Field(default="", max_length=512)
    position: int = Field(default=1, ge=1, le=500)


async def search_space(db, job, args):
    space = job.payload["agent_context"]["workspace"]
    stmt = select(Passage).join(Workspace).where(Workspace.user_id == job.user_id,
        Workspace.id == space["id"], Workspace.version == space["version"], Passage.position >= args.position)
    if args.filename:
        stmt = stmt.where(Passage.filename == args.filename)
    if args.query.strip():
        stmt = stmt.where(or_(*(Passage.content.icontains(word, autoescape=True)
                               for word in args.query.split()[:5])))
    rows = await db.scalars(stmt.order_by(Passage.position, Passage.filename).limit(3))
    hits = [{"file": p.filename, "position": p.position, "text": p.content} for p in rows]
    if len(hits) < 3:
        from agent.workspaces import search_links
        hits.extend(await search_links(db, job.user_id, space, args, 3-len(hits)))
    return {"passages": hits}


@dataclass(frozen=True)
class Tool:
    label: str
    description: str
    schema: type[Args]
    run: Callable[..., Awaitable[dict]]

    def spec(self, name):
        return {"type": "function", "function": {
            "name": name, "description": self.description, "parameters": self.schema.model_json_schema(),
        }}


async def goals(db, job, args):
    rows = await get_goals_list(db, job.user_id)
    allowed = goal_scope(job.payload)
    if allowed is not None:
        rows = [row for row in rows if row["id"] in allowed]
    return {"total": len(rows), "goals": [
        {key: row[key] for key in ("id", "title", "deadline", "status", "completed_nodes", "total_nodes")}
        for row in rows[-30:]]}


async def progress(db, job, args):
    if goal_scope(job.payload) is not None:
        return await goals(db, job, args)
    return await get_overview(job.user_id, db)


async def path(db, job, args):
    target = await owned_goal(db, args.goal_id, job.user_id)
    tree = await PathTree.load(db, target.id)
    pending = list(tree.ordered_leaves())
    return {"title": target.title, "remaining": len(pending),
            "next": [{"title": n.title, "status": n.status.value,
                      "estimated_hours": n.estimated_hours} for n in pending[:25]]}


async def schedule(db, job, args):
    start, end = date_bounds(args.start_date, args.end_date)
    allowed = goal_scope(job.payload)
    rows = (await db.scalars(overlapping_events(job.user_id, start, end).where(
        Schedules.goal_id.in_(allowed) if allowed is not None else True,
        Schedules.status != "cancelled").order_by(Schedules.start_time, Schedules.id).limit(41))).all()
    return {"truncated": len(rows) > 40, "events": [
        {"title": row.title, "day": row.start_time.date(), "minutes": row.planned_minutes,
         "status": row.status, "goal_id": row.goal_id}
        for row in rows[:40]]}


async def preferences(db, job, args):
    prefs = await db.scalar(select(UserPreferences).where(UserPreferences.user_id == job.user_id))
    _, rest, limit = study_preferences(prefs)
    return {"daily_minutes": limit, "rest_weekdays": [day + 1 for day in sorted(rest)]}


async def preview(db, job, args):
    data = AIGenerateSchedule(goal_id=args.goal_id, start_date=args.start_date, end_date=args.end_date, replan=args.replan)
    intent = SchedulePreference(max_daily_tasks=args.max_daily_tasks, skip_dates=args.skip_dates)
    result = await preview_schedule(db, job.user_id, data, intent)
    return {"planned_count": len(result["schedule"]), "backlog": len(result["unscheduled"]),
            "can_apply": result["can_apply"], "replaced": len(result["replaced"]),
            "needed_minutes": result["needed_minutes"], "free_minutes": result["free_minutes"],
            "first_entries": [{"day": e["day"], "title": e["title"], "minutes": e["minutes"]} for e in result["schedule"][:30]]}


async def document(db, job, args):
    docs = job.payload.get("documents") or []
    if args.index > len(docs):
        raise JobInputError("请从本轮附件列表选择资料")
    doc = docs[args.index - 1]
    return {"name": doc["name"], "length": len(doc["text"]),
            "excerpt": doc["text"][args.offset:args.offset + 4000]}


TOOLS = {
    "search_workspace": Tool("检索工作空间", "在本轮工作空间按关键词检索原文，可按文件名和起始片段号阅读", Search, search_space),
    "list_goals": Tool("查看学习目标", "最近的目标、编号、期限和完成数", Args, goals),
    "get_progress": Tool("查看学习进度", "查看总体完成情况与下一步知识点，完成不代表掌握", Args, progress),
    "get_learning_path": Tool("查看学习路径", "按学习顺序查看指定目标的待学节点", Goal, path),
    "get_schedule": Tool("查看日程", "查询日期区间内实际安排，含起止日期", Window, schedule),
    "get_preferences": Tool("查看学习偏好", "每日学习分钟数和休息日，周一为 1", Args, preferences),
    "preview_schedule": Tool("预览排程", "按时间预算试排已有路径，replan 可预览逾期及未来 AI 日程重排，应用需在日程页确认", Preview, preview),
    "read_document": Tool("阅读本轮附件", "读取本轮所选附件，编号从 1 开始，每次最多 4000 字", Document, document),
}


async def invoke(tool, job, arguments):
    try:
        args = tool.schema.model_validate(arguments)
        allowed = goal_scope(job.payload)
        if allowed is not None and hasattr(args, "goal_id") and args.goal_id not in allowed:
            return {"error": "只能查询当前 Work 项目"}
        async with AsyncSessionLocal() as db:
            result = await tool.run(db, job, args)
        return result
    except ValidationError:
        return {"error": "参数格式错误，请检查编号和日期范围"}
    except JobInputError as exc:
        return {"error": str(exc)}
    except HTTPException as exc:
        if exc.status_code not in (404, 422):
            raise
        return {"error": "记录不存在或参数无效"}
