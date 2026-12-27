from datetime import datetime
from sqlalchemy import BigInteger, String, Integer, Text, DateTime, Enum, JSON, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from config.model_conf import Base, TimestampConf


class Material(Base, TimestampConf):
    '''
    一份上传的学习资料 = materials 表里的一行。

    为什么拆成 materials + material_chunks 两张表？
    一份 PDF 会被切成几十上百个「切片(chunk)」交给 LLM 用。
    如果只用一张表，要么把几十个切片塞进一个 JSON 列（那就没法按切片查询/删除/统计），
    要么把文件信息在每一行里重复几十遍（冗余，改一个文件名要改几十行）。
    「一个文件 : N 个切片」= 典型的一对多，所以拆两张表，
    用 material_chunks.material_id 外键指回来。这就是数据库的「范式化」。
    '''

    __tablename__ = "materials"

    __table_args__ = (
        Index('idx_material_user', 'user_id'),
        Index('idx_material_fingerprint', 'user_id', 'fingerprint'),
        Index('idx_material_task', 'task_id'),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey('user.id', ondelete="CASCADE"), nullable=False, comment="上传者ID"
    )
    '''
    task_id 是「异步任务号」，和 Redis 里那条任务状态用的是同一个值。
    它不参与业务逻辑，纯粹是为了「前端拿着 task_id 来问进度时，能反查到这份资料」。
    '''
    task_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="异步任务ID")
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, comment="原始文件名")
    file_type: Mapped[str] = mapped_column(String(10), nullable=False, comment="文件后缀 pdf/txt/md")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, comment="落盘路径")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="字节数")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="切片数量")
    status: Mapped[str] = mapped_column(
        Enum('processing', 'success', 'failed'), nullable=False, default='processing', comment="处理状态"
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败原因")

    chunks: Mapped[list["MaterialChunk"]] = relationship(
        back_populates="material", cascade="all, delete-orphan"
    )


class MaterialChunk(Base, TimestampConf):
    '''
    切片表。一行 = 一段文字 + 它对应的向量。

    「向量」在 Python 里就是一个 list[float]（这里是 1024 个 float）。
    MySQL 8 没有原生向量类型（MySQL 9 才有 VECTOR），
    所以这里用 JSON 列存，读出来 json.loads 就是 list[float]，
    检索时在 Python 里算余弦相似度。教学项目数据量小，这样完全够用。
    '''

    __tablename__ = "material_chunks"

    __table_args__ = (
        Index('idx_chunk_material', 'material_id'),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    material_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey('materials.id', ondelete="CASCADE"), nullable=False, comment="所属资料ID"
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="第几片(从0开始)")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="切片原文")
    embedding: Mapped[list] = mapped_column(JSON, nullable=False, comment="1024维向量")
    '''
    注意 embedding 不写 Optional：切片存进库的前提就是向量已经算好了。
    允许它为空，等于允许库里存在「没法被检索到」的垃圾行。
    用 NOT NULL 让数据库帮你守住这个约束，而不是靠代码里记得判断。
    '''

    material: Mapped["Material"] = relationship(back_populates="chunks")


'''
-- auto-generated definition
create table materials
(
    id          bigint unsigned auto_increment primary key,
    user_id     bigint unsigned                  not null,
    task_id     varchar(64)                      not null,
    filename    varchar(255)                     not null,
    file_type   varchar(10)                      not null,
    file_path   varchar(500)                     not null,
    file_size   int unsigned                     not null default 0,
    chunk_count int unsigned                     not null default 0,
    status      enum ('processing','success','failed') not null default 'processing',
    error       text                             null,
    created_at  datetime default CURRENT_TIMESTAMP not null,
    updated_at  datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    constraint fk_material_user foreign key (user_id) references user (id) on delete cascade
);

create index idx_material_user on materials (user_id);
create index idx_material_task on materials (task_id);

create table material_chunks
(
    id          bigint unsigned auto_increment primary key,
    material_id bigint unsigned not null,
    chunk_index int unsigned    not null default 0,
    content     text            not null,
    embedding   json            not null,
    created_at  datetime default CURRENT_TIMESTAMP not null,
    updated_at  datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    constraint fk_chunk_material foreign key (material_id) references materials (id) on delete cascade
);

create index idx_chunk_material on material_chunks (material_id);
'''
