# The tooling layer

This folder holds every tool the app can use and the one door every tool call
goes through. If you want to know what an agent can do, read `catalogue.py`.
If you want to know what happens when it does it, read `executor.py`.

| File | What it holds |
|---|---|
| `spec.py` | `ToolSpec`, the one definition of a tool, and `Catalogue` |
| `arguments.py` | the argument model of every tool |
| `results.py` | result models of the local tools (gateway results are in `domain/gateway_types.py`) |
| `catalogue.py` | `CATALOGUE`: 13 gateway tools and 9 local tools. There is no other list in the backend. |
| `scopes.py` | which catalogue tools each caller may use, and which a model is bound to |
| `guards.py` | the rules a tool declares on its spec, run before the tool |
| `executor.py` | `ToolExecutor`, the one path for every call, and the Controls view |
| `transport.py` | how a call reaches an MCP server: long-lived clients, caller token, timeout, retry |
| `discovery.py` | `find_tools` and `describe_tool` |

## Two kinds of tool

- A **gateway tool** runs on one of the six MCP servers in the `gateways/`
  service. The code calls each of those servers a gateway. The part of the
  tool's name before the dot is the server: `banking.get_accounts`.
- A **local tool** is code inside the app: the planner's four plan-building
  tools (`plan.*`), three reads of the app's own stores (`book.*`), and the two
  discovery tools (`catalogue.*`).

Both kinds are in the same catalogue and take the same path. A local tool gets
the same scope check, the same validation and the same audit rows as a gateway
tool.

## The path of one tool call

The planner model, working on household HH-0007, calls `project_plan` with
`{"invest_amount": 105000, "portfolio_id": "MP-BAL"}`.

1. **The model was bound to it.** The plan step bound the model to
   `ScopeTable.model_tools("agent:planner")`. That list is generated from the
   catalogue. The planner works on one household, so the schema it was given
   has no `household_id`: the model cannot name another household.
2. **The agent layer looks the name up.** `agents/tools.py: call_for_model`
   finds the spec `planning.project_plan` in the catalogue and calls the
   planner's handle: `tools.call("planning.project_plan", args, run)`. The
   handle was made once with `executor.as_actor("agent:planner")`. A call
   takes no actor, so a call site cannot name another one for that call.
   `as_actor` itself is public: any code that holds the executor can make a
   handle for any name. The name grants nothing. The scope table and the
   guards decide, and a test that reads the source checks where each name is
   used.
3. **Budget, at the door.** `ToolExecutor._steps` first asks the run's
   budget for one more tool call (rule R10). It counts attempts, not
   successes: this call uses one whether it is then refused, is not valid,
   fails or runs. A run that has used its budget is refused and stops. Only
   calls by agents are counted.
4. **Kill switch and scope.** The executor asks the policy
   (`decide(CallTool)`). Rule R11 refuses if tools are switched off. Rule R6
   refuses if the tool is not in the catalogue or not in the caller's scope.
   The caller gets the same refusal for both, so guessing names does not map
   the catalogue. The audit row says which it was (`in_catalogue`).
5. **Bind.** The spec says `binds=("household_id",)`. The planner's scope is
   one household, so the executor takes the household from the run. If the
   caller had named another one, rule R12 refuses.
6. **Validate.** The arguments are parsed with the spec's argument model.
   Unknown arguments, missing ones and values out of bounds fail here. Nothing
   is sent.
7. **Guards.** The executor runs the guards the spec names, in order. This
   tool has none. `drafts.release_draft` names `approval_token` (rule R5),
   `drafts.create_meeting_invite_draft` names `no_outreach_if_opted_out` (R4),
   and both draft tools name `checked_plan` (R13). A tool that writes must
   name at least one guard, or its spec cannot be built. The R5 guard reads
   the stored plan and holds the token to its version.
8. **Audit.** `tool.called` is written, with the arguments. Secrets and long
   documents are not copied into the audit trail. When the spec says the
   arguments hold statements a model wrote (`unchecked_text`, the four
   `plan.*` tools),
   the row is marked `unchecked_model_text` and its title says "not yet
   checked".
9. **Run.** The transport signs a caller token (actor, run, household, tool,
   one minute) and sends the call over the long-lived MCP client for the
   `planning` gateway, with the spec's timeout. The gateway checks the caller
   token itself, logs the caller, and runs the tool. A tool marked safe to
   retry is tried once more if the gateway could not be reached or timed out.
10. **Parse.** The result must fit the spec's result model, here `Projection`.
    The caller gets a typed object, not a dictionary.
11. **Evidence and audit.** Every evidence item the tool returned is recorded
    for the run, so a statement may cite it. `tool.result` is written with the
    duration and the evidence refs.
12. **Back to the model.** `call_for_model` turns the result into the text of
    a tool message. A refusal or a failure goes back to the model as an error,
    and the run carries on. A refusal by the budget or the kill switch ends
    the run instead.

A refusal at steps 3, 4, 5 or 7 writes `tool.denied` with the rule id and
raises `ToolDenied`. A failure at step 6, 9 or 10 writes `tool.result` with
`ok: false` and a `cause`, and raises `ToolCallError`.

The budget is asked before the scope on purpose. If it were asked after the
guards, a refused or invalid call would cost nothing, and a model could make
them without limit. Inside the budget, a call outside the caller's scope is still
refused and recorded by rule R6, whatever its arguments. Once the budget is
spent, every further attempt is refused by rule R10 and the run stops.

## Discovery

The Ask agent is bound to six core tools and the two discovery tools. When a
question needs something else, it calls `find_tools`, and the tool it finds is
bound on its next turn. So it starts with eight tools. Discovery lists only
read tools inside the caller's own scope. It grants nothing: step 4 checks the
scope on every call, found or not. `describe_tool` gives one answer for a tool
that writes, a tool outside the scope and a tool that does not exist, and so
does a direct call to any of them. The planner has no discovery tools, because
its workflow is fixed.

## How to add a tool

1. Add its argument model to `arguments.py`.
2. Add a `ToolSpec` to `catalogue.py`. If it writes, name a guard.
3. Name it in a scope in `scopes.py`.
4. For a gateway tool, `tests/test_tool_conformance.py` will compare the spec
   with what the server lists. For a local tool, pass its code to
   `executor.as_actor(actor, local={...})`.

## How to add a gateway, or attach an MCP server that already exists

1. Give it a name and, if it is not at `{GATEWAYS_URL}/{name}/mcp`, an address
   in the `GATEWAY_URLS` setting.
2. Add specs for the tools you want to use, with the group set to that name.
   Only the tools in the catalogue can be called, whatever else the server has.
3. Name them in a scope.

What is not built: the transport expects every gateway tool to return
`{data, evidence}` and to accept this app's caller token. A third-party server
would need a small adapter that wraps its results in that shape, and real
credentials for that server in place of the caller token. Neither exists yet.

## What is simulated

- The caller token is a shared-key scheme. The gateway can tell the app
  signed it, not which agent inside the app made the call. See `transport.py`.
- The run budget is counted in memory, in one process.
- The kill switch is a setting read when the process starts. Changing it
  takes a restart. It is not a live switch.
- Discovery is a word match over names and descriptions. There is no
  embedding search.
