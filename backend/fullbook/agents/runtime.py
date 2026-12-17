"""What every graph needs: stores, the tool executor, the audit writer and a checkpointer.

`open_runtime()` is the real thing: Postgres and the gateways service over HTTP.
`memory_runtime()` keeps everything in the process, for tests and the evals.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import BaseMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from fullbook.config import Settings, get_settings
from fullbook.domain.models import ModelInfo
from fullbook.domain.runtime import RunContext
from fullbook.governance.audit import AuditWriter
from fullbook.model.factory import SCRIPTED, Role, get_chat_model, live_runs_available, model_info, resolve_model
from fullbook.model.usage import read_usage
from fullbook.stores import Stores, checkpointer, memory_stores, open_pool, postgres_stores
from fullbook.telemetry import setup_tracing, shutdown_tracing, span
from fullbook.tools.executor import ToolExecutor
from fullbook.tools.transport import Connector, HttpConnector


class ModelCallDenied(Exception):
    """Rule R10 refused one more model call: the run has used its budget. The run stops."""

    def __init__(self, rule_id: str, message: str) -> None:
        super().__init__(f"Refused by {rule_id}: {message}")
        self.rule_id = rule_id
        self.message = message


@dataclass(frozen=True)
class Runtime:
    stores: Stores
    tools: ToolExecutor  # the one door to every tool; agents call it through `tools.as_actor(...)`
    audit: AuditWriter
    saver: BaseCheckpointSaver

    @property
    def settings(self) -> Settings:
        """The settings of this process. They are read from the environment once, at first use.

        `get_settings` keeps what it read, so a changed variable takes effect at
        the next start, not in a running process. That holds for the kill
        switch (rule R11) too: to use it, change the setting and restart.
        """
        return get_settings()

    def provider(self, requested: str | None = None) -> str:
        """The model provider for a new run.

        A caller may ask for one, for example "scripted" for the seeded
        overnight run. Otherwise it is the configured provider when it can run
        (a real provider with its key), and the scripted model when it cannot.
        """
        if requested:
            return requested
        return self.settings.model_provider if live_runs_available() else SCRIPTED

    def model_info(self, provider: str) -> ModelInfo:
        return model_info(provider)

    async def invoke_model(
        self,
        model: Runnable,
        messages: Any,
        *,
        run: RunContext,
        actor: str,
        role: str,
        provider: str,
        turn: int | None = None,
        tools_offered: list[str] | None = None,
    ) -> Any:
        """Call a model for a run. This is the one place a model call is made and recorded.

        Before the call, the run's budget is asked for one more model call
        (rule R10). A refusal writes `model.denied` and raises ModelCallDenied,
        so a loop that will not end is stopped before it costs anything more.
        After the call, `model.called` is written with the duration, the tokens
        and the estimated cost.
        """
        spent = await self.tools.budget.spend("model_call", actor, self.tools.policy_context(run))
        if spent is not None and not spent.allowed:
            denial = spent.denials[0]
            await self.audit.write(
                "model.denied",
                run,
                actor,
                {
                    "role": role,
                    "rule_id": denial.rule_id,
                    "rule_version": denial.rule_version,
                    "rulebook_version": spent.rulebook_version,
                    "message": denial.message,
                },
            )
            raise ModelCallDenied(denial.rule_id, denial.message)
        info = self._model_for(role, provider)
        attributes = {"fullbook.actor": actor, "fullbook.model.role": role, "fullbook.model.name": info.model}
        with span("model.call", run, attributes) as current:
            started = time.perf_counter()
            reply = await model.ainvoke(messages)
            duration_ms = int((time.perf_counter() - started) * 1000)
            raw = reply.get("raw") if isinstance(reply, dict) else reply
            usage = read_usage(raw, info.model) if raw is not None else None
            if usage is not None:
                # Counts only. The prompt and the reply are never put on a span.
                current.set_attribute("fullbook.model.tokens_in", usage.tokens_in or 0)
                current.set_attribute("fullbook.model.tokens_out", usage.tokens_out or 0)
        await self.model_called(run, actor, role, provider, raw, duration_ms, turn, tools_offered)
        return reply

    @staticmethod
    def _model_for(role: str, provider: str) -> ModelInfo:
        """The model a role really uses. A role this module does not know is reported as the planner's."""
        known: Role = role if role in ("planner", "checker", "ask", "insight") else "planner"  # type: ignore[assignment]
        return model_info(provider, known)

    async def model_called(
        self,
        run: RunContext,
        actor: str,
        role: str,
        provider: str,
        reply: BaseMessage | None,
        duration_ms: int,
        turn: int | None = None,
        tools_offered: list[str] | None = None,
    ) -> None:
        """Write the `model.called` event for one model reply, with tokens and estimated cost.

        The model named is the one this role really used, so a separate checker
        model shows up in the audit log as such. `tools_offered` is the list of
        catalogue tools the model was bound to on this turn.
        """
        info = self._model_for(role, provider)
        usage = read_usage(reply, info.model) if reply is not None else None
        tool_calls = [call["name"] for call in getattr(reply, "tool_calls", None) or []]
        payload = {"role": role, "model": info.model, "provider": info.provider, "tool_calls": tool_calls}
        if turn is not None:
            payload["turn"] = turn
        if tools_offered is not None:
            payload["tools_offered"] = tools_offered
        await self.audit.write(
            "model.called",
            run,
            actor,
            payload,
            duration_ms=duration_ms,
            tokens_in=usage.tokens_in if usage else None,
            tokens_out=usage.tokens_out if usage else None,
            cost_usd=usage.cost_usd if usage else None,
        )


