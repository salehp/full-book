"""Lane and status from rule results and the number of refusals."""

from __future__ import annotations

from fullbook.domain.models import CheckerVerdict, Lane, PlanStatus, RuleOutcome, RuleResult
from fullbook.governance.lane import checker_review_reason, choose_lane


def result(rule_id: str, outcome: RuleOutcome, message: str = "m") -> RuleResult:
    return RuleResult(rule_id=rule_id, rule_version="1.0", title="t", outcome=outcome, message=message)


ALLOWED = [result("R1-record-fresh", RuleOutcome.allow), result("R3-cash-floor", RuleOutcome.allow)]
CASH_FLOOR_REFUSAL = result("R3-cash-floor", RuleOutcome.deny)


def test_fast_lane_when_nothing_fired():
    decision = choose_lane(ALLOWED, refusals=0)
    assert (decision.lane, decision.status) == (Lane.fast, PlanStatus.ready)
    assert decision.reasons


def test_one_refusal_stays_in_the_fast_lane():
    # HH-0007: refused once by the cash floor, then accepted.
    assert choose_lane([CASH_FLOOR_REFUSAL, *ALLOWED], refusals=1).lane == Lane.fast


def test_two_refusals_go_to_full_review():
    # HH-0031: refused for suitability, then for the cash floor.
    decision = choose_lane(
        [result("R2-shelf-and-suitability", RuleOutcome.deny), CASH_FLOOR_REFUSAL, *ALLOWED], refusals=2
    )
    assert (decision.lane, decision.status) == (Lane.full_review, PlanStatus.ready)
    assert "2 proposals were refused" in decision.reasons[0]


def test_a_review_outcome_goes_to_full_review():
    # HH-0042: above $250,000.
    review = result("R7-large-amount", RuleOutcome.review, "$580,000 is above $250,000.")
    decision = choose_lane([*ALLOWED, review], refusals=0)
    assert decision.lane == Lane.full_review
    assert decision.reasons == ["$580,000 is above $250,000."]


def test_a_vulnerable_customer_goes_to_full_review():
    assert choose_lane(ALLOWED, refusals=0, vulnerable=True).lane == Lane.full_review


def test_a_stale_record_is_a_data_request():
    # HH-0019.
    decision = choose_lane([result("R1-record-fresh", RuleOutcome.deny)], refusals=1)
    assert (decision.lane, decision.status) == (Lane.data_request, PlanStatus.needs_data)


def test_an_opt_out_is_a_hold():
    # HH-0023.
    decision = choose_lane([*ALLOWED, result("R4-no-outreach-if-opted-out", RuleOutcome.deny)], refusals=0)
    assert (decision.lane, decision.status) == (Lane.hold, PlanStatus.held)


def test_a_stale_record_wins_over_everything_else():
    results = [
        result("R1-record-fresh", RuleOutcome.deny),
        result("R4-no-outreach-if-opted-out", RuleOutcome.deny),
        result("R7-large-amount", RuleOutcome.review),
    ]
    assert choose_lane(results, refusals=3, vulnerable=True).lane == Lane.data_request


# ---- the checker's result ----------------------------------------------------


def verdict(dropped: int = 0, unconfirmed: int = 0) -> CheckerVerdict:
    return CheckerVerdict(
        passed=dropped == 0,
        statements_checked=12,
        statements_dropped=dropped,
        statements_unconfirmed=unconfirmed,
        notes=[],
    )


def test_a_plan_the_checker_passed_clean_keeps_its_lane():
    assert checker_review_reason(verdict()) is None
    assert choose_lane(ALLOWED, refusals=0, unconfirmed=checker_review_reason(verdict())).lane == Lane.fast


def test_a_plan_with_a_dropped_or_unconfirmed_statement_goes_to_full_review():
    for checked, words in (
        (verdict(dropped=1), "The evidence check dropped 1 statement."),
        (verdict(dropped=3, unconfirmed=2), "The evidence check dropped 3 statements, 2 of them because"),
    ):
        reason = checker_review_reason(checked)
        decision = choose_lane(ALLOWED, refusals=0, unconfirmed=reason)
        assert (decision.lane, decision.status) == (Lane.full_review, PlanStatus.ready)
        assert words in decision.reasons[0]


def test_a_plan_with_no_checker_verdict_is_not_a_fast_lane_plan():
    reason = checker_review_reason(None)
    assert reason and choose_lane(ALLOWED, refusals=0, unconfirmed=reason).lane == Lane.full_review


def test_the_checker_does_not_move_a_data_request_or_a_hold():
    reason = checker_review_reason(verdict(dropped=1))
    stale = choose_lane([result("R1-record-fresh", RuleOutcome.deny)], refusals=1, unconfirmed=reason)
    assert stale.lane == Lane.data_request and reason in stale.reasons
