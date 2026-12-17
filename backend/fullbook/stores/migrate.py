"""Create the tables, as the owner role. Safe to run again.

    python -m fullbook.stores.migrate          create anything that is missing
    python -m fullbook.stores.migrate --reset  drop everything and create it again

This is a job of its own, not part of the app. In Compose it is the one-shot
`migrate` service, which runs before the app starts and is the only service
given ADMIN_DATABASE_URL. The app connects as `fullbook_app` and never holds
the owner connection, so the running app cannot drop or alter a table.

The roles and the database come from infra/postgres/init, which the Postgres
image runs once. This module connects as `fullbook_owner`, runs sql/schema.sql
(the one copy of the schema), lets the LangGraph saver create its own tables,
and grants the app role what it needs on them.

There is no migration history. schema.sql is written so that running it on an
older database brings it up to date (CREATE IF NOT EXISTS, ADD COLUMN IF NOT
EXISTS). A real service would use numbered migrations.
"""

from __future__ import annotations

import asyncio
import sys
from importlib import resources

import psycopg
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row

from fullbook.config import check_settings, get_settings

APP_ROLE = "fullbook_app"
APP_TABLES = ("plans", "runs", "insights", "approvals", "ask_answers", "evidence", "audit_events")
CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def schema_sql() -> str:
    return resources.files("fullbook.stores").joinpath("sql/schema.sql").read_text(encoding="utf-8")


def _owner_url(admin_database_url: str | None) -> str:
    """The owner connection: the argument, or ADMIN_DATABASE_URL. There is no default."""
    if admin_database_url:
        return admin_database_url
    configured = get_settings().admin_database_url
    if configured is None:
        raise RuntimeError(
            "ADMIN_DATABASE_URL is not set. Only the migration job and the demo reset job have the owner connection."
        )
    return configured.get_secret_value()


async def migrate(admin_database_url: str | None = None) -> None:
    """Create missing tables and grants. Running it again changes nothing."""
    url = _owner_url(admin_database_url)
    async with await psycopg.AsyncConnection.connect(
        url, autocommit=True, prepare_threshold=None, row_factory=dict_row
    ) as conn:
        # One at a time, in case two migration jobs start together.
        await conn.execute("SELECT pg_advisory_lock(hashtext('fullbook.migrate'))")
        try:
            await conn.execute(schema_sql())  # type: ignore[arg-type]
            await AsyncPostgresSaver(conn).setup()  # type: ignore[arg-type]
            await conn.execute(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(CHECKPOINT_TABLES)} TO {APP_ROLE}"  # type: ignore[arg-type]
            )
        finally:
            await conn.execute("SELECT pg_advisory_unlock(hashtext('fullbook.migrate'))")


async def reset(admin_database_url: str | None = None) -> None:
    """Drop every table and create it again. Used by the demo reset job.

    The audit log is never edited in place: the app role cannot do it and a
    trigger stops the owner too. Reset replaces the table as a whole.
    """
    url = _owner_url(admin_database_url)
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute(f"DROP TABLE IF EXISTS {', '.join(APP_TABLES + CHECKPOINT_TABLES)} CASCADE")  # type: ignore[arg-type]
    await migrate(url)


def main() -> None:
    check_settings(process="migrate")
    if "--reset" in sys.argv[1:]:
        asyncio.run(reset())
        print("Database reset: tables dropped and created again.")
    else:
        asyncio.run(migrate())
        print("Database ready.")


if __name__ == "__main__":
    main()
