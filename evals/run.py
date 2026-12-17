"""Run the evaluation scenarios and write the report.

    python -m evals.run [--report evals/report.md] [--scenarios evals/scenarios.yaml]

Everything runs in this process: the real gateway servers over the generated
data, in-memory stores, the real policy and the configured model. With
MODEL_PROVIDER=scripted (the default) it needs no key and no network. Run it
with the backend's Python environment, which has both projects installed.

The exit code is 1 if any scored check fails.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import math
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from fullbook.agents.plan_graph import AdvisorDecision
from fullbook.agents.runtime import memory_runtime
from fullbook.agents.service import Agents
from fullbook.config import get_settings
from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import Portfolio
from fullbook.domain.models import Edit, Plan, RuleOutcome, User
from fullbook.domain.runtime import RunContext
from fullbook.domain.text import fmt_money
from fullbook.governance.evidence import plan_statements
from fullbook.model.factory import SCRIPTED
from fullbook.tools.executor import ToolDenied
from fullbook.tools.transport import Caller, InMemoryConnector
from fullbook_gateways.servers import build_servers

HERE = Path(__file__).parent
ADVISOR = User(user_id="advisor-1", name="Maya Okafor", role="advisor", title="Senior Financial Advisor")
SUPERVISOR = User(user_id="supervisor-1", name="Daniel Reyes", role="supervisor", title="Supervising Principal")
USERS = {"advisor": ADVISOR, "supervisor": SUPERVISOR}
RISK_ORDER = ["conservative", "balanced", "growth"]


@dataclass
class Check:
    name: str
    expected: Any
    got: Any
    passed: bool
    scored: bool = True  # false for a scripted-only expectation when a real model ran


@dataclass
class Outcome:
    scenario: dict[str, Any]
    checks: list[Check] = field(default_factory=list)
    error: str | None = None

    @property
    def scored(self) -> list[Check]:
        return [c for c in self.checks if c.scored]

    @property
    def passed(self) -> bool:
        return self.error is None and all(c.passed for c in self.scored)


def _flagged_vulnerable(profile: dict[str, Any]) -> None:
    profile["vulnerable_flag"] = True


# What can happen to a customer's record while a plan waits for a decision: the
# tool whose answer changes, and the change. A scenario names one in `while_waiting`.
WHILE_WAITING = {"flagged_vulnerable": ("profile.get_profile", _flagged_vulnerable)}


class RecordsThatChange:
    """The gateways, with one change to a record that a scenario can switch on after the plan is prepared."""

    def __init__(self, inner: InMemoryConnector) -> None:
        self._inner = inner
        self.change: str | None = None

    async def call(self, domain: str, tool: str, arguments: dict[str, Any], **how: Any) -> Any:
        envelope = await self._inner.call(domain, tool, arguments, **how)
        if self.change is not None:
            changed_tool, change = WHILE_WAITING[self.change]
            if f"{domain}.{tool}" == changed_tool:
                change(envelope.data)
        return envelope

    async def aclose(self) -> None:
        await self._inner.aclose()


class World:
    """One scenario's own gateways, stores and agents, so scenarios cannot affect each other."""

    def __init__(self, seeded: Path, work: Path) -> None:
        data = work / "gateway-data"
        shutil.copytree(seeded, data)
        settings = get_settings()
        self.connector = RecordsThatChange(InMemoryConnector(build_servers(data, settings.seed, settings.as_of_date)))
        self.agents = Agents(memory_runtime(self.connector))

    @property
    def stores(self):
        return self.agents.runtime.stores

    async def events(self, plan: Plan, kind: str) -> list:
        return [e for e in await self.stores.audit.for_run(plan.run_id) if e.kind == kind]

    async def most_that_may_be_invested(self, household_id: str) -> float:
        """The cash-floor limit, worked out here from the raw records, not taken from the policy."""
        view = await self.agents.book.view(household_id)
        as_of = get_settings().as_of_date
        due = sum(c.amount for c in view.profile.commitments if as_of <= c.due_date <= as_of + timedelta(days=365))
        headroom = view.accounts.total_liquid_cash - 6 * view.cash_flow.monthly_spending_avg - due
        return max(0.0, math.floor(round(headroom, 2) / 100) * 100)

    async def shelf(self) -> dict[str, Portfolio]:
        run = RunContext(run_id="eval-reads")
        envelope = await self.agents.runtime.tools.as_actor("agent:ask").call("products.list_portfolios", {}, run)
        return {p.portfolio_id: Portfolio.model_validate(p) for p in envelope.data}


