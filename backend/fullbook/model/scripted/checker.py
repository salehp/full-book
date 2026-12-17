"""The checker's script: one verdict for every statement it is given."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from fullbook.governance.evidence import unsupported_figures

from ..prompts import extract_json, text_of
from ..schemas import CheckerReport, StatementVerdict
from .conversation import last_human, structured


def checker_reply(messages: list[BaseMessage], tools: list[str]) -> AIMessage:
    """The scripted checker: one verdict for every statement it is given.

    It uses the same figure check as the code check that runs before it
    (governance/evidence.py), so in a scripted run it confirms what it is
    shown. It cannot disagree with the code check. What happens when a checker
    model refuses a statement, or says nothing, is proved in the tests with
    stand-in checkers, not with this one.
    """
    payload = extract_json(text_of(last_human(messages)))
    evidence: dict[str, dict[str, Any]] = payload.get("evidence", {})
    verdicts = []
    for statement in payload.get("statements", []):
        refs = statement.get("refs", [])
        missing = [r for r in refs if r not in evidence]
        figures = unsupported_figures(statement.get("text", ""), [evidence[r] for r in refs if r in evidence])
        if not refs:
            supported, reason = False, "no evidence is cited"
        elif missing:
            supported, reason = False, f"the cited evidence was not provided: {', '.join(missing)}"
        elif figures:
            supported, reason = False, f"{', '.join(figures)} does not appear in the cited evidence"
        else:
            supported, reason = True, "every figure appears in the cited evidence"
        verdicts.append(
            StatementVerdict(statement_id=statement.get("statement_id", ""), supported=supported, reason=reason)
        )
    return structured(messages, tools, CheckerReport(verdicts=verdicts).model_dump())
