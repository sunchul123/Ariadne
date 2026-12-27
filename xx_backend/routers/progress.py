from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.progress import get_overview, get_user_summary_progress, get_yesterday_dashboard, update_progress_crud
from schemas.progress import UpdateNodeProgress
from utils.response import success_response

router = APIRouter(prefix="/api/v1/progress")


@router.get("/overview")
async def overview(current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await get_overview(current_user["id"], db))


@router.get("/summary")
async def get_progress(goal_id: int, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await get_user_summary_progress(goal_id, current_user["id"], db))


@router.get("/yesterday")
async def get_yesterday(current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=await get_yesterday_dashboard(current_user["id"], db))


@router.post("/{node_id}")
async def update_progress(node_id: int, data: UpdateNodeProgress, current_user=Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    return success_response(data=await update_progress_crud(node_id, current_user["id"], data, db))
