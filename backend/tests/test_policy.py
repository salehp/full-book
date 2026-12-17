"""Every policy rule, with the exact numbers the demo depends on."""

from __future__ import annotations

from datetime import date

import pytest
import yaml
from pydantic import ValidationError

from fullbook.domain.models import Lane, RuleOutcome
from fullbook.governance.policy import (
    ACTION,
    R1,
    R2,
    R3,
    R4,
    R5,
    R6,
    R7,
    R8,
    R9,
    R10,
    R11,
    R12,
    R13,
    RULES_PATH,
    ApprovePlan,
    BindToRun,
    BoundValue,
    BudgetLimits,
    CallTool,
    CashFloorParameters,
    CreateDraft,
    CreateMeetingInvite,
    PolicyContext,
    ProposeRecommendation,
    ReleaseDraft,
    RuleBook,
    SpendBudget,
    ToolSwitches,
    decide,
    load_rules,
)

from .conftest import SIGNING_KEY
from .factories import forged_token


def invest(household_id: str, amount: float | None, portfolio_id: str | None = "MP-BAL") -> ProposeRecommendation:
    return ProposeRecommendation(
        household_id=household_id, kind="invest_cash", amount=amount, portfolio_id=portfolio_id
    )


def by_rule(decision):
    return {r.rule_id: r for r in decision.results}


def test_rule_file_has_thirteen_versioned_rules():
    rules = load_rules()
    assert rules.version
    assert sorted(r.id for r in rules.rules) == sorted([R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13])
    # The Controls screen lists them by number: R2 comes before R10.
    assert [info.rule_id for info in rules.infos()] == [R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13]
    assert all(r.version and r.title and r.description and r.applies_to for r in rules.rules)


# ---- the rule file is checked when it is loaded -----------------------------


def rule_file() -> dict:
    return yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))


def rule_in(book: dict, rule_id: str) -> dict:
    return next(rule for rule in book["rules"] if rule["id"] == rule_id)


def test_the_parameters_of_each_rule_are_typed():
    rules = load_rules()
    floor = rules.parameters(R3, CashFloorParameters)
    assert (floor.months_of_spending, floor.commitment_window_days, floor.round_down_to) == (6, 365, 100)
    assert RuleBook.model_validate(rule_file()) == rules
    # The Controls screen still gets plain numbers.
    assert next(i for i in rules.infos() if i.rule_id == R3).parameters == {
        "months_of_spending": 6,
        "commitment_window_days": 365,
        "round_down_to": 100.0,
    }


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda b: rule_in(b, R3)["parameters"].update(month_of_spending=6), "month_of_spending"),  # a misspelt key
        (lambda b: rule_in(b, R3)["parameters"].pop("round_down_to"), "round_down_to"),  # a missing key
        (lambda b: rule_in(b, R7)["parameters"].update(review_above="a lot"), "review_above"),  # not a number
        (lambda b: rule_in(b, R1)["parameters"].update(max_age_days=0), "max_age_days"),  # out of range
        (lambda b: rule_in(b, R8)["parameters"].update(approver_role="janitor"), "approver_role"),
        (lambda b: rule_in(b, R4).update(parameters={"anything": 1}), "anything"),  # a rule with no parameters
        (lambda b: rule_in(b, R2)["parameters"].update(risk_order=["safe", "risky"]), "risk_order"),
        (lambda b: rule_in(b, R1).update(applies_to=["invest_cahs"]), "applies_to"),  # a misspelt kind
        (lambda b: rule_in(b, R1).update(severity="high"), "severity"),  # an unknown field on a rule
        (lambda b: rule_in(b, R1).update(id="R1-record-fresh-ish"), "there is no rule"),
        (lambda b: b["rules"].remove(rule_in(b, R8)), "missing: R8-full-review-approver"),
        (lambda b: b["rules"].append(dict(rule_in(b, R3))), "repeated: R3-cash-floor"),
    ],
)
def test_a_mistake_in_the_rule_file_fails_at_load_not_inside_a_decision(change, message):
    book = rule_file()
    change(book)
    with pytest.raises(ValidationError, match=message):
        RuleBook.model_validate(book)


