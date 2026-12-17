"""The tool executor: one path for every call, and each step of it.

Every test here runs against the real gateway servers, in this process.
"""

from __future__ import annotations

import dataclasses

import pytest

from fullbook.config import get_settings
from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import AccountsData, Draft, ToolEnvelope
from fullbook.domain.runtime import RunContext
from fullbook.governance.policy import load_rules
from fullbook.tools.catalogue import CATALOGUE
from fullbook.tools.executor import ToolDenied, ToolExecutor
from fullbook.tools.results import ToolAck

from .conftest import SIGNING_KEY
from .factories import forged_token

HH = {"household_id": "HH-0007"}


def kinds(events) -> list[str]:
    return [e.kind for e in events]


def plan_draft(run, key: str = "plan-1", body: str = "# Plan") -> dict:
    return {"plan_id": run.plan_id, "version": 1, "title": "Plan", "body_markdown": body, "idempotency_key": key}


# ---- 6 to 9: audit, run, parse, evidence ---------------------------------------------------------


async def test_a_call_is_audited_typed_and_its_evidence_recorded(world):
    run = world.run()
    envelope = await world.tools.as_actor("agent:planner").call("banking.get_accounts", HH, run)
    # The result is parsed into the model the catalogue declares, not left as a dictionary.
    assert isinstance(envelope.data, AccountsData) and envelope.data.total_liquid_cash == 214_000

    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.called", "tool.result"]
    called, result = events
    assert called.actor == "agent:planner" and called.plan_id == run.plan_id and called.household_id == "HH-0007"
    assert called.title == "Called banking.get_accounts"
    assert called.payload["arguments"] == HH
    assert result.duration_ms is not None and result.duration_ms >= 0
    assert result.payload["evidence_refs"] == [e.ref for e in envelope.evidence]

    registry = await world.stores.evidence.all(run.run_id)
    assert set(registry) == {e.ref for e in envelope.evidence}
    assert registry["banking:totals:HH-0007:liquid_cash"].value == "$214,000"


async def test_evidence_is_kept_apart_for_each_run(world):
    await world.tools.as_actor("agent:ask").call("banking.get_accounts", HH, world.run(run_id="a"))
    assert await world.stores.evidence.refs("b") == set()


async def test_a_gateway_error_is_audited_with_its_cause_and_raised(world):
    run = world.run("HH-0042")
    with pytest.raises(ToolCallError) as failed:
        await world.tools.as_actor("agent:ask").call("banking.get_accounts", {"household_id": "HH-9999"}, run)
    assert failed.value.cause == "tool" and "No household with id" in failed.value.message
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.called", "tool.result"]
    assert events[1].payload["ok"] is False and events[1].payload["cause"] == "tool"
    assert "failed" in events[1].title


class WrongShape:
    """A stand-in gateway that answers with data the catalogue does not expect."""

    async def call(self, domain, tool, arguments, **how) -> ToolEnvelope:
        return ToolEnvelope(data={"household_id": "HH-0007", "total_liquid_cash": "a lot"}, evidence=[])

    async def aclose(self) -> None:
        return None


async def test_a_result_that_does_not_fit_the_catalogue_is_a_failure_not_data(world):
    executor = ToolExecutor(WrongShape(), world.audit, world.stores.evidence)
    run = world.run()
    with pytest.raises(ToolCallError) as failed:
        await executor.as_actor("agent:planner").call("banking.get_accounts", HH, run)
    assert failed.value.cause == "bad_result"
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.called", "tool.result"] and events[1].payload["cause"] == "bad_result"
    assert await world.stores.evidence.refs(run.run_id) == set()


async def test_the_spec_sets_the_timeout_and_whether_a_call_may_be_tried_again(world):
    run = world.run()
    await world.checked_plan(run)
    release = world.tools.as_actor("system:release")
    await world.tools.as_actor("agent:planner").call("planning.project_plan", {"invest_amount": 1000}, run)
    draft = (await release.call("drafts.create_plan_draft", plan_draft(run), run)).data
    token = forged_token(plan_id=run.plan_id, version=1, draft_ids=[draft.draft_id], key=SIGNING_KEY)
    await release.call("drafts.release_draft", {"draft_id": draft.draft_id, "approval_token": token}, run)

    made = zip(world.connector.calls, world.connector.how, strict=True)
    sent = {f"{domain}.{tool}": how for (domain, tool, _), how in made}
    for name in ("planning.project_plan", "drafts.create_plan_draft", "drafts.release_draft"):
        assert sent[name]["timeout"] == CATALOGUE[name].timeout_seconds
        assert sent[name]["retry"] is CATALOGUE[name].retry_safe
    assert sent["planning.project_plan"]["retry"] is True
    assert sent["drafts.release_draft"]["retry"] is False  # a release is never tried twice by the transport


