"""Small builders for store tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fullbook.domain.gateway_types import Evidence, Score
from fullbook.domain.models import (
    Approval,
    AskAnswer,
    Insight,
    Lane,
    ModelInfo,
    Plan,
    PlanStatus,
    RunInfo,
    Statement,
    User,
)
from fullbook.domain.runtime import NewAuditEvent
from fullbook.governance.approvals import TOKEN_LIFETIME_SECONDS, ApprovalClaims, _sign_claims

T0 = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
SCRIPTED = ModelInfo(provider="scripted", model="scripted-1", scripted=True)
ADVISOR = User(user_id="advisor-1", name="Maya Okafor", role="advisor", title="Senior Financial Advisor")
SUPERVISOR = User(user_id="supervisor-1", name="Daniel Reyes", role="supervisor", title="Supervising Principal")


def forged_token(
    *,
    plan_id: str,
    version: int,
    draft_ids: list[str],
    key: str,
    approver: str = "advisor-1",
    approver_role: str = "advisor",
    now: float | None = None,
) -> str:
    """A signed token with no stored approval behind it. Only tests do this.

    The app can only get a token from `issue_approval_token`, which needs the
    stored approval. Tests sign claims directly to prove what a verifier does
    with a token, whoever made it.
    """
    import time

    issued = time.time() if now is None else now
    claims = ApprovalClaims(
        plan_id=plan_id,
        version=version,
        draft_ids=list(draft_ids),
        approver=approver,
        approver_role=approver_role,
        approval_id=f"APR-{plan_id.removeprefix('PLAN-')}",
        exp=int(issued) + TOKEN_LIFETIME_SECONDS,
    )
    return _sign_claims(claims, key)


def make_plan(plan_id: str, household_id: str, run_id: str, minutes: int = 0, **changes) -> Plan:
    fields = dict(
        plan_id=plan_id,
        household_id=household_id,
        household_name="A household",
        run_id=run_id,
        status=PlanStatus.ready,
        lane=Lane.fast,
        headline="Invest $105,000 in Balanced Growth",
        findings=[Statement(statement_id="s1", text="Cash is $214,000.", refs=["a:b:c"], section="finding")],
        score=Score(household_id=household_id, score=91.0, band="high", reason_codes=[], model_version="v1"),
        model=SCRIPTED,
        created_at=T0 + timedelta(minutes=minutes),
        updated_at=T0 + timedelta(minutes=minutes),
    )
    return Plan(**{**fields, **changes})


def make_run(run_id: str, household_id: str = "HH-0007", minutes: int = 0, **changes) -> RunInfo:
    fields = dict(
        run_id=run_id,
        kind="plan",
        household_id=household_id,
        status="running",
        mode="scripted",
        started_at=T0 + timedelta(minutes=minutes),
    )
    return RunInfo(**{**fields, **changes})


def make_insight(insight_id: str, household_id: str, score: float) -> Insight:
    return Insight(
        insight_id=insight_id,
        household_id=household_id,
        household_name="A household",
        kind="idle_cash",
        headline="$214,000 is sitting in checking and savings",
        detail="d",
        amount=214_000,
        evidence=[make_evidence("banking:totals:x:liquid_cash", "$214,000")],
        score=score,
        created_at=T0,
    )


def make_evidence(ref: str, value: str) -> Evidence:
    return Evidence(ref=ref, label="Label", value=value, source=ref.split(":")[0], as_of="2026-12-15")


def make_approval(
    plan_id: str, decision: str = "approved", approval_id: str | None = None, version: int = 1, approver: User = ADVISOR
) -> Approval:
    return Approval(
        approval_id=approval_id or f"APR-{plan_id}",
        plan_id=plan_id,
        version=version,
        approver=approver,
        decision=decision,
        review_seconds=95,
        reviewed_version=version,
        created_at=T0,
    )


def make_answer(answer_id: str, thread_id: str, minutes: int = 0) -> AskAnswer:
    return AskAnswer(
        answer_id=answer_id,
        thread_id=thread_id,
        run_id=f"run-{answer_id}",
        question="What is the cash position?",
        answer_markdown="Liquid cash is $214,000 [1].",
        citations=[make_evidence("banking:totals:x:liquid_cash", "$214,000")],
        follow_ups=["What is maturing?"],
        model=SCRIPTED,
        created_at=T0 + timedelta(minutes=minutes),
    )


def make_event(run_id: str, kind: str = "tool.called", plan_id: str | None = None, **changes) -> NewAuditEvent:
    fields = dict(run_id=run_id, plan_id=plan_id, actor="agent:planner", kind=kind, title=kind, payload={"n": 1})
    return NewAuditEvent(**{**fields, **changes})
