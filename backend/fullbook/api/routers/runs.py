"""Starting a plan run and following it."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sse_starlette import EventSourceResponse

from fullbook.domain.models import RunInfo

from .. import events
from ..deps import KNOWN_USER, AgentsDep, UserDep, fail

router = APIRouter()


class StartRunRequest(BaseModel):
    household_id: str


@router.post("/runs", response_model=RunInfo)
async def start_run(body: StartRunRequest, agents: AgentsDep, user: UserDep) -> RunInfo:
    """Start a plan run for one household in the background and return at once.

    It uses the configured model when one is available, and the scripted model
    otherwise. A second run for a household makes a new plan. The run records
    who started it, and every audit row of the run names that person.
    """
    household = await agents.book.summary(body.household_id, user_id=user.user_id)
    if household is None:
        fail(404, f"There is no household {body.household_id}.")
    running = await agents.runtime.stores.runs.list_runs(kind="plan", status="running")
    if any(r.household_id == household.household_id for r in running):
        fail(409, "A plan is already being prepared for this household.")
    run = await agents.plans.create_run(household.household_id, household.name, started_by=user.user_id)
    agents.plans.start(run)
    return run


async def _run(agents, run_id: str) -> RunInfo:
    run = await agents.runtime.stores.runs.get(run_id)
    if run is None:
        fail(404, f"There is no run {run_id}.")
    return run


@router.get("/runs/{run_id}", response_model=RunInfo, dependencies=[KNOWN_USER])
async def get_run(run_id: str, agents: AgentsDep) -> RunInfo:
    return await _run(agents, run_id)


@router.get("/runs/{run_id}/events", dependencies=[KNOWN_USER])
async def run_events(run_id: str, agents: AgentsDep, replay: bool = False) -> EventSourceResponse:
    """Server-sent events: `event: audit` for each audit event of the run, then `event: done`."""
    await _run(agents, run_id)
    stores = agents.runtime.stores
    stream = events.replay(stores, run_id) if replay else events.live(stores, run_id)
    return EventSourceResponse(stream, ping=events.PING_SECONDS)
