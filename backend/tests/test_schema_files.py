"""There is one copy of the schema, and it gives the app role only what it needs."""

from __future__ import annotations

from pathlib import Path

from fullbook.stores.migrate import APP_TABLES, schema_sql

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "backend" / "fullbook" / "stores" / "sql" / "schema.sql"
SKIP = {".venv", "node_modules", ".git", ".terraform", "dist"}


def test_there_is_one_copy_of_the_schema():
    """The migration job runs schema.sql. No other file in the repository creates a table of the app's."""
    sql_files = [path for path in ROOT.rglob("*.sql") if not SKIP & set(path.relative_to(ROOT).parts)]
    with_tables = sorted(
        path.relative_to(ROOT).as_posix()
        for path in sql_files
        if "CREATE TABLE" in path.read_text(encoding="utf-8").upper()
    )
    assert with_tables == [SCHEMA.relative_to(ROOT).as_posix()]
    # What the Postgres image runs on first start makes the roles and the database, and nothing else.
    init = sorted(path.name for path in (ROOT / "infra" / "postgres" / "init").iterdir())
    assert init == ["01_roles_and_database.sql"]


def test_the_app_role_is_granted_only_insert_and_select_on_the_audit_log():
    grants = [line for line in schema_sql().splitlines() if "audit_events" in line and "fullbook_app" in line]
    assert grants == [
        "REVOKE ALL ON audit_events FROM fullbook_app;",
        "GRANT SELECT, INSERT ON audit_events TO fullbook_app;",
    ]
    for table in APP_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS {table} " in schema_sql()


def test_the_app_role_may_only_insert_into_and_read_the_evidence_registry():
    grants = [line for line in schema_sql().splitlines() if "evidence" in line and "fullbook_app" in line]
    assert grants == [
        "REVOKE ALL ON evidence FROM fullbook_app;",
        "GRANT SELECT, INSERT ON evidence TO fullbook_app;",
    ]
