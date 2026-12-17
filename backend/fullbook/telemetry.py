"""Traces: one span for a run, for each graph node, for each tool call and for each model call.

Nothing is exported unless OTEL_EXPORTER_OTLP_ENDPOINT is set. When it is,
spans go to that address over OTLP on HTTP, for example to the local viewer
that `docker compose --profile traces up` starts. With no endpoint the tracer
is a no-op and this module costs nothing.

What a span carries: ids, names and counts. The run, plan and household ids,
the actor, the tool or the model, the rule that refused a call, the duration
and the token counts. It never carries tool arguments, tool results, prompts,
model replies or exception messages, because those hold customer data. The
audit table is the record of what was done. A trace only shows where the time
went.

What is not done: the gateways service is not instrumented, and no trace
context is sent to it, so a tool call's span ends at the app's side of the call.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, Status, StatusCode, Tracer

from fullbook.domain.runtime import RunContext

SCOPE = "fullbook"
_NO_OP: Tracer = trace.NoOpTracer()
# The provider spans are sent to. None means tracing is off. It is kept here,
# not in OpenTelemetry's global, so a test can set its own and take it away.
_provider: TracerProvider | None = None


def configure(provider: TracerProvider | None) -> None:
    """Send spans to this provider from now on, or to nowhere when it is None."""
    global _provider
    _provider = provider


def tracer() -> Tracer:
    return _provider.get_tracer(SCOPE) if _provider is not None else _NO_OP


def traces_url(endpoint: str) -> str:
    """The OTLP over HTTP address for traces, from the base address in the setting."""
    return endpoint if endpoint.rstrip("/").endswith("/v1/traces") else endpoint.rstrip("/") + "/v1/traces"


def setup_tracing(endpoint: str, service_name: str = "fullbook-app", environment: str = "dev") -> TracerProvider | None:
    """Start exporting spans to `endpoint`. With no endpoint, do nothing and return None."""
    if not endpoint.strip():
        configure(None)
        return None
    # Imported here, so a process that exports nothing never loads the exporter.
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name, "deployment.environment.name": environment})
    )
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_url(endpoint))))
    configure(provider)
    return provider


def shutdown_tracing() -> None:
    """Send what is left and stop. Safe to call when tracing is off."""
    provider = _provider
    configure(None)
    if provider is not None:
        provider.shutdown()


def _run_attributes(run: RunContext | None) -> dict[str, str]:
    if run is None:
        return {}
    values = {
        "fullbook.run_id": run.run_id,
        "fullbook.plan_id": run.plan_id,
        "fullbook.household_id": run.household_id,
        "fullbook.user_id": run.user_id,
    }
    return {name: value for name, value in values.items() if value}


@contextmanager
def span(
    name: str,
    run: RunContext | None = None,
    attributes: Mapping[str, Any] | None = None,
    *,
    quiet: tuple[type[BaseException], ...] = (),
) -> Iterator[Span]:
    """One span around a piece of work. `attributes` must be ids, names or counts, never customer data.

    An exception marks the span as failed with the exception's type only. Its
    message is not recorded. An exception type in `quiet` is not a failure: the
    plan graph uses that for the pause that waits for the advisor.
    """
    with tracer().start_as_current_span(name, record_exception=False, set_status_on_exception=False) as current:
        for key, value in {**_run_attributes(run), **(attributes or {})}.items():
            if value is not None:
                current.set_attribute(key, value)
        try:
            yield current
        except quiet:
            current.set_attribute("fullbook.paused", True)
            raise
        except BaseException as exc:
            current.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


Node = Callable[[Any], Awaitable[Any]]


def traced_node(graph: str, name: str, node: Node, quiet: tuple[type[BaseException], ...] = ()) -> Node:
    """Wrap a graph node so that each pass through it is one span, named `node <graph>.<name>`."""

    @functools.wraps(node)
    async def run_node(state: Any) -> Any:
        ids = {
            f"fullbook.{key}": state.get(key)
            for key in ("run_id", "plan_id", "household_id")
            if isinstance(state, dict) and isinstance(state.get(key), str)
        }
        attributes = {"fullbook.graph": graph, "fullbook.node": name, **ids}
        with span(f"node {graph}.{name}", attributes=attributes, quiet=quiet):
            return await node(state)

    return run_node