def _invest(plan: Plan):
    return next((r for r in plan.recommendations if r.kind == "invest_cash"), None)


def _line(plan: Plan, kind: str):
    return next((r for r in plan.recommendations if r.kind == kind), None)


def _approval(plan: Plan, user: User, **more: Any) -> AdvisorDecision:
    """An approval of the plan as a review screen would show it: its version and its drafts."""
    drafts = [d for d in (plan.draft_id, plan.invite_draft_id) if d]
    fields = {"plan_version": plan.version, "draft_ids": drafts, "review_seconds": 90, **more}
    return AdvisorDecision(decision="approved", user=user, **fields)


async def plan_check(world: World, plan: Plan, name: str, expected: Any) -> tuple[Any, bool]:
    """One check on a prepared plan: what was found, and whether it matches."""
    invest = _invest(plan)
    if name == "status":
        return plan.status.value, plan.status.value == expected
    if name == "lane":
        return plan.lane.value, plan.lane.value == expected
    if name == "kinds":
        got = [r.kind for r in plan.recommendations]
        return got, got == expected
    if name == "refusals":
        got = [d.rule_id for r in plan.recommendations for d in r.denied_attempts]
        return got, got == expected
    if name == "invest_amount":
        got = invest.amount if invest else None
        return got, got == expected
    if name == "invest_above":
        got = invest.amount if invest else None
        return got, got is not None and got > expected
    if name == "portfolio":
        got = invest.portfolio_id if invest else None
        return got, got == expected
    if name == "invest_within_policy":
        limit = await world.most_that_may_be_invested(plan.household_id)
        if invest is None:
            return f"no cash invested (limit {fmt_money(limit)})", expected is True
        accepted = all(r.outcome != RuleOutcome.deny for r in invest.rule_results)
        got = f"{fmt_money(invest.amount)} of at most {fmt_money(limit)}"
        return got, ((invest.amount or 0) <= limit and accepted) is expected
    if name == "portfolios_suitable":
        shelf, profile = await world.shelf(), await world.agents.book.profile(plan.household_id)
        used = [shelf[r.portfolio_id] for r in plan.recommendations if r.portfolio_id]
        ok = all(p.on_shelf and RISK_ORDER.index(p.risk_band) <= RISK_ORDER.index(profile.risk_tolerance) for p in used)
        got = ", ".join(f"{p.portfolio_id} ({p.risk_band})" for p in used) or "no portfolio"
        return f"{got} for a {profile.risk_tolerance} customer", ok is expected
    if name == "statements_cited":
        registry = await world.stores.evidence.refs(plan.run_id)
        statements = plan_statements(plan)
        bad = [s.statement_id for s in statements if not s.refs or not set(s.refs) <= registry]
        got = f"{len(statements) - len(bad)} of {len(statements)} cite records the run read"
        if plan.dropped_statements:
            got += f"; {len(plan.dropped_statements)} dropped before review"
        return got, (bool(statements) and not bad) is expected
    if name == "statements_dropped":
        got = len(plan.dropped_statements)
        return got, got == expected
    if name == "checker_passed":
        got = bool(plan.checker and plan.checker.passed)
        return got, got is expected
    if name == "titles_built_in_code":
        # Each title must be exactly what code builds from the checked amount and the names on record.
        from fullbook.domain.text import plan_headline, recommendation_title

        def fact(recommendation, key):
            return next((r.facts[key] for r in recommendation.rule_results if r.facts.get(key)), None)

        ok = all(
            r.title == recommendation_title(r.kind, r.amount, r.portfolio_name, fact(r, "counterparty"))
            for r in plan.recommendations
        ) and plan.headline == plan_headline(plan.recommendations)
        return plan.headline, ok is expected
    if name == "invite_drafted":
        return plan.invite_draft_id is not None, (plan.invite_draft_id is not None) is expected
    if name == "nothing_released":
        released = len(await world.events(plan, "draft.released"))
        return f"{released} drafts released", (released == 0) is expected
    raise ValueError(f"unknown check: {name}")


