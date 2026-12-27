import argparse
import asyncio

from sqlalchemy import inspect, select, text
from sqlalchemy.exc import ProgrammingError, SQLAlchemyError
from sqlalchemy.schema import CreateColumn, CreateIndex

from config.db_conf import async_engine
from config.model_conf import Base
from models import agent, checkin, conversation, goals, job, material, note, path_node, progress, schedules, user, study, personal


def create_missing_tables(connection):
    # Older installations use unsigned keys. Match their types when adding missing tables.
    inspector = inspect(connection)
    existing = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name in existing:
            continue
        for fk in table.foreign_keys:
            if fk.column.table.name in existing:
                for column in inspector.get_columns(fk.column.table.name):
                    if column["name"] == fk.column.name:
                        fk.parent.type = column["type"]
                        break
        table.create(connection)
        existing.add(table.name)


def add_column(connection, table, name):
    if name not in {item["name"] for item in inspect(connection).get_columns(table.name)}:
        identifier = connection.dialect.identifier_preparer.quote(table.name)
        ddl = CreateColumn(table.c[name]).compile(dialect=connection.dialect)
        connection.exec_driver_sql(f"ALTER TABLE {identifier} ADD COLUMN {ddl}")


def add_index(connection, table, name):
    existing = {item["name"] for item in inspect(connection).get_indexes(table.name)}
    if name not in existing:
        index = next(item for item in table.indexes if item.name == name)
        connection.execute(CreateIndex(index))


def upgrade_learning_data(connection):
    tree = path_node.PathNode.__table__
    materials = material.Material.__table__
    add_column(connection, tree, "archived_at")
    add_column(connection, tree, "completion_source")
    add_column(connection, materials, "fingerprint")
    add_index(connection, tree, "idx_goal_active")
    add_index(connection, materials, "idx_material_fingerprint")
    connection.execute(text("""
        UPDATE learning_path_nodes
        SET completed_at = NULL
        WHERE status <> 'completed' AND completed_at IS NOT NULL
    """))


def repair_legacy_associations(connection):
    connection.execute(text("""
        UPDATE schedule_events e
        LEFT JOIN learning_path_nodes n ON n.id = e.node_id
        LEFT JOIN learning_goals g ON g.id = n.goal_id
        SET e.node_id = NULL
        WHERE e.node_id IS NOT NULL AND (g.id IS NULL OR g.user_id <> e.user_id)
    """))
    connection.execute(text("""
        UPDATE schedule_events e
        JOIN learning_path_nodes n ON n.id = e.node_id
        SET e.goal_id = n.goal_id
        WHERE e.goal_id IS NULL OR e.goal_id <> n.goal_id
    """))
    connection.execute(text("""
        UPDATE schedule_events e
        LEFT JOIN learning_goals g ON g.id = e.goal_id
        SET e.goal_id = NULL
        WHERE e.goal_id IS NOT NULL AND (g.id IS NULL OR g.user_id <> e.user_id)
    """))
    connection.execute(text("""
        UPDATE progress_records r
        LEFT JOIN schedule_events e ON e.id = r.schedule_event_id
        SET r.schedule_event_id = NULL
        WHERE r.schedule_event_id IS NOT NULL
          AND (e.id IS NULL OR e.user_id <> r.user_id OR (e.node_id IS NOT NULL AND e.node_id <> r.node_id))
    """))
    connection.execute(text("""
        UPDATE learning_path_nodes n
        LEFT JOIN learning_path_nodes p ON p.id = n.parent_id
        SET n.parent_id = NULL
        WHERE n.parent_id IS NOT NULL AND (p.id IS NULL OR p.goal_id <> n.goal_id OR p.id = n.id)
    """))


def upgrade_agent(connection):
    create_missing_tables(connection)
    add_column(connection, schedules.Schedules.__table__, "planned_minutes")
    add_column(connection, user.UserPreferences.__table__, "daily_minutes")


def upgrade_workspaces(connection):
    add_column(connection, agent.Workspace.__table__, "items")


REVISIONS = ((1, create_missing_tables), (2, upgrade_learning_data), (3, repair_legacy_associations), (4, create_missing_tables),
             (5, create_missing_tables), (6, create_missing_tables), (7, create_missing_tables), (8, upgrade_agent), (9, upgrade_workspaces))


class SchemaNotReady(RuntimeError):
    pass


async def require_current_schema():
    try:
        async with async_engine.connect() as connection:
            applied = set(await connection.scalars(text("SELECT version FROM lumina_schema_versions")))
            required = {number for number, _ in REVISIONS}
            if not required.issubset(applied):
                raise SchemaNotReady("数据库迁移未完成，请运行 python -m migrate")
            await connection.scalar(select(job.Job.id).limit(1))
    except ProgrammingError as exc:
        if getattr(exc.orig, "args", ())[:1] == (1146,):
            raise SchemaNotReady("数据库缺少迁移表，请运行 python -m migrate") from exc
        raise


def migrate(connection):
    if connection.dialect.name == "sqlite":
        Base.metadata.create_all(connection)
        upgrade_agent(connection)
        upgrade_workspaces(connection)
        connection.exec_driver_sql("CREATE TABLE IF NOT EXISTS lumina_schema_versions (version INTEGER PRIMARY KEY)")
        for version, _ in REVISIONS:
            connection.exec_driver_sql("INSERT OR IGNORE INTO lumina_schema_versions VALUES (?)", (version,))
        connection.commit()
        return
    db_name = connection.engine.url.database
    if not connection.scalar(text("SELECT GET_LOCK(:name, 30)"), {"name": f"{db_name[:45]}:lumina-schema"}):
        raise RuntimeError("无法取得数据库迁移锁")
    try:
        connection.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS lumina_schema_versions (
                version INTEGER PRIMARY KEY,
                applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        applied = set(connection.scalars(text("SELECT version FROM lumina_schema_versions")))
        for number, step in REVISIONS:
            if number not in applied:
                step(connection)
                connection.execute(text("INSERT INTO lumina_schema_versions (version) VALUES (:version)"),
                                   {"version": number})
                connection.commit()
    finally:
        connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": f"{db_name[:45]}:lumina-schema"})


async def main(check_only=False):
    try:
        if check_only:
            await require_current_schema()
        else:
            async with async_engine.connect() as db:
                await db.run_sync(migrate)
        print("Ariadne database schema is current.")
        return 0
    except SchemaNotReady as exc:
        print(exc)
        return 1
    except SQLAlchemyError as exc:
        code = getattr(getattr(exc, "orig", None), "args", (None,))[0]
        print(f"Ariadne database check failed ({type(exc).__name__}, MySQL code {code}).")
        return 1
    finally:
        await async_engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Check migration status without changing data.")
    raise SystemExit(asyncio.run(main(parser.parse_args().check)))
