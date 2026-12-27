from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from config.model_conf import Base
from config.time_conf import utc_now


class Workspace(Base):
    __tablename__ = "agent_workspaces"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("user.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    goal_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("learning_goals.id", ondelete="SET NULL"))
    items: Mapped[list | None] = mapped_column(JSON, nullable=True)
    version: Mapped[int] = mapped_column(default=1)


class Passage(Base):
    __tablename__ = "agent_passages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_workspaces.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(512))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)


class CoachingProfile(Base):
    __tablename__ = "agent_profiles"
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    bio: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(default=True)


class Skill(Base):
    __tablename__ = "agent_skills"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("user.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    instructions: Mapped[str] = mapped_column(Text)


class Assessment(Base):
    __tablename__ = "agent_assessments"
    __table_args__ = (Index("ix_agent_evidence", "user_id", "node_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("user.id", ondelete="CASCADE"))
    node_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("learning_path_nodes.id", ondelete="CASCADE"))
    topic: Mapped[str] = mapped_column(String(200))
    correct: Mapped[int]
    total: Mapped[int]
    mistakes: Mapped[list] = mapped_column(JSON)
    streak: Mapped[int]
    review_on: Mapped[date]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
