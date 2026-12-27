from sqlalchemy import case, delete, func, select, update
from sqlalchemy.orm import aliased

from crud.ownership import lock_user, owned_goal
from models.goals import LearningGoals
from models.path_node import GoalStatus, PathNode
from models.progress import ProgressRecord
from models.schedules import Schedules


def serialize_goal(goal):
    return {key: getattr(goal, key) for key in (
        "id", "title", "description", "deadline", "status", "created_at",
    )}


async def create_new_goal(db, user_id, data):
    await lock_user(db, user_id)
    goal = LearningGoals(user_id=user_id, **data.model_dump())
    db.add(goal)
    await db.flush()
    await db.refresh(goal)
    await db.commit()
    return serialize_goal(goal)


async def get_goals_list(db, user_id):
    child = aliased(PathNode)
    leaves = (
        select(PathNode.goal_id.label("goal_id"), func.count(PathNode.id).label("total"),
               func.sum(case((PathNode.status == GoalStatus.completed, 1), else_=0)).label("done"))
        .join(LearningGoals).where(
            LearningGoals.user_id == user_id, PathNode.archived_at.is_(None),
            PathNode.status != GoalStatus.skipped,
            ~select(child.id).where(child.parent_id == PathNode.id, child.archived_at.is_(None)).exists(),
        ).group_by(PathNode.goal_id).subquery()
    )
    rows = await db.execute(select(LearningGoals, leaves.c.total, leaves.c.done).outerjoin(
        leaves, leaves.c.goal_id == LearningGoals.id,
    ).where(LearningGoals.user_id == user_id).order_by(LearningGoals.id))
    return [dict(serialize_goal(goal), user_id=goal.user_id, total_nodes=total or 0,
                 completed_nodes=int(done or 0), completion_rate=round(done / total, 2) if total else 0.0,
                 updated_at=goal.updated_at)
            for goal, total, done in rows]


async def get_a_goal(db, goal_id, user_id):
    return serialize_goal(await owned_goal(db, goal_id, user_id))


async def update_the_goals(db, goal_id, user_id, data):
    await lock_user(db, user_id)
    goal = await owned_goal(db, goal_id, user_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is not None or key in {"description", "deadline"}:
            setattr(goal, key, value)
    await db.commit()
    return serialize_goal(goal)


async def delete_a_goal(db, goal_id, user_id):
    await lock_user(db, user_id)
    await owned_goal(db, goal_id, user_id)
    nodes = select(PathNode.id).where(PathNode.goal_id == goal_id)
    events = select(Schedules.id).where(Schedules.goal_id == goal_id, Schedules.user_id == user_id)
    await db.execute(update(ProgressRecord).where(
        ProgressRecord.schedule_event_id.in_(events),
    ).values(schedule_event_id=None))
    await db.execute(delete(ProgressRecord).where(ProgressRecord.node_id.in_(nodes)))
    await db.execute(delete(Schedules).where(Schedules.goal_id == goal_id, Schedules.user_id == user_id))
    await db.execute(update(Schedules).where(Schedules.node_id.in_(nodes)).values(node_id=None))
    await db.execute(update(PathNode).where(PathNode.goal_id == goal_id).values(parent_id=None))
    await db.execute(delete(PathNode).where(PathNode.goal_id == goal_id))
    await db.execute(delete(LearningGoals).where(LearningGoals.id == goal_id))
    await db.commit()
    return True