def build_runtime(stores: Stores, connector: Connector, saver: BaseCheckpointSaver) -> Runtime:
    audit = AuditWriter(stores.audit)
    executor = ToolExecutor(connector, audit, stores.evidence, plans=stores.plans)
    return Runtime(stores=stores, tools=executor, audit=audit, saver=saver)


def memory_runtime(connector: Connector) -> Runtime:
    """In-memory stores and checkpoints over any connector. For tests and the evals."""
    return build_runtime(memory_stores(), connector, InMemorySaver())


@asynccontextmanager
async def open_runtime() -> AsyncIterator[Runtime]:
    """Postgres stores and checkpoints, and the gateways service over HTTP.

    Everything here runs as the app role, which cannot change or delete an
    audit row. The tables are created beforehand by the migration job
    (`python -m fullbook.stores.migrate`), which alone has the owner connection.
    """
    settings = get_settings()
    # Traces are exported only when OTEL_EXPORTER_OTLP_ENDPOINT is set. See telemetry.py.
    setup_tracing(settings.otel_exporter_otlp_endpoint, settings.otel_service_name, settings.environment)
    connector = HttpConnector(
        settings.gateways_url, settings.caller_signing_key.get_secret_value(), settings.gateway_urls
    )
    try:
        async with open_pool() as pool:
            try:
                yield build_runtime(postgres_stores(pool), connector, checkpointer(pool))
            finally:
                # The MCP clients are kept open for the life of the service. Close them with it.
                await connector.aclose()
    finally:
        shutdown_tracing()  # sends the spans that are still waiting


def structured_model(role: Role, provider: str, schema: type[BaseModel]) -> Runnable:
    """The model for a role, set to answer with `schema`.

    Invoking it gives {"raw": the model's message, "parsed": a `schema` or None}.
    LangChain's default way to get structured output is a forced tool call.
    Current Claude models refuse a forced tool call, so for Anthropic the
    provider's own structured output (JSON that fits the schema) is used.
    """
    model = get_chat_model(role, provider)
    if resolve_model(role, provider)[0] == "anthropic":
        return model.with_structured_output(schema, include_raw=True, method="json_schema")
    return model.with_structured_output(schema, include_raw=True)


def new_run_id() -> str:
    return f"RUN-{uuid.uuid4().hex[:10].upper()}"


def now() -> datetime:
    return datetime.now(UTC)
