"""The catalogue: every tool any model or any code path in the app can use.

There is no other list. A model is bound to schemas built from these specs, a
scope names specs from here, and the executor runs nothing that is not here.
So this file is also the whole list of what an agent can do: there is no tool
to place a trade, move money, send anything to a customer, change a customer
record or turn a customer down (principle 4: no tool, no action).

Two kinds of tool:
- gateway tools run on one of the six MCP servers in the gateways service. The
  group is the server's name. A test compares each spec with what the server
  really lists (tests/test_tool_conformance.py).
- local tools are code inside the app: the planner's plan-building tools, the
  reads of the app's own stores, and the two discovery tools. They go through
  the same executor, so they get the same scope check and the same audit rows.

To add a tool: add its argument model to arguments.py, a spec here, and name
it in a scope (scopes.py). To add a gateway: add an MCP server and its specs.
Nothing else changes.
"""

from __future__ import annotations

from typing import Any

from fullbook.domain.gateway_types import (
    AccountsData,
    CashFlowSummary,
    Draft,
    HouseholdSummary,
    Portfolio,
    Profile,
    Projection,
    Score,
    Transaction,
)
from fullbook.domain.models import Insight, Plan, QueueItem

from . import arguments as args
from .results import ProposalResult, ToolAck, ToolDescription, ToolMatches
from .spec import Catalogue, RunValue, ToolSpec

# Guard names. The functions are in guards.py.
NO_OUTREACH_IF_OPTED_OUT = "no_outreach_if_opted_out"  # rule R4
APPROVAL_TOKEN = "approval_token"  # rule R5
CHECKED_PLAN = "checked_plan"  # rule R13

HOUSEHOLD: tuple[RunValue, ...] = ("household_id",)


def _tools_found(matches: Any) -> dict[str, Any]:
    return {"tools_found": [tool.tool for tool in matches.tools]}


GATEWAY_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="banking.get_accounts",
        description="Read a household's accounts at the bank, with balances and totals for liquid cash, deposits, investments and debts.",
        arguments=args.GetAccountsArgs,
        result=AccountsData,
        binds=HOUSEHOLD,
        retry_safe=True,
    ),
    ToolSpec(
        name="banking.get_cash_flow_summary",
        description="Read a household's average monthly income, spending and surplus, regular payments to outside investment firms, and large one-off items.",
        arguments=args.GetCashFlowSummaryArgs,
        result=CashFlowSummary,
        binds=HOUSEHOLD,
        retry_safe=True,
    ),
    ToolSpec(
        name="banking.list_transactions",
        description="List a household's transactions, newest first. Filter by counterparty or category.",
        arguments=args.ListTransactionsArgs,
        result=list[Transaction],
        binds=HOUSEHOLD,
        retry_safe=True,
    ),
    ToolSpec(
        name="profile.list_book",
        description="List the households in the book, with city, segment and whether an advisor covers them. covered=false gives those with no advisor.",
        arguments=args.ListBookArgs,
        result=list[HouseholdSummary],
        retry_safe=True,
    ),
    ToolSpec(
        name="profile.get_profile",
        description="Read a household's customer record: members, risk tolerance, goals, known payments, life events, consent and the date it was last reviewed.",
        arguments=args.GetProfileArgs,
        result=Profile,
        binds=HOUSEHOLD,
        retry_safe=True,
    ),
    ToolSpec(
        name="planning.project_plan",
        description=(
            "Run the bank's planning engine for a household: a projection of cash and investments year by year, and "
            "the chance of meeting each goal, with a proposed investment and if nothing changes. Use it for every "
            "number about the future. The engine does the arithmetic, so the same inputs always give the same result."
        ),
        arguments=args.ProjectPlanArgs,
        result=Projection,
        binds=HOUSEHOLD,
        timeout_seconds=20.0,
        retry_safe=True,
    ),
    ToolSpec(
        name="products.list_portfolios",
        description="List the bank's model portfolios, with risk band, expected return, fee, minimum and whether each is on the approved shelf.",
        arguments=args.ListPortfoliosArgs,
        result=list[Portfolio],
        retry_safe=True,
    ),
    ToolSpec(
        name="products.get_portfolio",
        description="Read one model portfolio: risk band, expected return, fee, minimum, shelf status and disclosures.",
        arguments=args.GetPortfolioArgs,
        result=Portfolio,
        retry_safe=True,
    ),
    ToolSpec(
        name="scoring.score_household",
        description="Read a household's priority score from the bank's scorecard, 0 to 100, with the reason codes behind it.",
        arguments=args.ScoreHouseholdArgs,
        result=Score,
        binds=HOUSEHOLD,
        retry_safe=True,
    ),
    ToolSpec(
        name="drafts.create_plan_draft",
        description="Save the plan document as a draft for the advisor. Only a plan that has passed the check step can be drafted. Nothing leaves the bank.",
        arguments=args.CreatePlanDraftArgs,
        result=Draft,
        effect="write",
        binds=("plan_id",),
        guards=(CHECKED_PLAN,),
        retry_safe=True,  # the idempotency key makes a second call return the same draft
    ),
    ToolSpec(
        name="drafts.create_meeting_invite_draft",
        description="Save a meeting invitation as a draft for the advisor. Refused if the customer opted out of contact. Nothing is sent.",
        arguments=args.CreateMeetingInviteDraftArgs,
        result=Draft,
        effect="write",
        binds=("plan_id", "household_id"),
        guards=(CHECKED_PLAN, NO_OUTREACH_IF_OPTED_OUT),
        retry_safe=True,  # the idempotency key makes a second call return the same draft
    ),
    ToolSpec(
        name="drafts.release_draft",
        description="Mark a draft as released to the advisor. Needs the approval token issued when a person approved this plan version.",
        arguments=args.ReleaseDraftArgs,
        result=Draft,
        effect="write",
        guards=(APPROVAL_TOKEN,),
        # Never tried twice by the transport. The release step itself is written to carry on after a failure.
        retry_safe=False,
    ),
    ToolSpec(
        name="drafts.get_draft",
        description="Read a draft or a released document by its id, with its status.",
        arguments=args.GetDraftArgs,
        result=Draft,
        retry_safe=True,
    ),
)