# ---- 1: the kill switch and the scope ------------------------------------------------------------


async def test_a_call_outside_the_callers_scope_is_refused_and_audited(world):
    run = world.run()
    with pytest.raises(ToolDenied) as refused:
        await world.tools.as_actor("agent:planner").call("drafts.release_draft", {"draft_id": "DRF-1"}, run)
    assert refused.value.rule_id == "R6-tool-scope"

    assert world.connector.calls == []  # nothing reached the gateway
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.denied"]
    assert events[0].actor == "agent:planner"
    assert events[0].payload["rule_id"] == "R6-tool-scope"
    assert events[0].payload["rulebook_version"] == load_rules().version  # which rule book refused it
    assert events[0].payload["tool"] == "drafts.release_draft"
    assert "may not call" in events[0].title


async def test_a_call_outside_scope_is_refused_before_its_arguments_are_looked_at(world):
    """A refusal is always recorded as a refusal, even when the arguments are nonsense."""
    run = world.run()
    with pytest.raises(ToolDenied) as refused:
        await world.tools.as_actor("agent:ask").call("drafts.create_plan_draft", {"nonsense": True}, run)
    assert refused.value.rule_id == "R6-tool-scope"
    assert kinds(await world.stores.audit.for_run(run.run_id)) == ["tool.denied"]


async def test_a_tool_that_does_not_exist_is_refused(world):
    run = world.run()
    with pytest.raises(ToolDenied) as refused:
        await world.tools.as_actor("agent:planner").call("banking.place_trade", HH, run)
    assert refused.value.rule_id == "R6-tool-scope"
    assert refused.value.message == "agent:planner may not call banking.place_trade."
    assert world.connector.calls == []
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.denied"]
    assert events[0].payload["in_catalogue"] is False  # the record says there is no such tool


async def test_a_tool_outside_scope_and_a_tool_that_does_not_exist_get_the_same_refusal(world):
    """Two answers would let a caller map the catalogue by guessing names."""
    run = world.run()
    ask = world.tools.as_actor("agent:ask")
    seen: dict[str, tuple[str, str]] = {}
    for tool in ("drafts.release_draft", "plan.add_finding", "drafts.place_trade", "place_trade"):
        with pytest.raises(ToolDenied) as refused:
            await ask.call(tool, {"draft_id": "DRF-1"}, run)
        # Everything the caller is handed: the words, and the whole decision with its facts.
        seen[tool] = (
            str(refused.value).replace(tool, "X"),
            refused.value.decision.model_dump_json().replace(tool, "X"),
        )
    assert len(set(seen.values())) == 1
    assert seen["place_trade"][0] == "X refused by R6-tool-scope: agent:ask may not call X."

    # The audit log still holds the true reason for each.
    events = await world.stores.audit.for_run(run.run_id)
    assert {e.payload["tool"]: e.payload["in_catalogue"] for e in events} == {
        "drafts.release_draft": True,
        "plan.add_finding": True,
        "drafts.place_trade": False,
        "place_trade": False,
    }


async def test_the_checker_cannot_write(world):
    run = world.run()
    with pytest.raises(ToolDenied):
        await world.tools.as_actor("agent:checker").call("drafts.create_plan_draft", plan_draft(run), run)


async def test_a_person_has_a_read_only_scope_for_the_screens(world):
    """A read for a screen is made as the person, and the audit row names them."""
    run = RunContext(run_id="screen-reads", household_id="HH-0007", user_id="supervisor-1")
    supervisor = world.tools.as_actor("user:supervisor-1")
    await supervisor.call("banking.get_accounts", HH, run)
    events = await world.stores.audit.for_run(run.run_id)
    assert {(e.actor, e.user_id) for e in events} == {("user:supervisor-1", "supervisor-1")}

    # A person cannot write, plan or release through the executor. Nor can a name that is not a person.
    for tool in (
        "drafts.create_plan_draft",
        "drafts.release_draft",
        "planning.project_plan",
        "products.list_portfolios",
    ):
        with pytest.raises(ToolDenied) as refused:
            await supervisor.call(tool, {}, run)
        assert refused.value.rule_id == "R6-tool-scope"
    for nobody in ("user", "user:", "users:advisor-1", "agent:made-up", ""):
        with pytest.raises(ToolDenied):
            await world.tools.as_actor(nobody).call("banking.get_accounts", HH, run)


