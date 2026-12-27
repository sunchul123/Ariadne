from uuid import UUID
from services.library import Source
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class QARequest(BaseModel):
    mode: Literal["library", "mixed", "general"] = "library"
    node_id: int | None = None
    note_id: int | None = None
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)
    top_k: int = Field(default=5, ge=1, le=20)


class NoteCreate(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=64)


class Attachment(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+$")
    text: str = Field(min_length=1, max_length=500000)


class ChatRequest(QARequest):
    project_id: int | None = Field(None, gt=0)
    workspace_id: UUID | None = None
    review_id: UUID | None = None
    skill: str | None = Field(None, max_length=64)
    mcp: str | None = Field(None, max_length=100)
    source: Source | None = None
    request_id: UUID
    proposal_id: UUID | None = None
    goal_id: int | None = Field(default=None, gt=0)
    mode: Literal["general", "mixed", "library", "agent"] = "general"
    documents: list[Attachment] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def validate_attachments(self):
        if (self.project_id or self.documents or self.workspace_id or self.review_id or self.skill or self.mcp) and self.mode != "agent":
            raise ValueError("请在学习 Agent 中使用附件、工作空间、复习记录、技能和 MCP")
        if sum(len(doc.text) for doc in self.documents) > 500000:
            raise ValueError("本轮附件文字总量不能超过 50 万字")
        return self
