from typing import Optional
from sqlalchemy import Index
from config.model_conf import Base,TimestampConf
from sqlalchemy import Integer, String, Text, Date, Enum, ForeignKey, BigInteger
from sqlalchemy.orm import Mapped, mapped_column, relationship
from models.path_node import PathNode
from models.schedules import Schedules

class LearningGoals(Base, TimestampConf):

    __tablename__ = 'learning_goals'

    __table_args__ = (
        Index('idx_deadline', 'deadline'),
        Index('idx_user_status', 'user_id', 'status')
    )

    id : Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    '''
    unsigned 字面含义：无符号
    在 MySQL 里，整数类型默认是 signed（有符号），
    也就是可以表示"负数、零、正数"。加上 unsigned 关键字后，这个字段就只能存 0 和正整数。
    '''
    user_id : Mapped[int] = mapped_column(BigInteger, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    title : Mapped[str] = mapped_column(String(200), nullable=False)
    description : Mapped[Optional[str|None]] = mapped_column(Text, nullable=True)
    deadline : Mapped[Optional[Date|None]] = mapped_column(Date, nullable=True)
    status : Mapped[str] = mapped_column(Enum('draft', 'active', 'completed', 'achieved'), default='active', nullable=False)
    total_nodes : Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_nodes : Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    nodes : Mapped[list["PathNode"]] = relationship(
        back_populates="goals",uselist=True, cascade="all, delete-orphan"
    )#uselist=False 声明成了"一对一"

    schedules : Mapped[list["Schedules"]] = relationship(
        uselist=True,back_populates="goal", cascade="all, delete-orphan"
    )

    user = relationship("User", back_populates="learning_goals")
