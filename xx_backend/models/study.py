from datetime import date, datetime
from sqlalchemy import BigInteger, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column
from config.model_conf import Base


class Activity(Base):
    __tablename__ = "daily_activity"
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    seconds: Mapped[int] = mapped_column(default=0)
    last_seen: Mapped[datetime]


class NoteIndex(Base):
    __tablename__ = "note_index"
    note_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True)
    vectors: Mapped[list] = mapped_column(JSON)