def test_the_policy_action_is_a_discriminated_union():
    action = ACTION.validate_python(
        {
            "type": "approve_plan",
            "plan_id": "PLAN-0031-1",
            "lane": "full_review",
            "approver_id": "a",
            "approver_role": "advisor",
        }
    )
    assert isinstance(action, ApprovePlan) and action.lane == Lane.full_review
    assert isinstance(ACTION.validate_python({"type": "call_tool", "agent": "a", "tool_name": "t"}), CallTool)
    proposal = ACTION.validate_python(
        {"type": "propose_recommendation", "household_id": "HH-0007", "kind": "invest_cash"}
    )
    assert isinstance(proposal, ProposeRecommendation)
    for bad in (
        {"type": "place_trade", "household_id": "HH-0007"},  # not an action the policy knows
        {"plan_id": "PLAN-0031-1", "lane": "full_review", "approver_id": "a", "approver_role": "advisor"},  # no type
        {"type": "approve_plan", "plan_id": "P", "lane": "full_review", "approver_id": "a", "approver_role": "root"},
        {"type": "call_tool", "agent": "a", "tool_name": "t", "household_id": "HH-0007"},  # a field of another action
    ):
        with pytest.raises(ValidationError):
            ACTION.validate_python(bad)


async def test_a_decision_carries_the_version_of_the_rule_book_that_made_it(world):
    decision = await decide(invest("HH-0007", 105_000), world.tools.policy_context(world.run()))
    assert decision.rulebook_version == load_rules().version


async def test_which_kinds_a_rule_applies_to_comes_from_the_rule_file(world):
    """`applies_to` is read by the code, so the file and the code cannot disagree."""
    book = rule_file()
    rule_in(book, R3)["applies_to"] = ["reinvest_maturing_cd"]  # a made-up change, to prove the file is what decides
    changed = RuleBook.model_validate(book)
    ctx = world.policy(world.run(), rules=changed)
    assert R3 not in by_rule(await decide(invest("HH-0007", 180_000), ctx))
    assert R3 in by_rule(await decide(invest("HH-0007", 180_000), world.tools.policy_context(world.run())))


# ---- R3 cash floor: the live-demo household -------------------------------


async def test_hh0007_180000_is_refused_by_the_cash_floor(world):
    decision = await decide(invest("HH-0007", 180_000), world.tools.policy_context(world.run()))
    assert not decision.allowed
    assert [d.rule_id for d in decision.denials] == [R3]
    refusal = decision.denials[0]
    assert refusal.max_allowed == 107_200
    assert refusal.facts["cash_floor"] == 106_800
    assert refusal.facts["liquid_cash"] == 214_000
    assert refusal.facts["spending_reserve"] == 58_800
    assert refusal.facts["commitments_total"] == 48_000
    assert "$106,800" in refusal.message and "$107,200" in refusal.message


async def test_hh0007_105000_is_allowed(world):
    decision = await decide(invest("HH-0007", 105_000), world.tools.policy_context(world.run()))
    assert decision.allowed
    results = by_rule(decision)
    assert list(results) == [R1, R9, R2, R3, R7]  # the order the rules run in
    assert all(r.outcome == RuleOutcome.allow for r in results.values())
    assert results[R3].max_allowed == 107_200
    assert results[R3].facts["cash_after"] == 109_000


async def test_hh0007_the_advisors_150000_is_refused_too(world):
    decision = await decide(invest("HH-0007", 150_000), world.tools.policy_context(world.run()))
    assert not decision.allowed
    assert decision.denials[0].rule_id == R3
    assert decision.denials[0].max_allowed == 107_200


