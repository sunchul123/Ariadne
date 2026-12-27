from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from config.db_conf import get_db
from schemas.goals import GoalsRequest, GoalsUpdate
from crud.auth import get_current_user
from crud.goals import create_new_goal, get_goals_list, get_a_goal, update_the_goals, delete_a_goal
from utils.response import success_response

router = APIRouter(prefix="/api/v1")


'''
一个"接口"不是由 URL 单独决定的
你现在直觉里可能觉得："接口 = URL"，所以 /goals 只能对应一个业务。
但在 HTTP 世界里，一个接口的唯一标识其实是这个二元组：
(HTTP Method, URL Path)
'''

@router.post("/goals")
async def create_goal(data:GoalsRequest,
                      current_user = Depends(get_current_user),
                      db:AsyncSession = Depends(get_db)):

    res = await create_new_goal(db,current_user["id"],data)

    return success_response(code= 200,data=res)


@router.get("/goals")
async def get_goals(current_user = Depends(get_current_user),
                    db:AsyncSession = Depends(get_db)):
    res = await get_goals_list(db,current_user["id"])

    data = [i for i in res]

    return success_response(data=data)

@router.get("/goals/{goal_id}")
async def get_goal(goal_id:int,
                   current_user : dict = Depends(get_current_user),
                   db:AsyncSession = Depends(get_db)):

    res = await get_a_goal(db,goal_id,current_user["id"])

    return success_response(data=res)

@router.patch("/goals/{goal_id}")
async def update_goal(goal_id:int,
                      goal_data : GoalsUpdate,
                      current_user : dict = Depends(get_current_user),
                      db:AsyncSession = Depends(get_db)):

    res = await update_the_goals(db,goal_id,current_user["id"],goal_data)

    return success_response(data=res)

@router.delete("/goals/{goal_id}")
async def remove_goal(goal_id:int,
                      current_user : dict = Depends(get_current_user),
                      db:AsyncSession = Depends(get_db)):

    res = await delete_a_goal(db,goal_id,current_user["id"])
    if res:
        return {
        "code":200,
        "message":"删除成功"
        }
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail="删除失败")