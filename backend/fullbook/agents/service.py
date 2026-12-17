"""One object that holds the three agents and the screen reader over one runtime."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from .ask_graph import AskAgent
from .book import BookReader
from .insight_graph import InsightScanner
from .plan_graph import PlanRunner
from .runtime import Runtime, open_runtime


class Agents:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.book = BookReader(runtime)
        self.plans = PlanRunner(runtime)
        self.insights = InsightScanner(runtime)
        self.ask = AskAgent(runtime, self.book)


@asynccontextmanager
async def open_agents() -> AsyncIterator[Agents]:
    """The agents over Postgres and the gateways service. Used by the API and the jobs."""
    async with open_runtime() as runtime:
        agents = Agents(runtime)
        try:
            yield agents
        finally:
            await agents.plans.stop()
