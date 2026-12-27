from datetime import timedelta, datetime, time
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func

from config.db_conf import get_db
from config.time_conf import local_now
from crud.auth import get_current_user
from crud.ownership import lock_user
from models.study import Activity
from models.goals import LearningGoals
from models.schedules import Schedules
from models.note import Note
from models.personal import NotebookPage, CanvasPage
from models.path_node import PathNode
from models.material import Material
from models.conversation import Conversation
from utils.response import success_response
from utils.rate_limit import enforce_limit
from services.guide import Dialogue, suggest
from services.jobs import JobInputError, enqueue
from services.providers import active_profiles, using_profiles

router = APIRouter(prefix="/api/v1/study")


@router.post("/heartbeat")
async def heartbeat(user=Depends(get_current_user), db=Depends(get_db)):
    uid = user["id"]
    await lock_user(db, uid)
    now = local_now().replace(microsecond=0)
    today = now.date()
    row = await db.get(Activity, (uid, today))
    if row is None:
        previous = await db.get(Activity, (uid, today - timedelta(days=1)))
        midnight = datetime.combine(today, time.min)
        if previous and 0 < (now - previous.last_seen).total_seconds() <= 45:
            previous.seconds += int((midnight - previous.last_seen).total_seconds())
            start = midnight
        else:
            start = now
        row = Activity(user_id=uid, day=today, seconds=0, last_seen=start)
        db.add(row)
    elapsed = int((now - row.last_seen).total_seconds())
    if 0 < elapsed <= 45:
        row.seconds += elapsed
    row.last_seen = now
    await db.commit()
    return success_response(data=row.seconds)


@router.get("/activity")
async def activity(user=Depends(get_current_user), db=Depends(get_db)):
    today = local_now().date()
    owner = Activity.user_id == user["id"]
    rows = await db.scalars(select(Activity).where(owner, Activity.day >= today - timedelta(days=83)))
    days = {row.day: row.seconds for row in rows}
    total = await db.scalar(select(func.sum(Activity.seconds)).where(owner))
    return success_response(data=dict(total=total or 0, today=days.get(today, 0),
        week=sum(v for d,v in days.items() if d >= today - timedelta(days=today.weekday())),
        days=[dict(day=str(day), seconds=days.get(day, 0))
              for day in (today - timedelta(days=n) for n in reversed(range(84)))]))


@router.get("/search")
async def search(q: str = Query(min_length=1, max_length=100), user=Depends(get_current_user), db=Depends(get_db)):
    term = q.strip()
    if not term:
        return success_response(data=[])
    results = []
    for model, field, kind in (
        (LearningGoals, LearningGoals.title, "goal"),
        (Schedules, Schedules.title, "schedule"),
        (Material, Material.filename, "material"),
        (Note, Note.title, "note"),
        (NotebookPage, NotebookPage.title, "page"),
    ):
        columns = [model.id, field.label("title")]
        if kind == "schedule":
            columns.append(model.start_time)
        rows = await db.execute(select(*columns).where(
            model.user_id == user["id"], field.icontains(term, autoescape=True)
        ).order_by(model.id.desc()).limit(6))
        for row in rows:
            item = dict(kind=kind, id=row.id, title=row.title)
            if kind == "schedule":
                item["day"] = str(row.start_time.date())
            results.append(item)
    linked = await db.execute(
        select(CanvasPage.id, CanvasPage.title, CanvasPage.node_id, PathNode.goal_id)
        .join(PathNode, PathNode.id == CanvasPage.node_id)
        .join(LearningGoals, LearningGoals.id == PathNode.goal_id)
        .where(LearningGoals.user_id == user["id"], PathNode.archived_at.is_(None),
               CanvasPage.title.icontains(term, autoescape=True))
        .order_by(CanvasPage.updated_at.desc()).limit(6)
    )
    results.extend(dict(kind="linked", **row) for row in linked.mappings())
    return success_response(data=results)


@router.get("/history")
async def history(user=Depends(get_current_user), db=Depends(get_db),
                  q: str = Query(default="", max_length=100), offset: int = Query(default=0, ge=0)):
    title = func.substr(Conversation.messages[0]["content"].as_string(), 1, 48)
    query = select(Conversation.id, title.label("title")).where(
        Conversation.user_id == user["id"], title.is_not(None)
    )
    if q.strip():
        query = query.where(title.icontains(q.strip(), autoescape=True))
    rows = await db.execute(query.order_by(Conversation.updated_at.desc(), Conversation.id.desc())
                            .offset(offset).limit(50))
    return success_response(data=[dict(id=row.id, title=row.title) for row in rows])


@router.post("/guide/tasks", status_code=202)
async def submit_guide(data: Dialogue, user=Depends(get_current_user), db=Depends(get_db)):
    await enforce_limit("guide", str(user["id"]), 60, 3600)
    job_id = await enqueue(db, user["id"], "guide", data.model_dump(), scope="draft")
    await db.commit()
    return success_response(code=202, data={"task_id": job_id})


@router.post("/guide")
async def guide(data: Dialogue, user=Depends(get_current_user), db=Depends(get_db)):
    # Keep the synchronous contract for installed clients.
    await enforce_limit("guide", str(user["id"]), 60, 3600)
    try:
        with using_profiles(await active_profiles(db, user["id"])):
            return success_response(data=await suggest(data))
    except JobInputError as exc:
        raise HTTPException(502, str(exc)) from exc
