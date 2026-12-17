"""The FastAPI app: `uvicorn fullbook.api.main:app`.

On start it checks its settings, opens the stores and the agents, and, when
AUTO_SEED is on and there are no plans yet, runs the overnight job with the
scripted model in the background so the morning queue is ready with no key.

It does not create tables. The migration job does that before the app starts,
and it alone has the owner connection.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from fullbook.agents.service import Agents, open_agents
from fullbook.config import check_settings, get_settings
from fullbook.jobs.overnight import run_overnight, summary

from .errors import add_error_handlers
from .routers import ask, book, plans, runs, system
from .static import serve_web

log = logging.getLogger("fullbook.api")

DEV_ORIGINS = ["http://localhost:5173"]  # the Vite dev server


def _show_own_log_lines() -> None:
    """Print this package's log lines beside uvicorn's. Other libraries stay at their defaults."""
    package = logging.getLogger("fullbook")
    if not package.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        package.addHandler(handler)
        package.setLevel(logging.INFO)
        package.propagate = False


async def _seed(agents: Agents) -> None:
    try:
        log.info("no plans yet: running the overnight job with the scripted model")
        log.info("%s", summary(await run_overnight(agents, provider="scripted")))
    except asyncio.CancelledError:
        raise
    except Exception:  # a failed seed must not take the service down
        log.exception("the seeded overnight run failed; the queue may be empty")


def create_app(agents: Agents | None = None, auto_seed: bool | None = None) -> FastAPI:
    """Build the app. Tests pass their own in-memory `agents`; the real app opens Postgres."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if agents is None:
            _show_own_log_lines()
            # Refuse public default keys and passwords outside dev, before anything is opened.
            check_settings(process="app")
        async with AsyncExitStack() as stack:
            app.state.agents = agents or await stack.enter_async_context(open_agents())
            app.state.seeding = None
            interrupted = await app.state.agents.plans.fail_interrupted_runs()
            if interrupted:
                log.warning("%s plan runs were cut short by a restart and are marked as failed", interrupted)
            seed = get_settings().auto_seed if auto_seed is None else auto_seed
            if seed and await app.state.agents.runtime.stores.plans.count() == 0:
                app.state.seeding = asyncio.create_task(_seed(app.state.agents))
            try:
                yield
            finally:
                if app.state.seeding is not None:
                    app.state.seeding.cancel()
                    await asyncio.gather(app.state.seeding, return_exceptions=True)
                await app.state.agents.plans.stop()

    app = FastAPI(
        title="Full Book",
        version="0.1.0",
        description="Plans prepared overnight by an agent, checked by policy code, approved by an advisor.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=DEV_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    add_error_handlers(app)
    for module in (system, plans, runs, book, ask):
        app.include_router(module.router, prefix="/api")
    serve_web(app)  # last, so it never hides an API route
    return app


app = create_app()
