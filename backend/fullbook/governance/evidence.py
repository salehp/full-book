"""The evidence check. A statement that cites nothing, cites a record the run
never read, or quotes a dollar figure its cited records do not contain, does
not reach the advisor.

These are the code checks. They run for every model provider. The checker model
runs after them, on what is left, and its result is applied here too: a
statement it does not confirm is dropped, and so is one it says nothing about.

What the code checks do not cover: dates, names and percentages in a sentence
are checked by the checker model only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import CheckerVerdict, DroppedStatement, Plan, Statement

NO_EVIDENCE = "no evidence cited"
NEVER_READ = "cites a record this run never read"
WRONG_FIGURE = "quotes a figure that is not in the cited evidence"
NOT_CONFIRMED = "the checker could not confirm it"
NO_VERDICT = "the checker gave no verdict on it, so it is treated as not confirmed"

# ---- figures ---------------------------------------------------------------

_DOLLARS = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _to_number(text: str) -> float | None:
    try:
        return float(text.replace(",", "").rstrip("."))
    except ValueError:
        return None


def unsupported_figures(text: str, evidence: Iterable[Evidence | Mapping[str, Any]]) -> list[str]:
    """Dollar figures in `text` that appear in none of the cited evidence labels or values.

    Numbers are compared as numbers, so "$214,000" matches "214000.00". Only
    figures written with a dollar sign are looked at.
    """
    available: list[float] = []
    for item in evidence:
        if isinstance(item, Evidence):
            label, value = item.label, item.value
        else:
            label, value = item.get("label", ""), item.get("value", "")
        for found in _NUMBER.findall(f"{label} {value}"):
            number = _to_number(found)
            if number is not None:
                available.append(number)
    missing = []
    for found in _DOLLARS.findall(text):
        number = _to_number(found)
        if number is not None and not any(abs(number - have) < 0.5 for have in available):
            missing.append("$" + found.rstrip(",."))
    return missing


def check_statements(
    statements: list[Statement], known_refs: set[str]
) -> tuple[list[Statement], list[DroppedStatement]]:
    """Split statements into kept and dropped. `known_refs` is the run's evidence registry."""
    kept: list[Statement] = []
    dropped: list[DroppedStatement] = []
    for statement in statements:
        missing = [ref for ref in statement.refs if ref not in known_refs]
        if not statement.refs:
            dropped.append(DroppedStatement(statement=statement, reason=NO_EVIDENCE))
        elif missing:
            dropped.append(DroppedStatement(statement=statement, reason=f"{NEVER_READ}: {', '.join(missing)}"))
        else:
            kept.append(statement)
    return kept, dropped


def plan_statements(plan: Plan) -> list[Statement]:
    """Every statement on the plan, in reading order."""
    statements = list(plan.summary) + list(plan.findings)
    for recommendation in plan.recommendations:
        statements.extend(recommendation.rationale)
    statements.extend(plan.open_questions)
    return statements


def drop_statements(plan: Plan, reasons: dict[str, str]) -> tuple[Plan, list[DroppedStatement]]:
    """Remove statements by id, keeping each on `plan.dropped_statements` with its reason.

    Used for the code check and again for the checker model's verdicts.
    """
    dropped: list[DroppedStatement] = []

    def keep(statements: list[Statement]) -> list[Statement]:
        kept = []
        for statement in statements:
            if statement.statement_id in reasons:
                dropped.append(DroppedStatement(statement=statement, reason=reasons[statement.statement_id]))
            else:
                kept.append(statement)
        return kept

    updated = plan.model_copy(
        update={
            "summary": keep(plan.summary),
            "findings": keep(plan.findings),
            "recommendations": [r.model_copy(update={"rationale": keep(r.rationale)}) for r in plan.recommendations],
            "open_questions": keep(plan.open_questions),
        }
    )
    updated = updated.model_copy(update={"dropped_statements": plan.dropped_statements + dropped})
    return updated, dropped


def check_plan(plan: Plan, known_refs: set[str]) -> tuple[Plan, list[DroppedStatement]]:
    """Run the code check over every statement of a plan.

    Returns the plan without the failing statements, and the statements dropped
    by this call (they are also appended to `plan.dropped_statements`).
    """
    _, failing = check_statements(plan_statements(plan), known_refs)
    return drop_statements(plan, {d.statement.statement_id: d.reason for d in failing})


def check_figures(plan: Plan, registry: Mapping[str, Evidence]) -> tuple[Plan, list[DroppedStatement]]:
    """Drop every statement that quotes a dollar figure its cited records do not contain.

    `registry` is the run's evidence registry. This is plain code. It runs for
    every provider, before the checker model, so a wrong figure is caught even
    when the checker model misses it or says nothing.
    """
    reasons: dict[str, str] = {}
    for statement in plan_statements(plan):
        cited = [registry[ref] for ref in statement.refs if ref in registry]
        missing = unsupported_figures(statement.text, cited)
        if missing:
            reasons[statement.statement_id] = f"{WRONG_FIGURE}: {', '.join(missing)}"
    return drop_statements(plan, reasons)