async def test_cash_floor_boundary(world):
    ctx = world.tools.policy_context(world.run())
    assert (await decide(invest("HH-0007", 107_200), ctx)).allowed
    assert not (await decide(invest("HH-0007", 107_300), ctx)).allowed


async def test_cash_floor_counts_only_commitments_due_within_twelve_months(world):
    # The tuition is due on 2027-08-15. One day earlier than a year before, it is outside the window.
    outside = world.policy(world.run(), as_of_date=date(2026, 8, 14))
    inside = world.policy(world.run(), as_of_date=date(2026, 8, 15))
    assert by_rule(await decide(invest("HH-0007", 105_000), outside))[R3].facts["commitments_total"] == 0
    assert by_rule(await decide(invest("HH-0007", 105_000), inside))[R3].facts["commitments_total"] == 48_000


async def test_investing_cash_needs_an_amount(world):
    decision = await decide(invest("HH-0007", None), world.tools.policy_context(world.run()))
    assert decision.denials[0].rule_id == R9


async def test_cash_floor_only_applies_to_investing_cash(world):
    action = ProposeRecommendation(
        household_id="HH-0007", kind="reinvest_maturing_cd", amount=85_000, portfolio_id="MP-BAL"
    )
    decision = await decide(action, world.tools.policy_context(world.run()))
    assert decision.allowed
    assert R3 not in by_rule(decision)


async def test_the_policy_reads_the_records_itself(world):
    """The numbers come from gateway reads made as system:policy, not from the proposal."""
    run = world.run()
    await decide(invest("HH-0007", 180_000), world.tools.policy_context(run))
    events = await world.stores.audit.for_run(run.run_id)
    reads = [e.payload["tool"] for e in events if e.kind == "tool.called"]
    assert {e.actor for e in events} == {"system:policy"}
    assert reads == [
        "profile.get_profile",
        "products.get_portfolio",
        "banking.get_accounts",
        "banking.get_cash_flow_summary",
    ]
    assert "banking:totals:HH-0007:liquid_cash" in await world.stores.evidence.refs(run.run_id)


# ---- R1 record fresh -------------------------------------------------------


async def test_stale_record_refuses_every_recommendation_but_a_data_request(world):
    ctx = world.tools.policy_context(world.run("HH-0019"))
    decision = await decide(invest("HH-0019", 50_000), ctx)
    assert [r.rule_id for r in decision.results] == [R1]  # stops at the first refusal
    assert decision.denials[0].facts["age_days"] == 561
    for kind in ("reinvest_maturing_cd", "consolidate_held_away", "schedule_review"):
        other = await decide(ProposeRecommendation(household_id="HH-0019", kind=kind), ctx)
        assert other.denials[0].rule_id == R1

    data_request = await decide(ProposeRecommendation(household_id="HH-0019", kind="request_data"), ctx)
    assert data_request.allowed and [r.rule_id for r in data_request.results] == [R9]


async def test_record_reviewed_exactly_365_days_ago_is_still_fresh(world):
    # HH-0019 was reviewed on 2025-06-02; 365 days later is 2026-06-02.
    on_limit = world.policy(world.run("HH-0019"), as_of_date=date(2026, 6, 2))
    past_limit = world.policy(world.run("HH-0019"), as_of_date=date(2026, 6, 3))
    kind = ProposeRecommendation(household_id="HH-0019", kind="schedule_review")
    assert (await decide(kind, on_limit)).allowed
    assert not (await decide(kind, past_limit)).allowed


# ---- R2 shelf and suitability ----------------------------------------------


async def test_portfolio_above_the_customers_risk_tolerance_is_refused(world):
    ctx = world.tools.policy_context(world.run("HH-0031"))  # conservative
    for portfolio_id in ("MP-BAL", "MP-GRO"):
        decision = await decide(invest("HH-0031", 20_000, portfolio_id), ctx)
        assert [d.rule_id for d in decision.denials] == [R2]
        assert decision.denials[0].facts["risk_tolerance"] == "conservative"
        assert R3 not in by_rule(decision)  # stops at the first refusal
    assert (await decide(invest("HH-0031", 20_000, "MP-CON"), ctx)).allowed


