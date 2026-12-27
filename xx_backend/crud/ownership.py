from fastapi import HTTPException
from sqlalchemy import select

from models.goals import LearningGoals
from models.path_node import PathNode
from models.user import User


async def lock_user(db, user_id):
    # Serialize related writes while allowing reads and other accounts to proceed.
    user = await db.scalar(
        select(User.id).where(User.id == user_id, User.is_active.is_(True)).with_for_update()
    )
    if user is None:
        raise HTTPException(401, "账号不可用")


async def owned_goal(db, goal_id, user_id):
    goal = await db.scalar(
        select(LearningGoals).where(LearningGoals.id == goal_id, LearningGoals.user_id == user_id)
    )
    if goal is None:
        raise HTTPException(404, "学习目标不存在")
    return goal


async def owned_node(db, node_id, user_id, goal_id=None, *, include_archived=False):
    stmt = select(PathNode).join(LearningGoals).where(
        PathNode.id == node_id, LearningGoals.user_id == user_id
    )
    if not include_archived:
        stmt = stmt.where(PathNode.archived_at.is_(None))
    if goal_id is not None:
        stmt = stmt.where(PathNode.goal_id == goal_id)
    node = await db.scalar(stmt)
    if node is None:
        raise HTTPException(404, "学习节点不存在")
    return node
