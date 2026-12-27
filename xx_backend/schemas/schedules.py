from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from config.time_conf import as_local
from schemas.path_node import Title

ScheduleStatus = Literal["planned", "in_progress", "completed", "cancelled"]


class AIGenerateSchedule(BaseModel):
    goal_id: int
    replan: bool = False
    approved: dict | None = None
    start_date: date
    end_date: date
    ignore_existing_events: bool = False
    description: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def valid_range(self):
        check_date_range(self.start_date, self.end_date, 366)
        return self


def check_date_range(start, end, max_days=366):
    if not 0 <= (end - start).days < max_days or end.year >= 9999:
        raise ValueError(f"结束日期须在开始日期之后或同日，区间最多 {max_days} 天")


class DayInput(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def expand_date(cls, values):
        if isinstance(values, dict) and "day" in values:
            day = date.fromisoformat(str(values["day"]))
            if day == date.max or "start_time" in values or "end_time" in values:
                raise ValueError("请使用单一有效日期")
            start = datetime.combine(day, datetime.min.time())
            return {**values, "start_time": start, "end_time": start + timedelta(days=1)}
        return values


class UserCreateSchedules(DayInput):
    node_id: int | None = None
    title: Title
    description: str | None = Field(None, max_length=8000)
    start_time: datetime
    end_time: datetime

    @model_validator(mode="after")
    def valid_times(self):
        if as_local(self.start_time) >= as_local(self.end_time):
            raise ValueError("结束时间须晚于开始时间")
        return self


class UpdateSchedules(DayInput):
    title: Title | None = None
    description: str | None = Field(None, max_length=8000)
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: ScheduleStatus | None = None
    node_id: int | None = None


class BulkUpdateTime(DayInput):
    id: int
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: ScheduleStatus | None = None


class BulkUpdateSchedules(DayInput):
    events: Annotated[list[BulkUpdateTime], Field(max_length=500)]


class BulkDeleteSchedules(BaseModel):
    ids: Annotated[list[int], Field(max_length=500)]