async def test_portfolio_below_the_customers_risk_tolerance_is_allowed(world):
    ctx = world.tools.policy_context(world.run("HH-0042"))  # growth
    assert (await decide(invest("HH-0042", 20_000, "MP-CON"), ctx)).allowed


async def test_off_shelf_portfolio_is_refused_even_when_the_band_fits(world):
    ctx = world.tools.policy_context(world.run("HH-0042"))  # growth customer, growth portfolio
    decision = await decide(invest("HH-0042", 50_000, "MP-THM"), ctx)
    assert decision.denials[0].rule_id == R2
    assert "not on the approved shelf" in decision.denials[0].message


async def test_unknown_portfolio_is_refused(world):
    decision = await decide(invest("HH-0007", 50_000, "MP-NOPE"), world.tools.policy_context(world.run()))
    assert decision.denials[0].rule_id == R2


# ---- R7 large amount -------------------------------------------------------


async def test_amount_above_250000_is_allowed_but_marked_for_review(world):
    decision = await decide(invest("HH-0042", 580_000, "MP-GRO"), world.tools.policy_context(world.run("HH-0042")))
    assert decision.allowed
    assert by_rule(decision)[R7].outcome == RuleOutcome.review


async def test_amount_of_exactly_250000_is_not_marked(world):
    decision = await decide(invest("HH-0042", 250_000, "MP-GRO"), world.tools.policy_context(world.run("HH-0042")))
    assert by_rule(decision)[R7].outcome == RuleOutcome.allow


# ---- R9 the amount fits the kind and the records ------------------------------


def proposal(kind: str, amount: float | None = None, portfolio_id: str | None = None, household_id: str = "HH-0007"):
    return ProposeRecommendation(household_id=household_id, kind=kind, amount=amount, portfolio_id=portfolio_id)


@pytest.mark.parametrize("amount", [0, -1, -105_000, float("nan"), float("inf")])
@pytest.mark.parametrize("kind", ["invest_cash", "reinvest_maturing_cd", "consolidate_held_away"])
async def test_an_amount_must_be_above_zero(world, kind, amount):
    portfolio = None if kind == "consolidate_held_away" else "MP-BAL"
    decision = await decide(proposal(kind, amount, portfolio), world.tools.policy_context(world.run()))
    assert [d.rule_id for d in decision.denials] == [R9]
    assert "above zero" in decision.denials[0].message


async def test_a_reinvestment_may_not_be_more_than_the_deposit_that_is_maturing(world):
    ctx = world.tools.policy_context(world.run())  # HH-0007 has an $85,000 deposit maturing on 2027-01-20
    allowed = await decide(proposal("reinvest_maturing_cd", 85_000, "MP-BAL"), ctx)
    assert allowed.allowed
    fact = by_rule(allowed)[R9].facts
    assert (fact["maturing_total"], fact["maturing_deposits"][0]["maturity_date"]) == (85_000, "2027-01-20")
    assert fact["evidence_refs"] == ["banking:account:ACC-00028"]  # the policy read the deposit itself
    assert (await decide(proposal("reinvest_maturing_cd", 40_000, "MP-BAL"), ctx)).allowed  # part of it is fine

    for too_much in (85_001, 240_000, 9_000_000):
        refused = await decide(proposal("reinvest_maturing_cd", too_much, "MP-BAL"), ctx)
        assert [d.rule_id for d in refused.denials] == [R9]
        assert refused.denials[0].max_allowed == 85_000
    assert not (await decide(proposal("reinvest_maturing_cd", None, "MP-BAL"), ctx)).allowed


