from datetime import datetime
from sqlalchemy import BigInteger, String, Text, JSON, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from config.model_conf import Base, TimestampConf


class Note(Base, TimestampConf):
    '''
    一份「由一次问答对话整理出来的学习笔记」= notes 表里的一行。

    为什么要单独一张表，而不是只把 PDF 落盘了事？
      PDF 是「呈现」，笔记内容是「数据」。
      以后 PDF 模板一定会改（加样式、加目录、换字体），但笔记内容本身不该跟着变 ——
      把数据（content_json 原样存一份）和呈现（pdf_path 指向渲染产物）分开存，
      改模板时只要拿着 content_json 重新渲染一遍，不用重新调一遍大模型（省钱、省时间）。

    content_json 为什么用 JSON 列存整个 note 对象？
      note 里的 key_points / terms / action_items 是变长结构（条数不定），
      拆成子表的话「一份笔记 : N 个要点」又是一对多，而我们从来没有
      「按要点查询」的需求 —— 查询永远以整份笔记为单位。
      没有按子项查询需求的变长结构，塞一个 JSON 列比拆表更合适。
      （对比 materials + material_chunks：那边需要按切片检索，所以必须拆表。）
      判断标准就一句话：**看你怎么查**。
    '''

    __tablename__ = "notes"

    __table_args__ = (
        # 列表页的固定查询姿势：「这个用户的笔记，按时间倒序」→ 联合索引正好覆盖
        Index('idx_note_user_created', 'user_id', 'created_at'),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey('user.id', ondelete="CASCADE"), nullable=False, comment="所属用户ID"
    )
    # 来自哪次问答对话（Redis 里 qa:{conversation_id} 那条记录的 key）
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="来源会话ID")
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="笔记标题")
    summary: Mapped[str] = mapped_column(Text, nullable=False, comment="整体概述")
    # 完整 note 对象原样存（key_points/terms/action_items/open_questions/tags）
    content_json: Mapped[dict] = mapped_column(JSON, nullable=False, comment="笔记完整内容(JSON)")
    # 生成的 PDF 的可访问 URL（/api/notes/xxx.pdf），渲染失败时为空
    pdf_path: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="PDF 访问路径")


'''
-- auto-generated definition
create table notes
(
    id              bigint unsigned auto_increment primary key,
    user_id         bigint unsigned  not null,
    conversation_id varchar(64)      not null,
    title           varchar(200)     not null,
    summary         text             not null,
    content_json    json             not null,
    pdf_path        varchar(500)     null,
    created_at      datetime default CURRENT_TIMESTAMP not null,
    updated_at      datetime default CURRENT_TIMESTAMP not null on update CURRENT_TIMESTAMP,
    constraint fk_note_user foreign key (user_id) references user (id) on delete cascade
);

create index idx_note_user_created on notes (user_id, created_at);
'''
