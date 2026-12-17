# Full Book: software architecture, as built

Status: this describes the repository as it stands. Every claim below names the code or the test behind it. Where something is simulated or not done, it says so. Seven controls are set out with their tests at the end of section 1. What is still open is listed in section 9.

Full Book is one use case: overnight, an agent builds a rule-checked financial plan for each affluent customer of a fictional bank that no advisor covers, and a licensed advisor reviews the evidence and approves. All data is generated. Nothing reaches a customer.

Four other documents go deeper and are not repeated here. [../README.md](../README.md) says what each is for and in what order to read them. One note on names: the code calls the service that holds the six MCP servers `gateways`, and this document uses "gateway" for one of those servers.

| Document | Covers |
|---|---|
| [system-architecture.md](system-architecture.md) | The logical system: services, trust zones, identity end to end, the path from one process to services |
| [data-architecture.md](data-architecture.md) | Systems of record, how each domain server is fed (batch and events), the deterministic and predictive models, MCP on top of existing systems |
| [deployment-architecture.md](deployment-architecture.md) | The physical side: where it would run, sizing, phases. A proposal. None of it is deployed |
| [contracts.md](contracts.md) | The exact tools, rules, settings, audit events and API |

## 1. Governing principles, and what is verified

"Verified" means a test in this repository fails if the control is removed, or a command checks it on the running stack. "Partly" says what is missing.

