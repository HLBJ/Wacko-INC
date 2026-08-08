from sqlalchemy import inspect, text

from database.db import Base, engine
from database.time_utils import utc_now
import database.models  # noqa


MIGRATIONS = [
    {
        "id": "0001_baseline_schema",
        "description": "Baseline schema managed by SQLAlchemy models.",
        "apply": lambda connection, inspector: None,
    },
    {
        "id": "0002_task_milestones",
        "description": "Add optional task milestone assignment.",
        "apply": lambda connection, inspector: add_column_if_missing(
            connection,
            inspector,
            "tasks",
            "milestone_id",
            "INTEGER",
        ),
    },
    {
        "id": "0003_task_acceptance_criteria",
        "description": "Add task-level acceptance criteria.",
        "apply": lambda connection, inspector: add_column_if_missing(
            connection,
            inspector,
            "tasks",
            "acceptance_criteria",
            "TEXT DEFAULT ''",
        ),
    },
    {
        "id": "0004_project_stack",
        "description": "Add the confirmed project stack key for pluggable stack permissions.",
        "apply": lambda connection, inspector: add_column_if_missing(
            connection,
            inspector,
            "projects",
            "stack",
            "VARCHAR DEFAULT ''",
        ),
    },
]


def add_column_if_missing(connection, inspector, table: str, column: str, definition: str):
    tables = set(inspector.get_table_names())
    if table not in tables:
        return
    columns = {item["name"] for item in inspector.get_columns(table)}
    if column not in columns:
        connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))


def ensure_migration_table():
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "id VARCHAR PRIMARY KEY, "
            "description TEXT DEFAULT '', "
            "applied_at DATETIME DEFAULT CURRENT_TIMESTAMP"
            ")"
        ))


def applied_migrations() -> set[str]:
    ensure_migration_table()
    with engine.begin() as connection:
        rows = connection.execute(text("SELECT id FROM schema_migrations")).fetchall()
    return {row[0] for row in rows}


def record_migration(connection, migration: dict):
    connection.execute(
        text("INSERT INTO schema_migrations (id, description, applied_at) VALUES (:id, :description, :applied_at)"),
        {
            "id": migration["id"],
            "description": migration["description"],
            "applied_at": utc_now(),
        },
    )


def apply_pending_migrations():
    ensure_migration_table()
    applied = applied_migrations()
    for migration in MIGRATIONS:
        if migration["id"] in applied:
            continue
        with engine.begin() as connection:
            inspector = inspect(engine)
            migration["apply"](connection, inspector)
            record_migration(connection, migration)


def ensure_legacy_columns():
    inspector = inspect(engine)
    with engine.begin() as connection:
        add_column_if_missing(connection, inspector, "projects", "project_path", "TEXT DEFAULT ''")
        add_column_if_missing(connection, inspector, "agent_runs", "output_file", "TEXT DEFAULT ''")
        add_column_if_missing(connection, inspector, "agent_runs", "output_files", "TEXT DEFAULT ''")
        add_column_if_missing(connection, inspector, "agent_runs", "branch_name", "VARCHAR DEFAULT ''")
        add_column_if_missing(connection, inspector, "tasks", "branch_name", "VARCHAR DEFAULT ''")
        add_column_if_missing(connection, inspector, "tasks", "milestone_id", "INTEGER")
        add_column_if_missing(connection, inspector, "tasks", "acceptance_criteria", "TEXT DEFAULT ''")
        add_column_if_missing(connection, inspector, "approvals", "assigned_reviewer", "VARCHAR DEFAULT 'ceo'")
        add_column_if_missing(connection, inspector, "build_runs", "branch_name", "VARCHAR DEFAULT ''")
        add_column_if_missing(connection, inspector, "jobs", "retry_of_job_id", "INTEGER")
        add_column_if_missing(connection, inspector, "jobs", "cancel_requested", "INTEGER DEFAULT 0")
        add_column_if_missing(connection, inspector, "jobs", "payload_json", "TEXT DEFAULT ''")
        add_column_if_missing(connection, inspector, "jobs", "process_id", "INTEGER")


def ensure_schema():
    Base.metadata.create_all(bind=engine)
    ensure_legacy_columns()
    Base.metadata.create_all(bind=engine)
    apply_pending_migrations()


def migration_status() -> dict:
    ensure_migration_table()
    applied = applied_migrations()
    return {
        "applied": sorted(applied),
        "pending": [migration["id"] for migration in MIGRATIONS if migration["id"] not in applied],
        "known": [migration["id"] for migration in MIGRATIONS],
    }
