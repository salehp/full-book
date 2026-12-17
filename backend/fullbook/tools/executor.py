"""ToolExecutor: the one door every tool call goes through.

A model's tool call and a line of code that reads a record take the same path.
The steps run in a fixed order, and a call that fails a step never reaches the
next one:

 1. budget             an agent's attempt is charged to the run's budget (R10)
                       at the door, before anything else is known about it
 2. switch and scope   the kill switch (R11), then the caller's scope (R6)
 3. bind               the household and the plan are taken from the run; a caller
                       that works on one household may not name another (R12)
 4. validate           the arguments must fit the tool's argument model
 5. guards             the rules the tool's spec declares (R4, R5, R13)
 6. audit              `tool.called`
 7. run                the MCP server, or the local code for a local tool
 8. parse              the result must fit the tool's result model
 9. evidence, audit    every evidence item is recorded for the run; `tool.result`

A refusal by a rule writes `tool.denied` and raises ToolDenied. A failure
writes `tool.result` with `ok: false` and raises ToolCallError.

The budget counts attempts, not successes. A call that is then refused, or
whose arguments are not valid, has still used one. So a model that loops on
calls that never run is stopped by rule R10 like any other. Inside the budget,
a call outside the caller's scope is still refused and recorded by rule R6.

The executor knows no tool by name. What a tool needs is declared on its spec
(spec.py, catalogue.py): the guards, the bound values, the timeout, the retry.

Callers do not pass an actor name to each call. Each agent holds a handle made
once with `as_actor(...)`, and calls through that.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import ToolEnvelope
from fullbook.domain.models import ControlsView, Decision, RunLimits, ToolInfo
from fullbook.domain.runtime import RunContext
from fullbook.governance.audit import UNCHECKED, AuditWriter
from fullbook.governance.budget import RunBudget
from fullbook.governance.policy import (
    AGENT_PREFIX,
    POLICY_ACTOR,
    R10,
    R11,
    BindToRun,
    BoundValue,
    CallTool,
    PolicyContext,
    RuleBook,
    budget_limit,
    decide,
    load_rules,
)
from fullbook.stores.protocols import EvidenceStore, PlanStore
from fullbook.telemetry import span

from . import discovery
from .catalogue import ABSENT_CAPABILITIES, APPROVAL_TOKEN, CATALOGUE, DESCRIBE_TOOL, FIND_TOOLS
from .guards import GUARD_RULES, GUARDS, GuardedCall
from .scopes import SCOPE_TABLE, ScopeTable
from .spec import Catalogue, ToolSpec, problems
from .transport import Caller, Connector

_SECRET_ARGUMENTS = {"approval_token"}
_LONG_ARGUMENTS = {"body_markdown"}
# A refusal by one of these rules is not something a model can work around. It ends the run.
RUN_STOPPING_RULES = (R10, R11)

# The code behind a local tool: it is given the validated arguments and returns {data, evidence}.
LocalTool = Callable[[Any], Awaitable[ToolEnvelope]]


class ToolDenied(Exception):
    """A rule refused the call. Nothing reached the tool."""

    def __init__(self, tool_name: str, decision: Decision) -> None:
        self.tool_name = tool_name
        self.decision = decision
        denial = decision.denials[0]
        self.rule_id = denial.rule_id
        self.message = denial.message
        super().__init__(f"{tool_name} refused by {denial.rule_id}: {denial.message}")

    @property
    def stops_run(self) -> bool:
        """True when the budget or the kill switch refused. The run must end, not try something else."""
        return self.rule_id in RUN_STOPPING_RULES


def _for_audit(arguments: dict[str, Any]) -> dict[str, Any]:
    """Arguments as stored in the audit log: no secrets, no long documents."""
    shown: dict[str, Any] = {}
    for key, value in arguments.items():
        if key in _SECRET_ARGUMENTS:
            shown[key] = "present" if value else "missing"
        elif key in _LONG_ARGUMENTS and isinstance(value, str):
            shown[key] = f"{len(value)} characters"
        else:
            shown[key] = value
    return shown


@dataclass(frozen=True)
class ActorTools:
    """One caller's handle on the executor. The actor is fixed when the handle is made.

    `local` is the code for the local tools this caller brings with it, by
    catalogue name. The planner brings its plan-building tools, for example.
    The executor still checks, audits and types every one of them.
    """

    actor: str
    _executor: ToolExecutor = field(repr=False)
    _local: Mapping[str, LocalTool] = field(default_factory=dict, repr=False)

    async def call(self, tool_name: str, arguments: dict[str, Any] | None, run: RunContext) -> ToolEnvelope:
        """Call a catalogue tool as this actor.

        Raises ToolDenied if a rule refuses the call and ToolCallError if it
        fails. Both are written to the audit log first.
        """
        return await self._executor._execute(self.actor, tool_name, arguments, run, self._local)


class ToolExecutor:
    def __init__(
        self,
        connector: Connector,
        audit: AuditWriter,
        evidence: EvidenceStore,
        plans: PlanStore | None = None,
        rules: RuleBook | None = None,
        budget: RunBudget | None = None,
        catalogue: Catalogue = CATALOGUE,
        scopes: ScopeTable | None = None,
    ) -> None:
        self._connector = connector
        self._audit = audit
        self._evidence = evidence
        self._plans = plans
        self._rules = rules or load_rules()
        self.budget = budget or RunBudget()
        self._catalogue = catalogue
        self.scopes = scopes or (SCOPE_TABLE if catalogue is CATALOGUE else ScopeTable(catalogue))
        # The discovery tools are local code that needs only the catalogue and the caller's scope.
        self._built_in: dict[str, Callable[[str, Any], ToolEnvelope]] = {
            FIND_TOOLS: lambda actor, arguments: discovery.find_tools(self.scopes, actor, arguments),
            DESCRIBE_TOOL: lambda actor, arguments: discovery.describe_tool(self.scopes, actor, arguments),
        }

    def as_actor(self, actor: str, local: Mapping[str, LocalTool] | None = None) -> ActorTools:
        """A handle that calls tools as `actor`. Naming an actor grants nothing: its scope decides."""
        return ActorTools(actor, self, dict(local or {}))

    def policy_context(self, run: RunContext) -> PolicyContext:
        """A context for `decide()`. The policy reads records through this executor, as `system:policy` only."""
        return PolicyContext(run=run, records=self.as_actor(POLICY_ACTOR), scopes=self.scopes, rules=self._rules)

    async def aclose(self) -> None:
        await self._connector.aclose()

    # ---- the one path ------------------------------------------------------

    async def _execute(
        self,
        actor: str,
        tool_name: str,
        arguments: dict[str, Any] | None,
        run: RunContext,
        local: Mapping[str, LocalTool],
    ) -> ToolEnvelope:
        # One span for the call. It names the tool and the caller, and what
        # stopped the call if anything did. It never holds arguments or results.
        with span("tool.call", run, {"fullbook.tool": tool_name, "fullbook.actor": actor}) as current:
            try:
                envelope = await self._steps(actor, tool_name, arguments, run, local)
            except ToolDenied as exc:
                current.set_attribute("fullbook.tool.refused_by", exc.rule_id)
                raise
            except ToolCallError as exc:
                current.set_attribute("fullbook.tool.failure", exc.cause)
                raise
            current.set_attribute("fullbook.tool.evidence_items", len(envelope.evidence))
            return envelope

    async def _steps(
        self,
        actor: str,
        tool_name: str,
        arguments: dict[str, Any] | None,
        run: RunContext,
        local: Mapping[str, LocalTool],
    ) -> ToolEnvelope:
        arguments = dict(arguments or {})
        ctx = self.policy_context(run)

        # 1. The run's budget, at the door. An agent's attempt is counted whatever becomes of it:
        #    refused, not valid, failed or run. Only an attempt the budget itself refuses is not counted.
        spent = await self.budget.spend("tool_call", actor, ctx)
        if spent is not None:
            await self._must_allow(spent, actor, tool_name, arguments, run)

        # 2. The kill switch, then the caller's scope. A tool that is not in the catalogue is refused here.
        allowed = await decide(CallTool(agent=actor, tool_name=tool_name), ctx)
        await self._must_allow(allowed, actor, tool_name, arguments, run)
        spec = self._catalogue[tool_name]

        # 3. Values that come from the run. A caller that works on one household cannot name another.
        if spec.binds and not self.scopes.whole_book(actor):
            values = [
                BoundValue(name=name, given=_text(arguments.get(name)), of_run=getattr(run, name))
                for name in spec.binds
            ]
            binding = await decide(BindToRun(agent=actor, tool_name=tool_name, values=values), ctx)
            await self._must_allow(binding, actor, tool_name, arguments, run)
            arguments.update({value.name: value.of_run for value in values})

        # 4. The arguments must fit the tool's argument model. Unknown arguments are refused.
        try:
            parsed = spec.parse_arguments(arguments)
        except ValidationError as exc:
            error = ToolCallError(
                spec.group,
                spec.model_name,
                f"The arguments for {spec.model_name} are not valid: {problems(exc)}",
                cause="invalid_arguments",
            )
            await self._audit_failure(actor, tool_name, run, error, duration_ms=None)
            raise error from exc

        # 5. The guards the spec declares, in order.
        for name in spec.guards:
            guarded = GuardedCall(actor=actor, spec=spec, arguments=parsed, run=run, policy=ctx, plans=self._plans)
            await self._must_allow(await GUARDS[name](guarded), actor, tool_name, arguments, run, arguments_valid=True)

        # 6. to 9. Audit, run, parse, record.
        called = self._call_payload(actor, tool_name, arguments, arguments_valid=True)
        await self._audit.write("tool.called", run, actor, called)
        started = time.perf_counter()
        try:
            envelope = await self._run(actor, spec, parsed, run, local)
            try:
                data = spec.parse_result(envelope.data)
            except ValidationError as exc:
                raise ToolCallError(
                    spec.group,
                    spec.model_name,
                    f"{tool_name} did not return the shape the catalogue declares: {problems(exc)}",
                    cause="bad_result",
                ) from exc
        except ToolCallError as exc:
            await self._audit_failure(actor, tool_name, run, exc, int((time.perf_counter() - started) * 1000))
            raise
        except Exception as exc:
            # A refusal or a fault inside a local tool's own code. The call was
            # recorded as made, so its end is recorded too, and the fault goes on up.
            fault = ToolCallError(spec.group, spec.model_name, f"{type(exc).__name__}: {exc}", cause="client")
            await self._audit_failure(actor, tool_name, run, fault, int((time.perf_counter() - started) * 1000))
            raise
        duration_ms = int((time.perf_counter() - started) * 1000)

        await self._evidence.add(run.run_id, envelope.evidence)
        payload: dict[str, Any] = {"tool": tool_name, "ok": True, "evidence_refs": [e.ref for e in envelope.evidence]}
        if spec.audit_result is not None:
            payload.update(spec.audit_result(data))
        await self._audit.write("tool.result", run, actor, payload, duration_ms=duration_ms)
        return ToolEnvelope(data=data, evidence=envelope.evidence)

    async def _run(
        self, actor: str, spec: ToolSpec, parsed: BaseModel, run: RunContext, local: Mapping[str, LocalTool]
    ) -> ToolEnvelope:
        if not spec.local:
            sent = parsed.model_dump(mode="json", exclude_none=True)
            # The household the call may touch: the one in the arguments, or else the run's own.
            household = _text(sent.get("household_id")) or run.household_id
            caller = Caller(actor=actor, run_id=run.run_id, household_id=household, user_id=run.user_id)
            return await self._connector.call(
                spec.group, spec.model_name, sent, caller=caller, timeout=spec.timeout_seconds, retry=spec.retry_safe
            )
        if spec.name in self._built_in:
            return self._built_in[spec.name](actor, parsed)
        code = local.get(spec.name)
        if code is None:
            raise ToolCallError(
                spec.group,
                spec.model_name,
                f"{spec.name} is a local tool and {actor} was given no code for it here.",
                cause="not_implemented",
            )
        return await code(parsed)

    async def _must_allow(
        self,
        decision: Decision,
        actor: str,
        tool_name: str,
        arguments: dict[str, Any],
        run: RunContext,
        arguments_valid: bool = False,
    ) -> None:
        """Write `tool.denied` and raise if a rule refused. Otherwise do nothing.

        `arguments_valid` says whether the arguments had passed the tool's
        argument model when the rule was asked. Before that they are whatever
        the caller sent.
        """
        if decision.allowed:
            return
        denial = decision.denials[0]
        await self._audit.write(
            "tool.denied",
            run,
            actor,
            {
                **self._call_payload(actor, tool_name, arguments, arguments_valid),
                # The record says whether the tool exists. The caller is not told: see rule R6.
                "in_catalogue": tool_name in self._catalogue,
                "rule_id": denial.rule_id,
                "rule_version": denial.rule_version,
                "rulebook_version": decision.rulebook_version,
                "message": denial.message,
            },
        )
        raise ToolDenied(tool_name, decision)

    def _call_payload(
        self, actor: str, tool_name: str, arguments: dict[str, Any], arguments_valid: bool
    ) -> dict[str, Any]:
        """The tool and its arguments, as an audit row holds them.

        The arguments are kept: the log is the record. A row is marked as
        unchecked model text when the tool's spec says its arguments hold
        sentences a model wrote, and when an agent's arguments were refused
        before they were validated, so they are whatever the model sent. The
        mark stops a screen showing them as checked.
        """
        payload: dict[str, Any] = {"tool": tool_name, "arguments": _for_audit(arguments)}
        spec = self._catalogue.get(tool_name)
        raw = bool(arguments) and not arguments_valid and actor.startswith(AGENT_PREFIX)
        if raw or (spec is not None and spec.unchecked_text):
            payload[UNCHECKED] = True
        return payload

    async def _audit_failure(
        self, actor: str, tool_name: str, run: RunContext, error: ToolCallError, duration_ms: int | None
    ) -> None:
        await self._audit.write(
            "tool.result",
            run,
            actor,
            {"tool": tool_name, "ok": False, "error": error.message, "cause": error.cause},
            duration_ms=duration_ms,
        )


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def tool_infos(catalogue: Catalogue = CATALOGUE) -> list[ToolInfo]:
    """Every catalogue entry, as the Controls screen shows it."""
    return [
        ToolInfo(
            name=spec.name,
            gateway=spec.gateway or "local",
            description=spec.description,
            writes=spec.writes,
            needs_approval_token=APPROVAL_TOKEN in spec.guards,
            local=spec.local,
            effect=spec.effect,
            model_name=spec.model_name,
            binds=list(spec.binds),
            guards=[GUARD_RULES[guard] for guard in spec.guards],
            timeout_seconds=None if spec.local else spec.timeout_seconds,
            retry_safe=spec.retry_safe,
        )
        for spec in catalogue
    ]


def run_limits(rules: RuleBook) -> RunLimits:
    """The kill switch and the run budget in force, read the way the policy reads them for a call."""
    ctx = PolicyContext(run=RunContext(run_id="controls"), rules=rules)
    return RunLimits(
        agent_tools_enabled=ctx.switches.agent_tools_enabled,
        disabled_tools=sorted(ctx.switches.disabled_tools),
        max_tool_calls=budget_limit("tool_call", ctx),
        max_model_calls=budget_limit("model_call", ctx),
    )


def controls_view(rules: RuleBook | None = None) -> ControlsView:
    """Everything the Controls screen shows: rules, scopes, tools, and what no tool can do. All from the catalogue."""
    rules = rules or load_rules()
    return ControlsView(
        rules=rules.infos(),
        agents=SCOPE_TABLE.agent_scopes(),
        tools=tool_infos(),
        absent_capabilities=list(ABSENT_CAPABILITIES),
        limits=run_limits(rules),
    )
