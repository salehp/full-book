"""The evidence check: no source, no sentence."""

from __future__ import annotations

from datetime import UTC, datetime

from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import Lane, ModelInfo, Plan, PlanStatus, Recommendation, Statement
from fullbook.governance.evidence import (
    NEVER_READ,
    NO_EVIDENCE,
    NO_VERDICT,
    apply_checker_verdicts,
    check_figures,
    check_plan,
    check_statements,
    checker_verdict,
    cited_refs,
    drop_statements,
    number_citations,
    plan_statements,
    unsupported_figures,
    without_statements,
)
from fullbook.model.schemas import StatementVerdict

READ = {"banking:totals:HH-0007:liquid_cash", "profile:risk:HH-0007"}


def statement(statement_id: str, refs: list[str], section: str = "finding") -> Statement:
    return Statement(statement_id=statement_id, text=f"Statement {statement_id}.", refs=refs, section=section)


def plan_with(statements: dict[str, list[Statement]]) -> Plan:
    now = datetime(2026, 12, 15, tzinfo=UTC)
    return Plan(
        plan_id="PLAN-0007-1",
        household_id="HH-0007",
        household_name="The Adeyemi-Clarke household",
        run_id="run-0007",
        status=PlanStatus.drafting,
        lane=Lane.fast,
        headline="h",
        summary=statements.get("summary", []),
        findings=statements.get("findings", []),
        open_questions=statements.get("questions", []),
        recommendations=[
            Recommendation(
                recommendation_id="REC-1",
                kind="invest_cash",
                title="Invest",
                amount=105_000,
                rationale=statements.get("rationale", []),
                rule_results=[],
            )
        ],
        model=ModelInfo(provider="scripted", model="scripted-1", scripted=True),
        created_at=now,
        updated_at=now,
    )


def test_a_statement_with_no_evidence_is_dropped():
    kept, dropped = check_statements([statement("s1", [])], READ)
    assert kept == []
    assert dropped[0].reason == NO_EVIDENCE


def test_a_statement_citing_a_ref_the_run_never_read_is_dropped():
    made_up = statement("s1", ["banking:account:ACC-99999"])
    half_real = statement("s2", ["profile:risk:HH-0007", "banking:account:ACC-99999"])
    kept, dropped = check_statements([made_up, half_real], READ)
    assert kept == []
    assert all(d.reason.startswith(NEVER_READ) for d in dropped)
    assert "banking:account:ACC-99999" in dropped[0].reason


def test_a_statement_citing_only_refs_the_run_read_is_kept():
    good = statement("s1", ["profile:risk:HH-0007"])
    assert check_statements([good], READ) == ([good], [])


def test_the_whole_plan_is_checked_and_dropped_statements_are_kept_with_reasons():
    plan = plan_with(
        {
            "summary": [statement("s1", ["profile:risk:HH-0007"], "summary"), statement("s2", [], "summary")],
            "findings": [statement("f1", ["banking:totals:HH-0007:liquid_cash"]), statement("f2", ["made:up:ref"])],
            "rationale": [statement("r1", [], "rationale"), statement("r2", ["profile:risk:HH-0007"], "rationale")],
            "questions": [statement("q1", ["other:run:ref"], "question")],
        }
    )
    checked, dropped = check_plan(plan, READ)
    assert [s.statement_id for s in checked.summary] == ["s1"]
    assert [s.statement_id for s in checked.findings] == ["f1"]
    assert [s.statement_id for s in checked.recommendations[0].rationale] == ["r2"]
    assert checked.open_questions == []
    assert sorted(d.statement.statement_id for d in dropped) == ["f2", "q1", "r1", "s2"]
    assert checked.dropped_statements == dropped
    assert plan.summary[1].statement_id == "s2"  # the original plan is not changed


def test_checker_verdicts_drop_statements_the_same_way():
    plan = plan_with(
        {"findings": [statement("f1", ["profile:risk:HH-0007"]), statement("f2", ["profile:risk:HH-0007"])]}
    )
    checked, dropped = drop_statements(plan, {"f2": "$999 does not appear in the cited evidence"})
    assert [s.statement_id for s in checked.findings] == ["f1"]
    assert dropped[0].reason == "$999 does not appear in the cited evidence"


def test_cited_refs_lists_each_ref_once():
    plan = plan_with(
        {
            "findings": [statement("f1", ["a:b:1", "a:b:2"])],
            "rationale": [statement("r1", ["a:b:2", "a:b:3"], "rationale")],
        }
    )
    assert cited_refs(plan) == ["a:b:1", "a:b:2", "a:b:3"]


def test_ask_citations_are_numbered_and_unread_refs_are_removed():
    cash = Evidence(ref="banking:totals:HH-0007:liquid_cash", label="Liquid cash", value="$214,000", source="banking")
    risk = Evidence(ref="profile:risk:HH-0007", label="Risk tolerance", value="balanced", source="profile")
    answer = number_citations(
        "Cash is $214,000 [banking:totals:HH-0007:liquid_cash]. Risk is balanced [profile:risk:HH-0007]. "
        "Cash again [banking:totals:HH-0007:liquid_cash]. A guess [banking:account:ACC-99999].",
        {cash.ref: cash, risk.ref: risk},
    )
    assert answer.text == "Cash is $214,000 [1]. Risk is balanced [2]. Cash again [1]. A guess."
    assert answer.citations == [cash, risk]
    assert answer.unknown_refs == ["banking:account:ACC-99999"]


# ---- the figure check, in code ---------------------------------------------------

