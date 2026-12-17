"""The gateways service: one ASGI app that serves every domain's MCP server.

Run it with:  uvicorn fullbook_gateways.app:app --host 0.0.0.0 --port 8100

Each server is mounted at `/<domain>/mcp` (streamable HTTP, stateless). Every
tool call must carry a caller token signed by the app (caller.py); a call
without one is refused and the refusal is logged.

`GET /health` reports that the service is up. `POST /admin/reset` puts the
data back to the seeded state. It needs the admin secret in the
`X-Admin-Secret` header. It exists for the demo reset and has no place in a
real deployment.
"""

from __future__ import annotations

import hmac
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import date
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from . import __version__
from .config import admin_secret, check_settings, load_settings
from .servers import build_servers, reset_all

ADMIN_HEADER = "X-Admin-Secret"


def _log_calls() -> None:
    """Send the caller log to the console. Uvicorn sets up only its own loggers."""
    calls = logging.getLogger("fullbook_gateways.calls")
    if not calls.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s gateways %(message)s"))
        calls.addHandler(handler)
        calls.setLevel(logging.INFO)
        calls.propagate = False


def create_app(
    data_dir: str | Path | None = None, seed: int | None = None, as_of: date | str | None = None
) -> Starlette:
    check_settings()  # refuses the public default keys when ENVIRONMENT is not dev
    settings = load_settings(data_dir, seed, as_of)
    _log_calls()
    servers = build_servers(settings.data_dir, settings.seed, settings.as_of)
    # Host checking is off because the app reaches this service by its Compose
    # service name. Compose does not publish this service's port to the host.
    mcp_apps = {
        domain: server.http_app(path="/mcp", stateless_http=True, json_response=True, host_origin_protection=False)
        for domain, server in servers.items()
    }

    @asynccontextmanager
    async def lifespan(app: Starlette):
        # A mounted app's lifespan does not run on its own, so run each one here.
        async with AsyncExitStack() as stack:
            for mcp_app in mcp_apps.values():
                await stack.enter_async_context(mcp_app.lifespan(mcp_app))
            yield

    async def health(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "service": "fullbook-gateways",
                "version": __version__,
                "as_of_date": settings.as_of.isoformat(),
                "seed": settings.seed,
                "servers": {domain: f"/{domain}/mcp" for domain in mcp_apps},
            }
        )

    async def reset(request: Request) -> JSONResponse:
        # The reset deletes every draft, so it is not open to any caller on the
        # network. This is one shared secret, read from the environment. A real
        # deployment would have no reset endpoint at all.
        given = request.headers.get(ADMIN_HEADER, "")
        if not hmac.compare_digest(given.encode("utf-8"), admin_secret().encode("utf-8")):
            logging.getLogger("fullbook_gateways.calls").warning("refused admin reset: wrong or missing admin secret")
            return JSONResponse({"detail": "The admin secret is missing or wrong."}, status_code=401)
        logging.getLogger("fullbook_gateways.calls").info("admin reset")
        await run_in_threadpool(reset_all, settings.data_dir, settings.seed, settings.as_of)
        return JSONResponse({"ok": True, "as_of_date": settings.as_of.isoformat(), "seed": settings.seed})

    routes = [
        Route("/health", health, methods=["GET"]),
        Route("/admin/reset", reset, methods=["POST"]),
        *[Mount(f"/{domain}", app=mcp_app) for domain, mcp_app in mcp_apps.items()],
    ]
    return Starlette(routes=routes, lifespan=lifespan)


app = create_app()
