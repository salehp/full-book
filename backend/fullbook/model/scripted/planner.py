"""The planner's script: read the brief, propose, re-plan after a refusal, write findings, finish."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from fullbook.domain.gateway_types import Evidence, Portfolio, Projection
from fullbook.domain.models import RuleOutcome
from fullbook.domain.text import fmt_money, name_list
from fullbook.governance.evidence import unsupported_figures
from fullbook.tools.results import ProposalResult

from ..prompts import extract_json, text_of
from ..schemas import PlannerBrief
from .conversation import calls_in, norm, reply_with

FIRST_PROPOSAL_SHARE = 0.84  # deliberately ambitious, so the policy has something to refuse
FIRST_PROPOSAL_ROUND_TO = 10_000
REPLAN_ROUND_DOWN_TO = 5_000
MATURITY_WINDOW_DAYS = 60
MAX_INVEST_ATTEMPTS = 4

# DELIBERATE FAULT, FOR THE DEMO ONLY.
# For this one household the scripted planner writes exactly one finding whose
# dollar figure is wrong: it is DELIBERATE_FAULT_ERROR more than the record it
# cites. Everything else the script writes is supported by its evidence. The
# fault is here so that seeded data shows the evidence check doing its job: the
# code check in governance/evidence.py drops the sentence, the plan keeps it
# under "dropped statements" with the reason, and the lane takes it into
# account. A real model needs no help to make this kind of mistake. Set the
# household to None to switch the fault off.
DELIBERATE_FAULT_HOUSEHOLD: str | None = "HH-0042"
DELIBERATE_FAULT_ERROR = 20_000


class Planner:
    def __init__(self, messages: list[BaseMessage], tools: list[str]) -> None:
        self.messages = messages
        self.tools = tools
        human = next(m for m in messages if isinstance(m, HumanMessage))
        self.brief = PlannerBrief.model_validate(extract_json(text_of(human)))
        self.hh = self.brief.household_id
        self.calls = calls_in(messages)
        self.evidence: dict[str, Evidence] = {e.ref: e for e in self.brief.evidence}
        for call in self.calls:
            if not call.failed and isinstance(call.result, dict):
                for item in call.result.get("evidence") or []:
                    try:
                        evidence = Evidence.model_validate(item)
                    except ValueError:
                        continue
                    self.evidence[evidence.ref] = evidence

        self.portfolios: list[Portfolio] = []
        self.projections: dict[tuple[float, str | None], Projection] = {}
        self.proposals: list[tuple[dict[str, Any], ProposalResult]] = []
        for call in self.calls:
            if call.failed:
                continue
            if call.name == "list_portfolios":
                self.portfolios = [Portfolio.model_validate(p) for p in call.result["data"]]
            elif call.name == "project_plan":
                projection = Projection.model_validate(call.result["data"])
                key = (float(projection.inputs.invest_amount), projection.inputs.portfolio_id)
                self.projections[key] = projection
            elif call.name == "propose_recommendation":
                self.proposals.append((call.args, ProposalResult.model_validate(call.result)))

    def called(self, name: str) -> bool:
        return any(c.name == name for c in self.calls)

    def done(self, name: str) -> bool:
        """True when a call to the tool worked. A call that was refused or failed is tried again."""
        return any(c.name == name and not c.failed for c in self.calls)

    # -- small helpers --

    def ref(self, ref: str) -> list[str]:
        return [ref] if ref in self.evidence else []

    def flow_ref(self, counterparty: str) -> list[str]:
        prefix = f"banking:external_flow:{self.hh}:"
        candidates = [r for r in self.evidence if r.startswith(prefix)]
        for ref in candidates:
            if norm(ref[len(prefix) :]) == norm(counterparty):
                return [ref]
        for ref in candidates:
            if counterparty.lower() in f"{self.evidence[ref].label} {self.evidence[ref].value}".lower():
                return [ref]
        return candidates[:1] if len(candidates) == 1 else []

    def say(
        self, text: str, refs: list[str], fallback: str | None = None, inferred: bool = False
    ) -> dict[str, Any] | None:
        """A statement, or None if it cannot be supported.

        The script never cites a ref it was not shown, and it only quotes a
        dollar figure it can see in the evidence it cites. If the figure is not
        there it uses the fallback wording, which has no figure.
        """
        refs = [r for r in dict.fromkeys(refs) if r in self.evidence]
        if not refs:
            return None
        if unsupported_figures(text, [self.evidence[r] for r in refs]):
            if fallback is None:
                return None
            text = fallback
        return {"text": text, "refs": refs, "inferred": inferred}

    def portfolio_for(self, band: str) -> Portfolio | None:
        return next((p for p in self.portfolios if p.on_shelf and p.risk_band == band), None)

    def portfolio(self, portfolio_id: str | None) -> Portfolio | None:
        return next((p for p in self.portfolios if p.portfolio_id == portfolio_id), None)

    # -- the main recommendation --

    def invest_proposals(self) -> list[tuple[dict[str, Any], ProposalResult]]:
        return [p for p in self.proposals if p[0].get("kind") == "invest_cash"]

    def accepted(self, kind: str) -> dict[str, Any] | None:
        return next((args for args, result in self.proposals if args.get("kind") == kind and result.accepted), None)

    def stale_record(self) -> bool:
        return any(args.get("kind") == "request_data" for args, _ in self.proposals) or any(
            r.rule_id.startswith("R1") and r.outcome == RuleOutcome.deny
            for _, result in self.proposals
            for r in result.results
        )

    def main_step(self) -> tuple[str, dict[str, Any]] | None:
        """The next call for the main recommendation, or None when it is settled."""
        if "propose_recommendation" not in self.tools:
            return None
        if self.accepted("invest_cash") or any(a.get("kind") == "request_data" for a, _ in self.proposals):
            return None
        tolerance = self.brief.profile.risk_tolerance
        attempts = self.invest_proposals()
        if not attempts:
            liquid = self.brief.accounts.total_liquid_cash
            amount = float(round(FIRST_PROPOSAL_SHARE * liquid / FIRST_PROPOSAL_ROUND_TO) * FIRST_PROPOSAL_ROUND_TO)
            # Ambitious on risk as well, for a conservative customer.
            portfolio = self.portfolio_for("growth" if tolerance == "conservative" else tolerance)
        else:
            args, result = attempts[-1]
            denial = next((r for r in result.results if r.outcome == RuleOutcome.deny), None)
            amount = float(args.get("amount") or 0)
            portfolio = self.portfolio(args.get("portfolio_id"))
            if denial is None or len(attempts) >= MAX_INVEST_ATTEMPTS:
                return None
            if denial.rule_id.startswith("R1"):
                return self.request_data()
            if denial.rule_id.startswith("R2"):
                portfolio = self.portfolio_for(tolerance)
            elif denial.rule_id.startswith("R3") and denial.max_allowed is not None:
                amount = float(math.floor(denial.max_allowed / REPLAN_ROUND_DOWN_TO) * REPLAN_ROUND_DOWN_TO)
            else:
                return None
        if portfolio is None or amount <= 0 or amount < portfolio.min_investment:
            return None
        if any(a.get("amount") == amount and a.get("portfolio_id") == portfolio.portfolio_id for a, _ in attempts):
            return None  # never repeat a refused proposal
        projection = self.projections.get((amount, portfolio.portfolio_id))
        if projection is None and "project_plan" in self.tools:
            if any(
                c.name == "project_plan"
                and c.failed
                and c.args.get("invest_amount") == amount
                and c.args.get("portfolio_id") == portfolio.portfolio_id
                for c in self.calls
            ):
                return None
            return "project_plan", {"invest_amount": amount, "portfolio_id": portfolio.portfolio_id}
        return "propose_recommendation", self.invest(amount, portfolio, projection)

    def invest(self, amount: float, portfolio: Portfolio, projection: Projection | None) -> dict[str, Any]:
        b, hh = self.brief, self.hh
        rationale = [
            self.say(
                f"Liquid cash is {fmt_money(b.accounts.total_liquid_cash)} and spending averages "
                f"{fmt_money(b.cash_flow.monthly_spending_avg)} a month, "
                "so part of this cash is not needed day to day.",
                self.ref(f"banking:totals:{hh}:liquid_cash") + self.ref(f"banking:cashflow:{hh}:spending"),
                fallback="The household holds more liquid cash than its day-to-day spending needs.",
            ),
            self.say(
                f"{portfolio.name} is a {portfolio.risk_band} portfolio. "
                f"The risk tolerance on record is {b.profile.risk_tolerance}.",
                self.ref(f"products:portfolio:{portfolio.portfolio_id}") + self.ref(f"profile:risk:{hh}"),
            ),
        ]
        if projection:
            moved = [g for g in projection.goal_results if g.probability_proposed != g.probability_baseline]
            for goal in moved[:2]:
                rationale.append(
                    self.say(
                        f'The projection puts the goal "{goal.label}" at {goal.probability_proposed:.0%} likely '
                        f"with this plan, against {goal.probability_baseline:.0%} if nothing changes.",
                        self.ref(f"planning:goal:{projection.projection_id}:{goal.goal_id}")
                        or self.ref(f"planning:projection:{projection.projection_id}"),
                    )
                )
        return {
            "kind": "invest_cash",
            "amount": amount,
            "portfolio_id": portfolio.portfolio_id,
            "rationale": [s for s in rationale if s],
        }

    def request_data(self) -> tuple[str, dict[str, Any]]:
        reviewed = self.brief.profile.kyc_reviewed_on.isoformat()
        rationale = [
            self.say(
                f"The customer record was last reviewed on {reviewed}. "
                "It must be refreshed before any recommendation can be made.",
                self.ref(f"profile:kyc:{self.hh}"),
            )
        ]
        return "propose_recommendation", {
            "kind": "request_data",
            "amount": None,
            "portfolio_id": None,
            "rationale": [s for s in rationale if s],
        }

    # -- other recommendations, findings, questions --

    def maturing_cds(self) -> list[Any]:
        end = self.brief.as_of_date + timedelta(days=MATURITY_WINDOW_DAYS)
        return [
            a
            for a in self.brief.accounts.accounts
            if a.kind == "cd" and a.maturity_date and self.brief.as_of_date <= a.maturity_date <= end
        ]

    def secondary(self) -> list[tuple[str, dict[str, Any]]]:
        """Reinvest a maturing deposit and consolidate money held elsewhere, when the data shows them."""
        if "propose_recommendation" not in self.tools or self.stale_record():
            return []
        b, hh = self.brief, self.hh
        proposed = {args.get("kind") for args, _ in self.proposals}
        calls: list[tuple[str, dict[str, Any]]] = []
        portfolio = self.portfolio_for(b.profile.risk_tolerance)
        if "reinvest_maturing_cd" not in proposed and portfolio:
            for cd in self.maturing_cds()[:1]:
                days = (cd.maturity_date - b.as_of_date).days
                rationale = [
                    self.say(
                        f"The {cd.name} of {fmt_money(cd.balance)} matures on {cd.maturity_date.isoformat()}, "
                        f"in {days} days.",
                        self.ref(f"banking:account:{cd.account_id}"),
                        fallback=f"The {cd.name} matures within {MATURITY_WINDOW_DAYS} days.",
                    ),
                    self.say(
                        f"{portfolio.name} matches the {b.profile.risk_tolerance} risk tolerance on record.",
                        self.ref(f"products:portfolio:{portfolio.portfolio_id}") + self.ref(f"profile:risk:{hh}"),
                    ),
                ]
                calls.append(
                    (
                        "propose_recommendation",
                        {
                            "kind": "reinvest_maturing_cd",
                            "amount": cd.balance,
                            "portfolio_id": portfolio.portfolio_id,
                            "rationale": [s for s in rationale if s],
                        },
                    )
                )
        flows = sorted(b.cash_flow.external_investment_flows, key=lambda f: f.total, reverse=True)
        if "consolidate_held_away" not in proposed and flows:
            top = flows[0]
            transactions = sorted(r for r in self.evidence if r.startswith("banking:transaction:"))[:2]
            estimate = "This is an estimate from payments, not a balance."
            if len(flows) == 1:
                rationale = [
                    self.say(
                        f"{fmt_money(top.monthly_average)} a month has gone to {top.counterparty} "
                        f"for {top.months_observed} months.",
                        self.flow_ref(top.counterparty) + transactions,
                        fallback=f"Regular payments have gone to {top.counterparty} for {top.months_observed} months.",
                    ),
                    self.say(
                        f"That suggests about {fmt_money(b.cash_flow.estimated_held_away)} is held outside the bank. "
                        f"{estimate}",
                        self.ref(f"banking:cashflow:{hh}:held_away") + self.flow_ref(top.counterparty),
                        fallback=f"That suggests money is held outside the bank. {estimate}",
                        inferred=True,
                    ),
                ]
            else:
                # The amount is the sum over every firm. So each firm is named with its own
                # sum, and the sentence with the total cites them all. No sum is put on one firm.
                rationale = [
                    self.say(
                        f"{fmt_money(flow.monthly_average)} a month has gone to {flow.counterparty} "
                        f"for {flow.months_observed} months, {fmt_money(flow.total)} in all.",
                        self.flow_ref(flow.counterparty) + (transactions if flow is top else []),
                        fallback=f"Regular payments have gone to {flow.counterparty} "
                        f"for {flow.months_observed} months.",
                    )
                    for flow in flows
                ]
                every_flow = [ref for flow in flows for ref in self.flow_ref(flow.counterparty)]
                rationale.append(
                    self.say(
                        f"Together that suggests about {fmt_money(b.cash_flow.estimated_held_away)} is held outside "
                        f"the bank, at {name_list([flow.counterparty for flow in flows])}. {estimate}",
                        self.ref(f"banking:cashflow:{hh}:held_away") + every_flow,
                        fallback=f"Together that suggests money is held outside the bank. {estimate}",
                        inferred=True,
                    )
                )
            calls.append(
                (
                    "propose_recommendation",
                    {
                        "kind": "consolidate_held_away",
                        "amount": b.cash_flow.estimated_held_away,
                        "portfolio_id": None,
                        "rationale": [s for s in rationale if s],
                    },
                )
            )
        return calls

    def findings(self) -> list[dict[str, Any]]:
        b, hh = self.brief, self.hh
        found = [
            self.say(
                f"Liquid cash is {fmt_money(b.accounts.total_liquid_cash)} across checking and savings.",
                self.ref(f"banking:totals:{hh}:liquid_cash"),
                fallback="Most of the household's deposits are in checking and savings.",
            ),
            self.say(
                f"Spending averages {fmt_money(b.cash_flow.monthly_spending_avg)} a month.",
                self.ref(f"banking:cashflow:{hh}:spending"),
            ),
            self.say(
                f"The risk tolerance on record is {b.profile.risk_tolerance}, "
                f"last reviewed on {b.profile.kyc_reviewed_on.isoformat()}.",
                self.ref(f"profile:risk:{hh}") + self.ref(f"profile:kyc:{hh}"),
            ),
        ]
        for commitment in b.profile.commitments:
            found.append(
                self.say(
                    f"{commitment.label} of {fmt_money(commitment.amount)} "
                    f"is due on {commitment.due_date.isoformat()}.",
                    self.ref(f"profile:commitment:{commitment.commitment_id}"),
                    fallback=f"{commitment.label} is due on {commitment.due_date.isoformat()}.",
                )
            )
        for cd in self.maturing_cds():
            found.append(
                self.say(
                    f"The {cd.name} of {fmt_money(cd.balance)} matures on {cd.maturity_date.isoformat()}.",
                    self.ref(f"banking:account:{cd.account_id}"),
                    fallback=f"The {cd.name} matures on {cd.maturity_date.isoformat()}.",
                )
            )
        for flow in b.cash_flow.external_investment_flows:
            found.append(
                self.say(
                    f"{fmt_money(flow.monthly_average)} a month goes to {flow.counterparty}, "
                    "an investment firm outside the bank.",
                    self.flow_ref(flow.counterparty),
                    fallback=f"Regular payments go to {flow.counterparty}, an investment firm outside the bank.",
                )
            )
        for one_off in b.cash_flow.large_one_offs[:1]:
            found.append(
                self.say(
                    f"A one-off of {fmt_money(abs(one_off.amount))} "
                    f"{'arrived' if one_off.amount > 0 else 'left'} on {one_off.date.isoformat()}: "
                    f"{one_off.description}.",
                    self.ref(f"banking:transaction:{one_off.transaction_id}"),
                )
            )
        return [f for f in found if f] + self.deliberate_fault()

    def deliberate_fault(self) -> list[dict[str, Any]]:
        """One finding with a wrong figure, for one household. See DELIBERATE_FAULT_HOUSEHOLD.

        It does not go through `say`, which would refuse to write it. It cites a
        real record the run has read, so only the figure check can catch it.
        """
        if self.hh != DELIBERATE_FAULT_HOUSEHOLD:
            return []
        b, hh = self.brief, self.hh
        for one_off in b.cash_flow.large_one_offs[:1]:
            refs = self.ref(f"banking:transaction:{one_off.transaction_id}")
            if refs:
                wrong = abs(one_off.amount) + DELIBERATE_FAULT_ERROR
                text = f"The one-off on {one_off.date.isoformat()} added {fmt_money(wrong)} to the household's cash."
                return [{"text": text, "refs": refs, "inferred": False}]
        refs = self.ref(f"banking:totals:{hh}:liquid_cash")
        wrong = b.accounts.total_liquid_cash + DELIBERATE_FAULT_ERROR
        text = f"The household holds {fmt_money(wrong)} in checking and savings."
        return [{"text": text, "refs": refs, "inferred": False}] if refs else []

    def questions(self) -> list[dict[str, Any]]:
        b, hh = self.brief, self.hh
        asked = []
        for flow in b.cash_flow.external_investment_flows[:1]:
            asked.append(
                self.say(
                    f"What is the money sent to {flow.counterparty} invested in, and what is it for?",
                    self.flow_ref(flow.counterparty),
                )
            )
        for cd in self.maturing_cds()[:1]:
            asked.append(
                self.say(
                    f"Does the customer already have a plan for the {cd.name} when it matures?",
                    self.ref(f"banking:account:{cd.account_id}"),
                )
            )
        if self.stale_record():
            asked.append(
                self.say(
                    "Have the customer's income, goals or risk tolerance changed since the last review?",
                    self.ref(f"profile:kyc:{hh}"),
                )
            )
        goal_refs = [r for g in b.profile.goals for r in self.ref(f"profile:goal:{g.goal_id}")]
        asked.append(self.say("Are the goals on record still the customer's priorities?", goal_refs))
        if b.profile.declared_external_assets is None:
            asked.append(
                self.say(
                    "What does the customer hold outside the bank? Nothing is declared on the record.",
                    self.ref(f"profile:household:{hh}"),
                )
            )
        return [q for q in asked if q]

    def finish(self) -> dict[str, Any]:
        b, hh = self.brief, self.hh
        invest = self.accepted("invest_cash")
        held = self.accepted("consolidate_held_away")
        cash_refs = self.ref(f"banking:totals:{hh}:liquid_cash") + self.ref(f"banking:cashflow:{hh}:spending")

        summary = [
            self.say(
                f"Liquid cash is {fmt_money(b.accounts.total_liquid_cash)}, against spending of "
                f"{fmt_money(b.cash_flow.monthly_spending_avg)} a month.",
                cash_refs,
                fallback="The household holds more liquid cash than its day-to-day spending needs.",
            )
        ]
        if self.stale_record():
            summary.append(
                self.say(
                    "The customer record is more than a year old, so the policy allows only a request "
                    "for updated details.",
                    self.ref(f"profile:kyc:{hh}"),
                )
            )
        elif invest:
            portfolio = self.portfolio(invest.get("portfolio_id"))
            if portfolio:
                summary.append(
                    self.say(
                        f"The plan moves part of the cash into {portfolio.name}, which is within the "
                        f"{b.profile.risk_tolerance} risk tolerance on record.",
                        self.ref(f"products:portfolio:{portfolio.portfolio_id}") + self.ref(f"profile:risk:{hh}"),
                    )
                )
        if held:
            flows = b.cash_flow.external_investment_flows
            summary.append(
                self.say(
                    "Regular payments to an outside investment firm suggest money is held elsewhere.",
                    self.flow_ref(flows[0].counterparty) if flows else [],
                    inferred=True,
                )
            )
        # No headline: the app builds it in code from the accepted recommendations.
        return {"summary": [s for s in summary if s]}

    # -- the script --

    def next(self) -> AIMessage:
        b = self.brief
        if not self.called("list_portfolios") and "list_portfolios" in self.tools:
            calls: list[tuple[str, dict[str, Any]]] = [("list_portfolios", {})]
            flows = sorted(b.cash_flow.external_investment_flows, key=lambda f: f.total, reverse=True)
            if flows and "list_transactions" in self.tools:
                calls.append(("list_transactions", {"counterparty": flows[0].counterparty, "limit": 6}))
            return reply_with(self.messages, calls)

        wrap_up = self.called("add_finding") or self.called("add_open_question") or self.called("finish")
        if not wrap_up:
            step = self.main_step()
            if step:
                return reply_with(self.messages, [step])
            # One turn for everything that does not depend on another answer:
            # the other recommendations, the findings and the open questions.
            batch = self.secondary()
            batch += [("add_finding", f) for f in self.findings() if "add_finding" in self.tools]
            batch += [
                ("add_open_question", {"text": q["text"], "refs": q["refs"]})
                for q in self.questions()
                if "add_open_question" in self.tools
            ]
            if batch:
                return reply_with(self.messages, batch)

        if not self.done("finish") and "finish" in self.tools:
            return reply_with(self.messages, [("finish", self.finish())])
        return AIMessage(content="The plan is ready for the advisor to review.")
