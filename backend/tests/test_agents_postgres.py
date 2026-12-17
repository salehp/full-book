"""The plan graph on a real Postgres: the stores and the LangGraph checkpointer the app uses.

Skipped unless TEST_DATABASE_URL is set. See tests/test_postgres.py for how to
start a throwaway database. The gateways still run in this process.
"""

from __future__ import annotations

import os

import pytest

from fullbook.agents.runtime import build_runtime
from fullbook.agents.service import Agents
from fullbook.domain.models import PlanStatus
from fullbook.stores import checkpointer, open_pool, postgres_stores
from fullbook.stores.migrate import migrate
from fullbook.tools.transport import InMemoryConnector

from .test_agents_support import approval, count, gateway_servers

pytestmark = pytest.mark.postgres

APP_URL = os.environ.get("TEST_DATABASE_URL", "")
ADMIN_URL = os.environ.get("TEST_ADMIN_DATABASE_URL") or APP_URL.replace(
    "fullbook_app:fullbook_app", "fullbook_owner:fullbook_owner"
)


def agents_on(pool, connector) -> Agents:
    return Agents(build_runtime(postgres_stores(pool), connector, checkpointer(pool)))


async def test_a_plan_waits_in_postgres_and_is_approved_after_a_restart(tmp_path):
    await migrate(ADMIN_URL)
    connector = InMemoryConnector(gateway_servers(tmp_path))

    # The run reaches the advisor. Its state is in the checkpoint tables.
    async with open_pool(APP_URL, max_size=4) as pool:
        agents = agents_on(pool, connector)
        plan = await agents.plans.prepare("HH-0007")
        assert plan.status == PlanStatus.ready
        assert [d.rule_id for d in plan.recommendations[0].denied_attempts] == ["R3-cash-floor"]
        config = {"configurable": {"thread_id": plan.run_id}}
        assert (await agents.plans.graph.aget_state(config)).next == ("await_approval",)

    # A new pool and new graph objects, as after a restart, carry on from the checkpoint.
    async with open_pool(APP_URL, max_size=4) as pool:
        agents = agents_on(pool, connector)
        stores = agents.runtime.stores
        assert await agents.plans.fail_interrupted_runs() == 0  # a waiting run is not an interrupted one

        outcome = await agents.plans.decide(plan.plan_id, approval(plan))

        assert outcome.status == "released" and outcome.plan.status == PlanStatus.released
        assert (await agents.book.draft(plan.draft_id)).status == "released"
        events = await stores.audit.for_run(plan.run_id)
        assert count(events, "approval.recorded") == 1
        assert count(events, "draft.released") == 2
        assert count(events, "run.completed") == 1
        assert (await stores.approvals.get_for_plan(plan.plan_id)).decision == "approved"
        assert (await stores.runs.get(plan.run_id)).status == "completed"

        # Approving again writes nothing.
        assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "not_waiting"
        assert len(await stores.audit.for_run(plan.run_id)) == len(events)


async def test_a_run_cut_short_by_a_restart_is_marked_as_failed(tmp_path):
    await migrate(ADMIN_URL)
    connector = InMemoryConnector(gateway_servers(tmp_path))
    async with open_pool(APP_URL, max_size=4) as pool:
        agents = agents_on(pool, connector)
        run = await agents.plans.create_run("HH-0048")  # recorded as running, then the process "dies"

    async with open_pool(APP_URL, max_size=4) as pool:
        agents = agents_on(pool, connector)
        stores = agents.runtime.stores

        assert await agents.plans.fail_interrupted_runs() >= 1

        assert (await stores.runs.get(run.run_id)).status == "failed"
        assert (await stores.plans.get(run.plan_id)).status == PlanStatus.failed
        assert (await stores.audit.for_run(run.run_id))[-1].kind == "run.failed"
