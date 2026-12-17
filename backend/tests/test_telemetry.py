"""Traces: a span for a run, each node, each tool call and each model call, and no customer data on any of them."""

from __future__ import annotations

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fullbook import telemetry
from fullbook.domain.models import AskRequest

from .test_agents_support import approval, real_agents


@pytest.fixture
def spans():
    """Collect spans in memory for one test, then switch tracing off again."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    telemetry.configure(provider)
    yield exporter
    telemetry.configure(None)


def named(exporter: InMemorySpanExporter, name: str) -> list:
    return [s for s in exporter.get_finished_spans() if s.name == name]


def parent_of(exporter: InMemorySpanExporter, span):
    by_id = {s.context.span_id: s for s in exporter.get_finished_spans()}
    return by_id.get(span.parent.span_id) if span.parent else None


async def test_a_plan_run_is_one_trace_with_a_span_for_each_node_tool_call_and_model_call(tmp_path, spans):
    agents = real_agents(tmp_path)
    plan = await agents.plans.prepare("HH-0007")
    events = await agents.runtime.stores.audit.for_run(plan.run_id)

    (run,) = named(spans, "plan.run")
    assert run.attributes["fullbook.run_id"] == plan.run_id
    assert run.attributes["fullbook.plan_id"] == plan.plan_id
    assert run.attributes["fullbook.household_id"] == "HH-0007"

    # One span for each node, in order, each a child of the run's span.
    nodes = [s for s in spans.get_finished_spans() if s.name.startswith("node plan.")]
    assert [s.attributes["fullbook.node"] for s in nodes] == [
        "gather",
        "plan",
        "check",
        "route",
        "draft",
        "await_approval",
    ]
    assert all(s.context.trace_id == run.context.trace_id for s in nodes)
    # The pause that waits for the advisor is not a failure.
    waiting = nodes[-1]
    assert waiting.attributes["fullbook.paused"] is True
    assert waiting.status.is_unset  # not marked as an error

    # One span for each tool call that was made or refused, and one for each model call.
    made = sum(1 for e in events if e.kind in ("tool.called", "tool.denied"))
    tool_spans = named(spans, "tool.call")
    assert len(tool_spans) == made > 20
    assert len(named(spans, "model.call")) == sum(1 for e in events if e.kind == "model.called") == 8
    for call in tool_spans + named(spans, "model.call"):
        assert call.context.trace_id == run.context.trace_id
    # A tool call made by a node hangs under that node's span.
    read = next(s for s in tool_spans if s.attributes["fullbook.tool"] == "banking.get_accounts")
    assert read.attributes["fullbook.actor"] == "agent:planner"
    assert parent_of(spans, read).name == "node plan.gather"
    model = named(spans, "model.call")[0]
    assert (
        model.attributes["fullbook.model.role"] == "planner" and model.attributes["fullbook.model.name"] == "scripted-1"
    )
    assert parent_of(spans, model).name == "node plan.plan"

    # The decision is its own trace, linked by the run id, with the release node under it.
    await agents.plans.decide(plan.plan_id, approval(plan))
    (decide,) = named(spans, "plan.decide")
    assert decide.attributes["fullbook.run_id"] == plan.run_id
    assert decide.attributes["fullbook.decision.outcome"] == "released"
    assert decide.attributes["fullbook.user_id"] == "advisor-1"
    (release,) = named(spans, "node plan.release")
    assert release.context.trace_id == decide.context.trace_id != run.context.trace_id
    released = [s for s in named(spans, "tool.call") if s.attributes["fullbook.tool"] == "drafts.release_draft"]
    assert len(released) == 2 and all(s.attributes["fullbook.actor"] == "system:release" for s in released)


async def test_a_refused_tool_call_names_the_rule_on_its_span(world, spans):
    from fullbook.tools.executor import ToolDenied

    run = world.run()
    with pytest.raises(ToolDenied):
        await world.tools.as_actor("agent:planner").call("drafts.release_draft", {"draft_id": "DR-1"}, run)
    (refused,) = named(spans, "tool.call")
    assert refused.attributes["fullbook.tool.refused_by"] == "R6-tool-scope"
    assert not refused.status.is_ok  # a refusal ends the span as an error, with the type only
    assert refused.status.description == "ToolDenied"
    assert not refused.events  # no exception event, so no message and no stack


async def test_no_span_carries_customer_data(tmp_path, spans):
    agents = real_agents(tmp_path)
    plan = await agents.plans.prepare("HH-0007")
    await agents.ask.ask(AskRequest(question="What is the cash position?", household_id="HH-0007"), user_id="advisor-1")

    assert named(spans, "ask.run") and named(spans, "node ask.model") and named(spans, "node ask.tools")
    allowed = {
        "fullbook.run_id", "fullbook.plan_id", "fullbook.household_id", "fullbook.user_id", "fullbook.actor",
        "fullbook.tool", "fullbook.tool.evidence_items", "fullbook.tool.refused_by", "fullbook.tool.failure",
        "fullbook.model.role", "fullbook.model.name", "fullbook.model.tokens_in", "fullbook.model.tokens_out",
        "fullbook.graph", "fullbook.node", "fullbook.paused", "fullbook.run.mode", "fullbook.run.failed",
        "fullbook.decision", "fullbook.decision.outcome",
    }  # fmt: skip
    for span in spans.get_finished_spans():
        assert set(span.attributes) <= allowed, span.name
        assert not span.events, span.name
        text = " ".join(str(value) for value in span.attributes.values())
        assert plan.household_name not in text and "$" not in text, span.name


async def test_with_no_endpoint_nothing_is_traced_and_nothing_is_exported(tmp_path):
    assert telemetry.setup_tracing("") is None
    assert telemetry.tracer() is telemetry._NO_OP
    agents = real_agents(tmp_path)
    assert (await agents.plans.prepare("HH-0019")).status.value == "needs_data"  # the app works the same


def test_an_endpoint_turns_the_exporter_on_and_shutdown_turns_it_off():
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    assert telemetry.traces_url("http://jaeger:4318") == "http://jaeger:4318/v1/traces"
    assert telemetry.traces_url("http://jaeger:4318/v1/traces/") == "http://jaeger:4318/v1/traces/"
    provider = telemetry.setup_tracing("http://127.0.0.1:9/", "fullbook-app", "test")
    try:
        assert provider is not None and telemetry.tracer() is not telemetry._NO_OP
        assert provider.resource.attributes["service.name"] == "fullbook-app"
        (processor,) = provider._active_span_processor._span_processors
        assert isinstance(processor, BatchSpanProcessor)
        assert isinstance(processor.span_exporter, OTLPSpanExporter)
        assert processor.span_exporter._endpoint == "http://127.0.0.1:9/v1/traces"
    finally:
        telemetry.shutdown_tracing()
    assert telemetry.tracer() is telemetry._NO_OP


def test_the_runtime_reads_the_endpoint_from_the_settings():
    """open_runtime is where the app and the jobs start tracing, from OTEL_EXPORTER_OTLP_ENDPOINT."""
    from pathlib import Path

    from fullbook.agents import runtime

    source = Path(runtime.__file__).read_text(encoding="utf-8")
    assert "setup_tracing(settings.otel_exporter_otlp_endpoint" in source and "shutdown_tracing()" in source