| # | Principle | Enforced by | Verified |
|---|---|---|---|
| 1 | **Runs on one laptop with one command.** No model key is needed to see a seeded queue. | `docker compose up --build`: Postgres, a one-shot migration job, the gateways, the app | Yes. `make smoke` starts the stack and checks health, twelve seeded plans, and the scripted model |
| 2 | **Data is reached only through the gateways.** | Six MCP servers in their own service. The app has no credential for their stores. Every tool call carries a caller token that the server checks. The gateways publish no port on the host | Yes: `gateways/tests/test_caller.py`, `backend/tests/test_transport.py`, and the smoke test calls a server with no token. Partly, in one respect: the token is a shared key, so a gateway knows the app signed it, not which agent did |
| 3 | **Controls are code, not prompts.** | One function, `governance.policy.decide()`, holds the thirteen rules of a versioned file. It is called on every tool call, every proposal, every edit, every approval and every release. Not every control is a rule in it. Three approval checks are plain code with no rule id: whether the plan can be approved at all, whether the approval names the version and drafts that were reviewed, and the note a full review needs. The evidence checks and the choice of lane are plain code too | Yes, for the rules and for the plain-code checks: each has a test. A one-off exercise removed 194 controls one at a time and recorded which tests failed. The suite caught 190 at first. Three got a new test, and one was an unreachable line that was deleted. The exercise is not part of the test suite and was not repeated after later changes |
| 4 | **No tool, no action.** The agent cannot place a trade, move money, send anything to a customer, change a customer record or decline a customer. | The tool catalogue holds every tool the backend can call, and nothing else in the backend keeps a list. Three hand-written lists exist outside it: the web app's labels for the 22 tool names (`web/src/lib/labels.ts`), the gateway tests' list of the 13 gateway tools (`gateways/tests/test_tools.py`), and the tables in contracts.md. None of them is a control. A tool that is in one of them and not in the catalogue cannot be called | Yes: `test_tool_catalogue.py` and the Controls screen. A web test checks that the labels cover the catalogue |
| 5 | **A person approves anything that leaves.** A plan in full review needs the supervisor. | The release step runs every approval check in one ordered function. The lane is worked out again there, on the plan after any edits and from the customer's record as it is then, before rule R8 says who may approve. The approval token is minted only from the stored approval, and both the app and the drafts gateway hold it to the plan version | Partly. The approval logic is verified (`test_agents_plan_graph.py`, `test_approvals.py`, `test_tool_executor.py`, ten evaluation scenarios). Identity is not: the person is named by a header that nothing proves. See section 6 |
| 6 | **Every statement carries evidence, and the check fails closed.** | Code drops a statement with no cited record, with a record the run never read, or with a dollar figure that is not in the record it cites. Then a checker model reads the rest. A statement with no verdict is dropped. A plan that did not pass clean goes to full review. The plan store, the plan screens and the drafts never hold an unchecked statement. The audit trail does: it keeps what the planner wrote, in rows marked `unchecked_model_text` whose titles say "not yet checked". The run screen and the audit trail tag those rows | Partly. Verified for plans (`test_evidence.py`, and the seeded HH-0042 plan shows one dropped statement) and for the marks (`test_every_audit_row_with_a_planner_sentence_is_marked_as_not_yet_checked`, `web/src/lib/events.test.ts`). The code check covers dollar figures only. A plan with no statement at all is marked as passed without the checker model being asked. Ask answers and insights are not checked statement by statement. The mark covers the planner's statements. Other rows can still hold a short string a model sent, such as a search query, an id or a made-up tool name, with no mark. A portfolio is named by an id with a fixed pattern, so a proposal's title cannot carry a model's words (`test_a_portfolio_is_named_by_an_id_so_a_model_cannot_put_its_own_words_in_a_proposal`) |
| 7 | **The one who makes does not check.** | Separate planner and checker roles. `CHECKER_MODEL_NAME` gives the checker a different model. The checker has a tool scope of its own, but it makes no tool call: the check step only asks the model, and shows it the records the planner cited. So that scope separates nothing at run time today | Partly. The setting is tested. No language model has been run, and the scripted checker shares the figure check with the code |
| 8 | **The model does no arithmetic and writes no titles.** | Projections come from a deterministic engine behind a gateway. Titles, headlines and amounts are built in code from records the policy read | Yes: `test_titles_and_the_headline_are_built_in_code_whatever_the_model_writes` |
| 9 | **Everything is recorded and cannot be edited.** | An insert-only audit table: the app's database role has no UPDATE or DELETE on it, and a trigger stops the owner too. The app does not hold the owner credential | Yes: `test_postgres.py`, `test_settings_and_privilege.py`, and the smoke test tries DROP, DELETE and CREATE as the app. Not done: a hash chain, and the demo reset replaces the table |
| 10 | **Typed contracts at every boundary, with one source each.** | Pydantic models. MCP servers publish output schemas, and a conformance test compares them with the catalogue. The web app's types are generated from the API's OpenAPI document | Yes: `test_tool_conformance.py`, `test_openapi_document.py`, `make types-check` in CI |
| 11 | **The layers are a contract, not a habit.** | Four import-linter contracts, a type checker on the domain, governance and tools packages, and a ruff rule set | Yes: `make lint`, CI, and `test_import_contracts.py`, which also breaks a copy on purpose and checks that it is caught. The contracts read import statements. One more test imports the governance package in a fresh interpreter and checks that no database driver and no framework was loaded |
| 12 | **The serving process has the least privilege.** | Migration is a one-shot job with the owner connection. The app has none, and its settings have no default for the owner connection or for the gateways' admin secret. The reset is an admin job, not an endpoint. When `ENVIRONMENT` is set to anything but `dev`, the app, the jobs and the gateways refuse to start on a public default key or password | Partly. The check is verified: `test_settings_and_privilege.py`, `gateways/tests/test_config.py`, the smoke test. But `ENVIRONMENT` defaults to `dev` on both sides, so a deployment that forgets to set it starts on the public defaults. The Postgres superuser password is not checked at all. The Terraform does force a value that is not `dev` |
| 13 | **A run is bounded, and new work can be switched off.** | Rule R10: 60 tool calls and 20 model calls for one household in one run. Every attempt at a tool call counts, whether it then runs, is refused or is not valid. Rule R11: a kill switch for all agent tool calls, and for single tools. The switch is a setting read when the process starts. It takes effect at a restart. It cannot stop a run in flight, and it does not cover the policy's reads or the release code | Yes for both rules: `test_tool_executor.py`, `test_agents_plan_graph.py`. The count is kept in memory in one process. There is no live switch |
| 14 | **Agent work is visible.** | Morning queue, plan review with the record beside each statement, the dropped statements, the Ask panel, the audit trail, the Controls screen | Seen on the screens. The web tests cover the logic behind them. Several components are rendered to a string in a test. No test runs in a browser |

### Seven controls and the test behind each

Seven controls, set out in full. Each has a test that fails without it.

