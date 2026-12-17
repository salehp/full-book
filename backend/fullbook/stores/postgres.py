"""Postgres stores (psycopg 3, one shared async pool).

The app connects as `fullbook_app`. Tables are created by `fullbook.stores.migrate`
with the owner role before the pool is opened.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from fullbook.config import get_settings
from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import Approval, AskAnswer, AuditEvent, Insight, Plan, RunInfo
from fullbook.domain.runtime import NewAuditEvent

from .memory import plan_id_for
from .protocols import Stores


@asynccontextmanager
async def open_pool(
    database_url: str | None = None, *, min_size: int = 1, max_size: int = 10
) -> AsyncIterator[AsyncConnectionPool]:
    """Open the connection pool the stores and the checkpointer share.

    Connections are autocommit with dictionary rows, which is what the LangGraph
    saver needs. Prepared statements are off, so the demo reset can drop and
    recreate tables under an open pool.
    """
    pool = AsyncConnectionPool(
        conninfo=database_url or get_settings().database_url.get_secret_value(),
        min_size=min_size,
        max_size=max_size,
        open=False,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
    )
    await pool.open()
    try:
        yield pool
    finally:
        await pool.close()


def checkpointer(pool: AsyncConnectionPool) -> AsyncPostgresSaver:
    """A LangGraph checkpointer on the shared pool, ready to use.

    Its tables are created and granted to the app role by `migrate`, so this
    never needs the owner role.
    """
    return AsyncPostgresSaver(pool)  # type: ignore[arg-type]


def _doc(model: Any) -> Jsonb:
    return Jsonb(model.model_dump(mode="json"))


class _PgStore:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def _fetch(self, query: str, params: tuple | dict | None = None) -> list[dict[str, Any]]:
        async with self._pool.connection() as conn:
            cursor = await conn.execute(query, params)
            return await cursor.fetchall()

    async def _execute(self, query: str, params: tuple | dict | None = None) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(query, params)


class PgPlanStore(_PgStore):
    async def save(self, plan: Plan) -> Plan:
        await self._execute(
            """
            INSERT INTO plans (plan_id, household_id, run_id, version, status, lane, score,
                               created_at, updated_at, doc)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (plan_id) DO UPDATE SET
                run_id = EXCLUDED.run_id, version = EXCLUDED.version, status = EXCLUDED.status,
                lane = EXCLUDED.lane, score = EXCLUDED.score, updated_at = EXCLUDED.updated_at,
                doc = EXCLUDED.doc
            """,
            (
                plan.plan_id,
                plan.household_id,
                plan.run_id,
                plan.version,
                plan.status.value,
                plan.lane.value,
                plan.score.score if plan.score else None,
                plan.created_at,
                plan.updated_at,
                _doc(plan),
            ),
        )
        return plan

    async def get(self, plan_id: str) -> Plan | None:
        rows = await self._fetch("SELECT doc FROM plans WHERE plan_id = %s", (plan_id,))
        return Plan.model_validate(rows[0]["doc"]) if rows else None

    async def get_by_run(self, run_id: str) -> Plan | None:
        rows = await self._fetch("SELECT doc FROM plans WHERE run_id = %s LIMIT 1", (run_id,))
        return Plan.model_validate(rows[0]["doc"]) if rows else None

    async def list_plans(self, household_id: str | None = None, statuses: list[str] | None = None) -> list[Plan]:
        rows = await self._fetch(
            """
            SELECT doc FROM plans
            WHERE (%(household_id)s::text IS NULL OR household_id = %(household_id)s)
              AND (%(statuses)s::text[] IS NULL OR status = ANY(%(statuses)s))
            ORDER BY created_at DESC, plan_id DESC
            """,
            {"household_id": household_id, "statuses": statuses},
        )
        return [Plan.model_validate(row["doc"]) for row in rows]

    async def latest_for_household(self, household_id: str) -> Plan | None:
        plans = await self.list_plans(household_id=household_id)
        return plans[0] if plans else None

    async def next_plan_id(self, household_id: str) -> str:
        rows = await self._fetch("SELECT count(*) AS n FROM plans WHERE household_id = %s", (household_id,))
        return plan_id_for(household_id, rows[0]["n"] + 1)

    async def count(self) -> int:
        rows = await self._fetch("SELECT count(*) AS n FROM plans")
        return rows[0]["n"]


class PgRunStore(_PgStore):
    async def save(self, run: RunInfo) -> RunInfo:
        await self._execute(
            """
            INSERT INTO runs (run_id, kind, plan_id, household_id, status, mode, started_at, finished_at,
                              started_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id) DO UPDATE SET
                plan_id = EXCLUDED.plan_id, household_id = EXCLUDED.household_id,
                status = EXCLUDED.status, mode = EXCLUDED.mode, finished_at = EXCLUDED.finished_at
            """,
            (
                run.run_id,
                run.kind,
                run.plan_id,
                run.household_id,
                run.status,
                run.mode,
                run.started_at,
                run.finished_at,
                run.started_by,
            ),
        )
        return run

    async def get(self, run_id: str) -> RunInfo | None:
        rows = await self._fetch("SELECT * FROM runs WHERE run_id = %s", (run_id,))
        return RunInfo.model_validate(rows[0]) if rows else None

    async def list_runs(self, kind: str | None = None, status: str | None = None) -> list[RunInfo]:
        rows = await self._fetch(
            """
            SELECT * FROM runs
            WHERE (%(kind)s::text IS NULL OR kind = %(kind)s)
              AND (%(status)s::text IS NULL OR status = %(status)s)
            ORDER BY started_at DESC, run_id DESC
            """,
            {"kind": kind, "status": status},
        )
        return [RunInfo.model_validate(row) for row in rows]


class PgInsightStore(_PgStore):
    async def save(self, insight: Insight) -> Insight:
        await self._execute(
            """
            INSERT INTO insights (insight_id, household_id, kind, score, plan_id, created_at, doc)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (insight_id) DO UPDATE SET
                kind = EXCLUDED.kind, score = EXCLUDED.score, plan_id = EXCLUDED.plan_id,
                doc = EXCLUDED.doc
            """,
            (
                insight.insight_id,
                insight.household_id,
                insight.kind,
                insight.score,
                insight.plan_id,
                insight.created_at,
                _doc(insight),
            ),
        )
        return insight

    async def get(self, insight_id: str) -> Insight | None:
        rows = await self._fetch("SELECT doc FROM insights WHERE insight_id = %s", (insight_id,))
        return Insight.model_validate(rows[0]["doc"]) if rows else None

    async def list_insights(self, household_id: str | None = None) -> list[Insight]:
        rows = await self._fetch(
            """
            SELECT doc FROM insights
            WHERE (%(household_id)s::text IS NULL OR household_id = %(household_id)s)
            ORDER BY score DESC, insight_id
            """,
            {"household_id": household_id},
        )
        return [Insight.model_validate(row["doc"]) for row in rows]

    async def link_plan(self, household_id: str, plan_id: str) -> None:
        await self._execute(
            """
            UPDATE insights
            SET plan_id = %(plan_id)s,
                doc = jsonb_set(doc, '{plan_id}', to_jsonb(%(plan_id)s::text))
            WHERE household_id = %(household_id)s
            """,
            {"household_id": household_id, "plan_id": plan_id},
        )


class PgApprovalStore(_PgStore):
    async def record(self, approval: Approval) -> Approval:
        await self._execute(
            """
            INSERT INTO approvals (approval_id, plan_id, version, decision, approver_id, created_at, doc)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            (
                approval.approval_id,
                approval.plan_id,
                approval.version,
                approval.decision,
                approval.approver.user_id,
                approval.created_at,
                _doc(approval),
            ),
        )
        stored = await self.get_for_plan(approval.plan_id)
        assert stored is not None
        return stored

    async def get_for_plan(self, plan_id: str) -> Approval | None:
        rows = await self._fetch("SELECT doc FROM approvals WHERE plan_id = %s", (plan_id,))
        return Approval.model_validate(rows[0]["doc"]) if rows else None

    async def list_approvals(self) -> list[Approval]:
        rows = await self._fetch("SELECT doc FROM approvals ORDER BY created_at, approval_id")
        return [Approval.model_validate(row["doc"]) for row in rows]


