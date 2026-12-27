import enum
from datetime import datetime
from typing import Optional
from sqlalchemy import func, Index, BigInteger, DateTime, String, SmallInteger, Integer, Text, Numeric, Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from config.model_conf import Base, TimestampConf

class GoalStatus(str, enum.Enum):
    '''
    1. enum.Enum（枚举基类）
    继承它之后，GoalStatus 才成为一个"枚举"。
    类体里那几行 draft = "draft" 不是普通类属性，
    而会被 Enum 自动转换成一个个枚举成员
    GoalStatus.draft          # <GoalStatus.draft: 'draft'>
    GoalStatus.draft.name     # 'draft'  （成员名）
    GoalStatus.draft.value    # 'draft'  （成员值）
    for s in GoalStatus: ...  # 可以遍历所有状态

    2. str（字符串基类）
    同时继承 str，是为了让每个枚举成员本身也是一个字符串。
    这种写法叫 str 枚举 / 字符串枚举，好处是枚举成员可以直接当字符串用：
    GoalStatus.draft == "draft"        # True！因为它本身就是 str
    print(GoalStatus.draft)            # 输出跟字符串一样
    json.dumps({"s": GoalStatus.draft})  # 能被 JSON 直接序列化
    '''
    not_started = 'not_started'
    in_progress = 'in_progress'
    completed = 'completed'
    skipped = 'skipped'



class PathNode(Base, TimestampConf):

    __tablename__ = "learning_path_nodes"

    __table_args__ = (
        Index('idx_goal_parent', 'goal_id', 'parent_id'),
        Index('idx_goal_active', 'goal_id', 'archived_at'),
        Index('idx_path', 'path'),
        Index('idx_goal_order', 'goal_id', 'order_index'),
        Index('parent_id', 'parent_id')
    )
    '''
    UniqueConstraint(...) 是唯一约束：
            它保证 (goal_id, parent_id, order_index) 这三列的组合值在整张表里不能重复。数据库底层会自动为它建一个唯一索引。
    __table_args__ 是 SQLAlchemy 里专门放"表级别配置"的地方。所谓表级别，
            就是那些不属于单个列、而是作用于整张表或多列组合的东西，比如：多列索引、唯一约束、字符集设置等。
    '''
    id :Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    goal_id :Mapped[int] = mapped_column(BigInteger, ForeignKey('learning_goals.id'),nullable=False, comment="目标ID")
    parent_id :Mapped[Optional[int|None]] = mapped_column(BigInteger, ForeignKey('learning_path_nodes.id'),nullable=True, comment="父节点ID")
    '''
    关键概念是 dialect（方言）。SQLAlchemy 是一个"跨数据库"的 ORM，它要同时支持 MySQL、PostgreSQL、SQLite 等。
    但 unsigned（无符号整数）只有 MySQL 才有，PostgreSQL 根本没有这个概念。
    
    A.把 unsigned=True 改成 mysql_unsigned=True。
    B.从 sqlalchemy.dialects.mysql 导入 BIGINT / SMALLINT，它们本身就接受 unsigned=True 作为构造参数，例如思路是 BIGINT(unsigned=True)
    '''
    title :Mapped[str] = mapped_column(String(200), nullable=False, comment="节点标题")
    description :Mapped[Optional[str|None]] = mapped_column(Text, nullable=True, comment="节点描述")
    order_index :Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序索引")
    depth :Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, comment="节点深度")
    path :Mapped[str] = mapped_column(String(500), nullable=False, default='', comment="节点路径")
    estimated_hours :Mapped[Optional[float|None]] = mapped_column(Numeric(5,1), nullable=True, comment="估计小时数")
    status :Mapped[str] = mapped_column(Enum(GoalStatus), nullable=False, default='not_started', comment="节点状态")
    completion_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at :Mapped[Optional[datetime|None]] = mapped_column(DateTime, nullable=True, comment="完成时间")
    created_at :Mapped[datetime] = mapped_column(DateTime, nullable=False, default=func.now(), comment="创建时间")
    updated_at :Mapped[datetime] = mapped_column(DateTime, nullable=False, default=func.now(), onupdate=func.now(), comment="更新时间")

    goals = relationship("LearningGoals",back_populates="nodes")

    schedule_events: Mapped[list["Schedules"]] = relationship(back_populates="node")

    # 父节点（多对一）
    parent: Mapped["PathNode | None"] = relationship(
        back_populates="children", remote_side=[id]
    )
    # 子节点列表（一对多）
    children: Mapped[list["PathNode"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan"
    )

    '''
    remote_side=[id]：它告诉 SQLAlchemy，“这个关系里，远端（被指向的一方）是 id 列”。
    因为父子都在同一张表，ORM 无法自动判断谁是“一”谁是“多”，必须显式指定 remote_side。
    
    parent 表示"我的父亲"，父亲是一个（多对一）。要找到父亲，就得拿着我这一行的 parent_id，去匹配别的行的 id——被匹配、被指向的那一列正是 id。所以 id 是远端。
    一旦 parent 这边定了 remote_side=[id]，
    反过来 children（一对多，"我的孩子们"）就不用再写 remote_side 了——SQLAlchemy 通过 back_populates="parent" 知道方向相反，会自动推导。
    '''

'''
-- auto-generated definition                        DEFAULT '0' 和 DEFAULT 0 是等价的——它会做一次隐式类型转换，
create table learning_path_nodes
(
    id              bigint unsigned                                                                       not null
        primary key,
    goal_id         bigint unsigned                                                                       not null,
    parent_id       bigint unsigned                                                                       null,
    title           varchar(200)                                                                          not null,
    description     text                                                                                  null,
    order_index     int                                                         default 0                 not null,
    depth           smallint unsigned                                           default '0'               not null,
    path            varchar(500)                                                default ''                not null,
    estimated_hours decimal(5, 1)                                                                         null,
    status          enum ('not_started', 'in_progress', 'completed', 'skipped') default 'not_started'     not null,
    completed_at    datetime                                                                              null,
    created_at      datetime                                                    default CURRENT_TIMESTAMP null,
    updated_at      datetime                                                    default CURRENT_TIMESTAMP null on update CURRENT_TIMESTAMP,
    constraint learning_path_nodes_ibfk_1
        foreign key (goal_id) references learning_goals (id),
    constraint learning_path_nodes_ibfk_2
        foreign key (parent_id) references learning_path_nodes (id)
);

create index idx_goal_parent
    on learning_path_nodes (goal_id, parent_id);

create index idx_path
    on learning_path_nodes (path);

create index index_goal_order
    on learning_path_nodes (goal_id, order_index);

create index parent_id
    on learning_path_nodes (parent_id);



'''
