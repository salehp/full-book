"""The book of households and the insight cards."""

from __future__ import annotations

from fastapi import APIRouter

from fullbook.domain.gateway_types import HouseholdSummary
from fullbook.domain.models import HouseholdView, Insight

from ..deps import KNOWN_USER, AgentsDep, UserDep, fail

router = APIRouter()


@router.get("/households", response_model=list[HouseholdSummary])
async def households(agents: AgentsDep, user: UserDep, covered: bool | None = None) -> list[HouseholdSummary]:
    return await agents.book.households(covered, user_id=user.user_id)


@router.get("/households/{household_id}", response_model=HouseholdView)
async def household(household_id: str, agents: AgentsDep, user: UserDep) -> HouseholdView:
    """One household's records. The reads are audited under the person who opened the page."""
    if await agents.book.summary(household_id, user_id=user.user_id) is None:
        fail(404, f"There is no household {household_id}.")
    return await agents.book.view(household_id, user_id=user.user_id)


@router.get("/insights", response_model=list[Insight], dependencies=[KNOWN_USER])
async def insights(agents: AgentsDep) -> list[Insight]:
    return await agents.runtime.stores.insights.list_insights()
