# 5. Plain LangGraph graphs, with a scripted model for tests and seeded runs

Status: accepted, 15 Dec 2026

## Context

The approval gate must fire at a known point every time, so the order of
steps cannot be left to a model. Higher-level agent frameworks were
considered. The one closest to this use case is still before version 1.0 and
changing weekly. Separately, a reader who clones the repository has no model
key, tests in CI must not call a paid service, and "overnight" cannot happen
during a demo.

## Decision

Each agent is an explicit LangGraph graph. The plan graph has fixed nodes:
gather, plan, check, route, draft, await approval, release. The model works
inside the plan and check nodes only. The model is created through a
provider-neutral factory.

`MODEL_PROVIDER=scripted` selects a deterministic stand-in that implements
the same chat-model interface. It drives the same graph, the same tools and
the same policy function. It is used for tests, for the seeded queue that
needs no key, and as a fallback when no model can be reached. Plans it writes
are labelled
"scripted model" in the app.

## What was rejected

- A higher-level agent framework. Less code, but the approval gate would
  depend on a library that is still changing its interfaces.
- Recorded model responses replayed in tests. They break when a prompt
  changes and say nothing about the control flow.
- Tests that call a language model. Slow, paid and not repeatable.

## Consequence

- The control flow can be read in one small package
  (`backend/fullbook/agents/plan_graph/`, one module for each job) and tested
  without a model.
- The app works with no key. A key is needed only to run a household live.
- The scripted model proves the controls, not the quality of the writing.
  The evaluations in `evals/` are where a language model is judged. No language model
  has been run against this build.
- The scripted planner writes one wrong figure, for one household, on
  purpose, so that seeded data shows the evidence check dropping a statement.
  It is marked in `model/scripted/planner.py` and can be switched off.
- The planner's model and tool loop is a hand-written loop inside one node,
  not LangChain's agent with middleware. That is the production step.