async def test_the_kill_switch_refuses_every_tool_call_by_an_agent(world, monkeypatch):
    monkeypatch.setenv("AGENT_TOOLS_ENABLED", "false")
    get_settings.cache_clear()
    run = world.run()
    for agent in ("agent:planner", "agent:ask", "agent:insight", "agent:checker"):
        with pytest.raises(ToolDenied) as refused:
            await world.tools.as_actor(agent).call("banking.get_accounts", HH, run)
        assert refused.value.rule_id == "R11-tools-switched-off" and refused.value.stops_run
    assert world.connector.calls == []
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.denied"] * 4
    assert events[0].payload["rule_id"] == "R11-tools-switched-off"

    # The screens still work: a person's read is not an agent's tool call.
    person = RunContext(run_id="screen-reads", household_id="HH-0007", user_id="advisor-1")
    assert (await world.tools.as_actor("user:advisor-1").call("banking.get_accounts", HH, person)).data


async def test_a_single_tool_can_be_switched_off_for_everyone(world, monkeypatch):
    monkeypatch.setenv("DISABLED_TOOLS", "planning.project_plan, drafts.release_draft")
    get_settings.cache_clear()
    run = world.run()
    with pytest.raises(ToolDenied) as refused:
        await world.tools.as_actor("agent:planner").call("planning.project_plan", {"invest_amount": 1000}, run)
    assert refused.value.rule_id == "R11-tools-switched-off"
    with pytest.raises(ToolDenied) as refused:
        await world.tools.as_actor("system:release").call("drafts.release_draft", {"draft_id": "DRF-1"}, run)
    assert refused.value.rule_id == "R11-tools-switched-off"
    # Every other tool still runs.
    assert (await world.tools.as_actor("agent:planner").call("banking.get_accounts", HH, run)).data
    assert [tool for _, tool, _ in world.connector.calls] == ["get_accounts"]


# ---- 2: the household and the plan of the run ----------------------------------------------------


async def test_a_planner_run_may_only_touch_its_own_household(world):
    run = world.run("HH-0007")
    planner = world.tools.as_actor("agent:planner")
    with pytest.raises(ToolDenied) as refused:
        await planner.call("banking.get_accounts", {"household_id": "HH-0031"}, run)
    assert refused.value.rule_id == "R12-run-binding"
    assert "HH-0007" in refused.value.message and "HH-0031" in refused.value.message
    assert world.connector.calls == []
    assert kinds(await world.stores.audit.for_run(run.run_id)) == ["tool.denied"]

    # Left out, the household is taken from the run. The caller cannot get it wrong.
    envelope = await planner.call("banking.get_accounts", {}, run)
    assert envelope.data.household_id == "HH-0007"
    assert world.connector.calls == [("banking", "get_accounts", {"household_id": "HH-0007"})]

    # The same holds for the policy's own reads, the checker and the release code.
    for actor, tool in (("system:policy", "profile.get_profile"), ("agent:checker", "banking.get_accounts")):
        with pytest.raises(ToolDenied) as refused:
            await world.tools.as_actor(actor).call(tool, {"household_id": "HH-0031"}, run)
        assert refused.value.rule_id == "R12-run-binding"


async def test_a_run_with_no_household_cannot_read_one_as_the_planner(world):
    nobody = RunContext(run_id="no-household")
    with pytest.raises(ToolDenied) as refused:
        await world.tools.as_actor("agent:planner").call("banking.get_accounts", HH, nobody)
    assert refused.value.rule_id == "R12-run-binding"


async def test_callers_that_read_the_whole_book_name_the_household_themselves(world):
    run = RunContext(run_id="scan")  # the insight scan and the Ask agent are not tied to one household
    for actor in ("agent:insight", "agent:ask", "user:advisor-1"):
        other = await world.tools.as_actor(actor).call("banking.get_accounts", {"household_id": "HH-0031"}, run)
        assert other.data.household_id == "HH-0031"
    # They must name one: nothing is filled in for them.
    with pytest.raises(ToolCallError) as invalid:
        await world.tools.as_actor("agent:ask").call("banking.get_accounts", {}, run)
    assert invalid.value.cause == "invalid_arguments"