class Verdict(Protocol):
    """One verdict from the checker model."""

    statement_id: str
    supported: bool
    reason: str


def apply_checker_verdicts(
    plan: Plan, verdicts: Iterable[Verdict]
) -> tuple[Plan, list[DroppedStatement], list[DroppedStatement]]:
    """Apply the checker model's verdicts to the statements still on the plan. It fails closed.

    A statement is kept only if the checker returned a verdict for it and every
    verdict for it says it is supported. Returns the plan, the statements the
    checker refused, and the statements the checker gave no verdict on. Both
    lists are dropped from the plan.
    """
    by_id: dict[str, list[Verdict]] = {}
    for verdict in verdicts:
        by_id.setdefault(verdict.statement_id, []).append(verdict)
    refused: dict[str, str] = {}
    silent: dict[str, str] = {}
    for statement in plan_statements(plan):
        given = by_id.get(statement.statement_id)
        if not given:
            silent[statement.statement_id] = NO_VERDICT
            continue
        against = [v for v in given if not v.supported]
        if against:
            refused[statement.statement_id] = f"{NOT_CONFIRMED}: {against[0].reason}"
    plan, by_checker = drop_statements(plan, refused)
    plan, unconfirmed = drop_statements(plan, silent)
    return plan, by_checker, unconfirmed


def _count(n: int) -> str:
    return "1 statement" if n == 1 else f"{n} statements"


def checker_verdict(
    total: int,
    by_refs: list[DroppedStatement],
    by_figures: list[DroppedStatement],
    by_checker: list[DroppedStatement],
    unconfirmed: list[DroppedStatement],
) -> CheckerVerdict:
    """The verdict for the whole check step. `passed` is true only when nothing was dropped."""
    notes: list[str] = []
    if by_refs:
        notes.append(f"{_count(len(by_refs))} cited no record, or a record this run never read.")
    if by_figures:
        notes.append(f"{_count(len(by_figures))} quoted a figure that is not in the cited evidence.")
    if by_checker:
        notes.append(f"The checker could not confirm {_count(len(by_checker))} against the cited evidence.")
    if unconfirmed:
        notes.append(
            f"The checker gave no verdict on {_count(len(unconfirmed))}. "
            "A statement with no verdict is not confirmed, so it was removed."
        )
    dropped = len(by_refs) + len(by_figures) + len(by_checker) + len(unconfirmed)
    if not dropped:
        notes.append("Every statement cites records this run read, and the checker confirmed each one.")
    return CheckerVerdict(
        passed=dropped == 0,
        statements_checked=total,
        statements_dropped=dropped,
        statements_unconfirmed=len(unconfirmed),
        notes=notes,
    )


def without_statements(plan: Plan) -> Plan:
    """The plan with every sentence removed. Titles, amounts and rule results stay.

    The plan store holds this until the check step has run, so no screen can
    show a sentence that has not been checked, even if the run fails first.
    """
    return plan.model_copy(
        update={
            "summary": [],
            "findings": [],
            "open_questions": [],
            "recommendations": [r.model_copy(update={"rationale": []}) for r in plan.recommendations],
        }
    )


def cited_refs(plan: Plan) -> list[str]:
    """Every ref the plan cites: statements, balance-sheet lines and the records the rules used."""
    refs: list[str] = []
    for statement in plan_statements(plan):
        refs.extend(statement.refs)
    if plan.balance_sheet:
        for line in plan.balance_sheet.lines:
            refs.extend(line.refs)
    for recommendation in plan.recommendations:
        for result in recommendation.rule_results + recommendation.denied_attempts:
            refs.extend(result.facts.get("evidence_refs", []))
    return list(dict.fromkeys(refs))


# ---- citations in Ask answers -------------------------------------------

# The model cites a record by its ref in square brackets:
#   "Liquid cash is $214,000 [banking:totals:HH-0007:liquid_cash]."
_CITATION = re.compile(r"\s*\[([a-z_]+:[^\[\]\s]+)\]")


@dataclass(frozen=True)
class NumberedAnswer:
    text: str  # the answer with [1], [2] in place of refs
    citations: list[Evidence]  # in the order of the numbers
    unknown_refs: list[str]  # refs the run never read; their markers were removed


def number_citations(text: str, evidence: dict[str, Evidence]) -> NumberedAnswer:
    """Turn `[ref]` markers into `[1]`, `[2]` and build the matching citation list.

    `evidence` is the run's evidence registry. A marker for a ref that is not in
    it is removed, and the ref is reported, so an answer can never show a source
    that was not read.
    """
    order: list[str] = []
    unknown: list[str] = []

    def replace(match: re.Match[str]) -> str:
        ref = match.group(1)
        if ref not in evidence:
            if ref not in unknown:
                unknown.append(ref)
            return ""
        if ref not in order:
            order.append(ref)
        return f" [{order.index(ref) + 1}]"

    numbered = _CITATION.sub(replace, text)
    return NumberedAnswer(text=numbered, citations=[evidence[ref] for ref in order], unknown_refs=unknown)
