"""Tests against a real Postgres. Skipped unless TEST_DATABASE_URL is set.

Start a throwaway database from the repository root, then run the tests:

    docker run -d --name fullbook-test-pg -e POSTGRES_PASSWORD=postgres -p 55432:5432 \\
        -v "$PWD/infra/postgres/init:/docker-entrypoint-initdb.d:ro" postgres:17-alpine
    cd backend
    TEST_DATABASE_URL=postgresql://fullbook_app:fullbook_app@localhost:55432/fullbook \\
        .venv/bin/python -m pytest tests/test_postgres.py
    docker rm -f fullbook-test-pg

TEST_DATABASE_URL is the app role. The owner role is taken from
TEST_ADMIN_DATABASE_URL, or worked out by swapping the role name.
"""

from __future__ import annotations

import os
import uuid
from typing import TypedDict

import psycopg
import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg import errors

from fullbook.stores import checkpointer, open_pool, postgres_stores
from fullbook.stores.migrate import APP_TABLES, CHECKPOINT_TABLES, migrate, reset

from .factories import make_approval, make_event, make_evidence
from .store_contract import ALL_CHECKS

pytestmark = pytest.mark.postgres

APP_URL = os.environ.get("TEST_DATABASE_URL", "")
ADMIN_URL = os.environ.get("TEST_ADMIN_DATABASE_URL") or APP_URL.replace(
    "fullbook_app:fullbook_app", "fullbook_owner:fullbook_owner"
)


def unique() -> str:
    return uuid.uuid4().hex[:8]


@pytest.fixture
async def pool():
    await migrate(ADMIN_URL)
    async with open_pool(APP_URL, max_size=4) as opened:
        yield opened


async def run_as(url: str, sql: str, params: tuple = ()) -> list[tuple]:
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
        cursor = await conn.execute(sql, params)
        return await cursor.fetchall() if cursor.description else []