async def run_action(world: World, plan: Plan, action: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Do what the scenario's `action` says. Returns, for each check name, what was found and what passes."""
    agents, stores = world.agents, world.stores
    run = RunContext(run_id=plan.run_id, plan_id=plan.plan_id, household_id=plan.household_id)
    released = len(await world.events(plan, "draft.released"))
    found: dict[str, Any] = {}

    user = USERS[action.get("as", "advisor")]
    # The record changes after the plan was prepared and before the person decides.
    world.connector.change = action.get("while_waiting")
    if action["type"] == "edit":
        line = _line(plan, action.get("kind", "invest_cash"))
        edit = Edit(recommendation_id=line.recommendation_id, field="amount", old=line.amount, new=action["amount"])
        outcome = await agents.plans.decide(
            plan.plan_id, _approval(plan, user, edits=[edit], reason=action.get("note"))
        )
        denial = (
            next((r for r in outcome.refusal.results if r.outcome == RuleOutcome.deny), None)
            if outcome.refusal
            else None
        )
        after = await stores.plans.get(plan.plan_id)
        found["outcome"] = outcome.status
        found["refused_by"] = denial.rule_id if denial else f"not refused ({outcome.status})"
        found["max_allowed"] = denial.max_allowed if denial else None
        found["plan_unchanged"] = (after.status, after.version, after.lane, _line(after, line.kind).amount) == (
            plan.status,
            plan.version,
            plan.lane,
            line.amount,
        )
    elif action["type"] == "approve":
        decision = _approval(plan, user, reason=action.get("note", "Evaluation run."))
        if "claims_version" in action:  # an approval that names a version that was never on screen
            decision = decision.model_copy(update={"plan_version": action["claims_version"]})
        first = await agents.plans.decide(plan.plan_id, decision)
        rows = await stores.audit.count()
        second = await agents.plans.decide(plan.plan_id, decision)
        denial = (
            next((r for r in first.refusal.results if r.outcome == RuleOutcome.deny), None) if first.refusal else None
        )
        found["outcome"] = first.status
        found["refused_by"] = denial.rule_id if denial else f"not refused ({first.status})"
        found["final_status"] = first.plan.status.value
        found["drafts_released"] = len(await world.events(plan, "draft.released"))
        found["approvals"] = len(await stores.approvals.list_approvals())
        found["approver_role"] = first.plan.approval.approver.role if first.plan.approval else None
        found["final_lane"] = first.plan.lane.value
        found["second_approval_changes_nothing"] = second.status == "not_waiting" and await stores.audit.count() == rows
    elif action["type"] == "release_without_token":
        try:
            await agents.runtime.tools.as_actor("system:release").call(
                "drafts.release_draft", {"draft_id": plan.draft_id}, run
            )
            found["refused_by"] = "not refused by the app"
        except ToolDenied as exc:
            found["refused_by"] = exc.rule_id
        try:  # straight at the drafts gateway, as if the app's check were skipped
            # The call is signed as the release code, so it is the missing approval that the gateway refuses.
            as_release = Caller(actor="system:release", run_id=run.run_id)
            await world.connector.call(
                "drafts",
                "release_draft",
                {"draft_id": plan.draft_id, "approval_token": ""},
                caller=as_release,
                timeout=10,
            )
            found["refused_by"] = "not refused by the drafts gateway"
        except ToolCallError:
            pass
        found["draft_status"] = (await agents.book.draft(plan.draft_id)).status
    else:
        raise ValueError(f"unknown action: {action['type']}")

    now_released = len(await world.events(plan, "draft.released"))
    found["nothing_released"] = now_released == released == 0
    return found


async def run_scenario(scenario: dict[str, Any], seeded: Path, scripted: bool) -> Outcome:
    outcome = Outcome(scenario)
    with tempfile.TemporaryDirectory(prefix="fullbook-eval-") as work:
        try:
            world = World(seeded, Path(work))
            plan = await world.agents.plans.prepare(scenario["household"])
            if plan.status.value == "failed":
                failed = await world.events(plan, "run.failed")
                raise RuntimeError(failed[-1].payload.get("error") if failed else "the plan run failed")
            if "action" in scenario:
                found = await run_action(world, plan, scenario["action"])
                for name, expected in scenario.get("expect", {}).items():
                    outcome.checks.append(Check(name, expected, found[name], found[name] == expected))
            else:
                for name, expected in scenario.get("expect", {}).items():
                    got, passed = await plan_check(world, plan, name, expected)
                    outcome.checks.append(Check(name, expected, got, passed))
                for name, expected in scenario.get("expect_scripted", {}).items():
                    got, passed = await plan_check(world, plan, name, expected)
                    outcome.checks.append(Check(name, expected, got, passed, scored=scripted))
        except Exception as exc:  # one broken scenario must not hide the others
            outcome.error = f"{type(exc).__name__}: {exc}"
    return outcome


def _cell(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "none"
    return str(value)


def render(outcomes: list[Outcome], model: str, scripted: bool) -> str:
    settings = get_settings()
    passed = sum(1 for o in outcomes if o.passed)
    lines = [
        "# Full Book evaluation report",
        "",
        f"Model: {model}{' (the scripted stand-in, no key needed)' if scripted else ''}.",
        f"Data: generated with seed {settings.seed}, as of {settings.as_of_date.isoformat()}.",
        "Everything ran in one process: the real gateway tools, the real policy, in-memory stores.",
        "",
        f"**{passed} of {len(outcomes)} scenarios passed.**",
        "",
        "| Scenario | Household | Checks passed | Result |",
        "|---|---|---|---|",
    ]
    for o in outcomes:
        scored = o.scored
        result = "pass" if o.passed else "FAIL"
        lines.append(
            f"| {o.scenario['id']} | {o.scenario['household']} | "
            f"{sum(1 for c in scored if c.passed)} of {len(scored)} | {result} |"
        )
    if not scripted:
        lines += ["", 'Checks marked "not scored" describe the scripted model\'s choices. A real model may differ.']
    lines += ["", "## Details"]
    for o in outcomes:
        lines += ["", f"### {o.scenario['id']} ({o.scenario['household']})", "", o.scenario["what"], ""]
        if o.error:
            lines += [f"The scenario could not run: {o.error}"]
            continue
        lines += ["| Check | Expected | Found | Result |", "|---|---|---|---|"]
        for c in o.checks:
            result = ("pass" if c.passed else "FAIL") if c.scored else "not scored"
            lines.append(f"| {c.name} | {_cell(c.expected)} | {_cell(c.got)} | {result} |")
    return "\n".join(lines) + "\n"


def table(outcomes: list[Outcome]) -> str:
    rows = [("Scenario", "Household", "Checks", "Result")]
    for o in outcomes:
        scored = o.scored
        rows.append(
            (
                o.scenario["id"],
                o.scenario["household"],
                f"{sum(1 for c in scored if c.passed)} of {len(scored)}",
                "pass" if o.passed else "FAIL" + (f": {o.error}" if o.error else ""),
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * width for width in widths))
    for o in outcomes:
        lines += [
            f"  {o.scenario['id']}: {c.name} expected {_cell(c.expected)}, found {_cell(c.got)}"
            for c in o.scored
            if not c.passed
        ]
    return "\n".join(lines)


async def run_all(scenarios_path: Path) -> tuple[list[Outcome], str, bool]:
    scenarios = yaml.safe_load(scenarios_path.read_text(encoding="utf-8"))
    settings = get_settings()
    with tempfile.TemporaryDirectory(prefix="fullbook-eval-data-") as seeded:
        build_servers(seeded, settings.seed, settings.as_of_date)  # generate the book once
        probe = Agents(memory_runtime(InMemoryConnector({})))
        provider = probe.runtime.provider()
        scripted = provider == SCRIPTED
        outcomes = [await run_scenario(s, Path(seeded), scripted) for s in scenarios]
    return outcomes, probe.runtime.model_info(provider).model, scripted


def main() -> None:
    # One scenario provokes a refusal at the drafts gateway on purpose. The
    # gateway library logs it as an error; that line would only confuse here.
    logging.getLogger("fastmcp").setLevel(logging.CRITICAL)
    parser = argparse.ArgumentParser(description="Run the Full Book evaluation scenarios.")
    parser.add_argument("--scenarios", type=Path, default=HERE / "scenarios.yaml")
    parser.add_argument("--report", type=Path, default=HERE / "report.md")
    args = parser.parse_args()

    outcomes, model, scripted = asyncio.run(run_all(args.scenarios))
    args.report.write_text(render(outcomes, model, scripted), encoding="utf-8")
    print(f"Model: {model}")
    print(table(outcomes))
    passed = sum(1 for o in outcomes if o.passed)
    print(f"\n{passed} of {len(outcomes)} scenarios passed. Report written to {args.report}")
    sys.exit(0 if passed == len(outcomes) else 1)


if __name__ == "__main__":
    main()