async def test_a_reinvestment_needs_a_deposit_that_matures_soon(world):
    # HH-0042 has no certificate of deposit at all in this book.
    none = await decide(
        proposal("reinvest_maturing_cd", 50_000, "MP-GRO", "HH-0042"), world.tools.policy_context(world.run("HH-0042"))
    )
    assert [d.rule_id for d in none.denials] == [R9] and "nothing to reinvest" in none.denials[0].message
    # HH-0007's deposit matures on 2027-01-20. Seen from 61 days before, it is outside the window.
    early = world.policy(world.run(), as_of_date=date(2026, 11, 20))
    on_time = world.policy(world.run(), as_of_date=date(2026, 11, 21))
    assert not (await decide(proposal("reinvest_maturing_cd", 85_000, "MP-BAL"), early)).allowed
    assert (await decide(proposal("reinvest_maturing_cd", 85_000, "MP-BAL"), on_time)).allowed


async def test_a_held_away_amount_may_not_be_more_than_the_estimate_on_record(world):
    ctx = world.tools.policy_context(world.run())  # $2,500 a month for 24 months: about $60,000
    allowed = await decide(proposal("consolidate_held_away", 60_000), ctx)
    assert allowed.allowed
    fact = by_rule(allowed)[R9].facts
    assert (fact["estimated_held_away"], fact["counterparty"]) == (60_000, "Larkspur Securities")
    assert "banking:cashflow:HH-0007:held_away" in fact["evidence_refs"]
    assert (await decide(proposal("consolidate_held_away", None), ctx)).allowed  # a conversation needs no figure

    refused = await decide(proposal("consolidate_held_away", 9_999_999), ctx)
    assert [d.rule_id for d in refused.denials] == [R9] and refused.denials[0].max_allowed == 60_000
    # HH-0031 sends nothing to an outside firm, so there is nothing to consolidate, with or without an amount.
    for amount in (None, 1_000):
        nothing = await decide(
            proposal("consolidate_held_away", amount, household_id="HH-0031"),
            world.tools.policy_context(world.run("HH-0031")),
        )
        assert [d.rule_id for d in nothing.denials] == [R9]


@pytest.mark.parametrize("kind", ["request_data", "schedule_review"])
async def test_a_kind_that_carries_no_amount_must_not_carry_one(world, kind):
    ctx = world.tools.policy_context(world.run())
    assert (await decide(proposal(kind), ctx)).allowed
    for amount in (1, 1e12):
        refused = await decide(proposal(kind, amount), ctx)
        assert [d.rule_id for d in refused.denials] == [R9] and "carries no amount" in refused.denials[0].message


# ---- R2 again: a portfolio is needed, and its minimum ---------------------------


@pytest.mark.parametrize("kind", ["invest_cash", "reinvest_maturing_cd"])
async def test_investing_and_reinvesting_need_a_portfolio(world, kind):
    decision = await decide(proposal(kind, 50_000, None), world.tools.policy_context(world.run()))
    assert [d.rule_id for d in decision.denials] == [R2]
    assert "must be named" in decision.denials[0].message


async def test_an_amount_below_the_portfolios_minimum_is_refused(world):
    ctx = world.tools.policy_context(world.run())  # Balanced Growth takes at least $10,000
    refused = await decide(invest("HH-0007", 500), ctx)
    assert [d.rule_id for d in refused.denials] == [R2] and "at least $10,000" in refused.denials[0].message
    assert (await decide(invest("HH-0007", 10_000), ctx)).allowed


# ---- R8 full review needs a supervisor --------------------------------------------


def approve(lane: Lane, role: str, user_id: str = "someone") -> ApprovePlan:
    return ApprovePlan(plan_id="PLAN-0031-1", lane=lane, approver_id=user_id, approver_role=role)