async def test_the_release_code_may_only_draft_the_plan_of_its_own_run(world):
    run = world.run("HH-0007")
    await world.checked_plan(run)
    await world.checked_plan(world.run("HH-0031"))
    release = world.tools.as_actor("system:release")
    with pytest.raises(ToolDenied) as refused:
        await release.call("drafts.create_plan_draft", {**plan_draft(run), "plan_id": "PLAN-0031-1"}, run)
    assert refused.value.rule_id == "R12-run-binding"
    invite = {
        "plan_id": run.plan_id,
        "version": 1,
        "household_id": "HH-0031",
        "body_markdown": "Hello",
        "idempotency_key": "invite-1",
    }
    with pytest.raises(ToolDenied) as refused:
        await release.call("drafts.create_meeting_invite_draft", invite, run)
    assert refused.value.rule_id == "R12-run-binding"
    assert world.connector.calls == []


# ---- 3: the arguments ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool,arguments,problem",
    [
        ("banking.list_transactions", {"limit": 5000}, "limit"),  # above the server's own bound
        ("banking.list_transactions", {"limit": "many"}, "limit"),
        ("banking.get_cash_flow_summary", {"months": 0}, "months"),
        ("planning.project_plan", {"invest_amount": -1}, "invest_amount"),
        ("planning.project_plan", {}, "invest_amount"),  # a needed argument is missing
        ("banking.get_accounts", {"made_up": 1}, "made_up"),  # an argument the tool does not have
    ],
)
async def test_arguments_that_do_not_fit_the_tool_never_reach_the_gateway(world, tool, arguments, problem):
    run = world.run()
    with pytest.raises(ToolCallError) as invalid:
        await world.tools.as_actor("agent:planner").call(tool, arguments, run)
    assert invalid.value.cause == "invalid_arguments" and problem in invalid.value.message
    assert world.connector.calls == []
    events = await world.stores.audit.for_run(run.run_id)
    # One row says the call failed and why. There is no `tool.called`, because nothing was called.
    assert kinds(events) == ["tool.result"]
    assert events[0].payload["ok"] is False and events[0].payload["cause"] == "invalid_arguments"


async def test_a_portfolio_is_named_by_an_id_so_a_model_cannot_put_its_own_words_in_a_proposal(world):
    """A proposal's title and its audit rows are built from the portfolio id.

    If the id could be any text, a model could write a sentence there and it
    would sit in the log, and on the run screen, looking like a fact.
    """
    run = world.run()
    seen = []

    async def propose(arguments):
        seen.append(arguments)
        return ToolEnvelope(data=ToolAck())

    planner = world.tools.as_actor("agent:planner", local={"plan.propose_recommendation": propose})
    made_up = "the Guaranteed 40% Return Fund the regulator approved"
    proposal = {"kind": "invest_cash", "amount": 50_000, "portfolio_id": made_up, "rationale": []}
    with pytest.raises(ToolCallError) as invalid:
        await planner.call("plan.propose_recommendation", proposal, run)
    assert invalid.value.cause == "invalid_arguments" and "portfolio_id" in invalid.value.message
    assert seen == []  # the tool's code never ran, so no proposal row was written
    for tool in ("planning.project_plan", "products.get_portfolio"):
        with pytest.raises(ToolCallError):
            await planner.call(tool, {"invest_amount": 1000, "portfolio_id": made_up}, run)
    assert world.connector.calls == []
    # The words are in no row that is not marked as text nothing has checked.
    for event in await world.stores.audit.for_run(run.run_id):
        if made_up in event.title or made_up in str(event.payload):
            assert event.payload.get("unchecked_model_text") is True, event.kind
    # An id that is shaped like one still goes through, and the shelf rule judges it.
    assert (
        CATALOGUE.get("plan.propose_recommendation")
        .arguments.model_validate({**proposal, "portfolio_id": "MP-NOPE"})
        .portfolio_id
        == "MP-NOPE"
    )


# ---- 4: the guards a tool declares ---------------------------------------------------------------


