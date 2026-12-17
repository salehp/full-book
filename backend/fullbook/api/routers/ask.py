"""The Ask panel: a question with cited answers, and starter questions."""

from __future__ import annotations

from fastapi import APIRouter

from fullbook.domain.models import AskAnswer, AskRequest

from ..deps import AgentsDep, UserDep, fail

router = APIRouter()


@router.post("/ask", response_model=AskAnswer)
async def ask(body: AskRequest, agents: AgentsDep, user: UserDep) -> AskAnswer:
    """Answer a question. The run, and every record it reads, is audited under the person who asked."""
    if not body.question.strip():
        fail(422, "Type a question first.")
    return await agents.ask.ask(body, user_id=user.user_id)


@router.get("/ask/suggestions", response_model=list[str])
async def suggestions(
    agents: AgentsDep, user: UserDep, household_id: str | None = None, plan_id: str | None = None
) -> list[str]:
    return await agents.ask.suggestions(household_id, plan_id, user_id=user.user_id)
