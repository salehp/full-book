"""The wiring of the plan graph: which node follows which."""

from __future__ import annotations

from itertools import pairwise

from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph

from fullbook.telemetry import traced_node

from ..runtime import Runtime
from .nodes import PrepareNodes
from .release import ReleaseNode
from .state import STILL_WAITING, PlanState

PREPARE = ["gather", "plan", "check", "route", "draft", "await_approval"]


def build_plan_graph(runtime: Runtime):
    """Compile the graph on the runtime's checkpointer: Postgres in the app, memory in tests."""
    prepare, release = PrepareNodes(runtime), ReleaseNode(runtime)
    graph = StateGraph(PlanState)
    order = [*PREPARE, "release"]
    # Each pass through a node is one trace span. The pause that waits for the
    # advisor leaves `await_approval` as an exception, which is not a failure.
    for name in PREPARE:
        graph.add_node(name, traced_node("plan", name, getattr(prepare, name), quiet=(GraphBubbleUp,)))
    graph.add_node("release", traced_node("plan", "release", release.release))
    graph.add_edge(START, order[0])
    for here, there in pairwise(order):
        graph.add_edge(here, there)
    # An approval that may not be given, or an edit that is refused or cannot be
    # read, is not a decision. The plan goes back to waiting.
    graph.add_conditional_edges(
        "release",
        lambda state: "await_approval" if state.get("outcome") in STILL_WAITING else END,
        ["await_approval", END],
    )
    return graph.compile(checkpointer=runtime.saver)
