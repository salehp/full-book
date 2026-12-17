"""The argument model of every tool.

For a gateway tool the model repeats the server's own argument schema: the same
names, defaults and bounds. A test builds the real servers and compares the two
(tests/test_tool_conformance.py), so this file cannot drift from them unseen.

Unknown arguments are refused. A model that invents an argument is told so.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from fullbook.domain.models import RecommendationKind


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


HouseholdId = Annotated[str, Field(description="Household id, for example HH-0007.")]
PlanId = Annotated[str, Field(description="Plan id, for example PLAN-0007-1.", min_length=1)]
Version = Annotated[int, Field(description="Plan version, starting at 1.", ge=1)]
Body = Annotated[str, Field(description="The text of the draft, in Markdown.", min_length=1)]
IdempotencyKey = Annotated[
    str,
    Field(
        description="A key that names this one draft. Sending the same key again returns the same draft.", min_length=1
    ),
]
DraftId = Annotated[str, Field(description="Draft id, for example DRF-1A2B3C4D5E6F.")]
# A portfolio is named by its id and nothing else. The pattern keeps a model
# from putting words of its own where an id belongs: a proposal's title and
# its audit rows are built from this value.
PORTFOLIO_ID_PATTERN = r"^[A-Z0-9][A-Z0-9-]{1,15}$"

# ---- banking -------------------------------------------------------------


class GetAccountsArgs(ToolArguments):
    household_id: HouseholdId


class GetCashFlowSummaryArgs(ToolArguments):
    household_id: HouseholdId
    months: Annotated[
        int, Field(description="How many months back from today to average over, 1 to 24.", ge=1, le=24)
    ] = 24


class ListTransactionsArgs(ToolArguments):
    household_id: HouseholdId
    counterparty: Annotated[
        str | None, Field(description="Only transactions whose counterparty contains this text, for example Larkspur.")
    ] = None
    category: Annotated[
        str | None, Field(description="Only this category, for example salary or investment_transfer.")
    ] = None
    limit: Annotated[int, Field(description="Most rows to return, 1 to 200.", ge=1, le=200)] = 20


# ---- profile -------------------------------------------------------------


class ListBookArgs(ToolArguments):
    covered: Annotated[
        bool | None,
        Field(description="true for households with an advisor, false for households nobody covers, omit for all."),
    ] = None


class GetProfileArgs(ToolArguments):
    household_id: HouseholdId


# ---- planning ------------------------------------------------------------


class ProjectPlanArgs(ToolArguments):
    household_id: HouseholdId
    invest_amount: Annotated[
        float, Field(description="Dollars to move from liquid cash into the portfolio today. 0 for no move.", ge=0)
    ]
    portfolio_id: Annotated[
        str | None,
        Field(
            pattern=PORTFOLIO_ID_PATTERN,
            description="Portfolio for the invested money, for example MP-BAL. "
            "Omit to use the one that fits the risk tolerance on record.",
        ),
    ] = None
    monthly_contribution: Annotated[
        float, Field(description="Dollars moved from cash into the portfolio each month.", ge=0)
    ] = 0
    years: Annotated[int, Field(description="Years to project, 1 to 40.", ge=1, le=40)] = 20


# ---- products ------------------------------------------------------------


class ListPortfoliosArgs(ToolArguments):
    pass


class GetPortfolioArgs(ToolArguments):
    portfolio_id: Annotated[str, Field(pattern=PORTFOLIO_ID_PATTERN, description="Portfolio id, for example MP-BAL.")]


# ---- scoring -------------------------------------------------------------


class ScoreHouseholdArgs(ToolArguments):
    household_id: HouseholdId


# ---- drafts --------------------------------------------------------------


class CreatePlanDraftArgs(ToolArguments):
    plan_id: PlanId
    version: Version
    title: Annotated[str, Field(description="Title of the plan document.", min_length=1)]
    body_markdown: Body
    idempotency_key: IdempotencyKey


class CreateMeetingInviteDraftArgs(ToolArguments):
    plan_id: PlanId
    version: Version
    household_id: HouseholdId
    body_markdown: Body
    idempotency_key: IdempotencyKey


class ReleaseDraftArgs(ToolArguments):
    draft_id: DraftId
    # Optional, so a release with no token reaches the approval rule (R5) and is
    # refused there by name. The drafts gateway refuses it again on its side.
    approval_token: Annotated[
        str | None, Field(description="The signed approval token issued when a person approved this plan version.")
    ] = None


class GetDraftArgs(ToolArguments):
    draft_id: DraftId


# ---- plan building (local) -----------------------------------------------


class StatementInput(ToolArguments):
    """One sentence, with the evidence refs that support it."""

    text: str = Field(description="One plain-English sentence.")
    refs: list[str] = Field(description="Evidence refs that support the sentence. At least one.")
    inferred: bool = Field(default=False, description="True when this is an inference to confirm with the client.")


class ProposeRecommendationArgs(ToolArguments):
    kind: RecommendationKind
    amount: Annotated[float | None, Field(description="Dollars. Needed to invest cash or reinvest a deposit.")] = None
    portfolio_id: Annotated[str | None, Field(pattern=PORTFOLIO_ID_PATTERN, description="For example MP-BAL.")] = None
    rationale: list[StatementInput] = Field(description="Why, each sentence with its evidence refs.")


class AddFindingArgs(ToolArguments):
    text: str = Field(description="One plain-English sentence.")
    refs: list[str] = Field(description="Evidence refs that support the sentence. At least one.")
    inferred: bool = False


class AddOpenQuestionArgs(ToolArguments):
    text: str = Field(description="One question for the advisor to ask the customer.")
    refs: list[str] = Field(description="Evidence refs that raise the question.")


class FinishArgs(ToolArguments):
    summary: list[StatementInput] = Field(description="Two to four sentences, each with evidence refs.")


# ---- the app's own stores (local) ----------------------------------------


class GetPlanArgs(ToolArguments):
    plan_id: Annotated[str | None, Field(description="A plan id, for example PLAN-0007-1.")] = None
    household_id: Annotated[str | None, Field(description="Or a household id, for its latest plan.")] = None


class ListQueueArgs(ToolArguments):
    pass


class ListInsightsArgs(ToolArguments):
    household_id: Annotated[str | None, Field(description="Leave empty for the whole book.")] = None


# ---- discovery (local) ---------------------------------------------------


class FindToolsArgs(ToolArguments):
    query: Annotated[
        str,
        Field(
            description="A few words about what you need, for example 'chance of meeting a goal'.",
            min_length=2,
            max_length=200,
        ),
    ]
    limit: Annotated[int, Field(description="Most tools to return, 1 to 10.", ge=1, le=10)] = 5


class DescribeToolArgs(ToolArguments):
    name: Annotated[str, Field(description="A tool name returned by find_tools.", min_length=1, max_length=80)]