| Control | How the code holds it | Test |
|---|---|---|
| A customer flagged as vulnerable while a plan waits needs the supervisor. Neither the stored lane nor a copy of the flag made when the plan was prepared is trusted | The lane is worked out again at every approval, edits or no edits, from the policy's decisions of that moment and the flag read then (`agents/plan_graph/release.py`, `governance/policy.py: customer_is_vulnerable`). An approval can move a plan into full review and never out of it | `test_a_customer_flagged_vulnerable_while_the_plan_waited_needs_the_supervisor` (no edit, and an allowed edit), `test_a_flag_that_was_lifted_while_the_plan_waited_does_not_move_it_out_of_full_review`, and two evaluation scenarios |
| The planner's statements are in audit rows before the check step, and those rows are marked as not yet checked | The audit trail keeps what the model wrote, because it is the record, and it must never look checked. The rows carry `unchecked_model_text: true` and a title that says "not yet checked" (`governance/audit.py`, `tools/executor.py`, `ToolSpec.unchecked_text`). The run screen and the audit trail show a "Not yet checked" tag, and a second tag when the check later dropped the statement | `test_every_audit_row_with_a_planner_sentence_is_marked_as_not_yet_checked`, `test_a_run_that_fails_at_the_check_step_leaves_only_marked_rows_for_what_the_planner_wrote`, `web/src/lib/events.test.ts` |
| A refused or invalid call uses the run budget. If the budget were charged after the scope, the binding, the validation and the guards, a budget of 3 would not stop 100 refused and invalid calls | The budget is asked first, at the door. It counts attempts (`tools/executor.py`) | `test_a_call_that_is_refused_or_not_valid_still_uses_the_budget`, `test_the_budget_is_asked_before_the_scope_and_before_the_arguments_are_looked_at` |
| A direct call gets the same answer for a tool outside the scope and for a tool that does not exist | Rule R6 gives one refusal for both. The reply to a model repeats the name the model used. The audit row records which it was (`in_catalogue`) | `test_a_tool_outside_scope_and_a_tool_that_does_not_exist_get_the_same_refusal`, `test_a_model_is_told_the_same_for_a_tool_outside_its_scope_and_a_tool_that_does_not_exist` |
| The app-side check of the approval token (R5) holds the token to the plan version | The guard reads the stored plan and passes its version. With no stored plan it refuses (`tools/guards.py`) | `test_a_token_for_an_older_version_of_the_plan_is_refused_by_the_app` |
| The app holds no admin secret, not even the gateways' public dev default | The setting has no default. Only the reset job is given the variable. Outside dev the app refuses to start if it is set (`config.py`) | `test_the_app_holds_no_admin_secret_not_even_the_public_dev_one` |
| Importing the governance package loads no database driver, not even through `stores/__init__.py` | The Postgres names in `fullbook.stores` are loaded on first use | `test_importing_governance_loads_no_database_driver_and_no_framework` |

The rule book is at `2026.12.15-4`. R5 is at version 1.2, and R2, R6, R8, R10 and R11 are at 1.1. The Controls screen shows the version of each rule.

## 2. What runs

```mermaid
flowchart TB
  browser["Advisor's browser<br/>React app"]
  model["Model provider<br/>only when a key is set"]
  subgraph compose["Docker Compose on one laptop"]
    migrate["migrate<br/>one-shot job, owner role"]
    app["app<br/>FastAPI, LangGraph, the built React app<br/>runs as the app role"]
    gw["gateways<br/>six MCP servers over generated data"]
    pg[("Postgres<br/>plans, approvals, audit trail, checkpoints")]
    reset["demo-reset<br/>admin job, only on request"]
    jaeger["jaeger<br/>trace viewer, only on request"]
    migrate -- "creates the tables, then exits" --> pg
    app -- "app role: no DDL, audit insert-only" --> pg
    app -- "MCP over HTTP, caller token on every call" --> gw
    reset -. "owner role, admin secret" .-> pg
    reset -.-> gw
    app -. "OTLP, when set" .-> jaeger
  end
  browser --> app
  app -.-> model
```

| Service | What it runs | Credentials it holds |
|---|---|---|
| `postgres` | One database. The init SQL creates two roles and no table | |
| `migrate` | `python -m fullbook.stores.migrate`, then exits. The app starts only after it has finished | The owner connection, and nothing else |
| `gateways` | Six FastMCP servers, one per domain, each on its own path, over data generated from a seed | The two keys it verifies with, and the admin secret |
| `app` | The API, the four agents in their three graphs, the governance code and the built web app | The app-role connection, the two signing keys, the model key if one is set. No owner connection and no admin secret: Compose passes neither, and the settings have no default for either. The public dev value of the admin secret is still a constant in `config.py`, only so that the reset job can refuse it outside dev |
| `demo-reset` | `python -m fullbook.jobs.reset`. Runs only through `make demo-reset` | The owner connection and the admin secret |
| `jaeger` | A local trace viewer. Runs only with the `traces` profile | |

