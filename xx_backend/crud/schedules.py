from datetime import datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, select

from config.time_conf import as_local
from crud.ownership import lock_user, owned_node
from crud.path_node import PathTree
from crud.progress import sync_node_sessions
from models.goals import LearningGoals
from models.path_node import PathNode
from models.schedules import Schedules
from schemas.schedules import check_date_range


def date_bounds(start, end):
    try:
        check_date_range(start, end)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min)


def overlapping_events(user_id, start, end):
    return select(Schedules).where(
        Schedules.user_id == user_id, Schedules.start_time < end, Schedules.end_time > start
    )


async def get_schedules_crud(start_date, end_date, user_id, db):
    start, end = date_bounds(start_date, end_date)
    stmt = (
        overlapping_events(user_id, start, end)
        .add_columns(PathNode.title, PathNode.description)
        .outerjoin(PathNode, and_(
            PathNode.id == Schedules.node_id,
            select(LearningGoals.id).where(
                LearningGoals.id == PathNode.goal_id, LearningGoals.user_id == user_id,
            ).exists(),
        ))
        .order_by(Schedules.start_time, Schedules.id)
    )
    rows = await db.execute(stmt)
    fields = ("id", "user_id", "goal_id", "node_id", "title", "description",
              "start_time", "end_time", "status", "source", "planned_minutes")
    return [dict(
        {field: getattr(event, field) for field in fields},
        node_title=title, node_description=description,
    ) for event, title, description in rows]


async def owned_event(db, event_id, user_id):
    event = await db.scalar(select(Schedules).where(
        Schedules.id == event_id, Schedules.user_id == user_id
    ))
    if event is None:
        raise HTTPException(404, "日程不存在")
    return event


async def validate_events(db, user_id, events):
    for event in events:
        if event.start_time >= event.end_time:
            raise HTTPException(422, "结束时间须晚于开始时间")
    # Manual events can intentionally overlap. Reject exact duplicates of a linked study session.
    for event in events:
        if event.status == "cancelled" or event.node_id is None:
            continue
        duplicate = await db.scalar(select(Schedules.id).where(
            Schedules.user_id == user_id, Schedules.node_id == event.node_id,
            Schedules.start_time == event.start_time, Schedules.end_time == event.end_time,
            Schedules.status != "cancelled", Schedules.id != event.id,
        ).limit(1))
        if duplicate is not None:
            raise HTTPException(409, "同一学习节点已在该时段安排日程")


async def sync_linked_nodes(db, user_id, ids):
    for node_id in sorted(ids - {None}):
        node = await owned_node(db, node_id, user_id, include_archived=True)
        await sync_node_sessions(db, await PathTree.load(db, node.goal_id), node)


async def create_schedules_by_user(data, user_id, db):
    await lock_user(db, user_id)
    node = await owned_node(db, data.node_id, user_id) if data.node_id is not None else None
    fields = data.model_dump(exclude={"start_time", "end_time"})
    event = Schedules(
        **fields, user_id=user_id, goal_id=node.goal_id if node else None,
        start_time=as_local(data.start_time), end_time=as_local(data.end_time),
    )
    db.add(event)
    await db.flush()
    await validate_events(db, user_id, [event])
    if node:
        await sync_linked_nodes(db, user_id, {node.id})
    await db.commit()
    return event


def apply_patch(event, data):
    original = event.start_time, event.end_time, event.title, event.description
    for key, value in data.model_dump(exclude_unset=True, exclude={"id", "node_id"}).items():
        if key in {"start_time", "end_time"} and value is not None:
            setattr(event, key, as_local(value))
        elif key == "description" or value is not None:
            setattr(event, key, value)
    # User-edited sessions are pinned, including drag-and-drop and bulk moves.
    if original != (event.start_time, event.end_time, event.title, event.description):
        event.source = "manual"
        if original[:2] != (event.start_time, event.end_time) and (
            event.start_time.time() != time.min or event.end_time - event.start_time != timedelta(days=1)
        ):
            event.planned_minutes = None


async def update_schedules_crud(data, event_id, user_id, db):
    await lock_user(db, user_id)
    event = await owned_event(db, event_id, user_id)
    old_node = event.node_id
    previous_status = event.status
    if "node_id" in data.model_fields_set and data.node_id != old_node:
        if previous_status == "completed":
            raise HTTPException(409, "已完成日程不能更改关联节点")
        node = await owned_node(db, data.node_id, user_id) if data.node_id is not None else None
        event.node_id = node.id if node else None
        event.goal_id = node.goal_id if node else None
        event.source = "manual"
        event.planned_minutes = None
    apply_patch(event, data)
    await validate_events(db, user_id, [event])
    if event.status != previous_status or event.node_id != old_node:
        await sync_linked_nodes(db, user_id, {old_node, event.node_id})
    await db.commit()
    return event


async def bulk_update_schedules_crud(data, user_id, db):
    await lock_user(db, user_id)
    ids = [item.id for item in data.events]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "同一日程只能修改一次")
    rows = (await db.scalars(select(Schedules).where(
        Schedules.user_id == user_id, Schedules.id.in_(ids)
    ))).all()
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(ids):
        raise HTTPException(404, "部分日程不存在")
    affected = set()
    for item in data.events:
        event = by_id[item.id]
        previous_status = event.status
        apply_patch(event, item)
        if event.status != previous_status:
            affected.add(event.node_id)
    await validate_events(db, user_id, rows)
    await sync_linked_nodes(db, user_id, affected)
    await db.commit()
    return len(rows)


async def remove_schedules(event_id, user_id, db):
    await lock_user(db, user_id)
    event = await owned_event(db, event_id, user_id)
    await db.delete(event)
    await sync_linked_nodes(db, user_id, {event.node_id})
    await db.commit()


async def bulk_remove_schedules(ids, user_id, db):
    await lock_user(db, user_id)
    rows = (await db.scalars(select(Schedules).where(
        Schedules.user_id == user_id, Schedules.id.in_(ids)
    ))).all()
    for event in rows:
        await db.delete(event)
    await sync_linked_nodes(db, user_id, {row.node_id for row in rows})
    await db.commit()
    return len(rows)
