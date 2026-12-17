"""Every error leaves the API as JSON with a plain-English `detail`."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from fullbook.agents.ask_graph import AskError
from fullbook.domain.errors import ToolCallError
from fullbook.governance.approvals import EditError
from fullbook.tools.executor import ToolDenied

log = logging.getLogger(__name__)

PLAIN = {
    404: "There is nothing at this address.",
    405: "That method is not allowed at this address.",
}


def _json(status: int, detail: str, **extra: object) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail, **extra})


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        # Starlette's own 404 and 405 carry only the status phrase.
        if detail in ("Not Found", "Method Not Allowed"):
            detail = PLAIN[exc.status_code]
        return _json(exc.status_code, detail)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        problems = [f"{'.'.join(str(p) for p in e['loc'][1:]) or e['loc'][0]}: {e['msg']}" for e in exc.errors()]
        return _json(422, "The request is not valid. " + "; ".join(problems) + ".", errors=problems)

    @app.exception_handler(EditError)
    async def invalid_edit(request: Request, exc: EditError) -> JSONResponse:
        return _json(422, f"The edit is not valid: {exc}.")

    @app.exception_handler(ToolDenied)
    async def tool_denied(request: Request, exc: ToolDenied) -> JSONResponse:
        return _json(403, f"Refused by {exc.rule_id}: {exc.message}")

    @app.exception_handler(ToolCallError)
    async def gateway_error(request: Request, exc: ToolCallError) -> JSONResponse:
        if exc.message.startswith("No "):  # "No household with id ...", "No draft with id ..."
            return _json(404, exc.message if exc.message.endswith(".") else exc.message + ".")
        log.error("tool call failed (%s): %s", exc.cause, exc)
        if exc.cause in ("unreachable", "timeout"):
            return _json(502, f"The {exc.domain} gateway did not answer. Check that the gateways service is running.")
        # The gateway answered, so say what really went wrong, not that it is down.
        return _json(502, f"A call to {exc.domain}.{exc.tool} failed: {exc.message}")

    @app.exception_handler(AskError)
    async def ask_error(request: Request, exc: AskError) -> JSONResponse:
        return _json(502, str(exc))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return _json(500, "Something went wrong in the service. The error is in its log.")