The cloud path is Terraform in `infra/terraform`. It mirrors this shape, with the migration as its own task definition and its own execution role. It passes `terraform validate` and has never been applied.

## 3. The software layers

The layers are the import contract in `backend/pyproject.toml`. A package may import the ones below it and never the ones above. `make lint` and CI fail on a violation.

```mermaid
flowchart TB
  web["web/  React<br/>types generated from the API's OpenAPI document"]
  api["fullbook.api<br/>routes, identity seam, event stream"]
  jobs["fullbook.jobs<br/>overnight job, demo reset job"]
  agents["fullbook.agents<br/>plan graph, Ask graph, insight graph"]
  model["fullbook.model<br/>model factory, prompts, scripted model"]
  tools["fullbook.tools<br/>THE TOOLING LAYER: catalogue, scopes, guards, executor, transport, discovery"]
  gov["fullbook.governance<br/>policy, approvals, evidence, lane, audit, budget"]
  stores["fullbook.stores<br/>store interfaces, Postgres, memory, schema"]
  base["fullbook.config  |  fullbook.telemetry"]
  domain["fullbook.domain<br/>Pydantic models, no framework"]
  gw["gateways/  six MCP servers<br/>a separate project and service"]
  web --> api --> jobs --> agents --> model --> tools --> gov --> stores --> base --> domain
  tools -- "MCP over HTTP" --> gw
```

| Layer | Holds | Rule that is checked |
|---|---|---|
| `domain` | The models of the API and of what gateways return. Pure text helpers | Imports no framework and no other package of the app |
| `config`, `telemetry` | Settings with the start-up check. Trace spans | Below everything but the domain |
| `stores` | Store interfaces, Postgres and in-memory stores, the one schema file, the migration code | |
| `governance` | `decide()`, the rule book, approvals and the token, evidence checks, the lane, the audit writer, the run budget | Imports no web, agent, model, MCP or database library, and loads none when it is imported. Takes records and scopes through two small protocols |
| `tools` | The tooling layer. See section 4 | Imports nothing from the agents or the API |
| `model` | The model factory, prompts, structured-output schemas, the scripted model | |
| `agents` | Three LangGraph graphs (four agents) and the handlers that turn a model's tool call into an executor call | Only the admin jobs may reach the code that connects as the table owner |
| `jobs` | The overnight job and the demo reset job | |
| `api` | FastAPI routes, the identity seam, the event stream, the OpenAPI writer | |

A type checker (mypy, strict on definitions) runs on `domain`, `governance`, `tools`, `config` and `telemetry`. The agents, the API and the stores are not type checked yet.

### The three graphs

| Graph | Starts when | Does | May not |
|---|---|---|---|
| Plan (`agents/plan_graph/`) | The overnight job, or a person asks for one household | Seven nodes: gather, plan, check, route, draft, await approval, release. Two agents work in it: the planner agent in the plan node and the checker agent in the check node | Release anything without a stored approval. Read any household but its own |
| Ask (`agents/ask_graph.py`) | A person asks a question on any screen | The Ask agent answers with a numbered source for each fact. It starts with eight tools: six data tools and the two discovery tools. It may look up more | Write anything |
| Insight (`agents/insight_graph.py`) | Overnight | The insight agent scans the households with no advisor for signals and writes the insights that explain the queue | Write anything except insights |

LangGraph holds the fixed workflow and the pause for the advisor, with a Postgres checkpointer. The planner's model and tool loop is a hand-written loop inside one node. It is not LangChain's agent with middleware. That is a known limit.

## 4. The tooling layer

The tooling layer is one package, `backend/fullbook/tools`. Its own README follows one call step by step. It holds the one tool list in the backend, and ADR 0007 records why.

**One definition.** A tool is one `ToolSpec` in one catalogue: its name, whether it runs on a gateway or inside the app, what it may change (read, run, write), its argument model, its result model, the values that come from the run, the guards that must pass, its timeout and whether it may be tried again. The schemas a model is bound to are generated from the catalogue. There are 22 tools: 13 on the gateways and 9 inside the app.

**One door.** `ToolExecutor` runs every call, from a model or from code, in a fixed order. A call that fails a step never reaches the next one.

