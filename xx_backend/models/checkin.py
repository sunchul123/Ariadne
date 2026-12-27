from datetime import date
from sqlalchemy import Date, ForeignKey, Index
from sqlalchemy.dialects.mysql import BIGINT as BigInteger
from sqlalchemy.orm import Mapped, mapped_column
from config.model_conf import Base, TimestampConf


class DailyCheckin(Base, TimestampConf):
    '''
    每日打卡 = daily_checkins 表里的一行。「打卡天数」就是这张表的行数。

    为什么单独一张表，而不是在 user 表上加一个计数列？
      计数列回答不了「连续打卡几天」——那是「哪些天打过」的集合问题，
      只有存下每一天的记录才能算。而且打卡天然是「一天最多一行」的事实数据，
      按行存以后想做打卡日历（哪天打了、哪天漏了）也不用改表。
    '''
    __tablename__ = "daily_checkins"

    __table_args__ = (
        # 幂等的关键：一个用户同一天只能有一行。
        # 并发下两次打卡请求，第二次会被这个唯一索引挡下（数据库兜底，不只靠代码判断）。
        Index('uq_user_date', 'user_id', 'checkin_date', unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey('user.id', ondelete="CASCADE"), nullable=False, comment="打卡用户ID"
    )
    checkin_date: Mapped[date] = mapped_column(Date, nullable=False, comment="打卡日期")


'''
-- auto-generated definition
create table daily_checkins
(
    id           bigint unsigned auto_increment primary key,
    user_id      bigint unsigned                    not null,
    checkin_date date                               not null,
    created_at   datetime default CURRENT_TIMESTAMP not null,
    updated_at   datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    constraint fk_checkin_user foreign key (user_id) references user (id) on delete cascade
);

-- 唯一索引 = 幂等兜底：同一天同一用户只有一行
create unique index uq_user_date on daily_checkins (user_id, checkin_date);
'''
