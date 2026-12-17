"""The run budget: how many tool calls and model calls a run has made (rule R10).

One counter for each run, household and kind of call. `spend()` asks the policy
whether one more call fits, and counts it if it does. The tool executor calls
it first thing on every tool call, before the scope check and before the
arguments are looked at, so it counts attempts: a call that is then refused or
is not valid has still used one. The runtime calls it before every model call.
So a model that loops is stopped by a rule and the refusal is in the audit log.

Only calls by agents count. The policy's own reads, the release code and
people's screen reads are plain code paths with no loop to run away.

The counters are kept in memory. A restart sets them back to zero, and two app
processes would each count on their own. That is enough for one process. A
production build would count in a shared store.
"""

from __future__ import annotations

from typing import Literal

from fullbook.domain.models import Decision
from fullbook.domain.runtime import RunContext

from .policy import AGENT_PREFIX, PolicyContext, SpendBudget, decide

Spend = Literal["tool_call", "model_call"]


class RunBudget:
    def __init__(self) -> None:
        self._used: dict[tuple[str, str | None, str], int] = {}

    def used(self, what: Spend, run: RunContext) -> int:
        return self._used.get((run.run_id, run.household_id, what), 0)

    async def spend(self, what: Spend, actor: str, ctx: PolicyContext) -> Decision | None:
        """Ask for one more call. Returns the decision, or None when this actor's calls are not counted.

        A call the budget itself refuses is not counted, so the audit log shows the limit and not a number above it.
        """
        if not actor.startswith(AGENT_PREFIX):
            return None
        run = ctx.run
        decision = await decide(SpendBudget(agent=actor, what=what, used=self.used(what, run)), ctx)
        if decision.allowed:
            key = (run.run_id, run.household_id, what)
            self._used[key] = self._used.get(key, 0) + 1
        return decision

    def forget(self, run_id: str | None = None) -> None:
        """Drop the counters of one run, or of every run. Called by the demo reset."""
        if run_id is None:
            self._used.clear()
        else:
            for key in [k for k in self._used if k[0] == run_id]:
                del self._used[key]