1. Budget (rule R10), at the door. An agent's attempt is counted before anything else is known about it, so a call that is then refused or is not valid has still used one.
2. Kill switch and scope (rules R11 and R6). A tool that is not in the catalogue is refused here, with the same words as a tool outside the caller's scope.
3. Bind. A caller that works on one household has the household and the plan taken from the run (rule R12).
4. Validate the arguments against the tool's model. Unknown arguments are refused.
5. Guards the spec names: the approval token for the stored plan version (R5), no outreach to a customer who opted out (R4), only a checked plan is drafted (R13). A tool that writes cannot be defined without a guard.
6. Audit: `tool.called`. For the four plan-building tools the row is marked as unchecked model text.
7. Run: on a gateway through the transport, or as local code.
8. Parse the result into the tool's result model.
9. Record the evidence for the run, and audit: `tool.result`.

A refusal writes `tool.denied` with the rule. Each call is also one trace span. Inside the budget, a call outside the caller's scope is refused and recorded by R6 whatever its arguments. Once the budget is spent, every further attempt is refused by R10 and the run stops.

**Scopes.** Seven callers, each with a closed list: four agents, the policy's own reader, the release code, and a person using the app reading a screen. Only the release code can write. One of the four agent scopes, the checker's, is never used: the checker makes no tool call. A caller holds a handle made with `as_actor`, and a call takes no actor, so a call site cannot name another one for that call. `as_actor` itself is public. Any code that holds the executor can make a handle for any name, `system:release` included, and the node class that runs the planner loop inherits the release handle. What keeps each name where it belongs is a test that reads the source, not the type. The name alone grants nothing: the scope table, the guards (R5, R13) and the gateway's own check still apply to that handle.

**The transport.** One long-lived MCP client for each gateway, a timeout from the spec, one second try only for a tool marked safe and only when the gateway did not answer. Every call carries a caller token, signed by the app and good for one minute, that names the actor, the run, the household, the person and the one tool it is for. Each server checks it before the tool runs and logs the caller.

**Discovery, scoped on purpose.** A "discovery" tool, one that lets a model find tools, can be too wide. It is not, if it is narrow. `find_tools` and `describe_tool` are two local read tools in the Ask agent's scope only. They list only read tools inside the caller's own scope, and `describe_tool` gives the same answer for a write tool, a tool outside the scope and a tool that does not exist. A direct call is treated the same way: rule R6 gives one refusal for a tool outside the scope and for a tool that does not exist, and the reply to a model repeats the name the model used. One exception: a tool an operator has named in `DISABLED_TOOLS` is refused by rule R11, which says it is switched off. Finding a tool grants nothing: step 2 checks the scope on every call. The planner has no discovery, because its workflow is fixed. The Ask panel shows when the agent looked a tool up. See ADR 0009.

**Connecting an MCP server on top of an existing system.** A gateway can be given its own address (`GATEWAY_URLS`), and only the tools written into the catalogue can be called, whatever else a server offers. This is half built. The transport still expects this app's result shape (`{data, evidence}`) and sends this app's caller token. A third-party server needs a small result adapter and real credentials for that server. Neither exists. The design for it is in [system-architecture.md](system-architecture.md) section 7 and [data-architecture.md](data-architecture.md) section 7.

**Not added, and why.** There is no SQL tool, no web tool and no code sandbox. No agent needs them, the six domain servers are the safer form of a data tool, and having no web access keeps the agent away from the mix of private data, untrusted content and an outbound channel. Each would be one more server behind the same door with its own policy action.

## 5. The plan run and the approval

```
gather -> plan -> check -> route -> draft -> await_approval -> release
```

| Node | What it does |
|---|---|
| gather | Code reads the household's records and builds the balance sheet |
| plan | The planner model works in a tool loop. The policy judges every proposal and a refusal returns the rule, so the model plans again |
| check | Code drops unsupported statements. Then the checker model reads the rest. Statements travel in the graph state until this step, so the plan store, the plan screens and the drafts never hold an unchecked statement, even if a run fails. The audit trail holds them from the plan step on, because it is the record of what the model wrote. Those rows are marked as unchecked, and the run screen and the audit trail show a "Not yet checked" tag on each, and a second tag once the check has dropped the statement |
| route | Code chooses the lane: Fast lane, Full review, Data request or On hold |
| draft | The plan document and the meeting invitation are saved as drafts |
| await_approval | The graph stops until a person decides |
| release | Every approval check, in order, then the release |

The approval checks run in one function and nothing is saved until all pass:

