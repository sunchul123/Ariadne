from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from config.db_conf import get_db
from crud.auth import get_current_user
from crud.user import get_me, update_user_pref
from schemas.user import UserPrefUpdate
from utils.response import success_response

router = APIRouter(prefix="/api/v1/users")


def serialize_user(user):
    prefs = user.preferences
    return {
        "id": user.id, "username": user.username, "email": user.email,
        "preferences": {
            "daily_study_hours": (prefs.daily_minutes / 60 if prefs.daily_minutes is not None
                                  else prefs.daily_study_hours) if prefs else 2.0,
            "available_time_slots": prefs.available_time_slots if prefs else [],
            "rest_days": prefs.rest_days if prefs else [],
        },
    }


@router.get("/me")
async def get_profile(current_user=Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return success_response(data=serialize_user(await get_me(db, current_user["id"])))


@router.patch("/me/preferences")
async def update_preferences(data: UserPrefUpdate, current_user=Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)):
    return success_response(data=serialize_user(await update_user_pref(db, current_user["id"], data)))
