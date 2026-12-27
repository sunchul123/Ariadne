from datetime import datetime, time, timedelta
from math import isfinite

DEFAULT_SLOT = (time(19), time(21))
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_slot(value):
    start, end = (time.fromisoformat(part.strip()) for part in value.split("-", 1))
    if start.tzinfo or end.tzinfo or start >= end:
        raise ValueError("时间段须为同日的本地时间，且结束晚于开始")
    return start, end


def parse_weekday(value):
    name = value.strip().lower()
    for day, english in enumerate(WEEKDAYS):
        chinese = "一二三四五六日"[day]
        if name in {english, english[:3], str(day + 1), f"周{chinese}", f"星期{chinese}"}:
            return day
    if name in {"周天", "星期天"}:
        return 6
    raise ValueError(f"无法识别休息日 {value}")


def intervals_for_day(day, slots):
    return merge_intervals([(datetime.combine(day, a), datetime.combine(day, b)) for a, b in slots])


def merge_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            start_, end_ = merged[-1]
            merged[-1] = start_, max(end, end_)
        else:
            merged.append((start, end))
    return merged


def subtract_intervals(windows, busy):
    for start, end in windows:
        if start >= end:
            continue
        cursor = start
        for a, b in busy:
            if a >= end:
                break
            if b <= cursor:
                continue
            if a > cursor:
                yield cursor, a
            cursor = max(cursor, b)
            if cursor >= end:
                break
        if cursor < end:
            yield cursor, end


def dates_between(start, end):
    for offset in range(max(0, (end - start).days + 1)):
        yield start + timedelta(days=offset)


def minutes(start, end):
    return max(0, int((end - start).total_seconds() // 60))


def study_preferences(pref):
    slots, rest = [], set()
    for value in (pref.available_time_slots or []) if pref else []:
        try:
            slots.append(parse_slot(value))
        except (ValueError, TypeError, AttributeError):
            continue
    for value in (pref.rest_days or []) if pref else []:
        try:
            rest.add(parse_weekday(value))
        except (ValueError, TypeError, AttributeError):
            continue
    hours = float(pref.daily_study_hours) if pref and pref.daily_study_hours is not None else 2.0
    limit = round(hours * 60) if isfinite(hours) and 0 <= hours <= 24 else 120
    if getattr(pref, "daily_minutes", None) is not None:
        limit = pref.daily_minutes
    return slots or [DEFAULT_SLOT], rest, limit


def available_budget(start, end, slots, rest, limit):
    count = sum(day.weekday() not in rest for day in dates_between(start, end))
    day_capacity = sum(minutes(a, b) for a, b in intervals_for_day(start, slots))
    return count * min(day_capacity, limit)