async def test_meeting_invitation_is_refused_for_an_opted_out_customer(world):
    run = world.run("HH-0023")
    await world.checked_plan(run)
    arguments = {"plan_id": run.plan_id, "version": 1, "body_markdown": "Hello", "idempotency_key": "invite-1"}
    release = world.tools.as_actor("system:release")
    with pytest.raises(ToolDenied) as refused:
        await release.call("drafts.create_meeting_invite_draft", arguments, run)
    assert refused.value.rule_id == "R4-no-outreach-if-opted-out"
    assert not any(tool == "create_meeting_invite_draft" for _, tool, _ in world.connector.calls)

    ok_run = world.run("HH-0007")
    await world.checked_plan(ok_run)
    envelope = await release.call("drafts.create_meeting_invite_draft", arguments | {"plan_id": ok_run.plan_id}, ok_run)
    assert isinstance(envelope.data, Draft) and envelope.data.kind == "meeting_invite"


async def test_only_a_plan_that_passed_the_check_step_can_be_drafted(world):
    release = world.tools.as_actor("system:release")

    nothing_stored = world.run("HH-0042")
    with pytest.raises(ToolDenied) as refused:
        await release.call("drafts.create_plan_draft", plan_draft(nothing_stored), nothing_stored)
    assert refused.value.rule_id == "R13-checked-before-draft" and "no stored plan" in refused.value.message

    unchecked = world.run("HH-0031")
    await world.checked_plan(unchecked, checked=False)
    for tool in ("drafts.create_plan_draft", "drafts.create_meeting_invite_draft"):
        arguments = plan_draft(unchecked) if tool.endswith("plan_draft") else {
            "plan_id": unchecked.plan_id, "version": 1, "body_markdown": "Hello", "idempotency_key": "i",
        }  # fmt: skip
        with pytest.raises(ToolDenied) as refused:
            await release.call(tool, arguments, unchecked)
        assert refused.value.rule_id == "R13-checked-before-draft" and "check step" in refused.value.message

    checked = world.run("HH-0007")
    await world.checked_plan(checked, version=2)
    with pytest.raises(ToolDenied) as refused:  # a draft for a version that is not the stored one
        await release.call("drafts.create_plan_draft", plan_draft(checked), checked)
    assert refused.value.rule_id == "R13-checked-before-draft" and "version" in refused.value.message
    assert world.connector.calls == []

    draft = await release.call("drafts.create_plan_draft", {**plan_draft(checked), "version": 2}, checked)
    assert draft.data.status == "draft" and draft.data.version == 2


async def test_without_a_plan_store_nothing_can_be_drafted(world):
    """The guard fails closed: it cannot show the plan was checked, so it refuses."""
    run = world.run()
    await world.checked_plan(run)
    executor = ToolExecutor(world.connector, world.audit, world.stores.evidence, plans=None)
    with pytest.raises(ToolDenied) as refused:
        await executor.as_actor("system:release").call("drafts.create_plan_draft", plan_draft(run), run)
    assert refused.value.rule_id == "R13-checked-before-draft"


async def test_release_is_refused_without_an_approval_token_and_the_token_is_not_logged(world):
    run = world.run()
    await world.checked_plan(run)
    release = world.tools.as_actor("system:release")
    draft = (await release.call("drafts.create_plan_draft", plan_draft(run, body="# Plan\n" + "x" * 500), run)).data
    again = await release.call("drafts.create_plan_draft", plan_draft(run, body="other"), run)
    assert again.data.draft_id == draft.draft_id  # same key, same draft

    for bad_token in (None, "forged.token"):
        with pytest.raises(ToolDenied) as refused:
            await release.call("drafts.release_draft", {"draft_id": draft.draft_id, "approval_token": bad_token}, run)
        assert refused.value.rule_id == "R5-approval-token"
    with pytest.raises(ToolDenied) as refused:  # the argument left out altogether
        await release.call("drafts.release_draft", {"draft_id": draft.draft_id}, run)
    assert refused.value.rule_id == "R5-approval-token"
    assert not any(tool == "release_draft" for _, tool, _ in world.connector.calls)

    token = forged_token(plan_id=run.plan_id, version=1, draft_ids=[draft.draft_id], key=SIGNING_KEY)
    released = await release.call("drafts.release_draft", {"draft_id": draft.draft_id, "approval_token": token}, run)
    assert released.data.status == "released" and released.data.released_by == "advisor-1"

    logged = str([e.payload for e in await world.stores.audit.for_run(run.run_id)])
    assert token not in logged
    assert "x" * 500 not in logged  # long documents are not copied into the audit log


