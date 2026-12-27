from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.ownership import lock_user, owned_goal
from crud.path_node import create_node_user, get_ai_node, remove_node_user, reorder_nodes, update_node_user
from schemas.path_node import AIGenerateNode, NodeOrder, NodeUpdate, UserGenerateNode
from services.jobs import enqueue
from utils.response import success_response

router = APIRouter(prefix="/api/v1/goals")
flat_router = APIRouter(prefix="/api/v1/path-nodes")


@router.post("/{goal_id}/path-nodes/generate", status_code=202)
async def generate_nodes_by_ai(req: AIGenerateNode, goal_id: int,
                               current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    user_id = current_user["id"]
    await lock_user(db, user_id)
    await owned_goal(db, goal_id, user_id)
    task_id = await enqueue(db, user_id, "path", {**req.model_dump(), "goal_id": goal_id},
                            scope=str(goal_id), locked=True)
    await db.commit()
    return success_response(code=202, data={"task_id": task_id})


@router.get("/{goal_id}/path-nodes")
async def get_nodes(goal_id: int, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await get_ai_node(db, goal_id, current_user["id"]))


@router.post("/{goal_id}/path-nodes")
async def create_node(req: UserGenerateNode, goal_id: int, current_user=Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    return success_response(data=await create_node_user(db, goal_id, req, current_user["id"]))


@router.patch("/{goal_id}/path-nodes/order")
async def order_nodes(goal_id: int, data: NodeOrder, current_user=Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    await reorder_nodes(db, goal_id, current_user["id"], data.ids)
    return success_response()


@router.patch("/{goal_id}/path-nodes/{node_id}")
async def update_node(goal_id: int, node_id: int, data: NodeUpdate,
                      current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await update_node_user(db, goal_id, node_id, data, current_user["id"]))


@router.delete("/{goal_id}/path-nodes/{node_id}")
async def remove_node(goal_id: int, node_id: int, current_user=Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    await remove_node_user(db, goal_id, node_id, current_user["id"])
    return success_response()


@flat_router.patch("/{node_id}")
async def update_node_flat(node_id: int, data: NodeUpdate,
                           current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await update_node(None, node_id, data, current_user, db)


@flat_router.delete("/{node_id}")
async def remove_node_flat(node_id: int, current_user=Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    return await remove_node(None, node_id, current_user, db)
