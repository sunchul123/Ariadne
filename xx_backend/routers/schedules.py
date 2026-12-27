from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.ownership import lock_user, owned_goal
from crud.schedules import (
    bulk_remove_schedules, bulk_update_schedules_crud, create_schedules_by_user,
    get_schedules_crud, remove_schedules, update_schedules_crud,
)
from schemas.schedules import AIGenerateSchedule, BulkDeleteSchedules, BulkUpdateSchedules, UpdateSchedules, UserCreateSchedules
from services.jobs import enqueue, JobInputError
from services.scheduling import preview_schedule, save_schedule, SchedulePreference
from utils.response import success_response

router = APIRouter(prefix="/api/v1/schedules")


@router.post("/generate", status_code=202)
async def generate_schedules(data: AIGenerateSchedule, current_user=Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    user_id = current_user["id"]
    if data.replan or data.approved is not None:
        raise HTTPException(422, "请使用重排预览")
    await lock_user(db, user_id)
    await owned_goal(db, data.goal_id, user_id)
    task_id = await enqueue(db, user_id, "schedule", data.model_dump(mode="json"),
                            scope=str(data.goal_id), locked=True)
    await db.commit()
    return success_response(code=202, data={"task_id": task_id})


@router.post("/replan")
async def replan(data: AIGenerateSchedule, current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    uid = current_user["id"]
    await lock_user(db, uid)
    data.replan, data.ignore_existing_events = True, False
    try:
        operation = save_schedule if data.approved is not None else preview_schedule
        result = await operation(db, uid, data, SchedulePreference())
    except JobInputError as exc:
        raise HTTPException(409, str(exc)) from exc
    await db.commit()
    return success_response(data=result)


@router.get("")
async def get_schedules(start_date: date, end_date: date, current_user=Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    return success_response(data=await get_schedules_crud(start_date, end_date, current_user["id"], db))


@router.post("")
async def create_schedules(data: UserCreateSchedules, current_user=Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    return success_response(data=await create_schedules_by_user(data, current_user["id"], db))


@router.post("/bulk-delete")
async def bulk_delete(data: BulkDeleteSchedules, current_user=Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    removed = await bulk_remove_schedules(data.ids, current_user["id"], db)
    return success_response(data={"deleted_count": removed})


@router.patch("/bulk-update")
async def bulk_update(data: BulkUpdateSchedules, current_user=Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    updated = await bulk_update_schedules_crud(data, current_user["id"], db)
    return success_response(data={"updated_count": updated})


@router.patch("/{event_id}")
async def update_schedule(event_id: int, data: UpdateSchedules, current_user=Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    return success_response(data=await update_schedules_crud(data, event_id, current_user["id"], db))


@router.delete("/{event_id}")
async def delete_schedule(event_id: int, current_user=Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    await remove_schedules(event_id, current_user["id"], db)
    return success_response()