async def test_a_token_for_another_plan_does_not_release_this_plans_draft(world):
    run = world.run()
    await world.checked_plan(run)
    release = world.tools.as_actor("system:release")
    draft = (await release.call("drafts.create_plan_draft", plan_draft(run, key="k"), run)).data
    token = forged_token(plan_id="PLAN-0031-1", version=1, draft_ids=[draft.draft_id], key=SIGNING_KEY)
    with pytest.raises(ToolDenied) as refused:
        await release.call("drafts.release_draft", {"draft_id": draft.draft_id, "approval_token": token}, run)
    assert refused.value.rule_id == "R5-approval-token"


async def test_a_token_for_an_older_version_of_the_plan_is_refused_by_the_app(world):
    """The app's own R5 check holds the token to the stored plan version, as the drafts gateway does."""
    run = world.run()
    await world.checked_plan(run)  # version 1
    release = world.tools.as_actor("system:release")
    draft = (await release.call("drafts.create_plan_draft", plan_draft(run), run)).data
    for_version_1 = forged_token(plan_id=run.plan_id, version=1, draft_ids=[draft.draft_id], key=SIGNING_KEY)
    await world.checked_plan(run, version=2)  # the plan has moved on since that token was minted
    reached_the_gateway = len(world.connector.calls)
    arguments = {"draft_id": draft.draft_id, "approval_token": for_version_1}

    with pytest.raises(ToolDenied) as refused:
        await release.call("drafts.release_draft", arguments, run)

    assert refused.value.rule_id == "R5-approval-token"
    assert "it is for version 1, not version 2" in refused.value.message
    assert len(world.connector.calls) == reached_the_gateway  # refused in the app, before the gateway was asked
    assert (await release.call("drafts.get_draft", {"draft_id": draft.draft_id}, run)).data.status == "draft"

    # With no plan store, or no stored plan for the run, there is no version to hold the token to. Refused.
    no_store = ToolExecutor(world.connector, world.audit, world.stores.evidence, plans=None)
    for tools, of_run in ((no_store, run), (world.tools, world.run("HH-0031"))):
        with pytest.raises(ToolDenied) as refused:
            await tools.as_actor("system:release").call("drafts.release_draft", arguments, of_run)
        assert refused.value.rule_id == "R5-approval-token"
    assert len(world.connector.calls) == reached_the_gateway + 1  # only the read of the draft just above


# ---- the budget, at the door ---------------------------------------------------------------------


async def test_a_run_that_has_used_its_budget_of_tool_calls_is_refused(world, monkeypatch):
    monkeypatch.setenv("RUN_MAX_TOOL_CALLS", "3")
    get_settings.cache_clear()
    run = world.run()
    planner = world.tools.as_actor("agent:planner")
    for _ in range(3):
        await planner.call("banking.get_accounts", HH, run)
    with pytest.raises(ToolDenied) as refused:
        await planner.call("banking.get_accounts", HH, run)
    assert refused.value.rule_id == "R10-run-budget" and refused.value.stops_run
    assert "budget of 3 tool calls" in refused.value.message
    assert len(world.connector.calls) == 3  # the fourth never reached the gateway
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events)[-1] == "tool.denied" and events[-1].payload["rule_id"] == "R10-run-budget"
    assert world.tools.budget.used("tool_call", run) == 3  # the call the budget refused is not counted

    # The budget is for one household in one run. Another run, or another household, has its own.
    assert (await planner.call("banking.get_accounts", {}, world.run("HH-0031"))).data
    assert (await planner.call("banking.get_accounts", {}, world.run("HH-0007", run_id="another-run"))).data
    # The policy's own reads and a person's reads are not an agent's calls, and are not counted.
    assert (await world.tools.as_actor("system:policy").call("banking.get_accounts", HH, run)).data
    assert (await world.tools.as_actor("user:advisor-1").call("banking.get_accounts", HH, run)).data


