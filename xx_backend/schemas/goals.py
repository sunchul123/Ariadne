from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from schemas.path_node import Title


class GoalsRequest(BaseModel):
    title: Title
    description: str | None = Field(default=None, max_length=8000)
    deadline: date | None = None


class GoalsUpdate(BaseModel):
    title: Title | None = None
    description: str | None = Field(default=None, max_length=8000)
    deadline: date | None = None
    status: Literal["draft", "active", "completed", "achieved"] | None = None