async def test_the_approver_rule_names_the_person_and_the_role_they_act_in(world):
    """A person reads these sentences. They carry a name, not a user id, and there is no sign-in to speak of."""
    ctx = PolicyContext(run=world.run("HH-0031"))

    def by(lane: Lane, role: str, user_id: str, name: str | None) -> ApprovePlan:
        return approve(lane, role, user_id).model_copy(update={"approver_name": name})

    fast = await decide(by(Lane.fast, "advisor", "advisor-1", "Maya Okafor"), ctx)
    refused = await decide(by(Lane.full_review, "advisor", "advisor-1", "Maya Okafor"), ctx)
    allowed = await decide(by(Lane.full_review, "supervisor", "supervisor-1", "Daniel Reyes"), ctx)

    assert fast.results[0].message == "This plan is not in full review, so Maya Okafor, advisor, may approve it."
    assert refused.denials[0].message == (
        "This plan is in full review. Only a supervisor may approve it. Maya Okafor is acting as advisor."
    )
    assert allowed.results[0].message == "This plan is in full review and Daniel Reyes is acting as supervisor."
    for decision in (fast, refused, allowed):
        message = decision.results[0].message
        assert "signed in" not in message and "advisor-1" not in message and "supervisor-1" not in message
    # The name changes the words only. The rule judges the role, and who was refused is still on record.
    assert (fast.allowed, refused.allowed, allowed.allowed) == (True, False, True)
    assert refused.denials[0].facts["approver_id"] == "advisor-1"
    # With no name given, the sentence falls back to the id. It never says "signed in".
    plain = await decide(approve(Lane.full_review, "advisor", "advisor-1"), ctx)
    assert plain.denials[0].message.endswith("advisor-1 is acting as advisor.")


async def test_a_plan_in_full_review_can_be_approved_only_by_a_supervisor(world):
    ctx = PolicyContext(run=world.run("HH-0031"))  # the rule reads no records

    refused = await decide(approve(Lane.full_review, "advisor", "advisor-1"), ctx)
    assert not refused.allowed and [d.rule_id for d in refused.denials] == [R8]
    assert "Only a supervisor may approve it" in refused.denials[0].message
    assert refused.denials[0].facts == {
        "plan_id": "PLAN-0031-1",
        "lane": "full_review",
        "approver_id": "advisor-1",
        "approver_role": "advisor",
        "required_role": "supervisor",
    }

    allowed = await decide(approve(Lane.full_review, "supervisor", "supervisor-1"), ctx)
    assert allowed.allowed and [r.rule_id for r in allowed.results] == [R8]
    assert allowed.rulebook_version == load_rules().version


@pytest.mark.parametrize("role", ["advisor", "supervisor"])
async def test_either_role_may_approve_a_plan_in_the_fast_lane(world, role):
    decision = await decide(approve(Lane.fast, role), PolicyContext(run=world.run()))
    assert decision.allowed and decision.results[0].rule_id == R8


# ---- R4 outreach -----------------------------------------------------------


async def test_no_meeting_invitation_for_a_customer_who_opted_out(world):
    refused = await decide(
        CreateMeetingInvite(household_id="HH-0023"), world.tools.policy_context(world.run("HH-0023"))
    )
    assert [d.rule_id for d in refused.denials] == [R4]
    allowed = await decide(CreateMeetingInvite(household_id="HH-0007"), world.tools.policy_context(world.run()))
    assert allowed.allowed


# ---- R5 approval token -----------------------------------------------------


async def test_release_needs_a_valid_token_for_this_plan_version(world):
    ctx = PolicyContext(run=world.run(), signing_key=SIGNING_KEY, now=1_000.0)
    token = forged_token(plan_id="PLAN-0007-1", version=2, draft_ids=["DRF-1"], key=SIGNING_KEY, now=1_000.0)

    def release(**changes):
        fields = {"draft_id": "DRF-1", "approval_token": token, "plan_id": "PLAN-0007-1", "version": 2}
        return ReleaseDraft(**{**fields, **changes})

    allowed = await decide(release(), ctx)
    assert allowed.allowed
    assert (allowed.results[0].facts["approver"], allowed.results[0].facts["approver_role"]) == ("advisor-1", "advisor")
    for bad in (
        release(approval_token=None),
        release(approval_token="not-a-token"),
        release(version=3),
        release(plan_id="PLAN-0031-1"),
        release(draft_id="DRF-2"),
    ):
        decision = await decide(bad, ctx)
        assert [d.rule_id for d in decision.denials] == [R5]
    expired = PolicyContext(run=world.run(), signing_key=SIGNING_KEY, now=1_000.0 + 601)
    assert not (await decide(release(), expired)).allowed


