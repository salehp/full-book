"""The Ask agent's script: work out the question, read what it needs, answer with citations."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from fullbook.domain.text import fmt_money

from ..prompts import text_of
from .conversation import calls_in, norm, parse_json, reply_with

CAN_ANSWER = (
    "I can answer these: a household's cash position, why a household is in the queue, "
    "what the policy refused and why, what is maturing, who holds the most outside the bank, "
    "and the chance of meeting a household's goals."
)

# What the script types into find_tools when a question needs a tool it was not given.
_TOOL_SEARCH = {
    "goal": "chance of meeting a goal",
    "flagged": "priority score",
    "refused": "stored plan refused proposals",
    "held_away": "payments to outside investment firms",
    "maturing": "accounts balances",
    "cash": "accounts balances cash flow",
}

_INTENTS: list[tuple[str, str]] = [
    ("goal", r"chance|probab|likel|on track|meet(ing)? .*goal|\bgoals?\b"),
    ("refused", r"refus|denied|deny|blocked|turned down|rejected by|which rule"),
    ("flagged", r"flag|why .*(queue|list|here|picked|chosen|priorit|score)|in the queue"),
    ("held_away", r"held[ -]away|outside the bank|elsewhere|other firm|outside firm|leaving"),
    ("maturing", r"matur|certificate|\bcds?\b"),
    ("cash", r"cash|liquid|balance"),
]


class Ask:
    def __init__(self, messages: list[BaseMessage], tools: list[str]) -> None:
        self.messages = messages
        self.tools = tools
        human_index = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        text = text_of(messages[human_index])
        question = re.search(r"Question:\s*(.*)", text)
        self.question = (question.group(1) if question else text).strip()
        context: dict[str, Any] = {}
        found = re.search(r"^Context:\s*(\{.*\})\s*$", text, re.MULTILINE)
        if found:
            context = parse_json(found.group(1)) or {}
        in_question = re.search(r"HH-\d{4}", self.question)
        plan_in_question = re.search(r"PLAN-\d{4}-\d+", self.question)
        self.hh: str | None = in_question.group(0) if in_question else context.get("household_id")
        self.plan_id: str | None = plan_in_question.group(0) if plan_in_question else context.get("plan_id")
        self.calls = calls_in(messages[human_index:])
        self.evidence: set[str] = set()
        for call in self.calls:
            if not call.failed and isinstance(call.result, dict):
                self.evidence.update(e.get("ref", "") for e in call.result.get("evidence") or [])
        lowered = self.question.lower()
        self.intent = next((name for name, pattern in _INTENTS if re.search(pattern, lowered)), None)
        self.whole_book = bool(re.search(r"\bwho\b|which household|\bmost\b|whole book|across the book", lowered))

    def data(self, name: str) -> Any:
        call = next((c for c in self.calls if c.name == name and not c.failed), None)
        return call.result.get("data") if call and isinstance(call.result, dict) else None

    def cite(self, *refs: str) -> str:
        return "".join(f" [{r}]" for r in refs if r in self.evidence)

    def called(self, name: str) -> bool:
        return any(c.name == name for c in self.calls)

    def wanted(self) -> list[tuple[str, dict[str, Any] | None]] | str:
        """The tool calls this question needs, in order, or a sentence when it cannot be answered.

        A call may depend on the result of an earlier one. Its arguments are None until that result is in.
        """
        hh = {"household_id": self.hh}
        need_household = "Open a household, or name one like HH-0007, and ask again."
        if self.intent == "goal":
            if not self.hh:
                return need_household
            if not self.called("get_plan"):
                return [("get_plan", hh), ("project_plan", None)]
            # Project the investment the plan recommends. With no plan, project what happens if nothing changes.
            invest = next(
                (r for r in (self.data("get_plan") or {}).get("recommendations", []) if r.get("kind") == "invest_cash"),
                {},
            )
            arguments: dict[str, Any] = {"household_id": self.hh, "invest_amount": invest.get("amount") or 0}
            if invest.get("portfolio_id"):
                arguments["portfolio_id"] = invest["portfolio_id"]
            return [("get_plan", hh), ("project_plan", arguments)]
        if self.intent == "refused":
            if self.plan_id:
                return [("get_plan", {"plan_id": self.plan_id})]
            return [("get_plan", hh)] if self.hh else "Open a plan, or name a household like HH-0007, and ask again."
        if self.intent == "flagged":
            return [("score_household", hh), ("list_insights", hh)] if self.hh else need_household
        if self.intent == "held_away":
            if self.hh and not self.whole_book:
                return [("get_cash_flow_summary", hh)]
            return [("list_insights", {})]
        if self.intent == "maturing":
            return [("get_accounts", hh)] if self.hh and not self.whole_book else [("list_insights", {})]
        if self.intent == "cash":
            return [("get_accounts", hh), ("get_cash_flow_summary", hh)] if self.hh else need_household
        return CAN_ANSWER

    def next(self) -> AIMessage:
        wanted = self.wanted()
        if isinstance(wanted, str):
            return AIMessage(content=wanted)
        todo = [(name, args) for name, args in wanted if not self.called(name)]
        ready = [(name, args) for name, args in todo if name in self.tools and args is not None]
        missing = [name for name, _ in todo if name not in self.tools]
        if missing and "find_tools" in self.tools and not self.called("find_tools"):
            # A tool this question needs was not given. Ask the catalogue for it,
            # and make the calls that can already be made in the same turn. A tool
            # that is found is bound on the next turn. Finding it grants nothing:
            # the call is still checked against this agent's scope.
            ready.append(("find_tools", {"query": _TOOL_SEARCH.get(self.intent or "", self.question[:80])}))
        if ready:
            return reply_with(self.messages, ready)
        if missing:
            return AIMessage(content="I do not have the tools to look that up. " + CAN_ANSWER)
        # A missing plan is not a failure for the goal question: it is answered from the projection alone.
        failed = [c for c in self.calls if c.failed and not (self.intent == "goal" and c.name == "get_plan")]
        if failed:
            return AIMessage(content="I could not read the records needed to answer that.")
        return AIMessage(content=getattr(self, f"answer_{self.intent}")())

    # -- answers --

    def answer_goal(self) -> str:
        projection = self.data("project_plan") or {}
        inputs, goals = projection.get("inputs", {}), projection.get("goal_results", [])
        projection_id = projection.get("projection_id")
        if not goals:
            return f"{self.hh} has no goal on record, so there is no chance to work out."
        amount = inputs.get("invest_amount") or 0
        if amount:
            lines = [
                f"The planning engine was run for the plan's investment of {fmt_money(amount)}"
                f"{self.cite(f'planning:projection:{projection_id}')}:"
            ]
        else:
            lines = [f"The planning engine was run with no change{self.cite(f'planning:projection:{projection_id}')}:"]
        for goal in goals:
            ref = f"planning:goal:{projection_id}:{goal.get('goal_id')}"
            if amount:
                chance = (
                    f"{goal.get('probability_proposed', 0):.0%} with the plan, "
                    f"{goal.get('probability_baseline', 0):.0%} if nothing changes"
                )
            else:
                chance = f"{goal.get('probability_baseline', 0):.0%} if nothing changes"
            lines.append(f"- {goal.get('label')}: {chance}{self.cite(ref)}")
        lines += [
            "These are the engine's estimates, not a promise.",
            "",
            "Follow-up: What is this household's cash position?",
        ]
        return "\n".join(lines)

    def answer_cash(self) -> str:
        accounts, flow = self.data("get_accounts") or {}, self.data("get_cash_flow_summary") or {}
        hh = self.hh
        liquid, spending = accounts.get("total_liquid_cash"), flow.get("monthly_spending_avg")
        lines = [f"Liquid cash is {fmt_money(liquid)}{self.cite(f'banking:totals:{hh}:liquid_cash')}."]
        if spending:
            lines.append(
                f"Spending averages {fmt_money(spending)} a month{self.cite(f'banking:cashflow:{hh}:spending')}, "
                f"so that is about {liquid / spending:.0f} months of spending."
            )
        deposits = accounts.get("total_deposits")
        if deposits and deposits != liquid:
            lines.append(
                f"Total deposits, with certificates of deposit, are {fmt_money(deposits)}"
                f"{self.cite(f'banking:totals:{hh}:deposits')}."
            )
        lines += ["", "Follow-up: What is maturing for this household?", "Follow-up: What did the policy refuse?"]
        return "\n".join(lines)

    def answer_flagged(self) -> str:
        score, insights = self.data("score_household") or {}, self.data("list_insights") or []
        hh = self.hh
        lines = [
            f"{hh} scored {score.get('score', 0):.0f} out of 100, in the {score.get('band', 'unknown')} band"
            f"{self.cite(f'scoring:score:{hh}')}."
        ]
        reasons = [r.get("label", "") for r in score.get("reason_codes", [])[:3]]
        if reasons:
            lines.append("The scorecard's main reasons: " + "; ".join(reasons) + ".")
        for insight in insights[:3]:
            refs = [e.get("ref", "") for e in insight.get("evidence", [])[:2]]
            lines.append(f"- {insight.get('headline', '')}{self.cite(*refs)}")
        if not insights:
            lines.append("There are no insight cards for this household.")
        lines += ["", "Follow-up: What is this household's cash position?"]
        return "\n".join(lines)

    def answer_refused(self) -> str:
        plan = self.data("get_plan") or {}
        lines: list[str] = []
        for recommendation in plan.get("recommendations", []):
            denied = recommendation.get("denied_attempts", [])
            if not denied:
                continue
            count = "one earlier proposal" if len(denied) == 1 else f"{len(denied)} earlier proposals"
            lines.append(f'Before "{recommendation.get("title", "")}" was accepted, the policy refused {count}:')
            for result in denied:
                refs = result.get("facts", {}).get("evidence_refs", [])
                lines.append(f"- {result.get('rule_id', '')}: {result.get('message', '')}{self.cite(*refs)}")
        if not lines:
            return "Nothing was refused while this plan was built.\n\nFollow-up: Why is this household in the queue?"
        lines += ["", "Follow-up: What is this household's cash position?"]
        return "\n".join(lines)

    def answer_maturing(self) -> str:
        accounts = self.data("get_accounts")
        if accounts is not None:
            cds = [a for a in accounts.get("accounts", []) if a.get("kind") == "cd" and a.get("maturity_date")]
            if not cds:
                return f"{self.hh} has no certificate of deposit on record."
            lines = [
                f"- {a.get('name')}: {fmt_money(a.get('balance'))} matures on {a.get('maturity_date')}"
                f"{self.cite('banking:account:' + str(a.get('account_id')))}"
                for a in sorted(cds, key=lambda a: a["maturity_date"])
            ]
            return "\n".join(
                ["Certificates of deposit on record:", *lines, "", "Follow-up: What is the cash position?"]
            )
        cards = [i for i in self.data("list_insights") or [] if i.get("kind") == "maturing_deposit"]
        if not cards:
            return "No deposits are maturing within 60 days across the households with no advisor."
        lines = ["Deposits maturing soon:"]
        for card in sorted(cards, key=lambda i: -(i.get("amount") or 0))[:5]:
            refs = [e.get("ref", "") for e in card.get("evidence", [])[:1]]
            lines.append(f"- {card.get('household_name')}: {card.get('headline')}{self.cite(*refs)}")
        return "\n".join(lines)

    def answer_held_away(self) -> str:
        flow = self.data("get_cash_flow_summary")
        if flow is not None:
            flows = flow.get("external_investment_flows", [])
            if not flows:
                return f"No regular payments to outside investment firms were found for {self.hh}."
            known = sorted(r for r in self.evidence if r.startswith(f"banking:external_flow:{self.hh}:"))
            lines = ["Regular payments to outside investment firms:"]
            for item in flows:
                ref = next((r for r in known if norm(r.rsplit(":", 1)[-1]) == norm(item.get("counterparty", ""))), "")
                lines.append(
                    f"- {item.get('counterparty')}: {fmt_money(item.get('monthly_average'))} a month for "
                    f"{item.get('months_observed')} months{self.cite(ref)}"
                )
            lines.append(
                f"That suggests about {fmt_money(flow.get('estimated_held_away'))} held elsewhere"
                f"{self.cite(f'banking:cashflow:{self.hh}:held_away')}. It is an estimate from payments, not a balance."
            )
            return "\n".join(lines)
        cards = [i for i in self.data("list_insights") or [] if i.get("kind") == "money_in_motion"]
        if not cards:
            return "No household shows regular payments to outside investment firms."
        # One card for each outside firm. A household is ranked by its total over every firm,
        # the same sum its plan recommends, and each firm's own record is cited.
        totals: dict[str, dict[str, Any]] = {}
        for card in cards:
            household = totals.setdefault(
                str(card.get("household_id") or card.get("household_name")),
                {"name": card.get("household_name"), "amount": 0.0, "firms": [], "total": []},
            )
            refs = [e.get("ref", "") for e in card.get("evidence", [])]
            household["amount"] += card.get("amount") or 0
            household["firms"] += refs[:1]
            household["total"] += [r for r in refs if r.endswith(":held_away") and r not in household["total"]]
        lines = ["Households with the most money estimated to be held elsewhere:"]
        ranked = sorted(totals.items(), key=lambda item: (-item[1]["amount"], item[0]))[:3]
        for rank, (_, household) in enumerate(ranked, start=1):
            firms = len(household["firms"])
            # With more than one firm the total is on the record of all outside transfers, so that is cited too.
            across, refs = "", household["firms"]
            if firms > 1:
                across, refs = f" across {firms} firms", household["firms"] + household["total"]
            lines.append(
                f"{rank}. {household['name']}: about {fmt_money(household['amount'])}{across}{self.cite(*refs)}"
            )
        lines += ["These are estimates from payments, not balances.", "", "Follow-up: Why is HH-0007 in the queue?"]
        return "\n".join(lines)