1. Can this plan be approved at all?
2. Is the approval for the plan version and the drafts that were on screen?
3. The policy again, on every recommendation, with the edits applied and the records read now. A refusal stops the approval.
4. May the customer still be contacted?
5. Apply the edits in memory and work out the lane again, with or without edits. It uses the rule results stored on the plan, the rule results of step 3, the checker's result, and the vulnerable-customer flag read from the customer record at that moment. An approval can move a plan into full review and never out of it.
6. Rule R8: may this person approve a plan in this lane?
7. Full review needs a note.

Steps 1, 2 and 7 are plain code with no rule id. Steps 3, 4 and 6 are rules in `decide()`.

So a customer flagged as vulnerable while the plan waited is refused to the advisor by R8, and the supervisor may approve with a note. A refused approval saves nothing. That includes the new lane: the queue shows the plan in its old lane until a supervisor approves it. For that case the approve dialog lets a note be typed on a plan it shows in the fast lane. The rule results stored on a line nobody edited are left as they were written. Only the lane uses the fresh ones.

Then the approval is stored, the token is minted from the stored approval, the app checks the token against the stored plan version, and the drafts gateway checks it again on its side.

The thirteen rules, their numbers and what each applies to are in [contracts.md](contracts.md) section 4 and on the Controls screen.

## 6. Identity, as it is

Identity is simulated. There are two seeded users. The browser names one in the `X-User` header and nothing proves it. A missing header is the advisor. An unknown value is refused with 401.

What is real is the seam. One function, `api/deps.py: current_user`, is the only place a request becomes a person. Everything behind it already uses that person: the role rule R8 checks, the approver on the approval, the claims in the approval token, the caller token on a tool call, and `user_id` on every audit row. A production build replaces that one function with a check of a signed token from the organisation's sign-on. See ADR 0008.

Agent identities are names in a scope table inside one process. The gateways cannot tell one agent from another, and they accept any actor name the app signs for a read. A per-agent identity is production work.

## 7. Repository layout

```
compose.yaml             the stack: postgres, migrate, gateways, app; demo-reset and jaeger on request
compose.debug.yaml       opens the gateways' port on 127.0.0.1, for debugging only
Makefile                 up, smoke, traces, demo-reset, test, eval, lint, types, lock, tf-validate
.env.example             every setting, with the default Compose uses
infra/ci/ci.yml          a CI workflow, not switched on: tests, evaluations, lint, types, smoke, terraform
backend/
  pyproject.toml         pinned dependencies, ruff rules, import contracts, mypy settings
  constraints.txt        every package pinned, direct and indirect (make lock)
  Dockerfile             the app image: the React build, then the Python runtime
  fullbook/
    config.py            settings, secret types, the start-up check
    telemetry.py         trace spans, exported only when an endpoint is set
    domain/              models.py, gateway_types.py, runtime.py, text.py, errors.py
    stores/              protocols.py, postgres.py, memory.py, migrate.py, sql/schema.sql
    governance/          policy.py, rules/rules.yaml, approvals.py, evidence.py, lane.py, audit.py, budget.py
    tools/               spec.py, arguments.py, results.py, catalogue.py, scopes.py, guards.py,
                         executor.py, transport.py, discovery.py, README.md
    model/               factory.py, prompts.py, schemas.py, usage.py
      scripted/          chat_model.py, conversation.py, planner.py, checker.py, insight.py, ask.py
    agents/              ask_graph.py, insight_graph.py, tools.py, records.py, book.py,
                         documents.py, runtime.py, service.py
      plan_graph/        state.py, steps.py, nodes.py, release.py, graph.py, runner.py
    jobs/                overnight.py, reset.py
    api/                 main.py, deps.py, errors.py, events.py, static.py, openapi.py, routers/
  tests/
gateways/
  pyproject.toml  constraints.txt  Dockerfile
  fullbook_gateways/     app.py, servers.py, caller.py, tokens.py, config.py, shapes.py, storage.py, text.py
    domains/             common.py, banking.py, profile.py, planning.py, products.py, scoring.py, drafts.py
    calc/                cashflow.py, projection.py, scorecard.py
    synth/               the seeded data generator and the six fixed households
  tests/
web/
  src/api/               openapi.json and generated.ts (generated), types.ts, client.ts, hooks.ts
  src/mock/              the in-browser mock; controls.json is generated
  src/features/          queue, review, run, insights, household, audit, controls, ask, shell
  src/lib/  src/brand/
evals/                   scenarios.yaml, run.py, report.md
infra/
  postgres/init/         roles and database only
  terraform/             the cloud path: validated, never applied
  scripts/               smoke.sh, traces.sh
docs/                    README.md (the index), walkthrough.md, solution-design.md,
                         configuration.md, testing.md, architecture/, adr/, images/
```