async def test_migrate_is_safe_to_run_twice(pool):
    stores = postgres_stores(pool)
    run_id = f"run-{unique()}"
    kept = await stores.audit.append(make_event(run_id))

    await migrate(ADMIN_URL)
    await migrate(ADMIN_URL)

    tables = {row[0] for row in await run_as(ADMIN_URL, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert set(APP_TABLES) | set(CHECKPOINT_TABLES) <= tables
    owners = await run_as(ADMIN_URL, "SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public'")
    assert owners == [("fullbook_owner",)]
    assert await stores.audit.for_run(run_id) == [kept]  # nothing was lost


async def test_the_app_role_can_insert_and_read_audit_events_and_nothing_else(pool):
    stores = postgres_stores(pool)
    run_id = f"run-{unique()}"
    event = await stores.audit.append(make_event(run_id))
    assert (await stores.audit.for_run(run_id))[0].event_id == event.event_id

    for statement in (
        "UPDATE audit_events SET title = 'changed' WHERE event_id = %s",
        "DELETE FROM audit_events WHERE event_id = %s",
    ):
        with pytest.raises(errors.InsufficientPrivilege):
            await run_as(APP_URL, statement, (event.event_id,))
    for statement in (
        "TRUNCATE audit_events",
        "DROP TABLE audit_events",
        "ALTER TABLE audit_events DISABLE TRIGGER ALL",
    ):
        with pytest.raises(errors.InsufficientPrivilege):
            await run_as(APP_URL, statement)

    privileges = await run_as(
        ADMIN_URL,
        "SELECT privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee = 'fullbook_app' AND table_name = 'audit_events' ORDER BY 1",
    )
    assert [p[0] for p in privileges] == ["INSERT", "SELECT"]
    assert (await stores.audit.for_run(run_id))[0].title == event.title  # untouched


async def test_even_the_owner_cannot_edit_audit_rows_in_place(pool):
    event = await postgres_stores(pool).audit.append(make_event(f"run-{unique()}"))
    for statement in (
        "UPDATE audit_events SET title = 'changed' WHERE event_id = %s",
        "DELETE FROM audit_events WHERE event_id = %s",
    ):
        with pytest.raises(errors.InsufficientPrivilege, match="append-only"):
            await run_as(ADMIN_URL, statement, (event.event_id,))
    with pytest.raises(errors.InsufficientPrivilege, match="append-only"):
        await run_as(ADMIN_URL, "TRUNCATE audit_events")


async def test_the_app_role_cannot_change_the_schema_or_rewrite_an_approval(pool):
    with pytest.raises(errors.InsufficientPrivilege):
        await run_as(APP_URL, "CREATE TABLE sneaky (id int)")
    plan_id = f"PLAN-{unique()}-1"
    await postgres_stores(pool).approvals.record(make_approval(plan_id))
    for statement in (
        "UPDATE approvals SET decision = 'rejected' WHERE plan_id = %s",
        "DELETE FROM approvals WHERE plan_id = %s",
    ):
        with pytest.raises(errors.InsufficientPrivilege):
            await run_as(APP_URL, statement, (plan_id,))


async def test_the_app_role_can_add_to_the_evidence_registry_but_never_change_it(pool):
    stores = postgres_stores(pool)
    run_id = f"run-{unique()}"
    await stores.evidence.add(run_id, [make_evidence("banking:totals:HH-1:liquid_cash", "$214,000")])
    for statement in (
        "UPDATE evidence SET doc = jsonb_set(doc, '{value}', '\"$999,000\"') WHERE run_id = %s",
        "DELETE FROM evidence WHERE run_id = %s",
    ):
        with pytest.raises(errors.InsufficientPrivilege):
            await run_as(APP_URL, statement, (run_id,))
    privileges = await run_as(
        ADMIN_URL,
        "SELECT privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee = 'fullbook_app' AND table_name = 'evidence' ORDER BY 1",
    )
    assert [p[0] for p in privileges] == ["INSERT", "SELECT"]
    assert (await stores.evidence.all(run_id))["banking:totals:HH-1:liquid_cash"].value == "$214,000"


async def test_migrate_brings_an_older_database_up_to_date(pool):
    """A database made before this change gets the new columns, and loses the right to update evidence."""
    await run_as(ADMIN_URL, "ALTER TABLE audit_events DROP COLUMN user_id")
    await run_as(ADMIN_URL, "ALTER TABLE runs DROP COLUMN started_by")
    await run_as(ADMIN_URL, "GRANT UPDATE ON evidence TO fullbook_app")

    await migrate(ADMIN_URL)

    stores = postgres_stores(pool)
    event = await stores.audit.append(make_event(f"run-{unique()}", user_id="advisor-1"))
    assert event.user_id == "advisor-1"
    with pytest.raises(errors.InsufficientPrivilege):
        await run_as(APP_URL, "UPDATE evidence SET ref = ref")


@pytest.mark.parametrize("check", ALL_CHECKS, ids=lambda c: c.__name__)
async def test_postgres_store(pool, check):
    await check(postgres_stores(pool), unique())


class _State(TypedDict):
    steps: list[str]


def _approval_graph(saver):
    def draft(state: _State) -> _State:
        return {"steps": [*state["steps"], "draft"]}

    def await_approval(state: _State) -> _State:
        decision = interrupt({"question": "approve?"})
        return {"steps": [*state["steps"], decision]}

    builder = StateGraph(_State)
    builder.add_node("draft", draft)
    builder.add_node("await_approval", await_approval)
    builder.add_edge(START, "draft")
    builder.add_edge("draft", "await_approval")
    builder.add_edge("await_approval", END)
    return builder.compile(checkpointer=saver)


async def test_the_checkpointer_works_with_the_app_role(pool):
    config = {"configurable": {"thread_id": f"run-{unique()}"}}
    paused = await _approval_graph(checkpointer(pool)).ainvoke({"steps": []}, config)
    assert paused["__interrupt__"][0].value == {"question": "approve?"}

    # A new pool and a new graph object, as after a restart, resume the same thread.
    async with open_pool(APP_URL, max_size=2) as second_pool:
        graph = _approval_graph(checkpointer(second_pool))
        state = await graph.aget_state(config)
        assert state.next == ("await_approval",) and state.values == {"steps": ["draft"]}
        finished = await graph.ainvoke(Command(resume="approved"), config)
    assert finished["steps"] == ["draft", "approved"]

    current = (await run_as(APP_URL, "SELECT current_user"))[0][0]
    assert current == "fullbook_app"


async def test_reset_recreates_the_tables_and_an_open_pool_keeps_working(pool):
    stores = postgres_stores(pool)
    run_id = f"run-{unique()}"
    for _ in range(8):  # enough use that a prepared statement would exist, if they were on
        await stores.audit.append(make_event(run_id))
    assert await stores.audit.count() >= 8

    await reset(ADMIN_URL)

    assert await stores.audit.count() == 0
    assert await stores.plans.count() == 0
    again = await stores.audit.append(make_event(run_id))
    assert again.event_id == 1
    with pytest.raises(errors.InsufficientPrivilege):
        await run_as(APP_URL, "DELETE FROM audit_events")
