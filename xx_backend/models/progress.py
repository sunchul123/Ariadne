from config.model_conf import TimestampConf,Base
from sqlalchemy import Column, Integer, Date, Text, ForeignKey, BigInteger, SmallInteger, Float
from sqlalchemy.orm import Mapped, mapped_column


class ProgressRecord(TimestampConf,Base):

    __tablename__ = "progress_records"


    id:Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True,nullable=False)
    user_id:Mapped[int] = mapped_column(BigInteger, ForeignKey("user.id", ondelete="CASCADE"),nullable=False)
    node_id:Mapped[int] = mapped_column(BigInteger, ForeignKey("learning_path_nodes.id", ondelete="CASCADE"),nullable=False)
    schedule_event_id:Mapped[int|None] = mapped_column(BigInteger, ForeignKey("schedule_events.id", ondelete="SET NULL"),nullable=True)
    completion_date:Mapped[Date] = mapped_column(Date,nullable=False)
    score:Mapped[int|None] = mapped_column(SmallInteger,nullable=True)
    duration_minutes:Mapped[int|None] = mapped_column(Integer,nullable=True)
    feedback:Mapped[str|None] = mapped_column(Text,nullable=True)



'''
-- auto-generated definition
create table progress_records
(
    id                bigint unsigned auto_increment
        primary key,
    user_id           bigint unsigned                    not null,
    node_id           bigint unsigned                    not null,
    schedule_event_id bigint unsigned                    not null,
    completion_date   date                               not null,
    score             tinyint unsigned                   null,
    duration_minutes  int unsigned                       null,
    feedback          text                               null,
    created_at        datetime default CURRENT_TIMESTAMP not null,
    updated_at        datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    constraint fk_node_id
        foreign key (node_id) references learning_path_nodes (id),
    constraint fk_sd_id
        foreign key (schedule_event_id) references schedule_events (id),
    constraint fk_user_id
        foreign key (user_id) references user (id)
);

create index idx_user_date
    on progress_records (user_id, completion_date);

create index idx_user_node
    on progress_records (user_id, node_id);


'''