class PgEvidenceStore(_PgStore):
    async def add(self, run_id: str, evidence: list[Evidence]) -> None:
        if not evidence:
            return
        first: dict[str, Evidence] = {}
        for item in evidence:
            first.setdefault(item.ref, item)
        async with self._pool.connection() as conn, conn.cursor() as cursor:
            # Insert only. A ref the run already holds keeps its first value;
            # the app role has no right to update this table.
            await cursor.executemany(
                """
                    INSERT INTO evidence (run_id, ref, doc) VALUES (%s, %s, %s)
                    ON CONFLICT (run_id, ref) DO NOTHING
                    """,
                [(run_id, ref, _doc(item)) for ref, item in first.items()],
            )

    async def refs(self, run_id: str) -> set[str]:
        rows = await self._fetch("SELECT ref FROM evidence WHERE run_id = %s", (run_id,))
        return {row["ref"] for row in rows}

    async def all(self, run_id: str) -> dict[str, Evidence]:
        rows = await self._fetch("SELECT ref, doc FROM evidence WHERE run_id = %s ORDER BY ref", (run_id,))
        return {row["ref"]: Evidence.model_validate(row["doc"]) for row in rows}

    async def get_many(self, run_id: str, refs: list[str]) -> dict[str, Evidence]:
        if not refs:
            return {}
        rows = await self._fetch(
            "SELECT ref, doc FROM evidence WHERE run_id = %s AND ref = ANY(%s)", (run_id, list(refs))
        )
        return {row["ref"]: Evidence.model_validate(row["doc"]) for row in rows}


