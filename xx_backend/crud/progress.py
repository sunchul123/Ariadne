from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import aliased

from crud.goals import get_goals_list

from config.time_conf import local_now
from crud.ownership import lock_user, owned_goal, owned_node
from crud.path_node import PathTree, apply_status
from models.goals import LearningGoals
from models.path_node import GoalStatus, PathNode
from models.progress import ProgressRecord
from models.schedules import Schedules


def manual_source(node):
    return node.status == GoalStatus.completed and node.completion_source != "schedule"


async def sync_node_sessions(db, tree, node):
    if node.archived_at or manual_source(node) or node.status == GoalStatus.skipped:
        return
    if tree.children(node.id):
        return
    await db.flush()
    events = (await db.scalars(select(Schedules).where(
        Schedules.node_id == node.id, Schedules.status != "cancelled"
    ))).all()
    done = [event for event in events if event.status == "completed"]
    if done and len(done) == len(events):
        apply_status(node, GoalStatus.completed, local_now(), source="schedule")
    elif done:
        apply_status(node, GoalStatus.in_progress, local_now())
    elif node.completion_source == "schedule" or (node.status == GoalStatus.in_progress and events):
        apply_status(node, GoalStatus.not_started, local_now())
    tree.recompute(node.parent_id)


async def update_progress_crud(node_id, user_id, data, db):
    await lock_user(db, user_id)
    node = await owned_node(db, node_id, user_id, include_archived=data.schedule_event_id is not None)
    tree = await PathTree.load(db, node.goal_id)
    event = None
    record = None
    if data.schedule_event_id is not None:
        event = await db.scalar(select(Schedules).where(
            Schedules.id == data.schedule_event_id,
            Schedules.user_id == user_id,
            Schedules.node_id == node_id,
        ))
        if event is None:
            raise HTTPException(404, "关联日程不存在")
        if event.status == "cancelled":
            raise HTTPException(409, "已取消的日程不能打卡")
        record = await db.scalar(select(ProgressRecord).where(
            ProgressRecord.user_id == user_id, ProgressRecord.schedule_event_id == event.id,
            ProgressRecord.node_id == node.id,
        ).order_by(ProgressRecord.id).limit(1))
        event.status = "completed"
        await sync_node_sessions(db, tree, node)
    else:
        tree.set_status(node, GoalStatus.completed)
        record = await db.scalar(select(ProgressRecord).where(
            ProgressRecord.user_id == user_id,
            ProgressRecord.node_id == node_id,
            ProgressRecord.schedule_event_id.is_(None),
            ProgressRecord.completion_date == data.completion_date,
        ).order_by(ProgressRecord.id).limit(1))

    if record is None:
        record = ProgressRecord(
            node_id=node.id, user_id=user_id,
            schedule_event_id=event.id if event else None,
            completion_date=data.completion_date,
        )
        db.add(record)
    await db.flush()
    await db.refresh(record)
    await db.commit()
    return record


async def get_user_summary_progress(goal_id, user_id, db):
    await owned_goal(db, goal_id, user_id)
    tree = await PathTree.load(db, goal_id)
    parents = {node.parent_id for node in tree.nodes.values()}
    leaves = [node for node in tree.nodes.values() if node.id not in parents and node.status != GoalStatus.skipped]
    unfinished = [node for node in leaves if node.status != GoalStatus.completed]
    total = len(leaves)
    done = total - len(unfinished)
    return {
        "total_nodes": total, "completed_nodes": done,
        "completion_rate": round(done / total, 2) if total else 0.0,

    }


async def get_overview(user_id, db):
    goals = await get_goals_list(db, user_id)
    today = local_now().date()
    active = [g for g in goals if g["status"] == "active"
              and (not g["total_nodes"] or g["completed_nodes"] < g["total_nodes"])]
    active.sort(key=lambda g: (g["deadline"] or date.max, -g["id"]))
    upcoming = [g for g in active if g["deadline"] and g["deadline"] >= today][:3]
    candidates = [g for g in active if g["total_nodes"]][:3]
    paths = defaultdict(list)
    if candidates:
        rows = await db.execute(select(
            PathNode.goal_id, PathNode.id, PathNode.parent_id, PathNode.status, PathNode.title
        ).where(PathNode.goal_id.in_([g["id"] for g in candidates]), PathNode.archived_at.is_(None))
          .order_by(PathNode.order_index, PathNode.id))
        for row in rows:
            paths[row.goal_id].append(row)
    next_nodes = []
    for goal in candidates:
        node = next(PathTree(paths[goal["id"]]).ordered_leaves(), None)
        if node:
            next_nodes.append(dict(goal_id=goal["id"], goal_title=goal["title"], node_id=node.id, title=node.title))
    return {
        "goal_count": len(goals),
        "total_nodes": sum(g["total_nodes"] for g in goals),
        "completed_nodes": sum(g["completed_nodes"] for g in goals),
        "next_nodes": next_nodes,
        "upcoming": [{k: g[k] for k in ("id", "title", "deadline", "total_nodes", "completed_nodes")}
                     for g in upcoming],
    }


async def get_yesterday_dashboard(user_id, db):
    today = local_now().date()
    yesterday = today - timedelta(days=1)
    start = min(yesterday, today - timedelta(days=today.weekday()))
    child = aliased(PathNode)
    rows = (await db.scalars(select(PathNode).join(LearningGoals).where(
        LearningGoals.user_id == user_id, PathNode.status == GoalStatus.completed,
        PathNode.archived_at.is_(None),
        ~select(child.id).where(child.parent_id == PathNode.id, child.archived_at.is_(None)).exists(),
        PathNode.completed_at >= datetime.combine(start, time.min),
        PathNode.completed_at < datetime.combine(today + timedelta(days=1), time.min),
    ).order_by(PathNode.completed_at))).all()
    yesterday_nodes = [node for node in rows if node.completed_at.date() == yesterday]
    return {
        "date": str(yesterday), "completed_count": len(yesterday_nodes),

        "week_completed_count": sum(
            node.completed_at.date() >= today - timedelta(days=today.weekday()) for node in rows
        ),
        "completed_nodes": [
            {"id": node.id, "title": node.title}
            for node in yesterday_nodes
        ],
    }
