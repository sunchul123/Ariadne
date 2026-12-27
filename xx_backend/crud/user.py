from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from crud.ownership import lock_user
from models.user import User, UserPreferences


async def get_me(db, user_id):
    user = await db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True))
                           .options(selectinload(User.preferences)))
    if user is None:
        raise HTTPException(404, "账号不存在")
    return user


async def update_user_pref(db, user_id, data):
    await lock_user(db, user_id)
    user = await get_me(db, user_id)
    if user.preferences is None:
        user.preferences = UserPreferences()
    user.preferences.daily_study_hours = data.daily_study_hours
    user.preferences.daily_minutes = round(data.daily_study_hours * 60)
    user.preferences.available_time_slots = data.available_time_slots
    user.preferences.rest_days = data.rest_days
    await db.commit()
    return user
