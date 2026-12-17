"""The two drafts, written by plain code from the checked plan. No model call.

Both are drafts for the advisor. Releasing one marks it as released to the
advisor. Nothing in Full Book sends anything to a customer.
"""

from __future__ import annotations

from fullbook.domain.gateway_types import Profile
from fullbook.domain.models import Lane, Plan
from fullbook.domain.text import fmt_money

RISK_WARNING = "The value of investments can fall as well as rise."


def plan_document(plan: Plan, bank_name: str) -> str:
    """The plan as a Markdown document, from the statements that passed the checks."""
    lines = [
        f"# Financial plan: {plan.household_name}",
        "",
        # True before and after release: a released document is still for the advisor only.
        f"Prepared by Full Book for {bank_name}. Version {plan.version}. For the advisor, not for the customer.",
        "",
        "## Summary",
        "",
    ]
    lines += [s.text for s in plan.summary] or ["No summary statement passed the evidence check."]
    lines += ["", "## Recommendations", ""]
    for number, recommendation in enumerate(plan.recommendations, start=1):
        lines.append(f"{number}. **{recommendation.title}**")
        lines += [
            f"   - {s.text}{' (inferred, confirm with the customer)' if s.inferred else ''}"
            for s in recommendation.rationale
        ]
        passed = [r.title for r in recommendation.rule_results]
        if passed:
            lines.append(f"   - Policy checks passed: {'; '.join(passed)}.")
        if recommendation.edited_by:
            lines.append(f"   - Edited by {_editor(plan, recommendation.edited_by)} before approval.")
    if not plan.recommendations:
        lines.append("No recommendation passed the bank's rules.")
    lines += ["", "## What we found", ""]
    lines += [f"- {s.text}{' (inferred, confirm with the customer)' if s.inferred else ''}" for s in plan.findings]
    if plan.balance_sheet:
        lines += ["", "## Balance sheet", "", "| Line | Amount |", "|---|---|"]
        lines += [
            f"| {line.label}{' (inferred)' if line.inferred else ''} | {fmt_money(line.amount)} |"
            for line in plan.balance_sheet.lines
        ]
    if plan.open_questions:
        lines += ["", "## Questions to ask the customer", ""]
        lines += [f"- {s.text}" for s in plan.open_questions]
    lines += ["", "## Notes", ""]
    lines.append(f"- Review lane: {_lane_name(plan.lane)}. {' '.join(plan.lane_reasons)}".rstrip())
    lines.append("- Lines marked as inferred are estimates. Confirm them with the customer.")
    lines.append(f"- {RISK_WARNING}")
    lines.append(
        f"- Written by {'the scripted model' if plan.model.scripted else plan.model.model}, checked by policy code."
    )
    return "\n".join(lines)


def meeting_invitation(plan: Plan, profile: Profile, bank_name: str) -> str:
    """A short invitation for the advisor to edit and send themselves. It contains no advice."""
    adults = [m.name for m in profile.members if m.role in ("primary", "partner")]
    greeting = " and ".join(adults) if adults else plan.household_name
    if plan.lane == Lane.data_request:
        reason = (
            f"Our record of your circumstances was last reviewed on {profile.kyc_reviewed_on.isoformat()}. "
            "I would like to check that the details we hold are still right."
        )
    else:
        reason = (
            "I have been looking at how your accounts with us are set up, "
            "and there are a few things I would like to talk through with you."
        )
    return "\n".join(
        [
            "Subject: A conversation about your finances",
            "",
            f"Dear {greeting},",
            "",
            f"I am an advisor at {bank_name}. {reason}",
            "",
            "Could we meet for 30 minutes in the next two weeks, in a branch or by phone? "
            "There is no cost and nothing to decide beforehand.",
            "",
            "Kind regards,",
            "[Advisor name]",
            "",
            "---",
            "Draft for the advisor to edit and send. Full Book has not sent this to anyone.",
        ]
    )


def _editor(plan: Plan, user_id: str) -> str:
    """The person who edited a line, by name and role. An edit is made by the person who approves."""
    approver = plan.approval.approver if plan.approval else None
    if approver is not None and approver.user_id == user_id:
        return f"{approver.name}, {approver.role},"
    return user_id


def _lane_name(lane: Lane) -> str:
    return {
        Lane.fast: "fast lane",
        Lane.full_review: "full review",
        Lane.data_request: "data request",
        Lane.hold: "on hold",
    }[lane]