# ---- R6 tool scope ---------------------------------------------------------


@pytest.mark.parametrize(
    ("agent", "tool", "allowed"),
    [
        ("agent:planner", "banking.get_accounts", True),
        ("agent:planner", "planning.project_plan", True),
        ("agent:planner", "profile.list_book", False),
        ("agent:planner", "drafts.create_plan_draft", False),
        ("agent:planner", "drafts.release_draft", False),
        ("agent:checker", "scoring.score_household", False),
        ("agent:insight", "profile.list_book", True),
        ("agent:insight", "planning.project_plan", False),
        ("agent:ask", "drafts.get_draft", True),
        ("agent:ask", "drafts.release_draft", False),
        ("system:policy", "products.get_portfolio", True),
        ("system:policy", "products.list_portfolios", False),
        ("system:release", "drafts.release_draft", True),
        ("system:release", "banking.get_accounts", False),
        ("agent:unknown", "banking.get_accounts", False),
        ("agent:planner", "banking.place_trade", False),
        ("user:advisor-1", "banking.get_accounts", True),
        ("user:supervisor-1", "drafts.get_draft", True),
        ("user:advisor-1", "drafts.release_draft", False),
        ("user:advisor-1", "drafts.create_plan_draft", False),
        ("user:advisor-1", "planning.project_plan", False),
        ("user", "banking.get_accounts", False),
        ("user:", "banking.get_accounts", False),
    ],
)
async def test_tool_scope(world, agent, tool, allowed):
    decision = await decide(CallTool(agent=agent, tool_name=tool), world.tools.policy_context(world.run()))
    assert decision.allowed is allowed
    # The kill switch (R11) is judged first, then the scope (R6).
    assert [r.rule_id for r in decision.results] == [R11, R6]


async def test_with_no_scope_table_no_tool_may_be_called(world):
    """The scope table comes from the tool layer. Without it the rule refuses, it does not guess."""
    decision = await decide(
        CallTool(agent="agent:planner", tool_name="banking.get_accounts"), PolicyContext(run=world.run())
    )
    assert not decision.allowed and decision.denials[0].rule_id == R6
    assert "no scope table" in decision.denials[0].message


# ---- R11 kill switch, R12 run binding, R10 budget, R13 checked before draft --


async def test_the_kill_switch_is_judged_before_the_scope(world):
    call = CallTool(agent="agent:planner", tool_name="banking.get_accounts")
    off = world.policy(world.run(), switches=ToolSwitches(agent_tools_enabled=False))
    decision = await decide(call, off)
    assert [(r.rule_id, r.outcome.value) for r in decision.results] == [(R11, "deny")]
    # Plain code and people are not agents. Their calls are still judged by scope alone.
    for actor in ("system:policy", "user:advisor-1"):
        assert (await decide(CallTool(agent=actor, tool_name="banking.get_accounts"), off)).allowed
    one_tool = world.policy(world.run(), switches=ToolSwitches(disabled_tools=frozenset({"banking.get_accounts"})))
    for actor in ("agent:planner", "system:policy", "user:advisor-1"):
        refused = await decide(CallTool(agent=actor, tool_name="banking.get_accounts"), one_tool)
        assert [d.rule_id for d in refused.denials] == [R11]
    assert (await decide(CallTool(agent="agent:planner", tool_name="banking.list_transactions"), one_tool)).allowed


