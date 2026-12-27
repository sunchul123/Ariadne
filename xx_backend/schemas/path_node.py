from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from models.path_node import GoalStatus

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Hours = Annotated[float, Field(ge=0, le=999.9)]


class AIGenerateNode(BaseModel):
    current_skill_level: str = Field(default="beginner", max_length=80)
    additional_context: str | None = Field(default=None, max_length=2000)


class PathNodeRes(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    title: str
    description: str | None
    order_index: int
    estimated_hours: float | None
    status: GoalStatus


class UserGenerateNode(BaseModel):
    parent_id: int | None = None
    title: Title
    description: str | None = Field(default=None, max_length=8000)
    estimated_hours: Hours | None = None
    order_index: int | None = Field(default=None, ge=0)


class NodeUpdate(BaseModel):
    parent_id: int | None = None
    title: Title | None = None
    description: str | None = Field(default=None, max_length=8000)
    estimated_hours: Hours | None = None
    order_index: int | None = Field(default=None, ge=0)
    status: GoalStatus | None = None


class NodeOrder(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class SuggestedNode(BaseModel):
    title: Title
    description: str | None = Field(default=None, max_length=8000)
    estimated_hours: Hours | None = None
    children: list["SuggestedNode"] = Field(default_factory=list, max_length=100)