CASH = Evidence(ref="banking:totals:HH-0007:liquid_cash", label="Liquid cash", value="$214,000.00", source="banking")
SPEND = Evidence(
    ref="banking:cashflow:HH-0007:spending", label="Average monthly spending", value="9800.0", source="banking"
)
REGISTRY = {CASH.ref: CASH, SPEND.ref: SPEND}


def test_unsupported_figures_compares_numbers_not_strings():
    assert unsupported_figures("Cash is $214,000.", [CASH]) == []
    assert unsupported_figures("Spending is $9,800, give or take.", [SPEND]) == []
    assert unsupported_figures("Cash is $214,001.", [CASH]) == ["$214,001"]
    assert unsupported_figures(
        "Cash is $214,000 and spending $9,800.", [{"label": "Liquid cash", "value": "214000"}]
    ) == ["$9,800"]
    assert unsupported_figures("It is likely.", []) == []


def said(statement_id: str, text: str, refs: list[str]) -> Statement:
    return Statement(statement_id=statement_id, text=text, refs=refs, section="finding")


def test_a_figure_that_is_not_in_the_cited_records_is_dropped_by_code():
    plan = plan_with(
        {
            "findings": [
                said("ok", "Liquid cash is $214,000 and spending is $9,800 a month.", [CASH.ref, SPEND.ref]),
                said("wrong", "Liquid cash is $241,000.", [CASH.ref]),
                said("wrong-source", "Spending is $9,800 a month.", [CASH.ref]),  # a real figure, the wrong record
                said("no-figures", "The risk tolerance on record is balanced.", [CASH.ref]),
            ]
        }
    )
    checked, dropped = check_figures(plan, REGISTRY)
    assert [s.statement_id for s in checked.findings] == ["ok", "no-figures"]
    assert {d.statement.statement_id: d.reason for d in dropped} == {
        "wrong": "quotes a figure that is not in the cited evidence: $241,000",
        "wrong-source": "quotes a figure that is not in the cited evidence: $9,800",
    }
    assert checked.dropped_statements == dropped


# ---- the checker model's verdicts: fail closed -----------------------------------


def verdict_for(statement_id: str, supported: bool = True, reason: str = "ok") -> StatementVerdict:
    return StatementVerdict(statement_id=statement_id, supported=supported, reason=reason)


def three_findings() -> Plan:
    return plan_with(
        {"findings": [statement("f1", [CASH.ref]), statement("f2", [CASH.ref]), statement("f3", [CASH.ref])]}
    )


def test_only_a_statement_with_a_supporting_verdict_is_kept():
    checked, refused, silent = apply_checker_verdicts(
        three_findings(), [verdict_for("f1"), verdict_for("f2", False, "the date is wrong")]
    )
    assert [s.statement_id for s in plan_statements(checked)] == ["f1"]
    assert [(d.statement.statement_id, d.reason) for d in refused] == [
        ("f2", "the checker could not confirm it: the date is wrong")
    ]
    # f3 got no verdict. Silence is not a yes.
    assert [(d.statement.statement_id, d.reason) for d in silent] == [("f3", NO_VERDICT)]
    assert len(checked.dropped_statements) == 2


def test_no_verdicts_at_all_confirm_nothing():
    checked, refused, silent = apply_checker_verdicts(three_findings(), [])
    assert plan_statements(checked) == [] and refused == [] and len(silent) == 3


def test_a_verdict_for_a_statement_that_is_not_on_the_plan_counts_for_nothing():
    checked, _, silent = apply_checker_verdicts(
        three_findings(), [verdict_for("f1"), verdict_for("made-up"), verdict_for("F2"), verdict_for("f3")]
    )
    assert [s.statement_id for s in plan_statements(checked)] == ["f1", "f3"]
    assert [d.statement.statement_id for d in silent] == ["f2"]


def test_two_verdicts_that_disagree_do_not_confirm_a_statement():
    _, refused, _ = apply_checker_verdicts(
        three_findings(), [verdict_for("f1"), verdict_for("f1", False, "no"), verdict_for("f2"), verdict_for("f3")]
    )
    assert [d.statement.statement_id for d in refused] == ["f1"]


def test_the_verdict_passes_only_when_nothing_was_dropped():
    plan = three_findings()
    one = drop_statements(plan, {"f1": "x"})[1]
    clean = checker_verdict(3, [], [], [], [])
    assert clean.passed and clean.statements_dropped == 0 and "confirmed each one" in clean.notes[-1]
    for by_refs, by_figures, by_checker, unconfirmed in (
        (one, [], [], []),
        ([], one, [], []),
        ([], [], one, []),
        ([], [], [], one),
    ):
        verdict = checker_verdict(3, by_refs, by_figures, by_checker, unconfirmed)
        assert verdict.passed is False and verdict.statements_dropped == 1
        assert verdict.statements_unconfirmed == len(unconfirmed)
        assert not any("confirmed each one" in note for note in verdict.notes)


def test_without_statements_removes_every_sentence_and_keeps_the_checked_fields():
    plan = plan_with(
        {
            "summary": [statement("s1", [CASH.ref], "summary")],
            "findings": [statement("f1", [CASH.ref])],
            "rationale": [statement("r1", [CASH.ref], "rationale")],
            "questions": [statement("q1", [CASH.ref], "question")],
        }
    )
    bare = without_statements(plan)
    assert plan_statements(bare) == []
    assert (bare.recommendations[0].title, bare.recommendations[0].amount) == ("Invest", 105_000)
    assert len(plan_statements(plan)) == 4  # the original is not changed
