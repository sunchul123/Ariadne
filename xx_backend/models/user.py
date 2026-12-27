from datetime import datetime
from sqlalchemy import DateTime,  BigInteger, String, Boolean, JSON, DECIMAL, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from config.model_conf import Base, TimestampConf
from models.goals import LearningGoals
from models.schedules import Schedules

class User(Base,TimestampConf):

    __tablename__ = "user"

    #方言隔离
    '''
    charset（字符集）= 字符怎么存
    collate（排序规则）= 字符怎么比
    
    片段          含义
    utf8mb4     所属字符集
    0900        基于 Unicode 9.0.0 标准
    ai          accent insensitive，不区分重音（é == e）
    ci          case insensitive，不区分大小写（A == a）
    '''
    __table_args__ = {"mysql_charset": "utf8mb4",
                      "mysql_collate": "utf8mb4_0900_ai_ci"
                      }

    id:Mapped[int] = mapped_column(BigInteger,primary_key=True,autoincrement=True,comment="主键ID")
    username:Mapped[str] = mapped_column(String(50),nullable=False,unique=True,comment="用户名称")
    email:Mapped[str] = mapped_column(String(120),nullable=False,unique=True,comment="用户邮箱")
    password_hash:Mapped[str] = mapped_column(String(255),nullable=False,comment="密码（已哈希）")
    nikname:Mapped[str|None] = mapped_column(String(50),nullable=True,comment="用户昵称")
    avatar_url:Mapped[str|None] = mapped_column(String(500),nullable=True,comment="头像连接")
    is_active:Mapped[bool] = mapped_column(Boolean,nullable=False,server_default="1",comment="是否在线")
    last_login_at:Mapped[datetime|None] = mapped_column(DateTime,nullable=True,comment="最后登录时间")

    preferences: Mapped["UserPreferences"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    learning_goals: Mapped[list["LearningGoals"]] = relationship(
        back_populates="user", uselist=True, cascade="all, delete-orphan"
    )
    '''
    uselist=False —— 声明这是"一对一"而不是"一对多"
    
    形态          例子              relationship 返回什么
    一对一     一个用户 ↔ 一份偏好设置     单个对象单个对象
    一对多     一个用户 ↔ 多个目标      一个列表
    多对多     多个学生 ↔ 多门课程      一个列表(需要中间表)
    
    
    cascade="all, delete-orphan" —— 级联删除规则
    
    当父对象(User)发生变化时，子对象(UserPreferences)要不要跟着一起处理。
    这是数据一致性里非常重要的一块。
    
    all:
    包含所有级联操作：save-update（保存/更新父对象时，子对象自动一起存）、
                  merge、delete（删除父对象时，子对象一起删）等等。
    最实用的是 save-update：你新建一个 user，给它挂上 preferences，
                          只要 session.add(user) 一次，
                          preferences 会自动跟着一起存进数据库，不用你单独再 add 一次。
    
    delete-orphan（孤儿删除）
    这个更精细，翻译成人话是：
    当一个偏好对象"脱离"了它的用户（变成孤儿），就把它删掉。
    两种触发场景：
    用户被删除 → 它的偏好也删除（这个 all 里的 delete 已经覆盖了）
    user.preferences = None 或换成另一个偏好对象 → 原来那个失去归属的偏好会被自动删除，不会在数据库里留下一条 user_id 悬空的脏数据
    为什么要加这个？ 想象一下没有 delete-orphan：你删了一个用户，但它的偏好设置可能还孤零零留在 user_preferences 表里，变成"没有主人的垃圾数据"。时间久了表里全是这种孤儿记录。加了它，ORM 帮你自动清理。
    '''


class UserPreferences(Base,TimestampConf):

    __tablename__ = "user_preferences"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
            BigInteger, ForeignKey("user.id", ondelete="CASCADE"),
            unique=True, nullable=False
        )
    '''
    ondelete="CASCADE" 是数据库层的规则 ---------- 用ORM建表时写入数据库里
    CASCADE     父行删除 → 子行跟着删除；父行主键更新 → 子行外键跟着更新     强附属关系：用户 ↔ 偏好、订单 ↔ 订单明细
    RESTRICT    只要还有子行引用父行，就拒绝删除父行（立即报错）            想保留历史数据：还有订单的用户不能删
    NO ACTION   和 RESTRICT 类似，但检查时机可以推迟到事务结束（MySQL 里等同于 RESTRICT）   一般不用
    SET NULL      父行删除 → 子行的外键字段自动置为 NULL（要求该字段 nullable）      弱附属：文章分类被删了，文章还在但分类变"未分类"
    SET DEFAULT   父行删除 → 子行外键设为默认值（MySQL 不支持）           很少用
    '''

    daily_study_hours: Mapped[float] = mapped_column(DECIMAL(3, 1), default=2.0, nullable=False)
    daily_minutes: Mapped[int | None] = mapped_column(nullable=True)
    available_time_slots: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rest_days: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Shanghai", nullable=False)
    preferred_llm_model: Mapped[str | None] = mapped_column(String(50))

    user: Mapped["User"] = relationship(back_populates="preferences")

    '''
    relationship 不是数据库层面的东西，它是 ORM(Python 对象)层面的东西
    。relationship 就是让 ORM 帮你把"外键关系"翻译成"Python 对象之间的属性访问"的工具
    双向绑定：back_populates 的原理
    关系通常要从两个方向都能访问：
    从用户找偏好：user.preferences
    从偏好找用户：pref.user
    要实现双向，就要在两个类里各写一个 relationship，并用 back_populates 互相"指名道姓"地绑定。
    
    前向引用(forward reference)。
    因为在 UserPreferences 定义的时候，如果用 Mapped[User]（不带引号），Python 会立刻去找 User 这个名字。
    虽然你这个文件里 User 在上面已经定义了能找得到，但很多情况下（比如两个类分散在不同文件、或者互相引用）会找不到。
    用字符串 "User"，ORM 会推迟到所有模型都加载完之后再去解析这个名字对应的类。
    这是 SQLAlchemy 处理"类还没定义/跨文件引用"的标准做法。
    
    参数          作用                                    什么时候必须写
第一个位置参数     目标类名                            一般都要写（除非能从类型注解 Mapped[...] 推断）
back_populates  双向绑定，填对方属性名                  想让两端同步时
uselist         True=返回列表，False=返回单个对象      一对一关系时必须显式设 False
cascade         级联操作（保存/删除）                 想让父删子也删时
remote_side     指定"远端"是哪一列                      仅自关联（同表父子）时需要
foreign_keys    指定用哪个外键列                        两表间有多个外键时才需要
lazy            加载策略                            异步项目里要特别注意
    '''


    '''
    1.让子对象跟着父对象一起存
    user = User(username="tom", email="tom@x.com", password_hash="xxx")
    # 关键：不用手动设 user_id，直接把对象挂上去
    user.preferences = UserPreferences(timezone="Asia/Shanghai", daily_study_hours=3.0)
    
    db.add(user)        # 只 add 父对象一次
    await db.commit()   # preferences 会被自动一起插入
    
    
    2.从父对象拿子对象
    user = await db.get(User, 1)   # 先查到用户      ##db.get(实体类, 主键值)
    tz = user.preferences.timezone # 直接顺着关系读
    
    
    3.从子对象拿父对象
    pref = await db.get(UserPreferences, 1) # 先查到偏好
    user = pref.user # 直接顺着关系读
    
    
    4.孤儿删除
    user = await db.get(User, 1)   # 先查到用户
    db.delete(user)                # 删除用户
    await db.commit()              # 删除用户的同时，会自动删除 user.preferences
    '''
