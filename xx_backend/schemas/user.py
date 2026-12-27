from pydantic import BaseModel, Field, field_validator

from services.calendar_rules import parse_slot, parse_weekday


class UserPrefUpdate(BaseModel):
    daily_study_hours: float = Field(ge=0, le=24)
    available_time_slots: list[str] = Field(max_length=24)
    rest_days: list[str] = Field(max_length=7)

    @field_validator("available_time_slots")
    @classmethod
    def valid_slots(cls, values):
        for value in values:
            parse_slot(value)
        return values

    @field_validator("rest_days")
    @classmethod
    def valid_rest_days(cls, values):
        for value in values:
            parse_weekday(value)
        return values