async def test_a_call_is_bound_to_the_household_and_plan_of_its_run(world):
    ctx = world.tools.policy_context(world.run())

    def bind(**values):
        return BindToRun(
            agent="agent:planner",
            tool_name="banking.get_accounts",
            values=[BoundValue(name=name, given=given, of_run=of_run) for name, (given, of_run) in values.items()],
        )

    assert (await decide(bind(household_id=(None, "HH-0007")), ctx)).allowed  # left out: the run supplies it
    assert (await decide(bind(household_id=("HH-0007", "HH-0007")), ctx)).allowed
    other = await decide(bind(household_id=("HH-0031", "HH-0007")), ctx)
    assert [d.rule_id for d in other.denials] == [R12] and "HH-0031" in other.denials[0].message
    no_household = await decide(bind(household_id=("HH-0007", None)), ctx)
    assert [d.rule_id for d in no_household.denials] == [R12] and "has none" in no_household.denials[0].message
    other_plan = await decide(bind(household_id=(None, "HH-0007"), plan_id=("PLAN-0031-1", "PLAN-0007-1")), ctx)
    assert [d.rule_id for d in other_plan.denials] == [R12] and "PLAN-0031-1" in other_plan.denials[0].message


async def test_the_run_budget_refuses_the_call_after_the_last_one_allowed(world):
    ctx = world.tools.policy_context(world.run())
    for what, limit in (("tool_call", 60), ("model_call", 20)):
        last = await decide(SpendBudget(agent="agent:planner", what=what, used=limit - 1), ctx)
        assert last.allowed and last.results[0].rule_id == R10
        over = await decide(SpendBudget(agent="agent:planner", what=what, used=limit), ctx)
        assert [d.rule_id for d in over.denials] == [R10] and str(limit) in over.denials[0].message
        assert over.denials[0].facts == {"agent": "agent:planner", "what": what, "used": limit, "limit": limit}
    lowered = world.policy(world.run(), limits=BudgetLimits(max_tool_calls=2, max_model_calls=5000))
    assert not (await decide(SpendBudget(agent="agent:planner", what="tool_call", used=2), lowered)).allowed
    # A setting above the rule's number does not raise the limit.
    assert not (await decide(SpendBudget(agent="agent:planner", what="model_call", used=20), lowered)).allowed


async def test_only_the_stored_version_of_a_checked_plan_may_be_drafted(world):
    ctx = world.tools.policy_context(world.run())

    def draft(**changes):
        facts = {"plan_id": "PLAN-0007-1", "version": 1, "plan_found": True, "plan_checked": True, "stored_version": 1}
        return CreateDraft(**{**facts, **changes})

    assert (await decide(draft(), ctx)).allowed
    for changes, words in (
        ({"plan_found": False, "plan_checked": False, "stored_version": None}, "no stored plan"),
        ({"plan_checked": False}, "has not passed the check step"),
        ({"stored_version": 2}, "version"),
    ):
        refused = await decide(draft(**changes), ctx)
        assert [d.rule_id for d in refused.denials] == [R13] and words in refused.denials[0].message


async def test_the_decisions_of_one_step_share_their_reads_and_a_new_context_reads_again(world):
    """Within one step the policy reads each record once, however many decisions it makes."""
    run = world.run()
    ctx = world.tools.policy_context(run)
    for amount in (180_000, 150_000, 105_000):
        await decide(invest("HH-0007", amount), ctx)
    await decide(CreateMeetingInvite(household_id="HH-0007"), ctx)
    reads = [tool for _, tool, _ in world.connector.calls]
    assert sorted(reads) == ["get_accounts", "get_cash_flow_summary", "get_portfolio", "get_profile"]  # each once
    # Every one of those reads is in the audit log, made by the policy itself.
    called = [e for e in await world.stores.audit.for_run(run.run_id) if e.kind == "tool.called"]
    assert len(called) == 4 and {e.actor for e in called} == {"system:policy"}

    # A new context reads the records as they are now. The approve path makes one for that reason.
    await decide(invest("HH-0007", 105_000), world.tools.policy_context(run))
    assert len(world.connector.calls) == 8