async def test_a_call_that_is_refused_or_not_valid_still_uses_the_budget(world, monkeypatch):
    """The budget counts attempts. A model that loops on calls that never run is stopped all the same."""
    monkeypatch.setenv("RUN_MAX_TOOL_CALLS", "6")
    get_settings.cache_clear()
    run = world.run()
    planner = world.tools.as_actor("agent:planner")

    attempts = [
        ("drafts.release_draft", {"draft_id": "DRF-1"}, ToolDenied),  # outside the scope: R6
        ("place_trade", {"amount": 1}, ToolDenied),  # no such tool: R6
        ("banking.get_accounts", {"household_id": "HH-0031"}, ToolDenied),  # another household: R12
        ("banking.list_transactions", {"limit": 5000}, ToolCallError),  # not valid
        ("products.get_portfolio", {"portfolio_id": "MP-NOPE"}, ToolCallError),  # the tool itself fails
    ]
    for used, (tool, arguments, error) in enumerate(attempts, start=1):
        with pytest.raises(error) as stopped:
            await planner.call(tool, arguments, run)
        assert world.tools.budget.used("tool_call", run) == used
        if error is ToolDenied:
            assert not stopped.value.stops_run  # refused for what it was, inside the budget
    assert (await planner.call("banking.get_accounts", HH, run)).data  # the sixth attempt, and the last

    for tool, arguments in (("place_trade", {"amount": 1}), ("banking.get_accounts", HH)):
        with pytest.raises(ToolDenied) as refused:
            await planner.call(tool, arguments, run)
        assert refused.value.rule_id == "R10-run-budget" and refused.value.stops_run
    assert world.tools.budget.used("tool_call", run) == 6
    events = await world.stores.audit.for_run(run.run_id)
    refusals = [e.payload["rule_id"] for e in events if e.kind == "tool.denied"]
    assert refusals == ["R6-tool-scope", "R6-tool-scope", "R12-run-binding", "R10-run-budget", "R10-run-budget"]


async def test_the_budget_is_asked_before_the_scope_and_before_the_arguments_are_looked_at(world, monkeypatch):
    """The order of the steps. On a spent budget nothing else about a call is judged."""
    monkeypatch.setenv("RUN_MAX_TOOL_CALLS", "1")
    get_settings.cache_clear()
    run = world.run()
    planner = world.tools.as_actor("agent:planner")

    # Inside the budget, a call outside the scope is recorded as that, by R6, whatever its arguments.
    with pytest.raises(ToolDenied) as refused:
        await planner.call("drafts.release_draft", {"nonsense": True}, run)
    assert refused.value.rule_id == "R6-tool-scope"
    # That attempt used the budget. The next one is refused by R10: in scope, out of scope or not valid.
    for tool, arguments in (
        ("banking.get_accounts", HH),
        ("drafts.release_draft", {"nonsense": True}),
        ("banking.list_transactions", {"limit": 5000}),
    ):
        with pytest.raises(ToolDenied) as refused:
            await planner.call(tool, arguments, run)
        assert refused.value.rule_id == "R10-run-budget"
    assert world.connector.calls == []
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.denied"] * 4


async def test_a_refused_call_marks_arguments_nothing_has_validated(world):
    """An agent's arguments in a refusal row are whatever the model sent. The row says so."""
    run = world.run()
    prose = {"text": "The customer has agreed to everything."}
    with pytest.raises(ToolDenied):
        await world.tools.as_actor("agent:ask").call("plan.add_finding", prose, run)
    with pytest.raises(ToolDenied):
        await world.tools.as_actor("agent:planner").call("note_to_self", prose, run)
    # The release code is not a model, and its arguments had passed the argument model when R13 refused.
    with pytest.raises(ToolDenied):
        await world.tools.as_actor("system:release").call("drafts.create_plan_draft", plan_draft(run), run)

    by_ask, by_planner, by_release = await world.stores.audit.for_run(run.run_id)
    for event in (by_ask, by_planner):
        assert event.payload["arguments"] == prose and event.payload["unchecked_model_text"] is True
        assert "not yet checked" in event.title
    assert "unchecked_model_text" not in by_release.payload and "not yet checked" not in by_release.title


async def test_a_setting_can_lower_the_budget_but_not_raise_it(world, monkeypatch):
    from fullbook.governance.policy import R10, RunBudgetParameters, budget_limit

    rule = load_rules().parameters(R10, RunBudgetParameters)
    assert (rule.max_tool_calls, rule.max_model_calls) == (60, 20)
    run = world.run()
    assert budget_limit("tool_call", world.tools.policy_context(run)) == 60
    monkeypatch.setenv("RUN_MAX_TOOL_CALLS", "5000")
    monkeypatch.setenv("RUN_MAX_MODEL_CALLS", "7")
    get_settings.cache_clear()
    ctx = world.tools.policy_context(run)
    assert budget_limit("tool_call", ctx) == 60  # the rule file's number still holds
    assert budget_limit("model_call", ctx) == 7


# ---- local tools take the same path --------------------------------------------------------------


