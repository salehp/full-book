"""Reads for the screens: the book, one household, and the morning queue.

The screens show the same records the agents read, so they go through the same
tool executor. A read for a screen is made as the person looking at it: the
actor is "user:<user_id>", which has a read-only scope of its own, and the
audit row names that person. The Ask agent uses the same reader for its own
look-ups, as "agent:ask", with the person who asked on the row.

The generated data does not change until a demo reset, so each read is kept in
memory for the person who made it. The audit log therefore gets one pair of
rows for each person and record, not one for each page view. A production
build would log every view.
"""

from __future__ import annotations

from typing import Any

from fullbook.domain.gateway_types import AccountsData, CashFlowSummary, Draft, HouseholdSummary, Profile, Score
from fullbook.domain.models import HouseholdView, Plan, PlanStatus, PlanSummary, QueueItem
from fullbook.domain.runtime import RunContext

from .runtime import Runtime

# Reads with no person behind them (a job, a test, the Ask agent with nobody
# named) are made by the Ask agent, which is read only.
NO_PERSON_ACTOR = "agent:ask"
SCREEN_RUN_ID = "screen-reads"


def reader(user_id: str | None, actor: str | None = None) -> tuple[str, str | None]:
    """Who a read is made as, and for whom: the actor name and the user id."""
    if actor is not None:
        return actor, user_id
    return (f"user:{user_id}" if user_id else NO_PERSON_ACTOR), user_id


class BookReader:
    """Every method takes `user_id`, the person the read is for.

    Pass `actor` only when an agent is doing the reading on that person's
    behalf. With neither, the read is made as the Ask agent.
    """

    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime
        self._cache: dict[tuple[str, str, str], Any] = {}

    def clear(self) -> None:
        """Forget everything read so far. Called by the demo reset."""
        self._cache.clear()

    async def _read(
        self, tool: str, household_id: str | None = None, *, user_id: str | None = None, actor: str | None = None
    ) -> Any:
        actor, user_id = reader(user_id, actor)
        key = (f"{actor}|{user_id or ''}", tool, household_id or "")
        if key not in self._cache:
            arguments = {"household_id": household_id} if household_id else {}
            run = RunContext(run_id=SCREEN_RUN_ID, household_id=household_id, user_id=user_id)
            envelope = await self._runtime.tools.as_actor(actor).call(tool, arguments, run)
            self._cache[key] = envelope.data
        return self._cache[key]

    async def households(
        self, covered: bool | None = None, *, user_id: str | None = None, actor: str | None = None
    ) -> list[HouseholdSummary]:
        data = await self._read("profile.list_book", user_id=user_id, actor=actor)
        book = [HouseholdSummary.model_validate(h) for h in data]
        return [h for h in book if covered is None or h.covered == covered]

    async def summary(
        self, household_id: str, *, user_id: str | None = None, actor: str | None = None
    ) -> HouseholdSummary | None:
        book = await self.households(user_id=user_id, actor=actor)
        return next((h for h in book if h.household_id == household_id), None)

    async def profile(self, household_id: str, *, user_id: str | None = None, actor: str | None = None) -> Profile:
        return Profile.model_validate(
            await self._read("profile.get_profile", household_id, user_id=user_id, actor=actor)
        )

    async def view(self, household_id: str, *, user_id: str | None = None) -> HouseholdView:
        """Everything the household screen shows. Raises ToolCallError for an unknown household."""
        stores = self._runtime.stores
        profile = await self.profile(household_id, user_id=user_id)
        plan = await latest_plan(stores, household_id)

        async def read(tool: str) -> Any:
            return await self._read(tool, household_id, user_id=user_id)

        return HouseholdView(
            profile=profile,
            accounts=AccountsData.model_validate(await read("banking.get_accounts")),
            cash_flow=CashFlowSummary.model_validate(await read("banking.get_cash_flow_summary")),
            score=Score.model_validate(await read("scoring.score_household")),
            insights=await stores.insights.list_insights(household_id),
            plan_id=plan.plan_id if plan else None,
            # Every plan stays reachable from here, also one that a newer plan has replaced in the queue.
            plans=[
                PlanSummary(
                    plan_id=p.plan_id,
                    status=p.status,
                    lane=p.lane,
                    headline=p.headline,
                    version=p.version,
                    created_at=p.created_at,
                    decided_at=p.approval.created_at if p.approval else None,
                )
                for p in await stores.plans.list_plans(household_id=household_id)  # newest first
            ],
        )

    async def draft(self, draft_id: str, *, user_id: str | None = None) -> Draft:
        """A draft as the drafts gateway holds it now: the plan document or the meeting invitation.

        Never cached: its status changes on release.
        """
        actor, user_id = reader(user_id)
        run = RunContext(run_id=SCREEN_RUN_ID, user_id=user_id)
        envelope = await self._runtime.tools.as_actor(actor).call("drafts.get_draft", {"draft_id": draft_id}, run)
        return Draft.model_validate(envelope.data)

    async def queue(self, *, user_id: str | None = None, actor: str | None = None) -> list[QueueItem]:
        """One line for each household with a plan, highest score first."""
        stores = self._runtime.stores
        cities = {h.household_id: h.city for h in await self.households(user_id=user_id, actor=actor)}
        # A run a person started is a live run. The overnight job starts its runs with nobody named.
        started_by_a_person = {r.run_id for r in await stores.runs.list_runs(kind="plan") if r.started_by}
        items = []
        for plan in await latest_plans(stores):
            insights = sorted(await stores.insights.list_insights(plan.household_id), key=lambda i: i.insight_id)
            # Every amount on a plan has been held to the customer's records by the policy (rules R3 and R9).
            amounts = [r.amount for r in plan.recommendations if r.amount is not None]
            items.append(
                QueueItem(
                    plan_id=plan.plan_id,
                    household_id=plan.household_id,
                    household_name=plan.household_name,
                    city=cities.get(plan.household_id, ""),
                    status=plan.status,
                    lane=plan.lane,
                    headline=plan.headline,
                    why=insights[0].headline if insights else "Prepared on request",
                    insight_kinds=list(dict.fromkeys(i.kind for i in insights)),
                    score=plan.score.score if plan.score else 0.0,
                    amount=max(amounts) if amounts else None,
                    denials=sum(len(r.denied_attempts) for r in plan.recommendations),
                    open_questions=len(plan.open_questions),
                    created_at=plan.created_at,
                    live_run=plan.run_id in started_by_a_person,
                )
            )
        return sorted(items, key=lambda item: (-item.score, item.household_id))


async def latest_plans(stores) -> list[Plan]:
    """The plan to show for each household: its newest, skipping failed runs when an older plan exists."""
    chosen: dict[str, Plan] = {}
    for plan in await stores.plans.list_plans():  # newest first
        shown = chosen.get(plan.household_id)
        if shown is None or (shown.status == PlanStatus.failed and plan.status != PlanStatus.failed):
            chosen[plan.household_id] = plan
    return list(chosen.values())


async def latest_plan(stores, household_id: str) -> Plan | None:
    plans = await stores.plans.list_plans(household_id=household_id)
    return next((p for p in plans if p.status != PlanStatus.failed), plans[0] if plans else None)