class PgAskAnswerStore(_PgStore):
    async def save(self, answer: AskAnswer) -> AskAnswer:
        await self._execute(
            """
            INSERT INTO ask_answers (answer_id, thread_id, run_id, created_at, doc)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (answer_id) DO UPDATE SET doc = EXCLUDED.doc
            """,
            (answer.answer_id, answer.thread_id, answer.run_id, answer.created_at, _doc(answer)),
        )
        return answer

    async def get(self, answer_id: str) -> AskAnswer | None:
        rows = await self._fetch("SELECT doc FROM ask_answers WHERE answer_id = %s", (answer_id,))
        return AskAnswer.model_validate(rows[0]["doc"]) if rows else None

    async def list_thread(self, thread_id: str) -> list[AskAnswer]:
        rows = await self._fetch(
            "SELECT doc FROM ask_answers WHERE thread_id = %s ORDER BY created_at, answer_id", (thread_id,)
        )
        return [AskAnswer.model_validate(row["doc"]) for row in rows]


_AUDIT_COLUMNS = (
    "event_id, ts, run_id, plan_id, household_id, actor, user_id, kind, title, payload, "
    "duration_ms, tokens_in, tokens_out, cost_usd"
)


class PgAuditStore(_PgStore):
    """Insert and select only. The app role has no other right on the table."""

    async def append(self, event: NewAuditEvent) -> AuditEvent:
        rows = await self._fetch(
            f"""
            INSERT INTO audit_events (ts, run_id, plan_id, household_id, actor, user_id, kind, title, payload,
                                      duration_ms, tokens_in, tokens_out, cost_usd)
            VALUES (COALESCE(%s, now()), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_AUDIT_COLUMNS}
            """,
            (
                event.ts,
                event.run_id,
                event.plan_id,
                event.household_id,
                event.actor,
                event.user_id,
                event.kind,
                event.title,
                Jsonb(event.payload),
                event.duration_ms,
                event.tokens_in,
                event.tokens_out,
                event.cost_usd,
            ),
        )
        return AuditEvent.model_validate(rows[0])

    async def for_run(self, run_id: str, after_event_id: int = 0) -> list[AuditEvent]:
        rows = await self._fetch(
            f"SELECT {_AUDIT_COLUMNS} FROM audit_events WHERE run_id = %s AND event_id > %s ORDER BY event_id",
            (run_id, after_event_id),
        )
        return [AuditEvent.model_validate(row) for row in rows]

    async def for_plan(self, plan_id: str) -> list[AuditEvent]:
        rows = await self._fetch(
            f"SELECT {_AUDIT_COLUMNS} FROM audit_events WHERE plan_id = %s ORDER BY event_id", (plan_id,)
        )
        return [AuditEvent.model_validate(row) for row in rows]

    async def recent(self, limit: int = 200) -> list[AuditEvent]:
        rows = await self._fetch(
            f"SELECT {_AUDIT_COLUMNS} FROM audit_events ORDER BY event_id DESC LIMIT %s", (max(limit, 0),)
        )
        return [AuditEvent.model_validate(row) for row in rows]

    async def search(
        self,
        *,
        actor: str | None = None,
        kind: str | None = None,
        household_id: str | None = None,
        plan_id: str | None = None,
        hide_run_id: str | None = None,
        hide_actor_prefix: str = "",
        limit: int = 200,
    ) -> list[AuditEvent]:
        rows = await self._fetch(
            f"""
            SELECT {_AUDIT_COLUMNS} FROM audit_events
            WHERE (%(actor)s::text IS NULL OR actor = %(actor)s)
              AND (%(kind)s::text IS NULL OR kind = %(kind)s)
              AND (%(household_id)s::text IS NULL OR household_id = %(household_id)s)
              AND (%(plan_id)s::text IS NULL OR plan_id = %(plan_id)s)
              AND (%(hide_run_id)s::text IS NULL
                   OR NOT (run_id = %(hide_run_id)s AND starts_with(actor, %(hide_actor_prefix)s::text)))
            ORDER BY event_id DESC
            LIMIT %(limit)s
            """,
            {
                "actor": actor,
                "kind": kind,
                "household_id": household_id,
                "plan_id": plan_id,
                "hide_run_id": hide_run_id,
                "hide_actor_prefix": hide_actor_prefix,
                "limit": max(limit, 0),
            },
        )
        return [AuditEvent.model_validate(row) for row in rows]

    async def actors_and_kinds(self) -> tuple[list[str], list[str]]:
        actors = await self._fetch("SELECT DISTINCT actor FROM audit_events ORDER BY actor")
        kinds = await self._fetch("SELECT DISTINCT kind FROM audit_events ORDER BY kind")
        return [row["actor"] for row in actors], [row["kind"] for row in kinds]

    async def count(self, kind: str | None = None) -> int:
        rows = await self._fetch(
            "SELECT count(*) AS n FROM audit_events WHERE (%(kind)s::text IS NULL OR kind = %(kind)s)",
            {"kind": kind},
        )
        return rows[0]["n"]


def postgres_stores(pool: AsyncConnectionPool) -> Stores:
    """The stores, all on one open pool."""
    return Stores(
        plans=PgPlanStore(pool),
        runs=PgRunStore(pool),
        insights=PgInsightStore(pool),
        approvals=PgApprovalStore(pool),
        evidence=PgEvidenceStore(pool),
        ask_answers=PgAskAnswerStore(pool),
        audit=PgAuditStore(pool),
    )
