from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, Text, DateTime, Enum, ForeignKey
from sqlalchemy.dialects.mysql import BIGINT as BigInteger
from datetime import datetime
from config.model_conf import TimestampConf,Base
from sqlalchemy.orm import relationship


class Schedules(TimestampConf,Base):

    __tablename__ = "schedule_events"

    id : Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True,nullable=False)
    user_id : Mapped[int] = mapped_column(BigInteger,  ForeignKey('user.id', ondelete='CASCADE'),nullable=False)
    goal_id : Mapped[int|None] = mapped_column(BigInteger,  ForeignKey('learning_goals.id', ondelete='SET NULL'),nullable=True)
    node_id : Mapped[int|None] = mapped_column(BigInteger, ForeignKey('learning_path_nodes.id', ondelete='SET NULL'),nullable=True)
    title : Mapped[str] = mapped_column(String(200), nullable=False)
    description : Mapped[str|None] = mapped_column(Text, nullable=True)
    start_time : Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time : Mapped[datetime] = mapped_column(DateTime, nullable=False)
    planned_minutes: Mapped[int | None] = mapped_column(nullable=True)
    status : Mapped[str] = mapped_column(Enum('planned', 'in_progress', 'completed', 'cancelled'), default='planned', nullable=False)
    source : Mapped[str] = mapped_column(Enum('manual', 'ai_generate'), default='manual', nullable=False)

    node : Mapped["PathNode | None"] = relationship("PathNode", back_populates="schedule_events")
    goal : Mapped["LearningGoals | None"] = relationship("LearningGoals", back_populates="schedules")


'''
-- auto-generated definition
create table schedule_events
(
    id          bigint unsigned auto_increment
        primary key,
    user_id     bigint unsigned                                                                     not null,
    goal_id     bigint unsigned                                                                     null,
    node_id     bigint unsigned                                                                     null,
    title       varchar(200)                                                                        not null,
    description text                                                                                null,
    start_time  datetime                                                                            not null,
    end_time    datetime                                                                            not null,
    status      enum ('planned', 'in_progress', 'completed', 'cancelled') default 'planned'         not null,
    source      enum ('manual', 'ai_generate')                            default 'manual'          not null,
    created_at  datetime                                                  default CURRENT_TIMESTAMP not null,
    updated_at  datetime                                                  default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    constraint schedule_events_ibfk_1
        foreign key (user_id) references user (id)
            on delete cascade,
    constraint schedule_events_ibfk_2
        foreign key (goal_id) references learning_goals (id)
            on delete set null,
    constraint schedule_events_ibfk_3
        foreign key (node_id) references learning_path_nodes (id)
            on delete set null
);

create index goal_id
    on schedule_events (goal_id);

create index idx_node
    on schedule_events (node_id);

create index idx_status
    on schedule_events (user_id, status);

create index idx_user_time
    on schedule_events (user_id, start_time, end_time);
'''
