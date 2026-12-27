import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

zone_name = os.getenv("LUMINA_TIMEZONE", "Asia/Shanghai")
try:
    APP_TIMEZONE = ZoneInfo(zone_name)
except ZoneInfoNotFoundError:
    if zone_name != "Asia/Shanghai":
        raise
    APP_TIMEZONE = timezone(timedelta(hours=8), name=zone_name)


def local_now():
    return datetime.now(APP_TIMEZONE).replace(tzinfo=None)


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def as_local(value):
    if value.tzinfo is None:
        return value
    return value.astimezone(APP_TIMEZONE).replace(tzinfo=None)