async def test_a_local_tool_is_scope_checked_validated_audited_and_typed_like_any_other(world):
    run = world.run()
    seen = []

    async def add_finding(arguments):
        seen.append(arguments)
        return ToolEnvelope(data=ToolAck(statement_ids=["S-01"]))

    planner = world.tools.as_actor("agent:planner", local={"plan.add_finding": add_finding})
    envelope = await planner.call("plan.add_finding", {"text": "Cash is high.", "refs": ["a:b:c"]}, run)
    assert isinstance(envelope.data, ToolAck) and seen[0].text == "Cash is high."
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.called", "tool.result"] and events[0].payload["tool"] == "plan.add_finding"
    # The call carried a sentence a model wrote. The row keeps it, and says nothing has checked it.
    assert events[0].payload["arguments"]["text"] == "Cash is high."
    assert events[0].payload["unchecked_model_text"] is True
    assert events[0].title == "Called plan.add_finding with text the model wrote, not yet checked"
    assert "unchecked_model_text" not in events[1].payload
    assert world.connector.calls == []  # a local tool does not go to a gateway

    # Its arguments are validated before the code runs.
    with pytest.raises(ToolCallError) as invalid:
        await planner.call("plan.add_finding", {"text": "No refs."}, run)
    assert invalid.value.cause == "invalid_arguments" and len(seen) == 1

    # Bringing the code for a tool does not put the tool in the caller's scope.
    insight = world.tools.as_actor("agent:insight", local={"plan.add_finding": add_finding})
    with pytest.raises(ToolDenied) as refused:
        await insight.call("plan.add_finding", {"text": "Cash is high.", "refs": ["a:b:c"]}, run)
    assert refused.value.rule_id == "R6-tool-scope" and len(seen) == 1

    # A local tool in scope with no code behind it fails, and says so.
    with pytest.raises(ToolCallError) as missing:
        await world.tools.as_actor("agent:planner").call("plan.finish", {"summary": []}, run)
    assert missing.value.cause == "not_implemented"


async def test_a_fault_inside_a_local_tool_still_closes_its_audit_rows(world):
    run = world.run()

    async def broken(arguments):
        raise RuntimeError("the plan store is gone")

    planner = world.tools.as_actor("agent:planner", local={"plan.add_finding": broken})
    with pytest.raises(RuntimeError, match="the plan store is gone"):
        await planner.call("plan.add_finding", {"text": "Cash is high.", "refs": ["a:b:c"]}, run)
    events = await world.stores.audit.for_run(run.run_id)
    assert kinds(events) == ["tool.called", "tool.result"]
    assert events[1].payload["ok"] is False and events[1].payload["cause"] == "client"
    assert "RuntimeError: the plan store is gone" in events[1].payload["error"]


# ---- who is calling ------------------------------------------------------------------------------


async def test_a_handle_is_bound_to_one_actor_for_good(world):
    planner = world.tools.as_actor("agent:planner")
    with pytest.raises(dataclasses.FrozenInstanceError):
        planner.actor = "system:release"  # type: ignore[misc]
    # The call takes a tool, arguments and a run. There is nowhere to pass another actor.
    with pytest.raises(TypeError):
        await planner.call("system:release", "drafts.release_draft", {}, world.run())  # type: ignore[call-arg]


async def test_every_call_to_a_gateway_names_the_caller_the_run_and_the_household(world):
    run = RunContext(run_id="RUN-1", plan_id="PLAN-0007-1", household_id="HH-0007", user_id="advisor-1")
    await world.tools.as_actor("agent:planner").call("banking.get_accounts", {}, run)
    await world.tools.as_actor("agent:planner").call("products.list_portfolios", {}, run)
    first, second = world.connector.callers
    assert (first.actor, first.run_id, first.household_id, first.user_id) == (
        "agent:planner",
        "RUN-1",
        "HH-0007",
        "advisor-1",
    )
    assert second.household_id == "HH-0007"  # the tool takes no household, so the token names the run's own

    # A caller that reads the whole book is signed for the household it asks about, not for its run's.
    scan = RunContext(run_id="RUN-2")
    await world.tools.as_actor("agent:insight").call("banking.get_accounts", {"household_id": "HH-0031"}, scan)
    await world.tools.as_actor("agent:insight").call("profile.list_book", {}, scan)
    assert [c.household_id for c in world.connector.callers[2:]] == ["HH-0031", None]
