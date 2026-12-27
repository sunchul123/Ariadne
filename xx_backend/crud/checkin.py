from datetime import timedelta

from sqlalchemy import select

from config.time_conf import local_now
from crud.ownership import lock_user
from models.checkin import DailyCheckin


async def _checked_dates(user_id, db):
    return set(await db.scalars(select(DailyCheckin.checkin_date).where(DailyCheckin.user_id == user_id)))


def _streak_of(dates, today):
    cursor = today if today in dates else today - timedelta(days=1)
    streak = 0
    while cursor in dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


async def checkin_today(user_id, db):
    await lock_user(db, user_id)
    today = local_now().date()
    dates = await _checked_dates(user_id, db)
    already = today in dates
    if not already:
        db.add(DailyCheckin(user_id=user_id, checkin_date=today))
        dates.add(today)
    await db.commit()
    return {"checkin_date": str(today), "already": already,
            "total_days": len(dates), "streak_days": _streak_of(dates, today)}


async def checkin_stats(user_id, db):
    dates = await _checked_dates(user_id, db)
    today = local_now().date()
    return {"total_days": len(dates), "streak_days": _streak_of(dates, today), "checked_today": today in dates}