## 8. Tests and checks

| Check | Command | What it holds |
|---|---|---|
| Gateways tests | `make test-gateways` | 156 tests: the data, the tools, the caller check, the token, a real HTTP round trip, the start-up check |
| Backend tests | `make test-backend` | 475 tests, against a throwaway Postgres: policy, approvals, evidence, the executor, conformance with the real servers, the graphs, the API, privilege, settings, traces, import contracts, generated files |
| Web tests | `make test-web` | 134 tests: labels, formats, the review logic, the mock told as the contract's story, and components rendered to a string: the audit row and the run event with their tags for unchecked model text, the approve dialog, the reject dialog, the released plan and the audit filters |
| Evaluations | `make eval` | 17 scenarios with known answers. A failing scenario fails the command |
| Lint | `make lint` | Ruff (E, F, I, B, UP, SIM, RUF) and format on both Python projects, four import contracts, mypy, TypeScript, ESLint, generated files current |
| Smoke | `make smoke` | The real stack: health, the migration job, twelve seeded plans, no owner credential in the app, the app role cannot drop a table, the gateways refuse a stranger |
| Traces | `make traces` | The stack with a trace viewer, and a check that spans arrive |
| Terraform | `make tf-validate` | Format and validate, through the Terraform Docker image |

The three test suites hold 765 tests in all. The CI workflow in `infra/ci/ci.yml` lists all of these checks but `make traces`. It is not switched on in this repository and has never run on GitHub. The counts above are from `make test` and `make eval`. [../testing.md](../testing.md) gives what each check needs and how long it takes. The Postgres tests are skipped, not failed, when no test database is given, so run them through `make test`.

## 9. What is simulated, and what is not done

Simulated:

- **Identity.** A header, two seeded users, no sign-on.
- **The demo's bank.** Every household, account and transaction is generated from a seed.
- **The model, by default.** A scripted model that drives the same loops through the same tools and rules. No language model has been run against this build.
- **Caller identity to the gateways.** A shared-key token.
- **The scorecard.** A transparent scorecard stands in for a deployed predictive model.

Not done. Every item below is open.

The larger pieces:

- Sign-on, per-agent identity, an MCP gateway product in front of the servers, an asymmetric key for the approval token.
- A content hash in the approval. The approver names the version and the drafts, not a hash of the text. With edits, the edited document is drafted and released in one step.
- Handling of prompt injection and of personal data before a model call.
- A code check for dates, names and percentages in a statement.
- A statement-level check of Ask answers and insights.
- A shared store for the run budget, a rate limit, and a limit on the size of what a tool returns to a model.
- A hash chain on the audit table, and an audit row for reading the audit trail.
- Migration history. There is one schema file that is safe to run again.
- A result adapter and credentials for a third-party MCP server.
- Type checking of the agents, the API and the stores.
- An applied Terraform.
- Traces from the gateways, and a trace context passed to them.

Approval and policy:

- A refused approval does not save the lane it worked out. A plan that now needs a full review stays in the fast lane on the queue until a supervisor approves it.
- No nonce in the approval token, and no check that the approver opened the plan (`review.opened`). The review time and the list of records opened are reported by the browser.
- The drafts gateway does not require `approval_id` or `approver_role` in a token. It accepts any token signed with the shared key that names the draft, the plan and the version.
- The test that the app mints tokens in one place is a search of the source text. Another spelling of the signing call would pass it.
- The policy writes no decision row of its own. There is no decision id and no hash of the rule book. An allowed tool call leaves `tool.called` with no rule book version.
- Three approval checks are plain code with no rule id (section 5). Two numbers they use are constants in the code, not in the rule book: the length of the full-review note (8) and the number of refusals that mean full review (2).
- One import inside a function in `governance/policy.py`, to avoid a cycle inside the package.
- The evaluations have no scenario for a silent checker or for injected text. Nothing ties a model name to a passed evaluation before a live run.

Model text:

- An audit row written by an older copy of the code, from before rows were marked, carries no mark. The seeded rows of a stack that has not been reset since then are such rows. The web app tags findings and questions by their kind all the same. It does not tag an old tool row.
- The checker model's reason for dropping a statement is shown as the model wrote it. So are an insight's headline and the Ask answer.
- The checker makes no tool call, and it sees only the records the planner cited.
- The evidence registry is kept for each run, not for each caller. The check accepts any record the run read, the policy's reads included.
- What was sent to a model and what it replied is not recorded. `model.called` holds tool names and token counts only.
- The structured-output branch for a live Anthropic model is run by no test.

