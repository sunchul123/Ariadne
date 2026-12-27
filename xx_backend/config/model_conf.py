from datetime import datetime
from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TimestampConf:
    created_at:Mapped[datetime] = mapped_column(DateTime,nullable=False,server_default=func.now())
    updated_at:Mapped[datetime] = mapped_column(DateTime,nullable=False,default=func.now(),onupdate=func.now())

    '''
    created_at  datetime  default CURRENT_TIMESTAMP  not null  comment '创建时间',
    updated_at  datetime  not null  on update CURRENT_TIMESTAMP  comment '更新时间',

    盯住 updated_at：它有 NOT NULL、有 ON UPDATE CURRENT_TIMESTAMP，但没有 DEFAULT。
    这是个很常见的误解：ON UPDATE CURRENT_TIMESTAMP 只管"更新时自动刷新"，它不提供"插入时的初始值"。 两件事互不相干。
    有人会说"MySQL 不是会给 TIMESTAMP 列自动加默认值吗"——那是 TIMESTAMP 类型在旧配置下的隐式行为，你这列是 DATETIME，享受不到。
    于是在 MySQL 8.0 + 严格模式（STRICT_TRANS_TABLES）下：
    一条 INSERT 省略了某个 NOT NULL 且无 DEFAULT 的列 → 错误 1364 Field doesn't have a default value

    把第 12 行的 server_default=func.now() 换成 default=func.now()（去掉 server_ 前缀）。
    这样 SQLAlchemy 会在 Python 侧算出时间并显式放进 INSERT，表不用动。
    缺点：表的 NOT NULL 无默认值这个隐患还在，任何绕过 ORM 的 INSERT 依然会失败。治标不治本。
    '''
