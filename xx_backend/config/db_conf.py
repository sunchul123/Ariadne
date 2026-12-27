import os

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config.env_conf import get_setting

local_db = os.getenv("LUMINA_SQLITE")
if local_db:
    from sqlalchemy import BigInteger, event
    from sqlalchemy.ext.compiler import compiles

    from sqlalchemy.dialects.mysql import BIGINT

    @compiles(BIGINT, "sqlite")
    @compiles(BigInteger, "sqlite")
    def sqlite_integer(element, compiler, **kwargs):
        return "INTEGER"

    async_engine = create_async_engine(URL.create("sqlite+aiosqlite", database=local_db),
                                       pool_size=1, max_overflow=0, hide_parameters=True)

    @event.listens_for(async_engine.sync_engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
else:
    engine_url = URL.create(
        "mysql+aiomysql",
        username=get_setting("DB_USER", "DB_USER"),
        password=get_setting("DB_PASSWORD", "DB_PASSWORD"),
        host=get_setting("DB_HOST", "DB_HOST"),
        port=int(get_setting("DB_PORT", "DB_PORT")),
        database=get_setting("DB_NAME", "DB_NAME"),
        query={"charset": "utf8mb4"},
    )
    async_engine = create_async_engine(
        engine_url, echo=os.getenv("SQL_ECHO") == "1",
        pool_pre_ping=True, pool_recycle=1800, hide_parameters=True, isolation_level="READ COMMITTED",
    )
AsyncSessionLocal = async_sessionmaker(async_engine, expire_on_commit=False)


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