Runs and the tooling layer:

- The kill switch is not a live switch (principle 13).
- The budget counter is kept for a run and a household. A run over the whole book has 60 for each household. Reads with no person share one run id, and its counters are never cleared.
- Nothing forbids agent code from calling a connector directly. It does not happen today, and no test or import contract would fail if it did.
- No timeout of the app's own on opening an MCP connection. The library's defaults apply: 30 seconds to connect and 300 to read. Other calls to that gateway wait behind it.
- The number of tries is not written to the `tool.result` row. No graph node has a retry or a timeout policy.
- The overnight job plans one household after another. One failed household or one unreadable insight fails the whole insight scan.
- The catalogue is compared with the servers in a test, not at start-up.
- An audit event is written "once" by reading the run's events and then writing, under a lock inside one process. There is no unique key in the table. The build assumes one app process.
- A projection that fails is left out of the plan. The only trace is the failed `tool.result` row.
- When the Ask agent lists the queue, the read of the book behind it is filed under the shared run id `screen-reads`, not under the question's own run. Screen reads are kept in memory, so only a person's first view of a record is logged.
- `tests/planner_loop.py` is a second copy of the planner loop, for tests.

Gateways:

- `list_tools` needs no caller token. A caller token can be used again inside its 60 seconds. The gateway's record of a caller is a line in its console log. Host and origin checking is switched off in the gateways app.
- The shapes of what the gateways return are written twice, in `gateways/fullbook_gateways/shapes.py` and `backend/fullbook/domain/gateway_types.py`, and the approval token is implemented on both sides. A conformance test keeps them equal (ADR 0010). The web mock's policy is a hand copy too.

The audit table:

- The store accepts a time given by the caller. The actor is free text. A person's read of a plan, an insight or the evidence through the API leaves no audit row.

Settings and secrets:

- `ENVIRONMENT` defaults to `dev` (principle 12). No minimum length is checked for a key. The Postgres superuser password and the two role passwords in the init SQL are laptop values that nothing checks.
- In dev the app starts without complaint if it is handed the owner connection or the admin secret. Outside dev it refuses.
- Two settings are read outside the settings class: the folder of the built web app, and the model key that says whether live runs are possible. The gateways read their environment with their own small module.

Code, tests and packaging:

- The API reaches the stores and the graphs through the agents' runtime object. There is no narrower interface between them.
- The type checker does not cover the model and jobs packages either. The gateways project has no type checker and no import contracts.
- The domain models are permissive: none forbids unknown fields, money is a float, an audit event's kind is a plain string, and an edit's old and new values have no type.
- No test with a live or recorded model, no browser test, no test with two app processes, no property tests, and no coverage measure. The Postgres tests are skipped when no test database is given.
- The constraints files pin versions without hashes. The app image uses an editable install. Base images are named by tag. The containers have no memory limit, restart policy, read-only file system or dropped capabilities. CORS for the Vite dev server is always on.
- In the Terraform, the task that creates the two database roles is not written, nothing runs the migration before the app, the shared execution role can read the gateways' admin secret, and the gateways keep `POST /admin/reset`.
- Names and file sizes: `domain/runtime.py` and `agents/runtime.py` share a name, `domain/models.py` mixes entities with API shapes, and the scripted model picks its role from the first line of the prompt.
- No ADR for plans stored as whole documents, for money as a float, or for one SQLite file for each gateway.
- Repository hygiene: no licence, owners file or pre-commit configuration.

## 10. Production path

The same two images run on any container platform with a managed Postgres. The order that matters:

1. The organisation's sign-on in place of `current_user`, and a per-agent identity on the hop to the MCP servers.
2. An MCP gateway in front of the servers as a second enforcement point, with the scopes held there too.
3. Each domain server put on top of the system it stands for, fed as [data-architecture.md](data-architecture.md) describes.
4. The scorecard replaced by a deployed predictive model, with the deterministic rules unchanged.
5. The planner and Ask loops moved to LangChain's agent with middleware, keeping the explicit graph and the approval pause.
6. Traces and the audit trail sent to the organisation's own monitoring.

The decisions behind all of this are in [../adr/](../adr/).