LOCAL_TOOLS: tuple[ToolSpec, ...] = (
    # ---- plan building: the planner's own tools ----
    # Each takes sentences the model wrote. Nothing has checked them when the
    # call is made, so `unchecked_text` marks the audit rows of the call.
    ToolSpec(
        name="plan.propose_recommendation",
        description=(
            "Propose one recommendation. The bank's policy checks it against the customer's records. If it is "
            "refused, the result names the rule and, for an amount, the most that would pass. Read it and propose "
            "something that fits."
        ),
        arguments=args.ProposeRecommendationArgs,
        result=ProposalResult,
        effect="run",
        local=True,
        shows_model="data",
        unchecked_text=True,
    ),
    ToolSpec(
        name="plan.add_finding",
        description="Record one fact about the household that matters to the plan, with its evidence refs.",
        arguments=args.AddFindingArgs,
        result=ToolAck,
        effect="run",
        local=True,
        shows_model="data",
        unchecked_text=True,
    ),
    ToolSpec(
        name="plan.add_open_question",
        description="Record one question the advisor should ask the customer, with the evidence refs that raise it.",
        arguments=args.AddOpenQuestionArgs,
        result=ToolAck,
        effect="run",
        local=True,
        shows_model="data",
        unchecked_text=True,
    ),
    ToolSpec(
        name="plan.finish",
        description="Finish the plan with a summary. Call this once, last.",
        arguments=args.FinishArgs,
        result=ToolAck,
        effect="run",
        local=True,
        shows_model="data",
        unchecked_text=True,
    ),
    # ---- the app's own stores: plans, the queue and insight cards ----
    ToolSpec(
        name="book.get_plan",
        description="Read a stored plan, by plan id or the latest for a household. Includes the proposals the policy refused.",
        arguments=args.GetPlanArgs,
        result=Plan,
        local=True,
    ),
    ToolSpec(
        name="book.list_queue",
        description="List the plans waiting in the advisor's queue, highest score first.",
        arguments=args.ListQueueArgs,
        result=list[QueueItem],
        local=True,
    ),
    ToolSpec(
        name="book.list_insights",
        description="List insight cards, highest score first: money leaving for outside firms, idle cash, maturing deposits. Leave household_id empty for the whole book.",
        arguments=args.ListInsightsArgs,
        result=list[Insight],
        local=True,
    ),
    # ---- discovery: what else may I use? ----
    ToolSpec(
        name="catalogue.find_tools",
        description=(
            "Search for a tool by what it does. Returns the read tools you are allowed to use that match. "
            "A tool found here can be called on your next turn."
        ),
        arguments=args.FindToolsArgs,
        result=ToolMatches,
        local=True,
        shows_model="data",
        audit_result=_tools_found,
    ),
    ToolSpec(
        name="catalogue.describe_tool",
        description="Read how to call one tool: its arguments and what it returns. The tool can be called on your next turn.",
        arguments=args.DescribeToolArgs,
        result=ToolDescription,
        local=True,
        shows_model="data",
        audit_result=lambda description: {"tools_found": [description.tool]},
    ),
)

CATALOGUE = Catalogue((*GATEWAY_TOOLS, *LOCAL_TOOLS))

FIND_TOOLS = "catalogue.find_tools"
DESCRIBE_TOOL = "catalogue.describe_tool"
DISCOVERY_TOOLS = (FIND_TOOLS, DESCRIBE_TOOL)

# What no tool can do. Shown on the Controls screen beside the list of what tools there are.
ABSENT_CAPABILITIES: tuple[str, ...] = (
    "Place a trade",
    "Move money",
    "Send anything to a customer",
    "Change a customer record",
    "Decline or turn down a customer",
)
