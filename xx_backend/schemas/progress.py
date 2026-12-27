from datetime import date

from pydantic import BaseModel


class UpdateNodeProgress(BaseModel):
    schedule_event_id: int | None = None
    completion_date: date
