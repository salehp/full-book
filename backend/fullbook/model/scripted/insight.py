"""The insight writer's script: a headline and a sentence for one signal."""

from __future__ import annotations

from langchain_core.messages import AIMessage, BaseMessage

from fullbook.domain.text import fmt_money

from ..prompts import extract_json, text_of
from ..schemas import InsightSignal, InsightText
from .conversation import last_human, structured


def insight_reply(messages: list[BaseMessage], tools: list[str]) -> AIMessage:
    s = InsightSignal.model_validate(extract_json(text_of(last_human(messages))))
    money, when = fmt_money(s.amount), s.date.isoformat() if s.date else "a date not on record"
    name = s.household_name
    if s.kind == "money_in_motion":
        firm = s.counterparty or "an outside investment firm"
        headline = f"{fmt_money(s.monthly_amount)} a month is leaving for {firm}"
        detail = f"{name} has paid {firm} {fmt_money(s.monthly_amount)} a month"
        detail += f" for {s.months:.0f} months" if s.months else ""
        detail += f", about {money} in total. " if s.amount else ". "
        detail += "The total is an estimate from payments, not a balance."
    elif s.kind == "maturing_deposit":
        headline = f"{money} deposit matures on {when}"
        detail = f"{s.label or 'A certificate of deposit'} held by {name} matures"
        detail += f" in {s.days} days." if s.days is not None else f" on {when}."
        detail += " Nobody covers this household, so nobody has asked what happens next."
    elif s.kind == "idle_cash":
        headline = f"{money} is sitting in checking and savings"
        detail = f"{name} holds {money} in liquid cash"
        detail += f", about {s.months:.0f} months of spending." if s.months else "."
    elif s.kind == "stale_record":
        headline = f"Customer record last reviewed on {when}"
        detail = f"The record for {name} is"
        detail += f" {s.days} days old." if s.days is not None else " out of date."
        detail += " It must be refreshed before any recommendation."
    elif s.kind == "upcoming_commitment":
        headline = f"{money} due on {when}"
        detail = f"{name} has a commitment on record: {s.label or 'a large payment'}, {money}, due on {when}."
    else:  # life_event
        headline = s.label or "A life event is on record"
        detail = f"{name}: {s.label or 'a life event'} on {when}."
    return structured(messages, tools, InsightText(headline=headline, detail=detail).model_dump())
