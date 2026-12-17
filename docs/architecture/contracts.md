# Full Book: build contracts

The contracts every part of the build is written against. This is a reference: names, ports, settings, tools, rules, audit events and the API. For the design, read [architecture.md](architecture.md) first. A note on names: the code calls the service that holds the six MCP servers `gateways`, and this document uses "gateway" for one of those servers.

The source of truth is the code. Types are in
`backend/fullbook/domain/gateway_types.py` (what gateways return) and
`backend/fullbook/domain/models.py` (the app's model and API shapes). If this
file and those two disagree, the Python files win.

The web app's types are not written by hand. `make types` writes the API's
OpenAPI document to `web/src/api/openapi.json` and generates
`web/src/api/generated.ts` from it, and `web/src/api/types.ts` only gives those
types names. `make types-check` and a backend test fail when a checked-in copy
is out of date. See ADR 0010.

## 1. Names, ports, settings

| Thing | Value |
|---|---|
| Product | Full Book |
| Fictional bank | Harbourline Bank (all data is generated) |
| Seeded users | `advisor-1` Maya Okafor, Senior Financial Advisor (role `advisor`); `supervisor-1` Daniel Reyes, Supervising Principal (role `supervisor`). There is no sign-in. Identity is simulated: the browser names the user in a header and nothing proves it |
| App service | `app`, port 8000: API under `/api`, built React app at `/`. Runs as the database role `fullbook_app` and holds no owner credential |
| Migration job | `migrate`, a one-shot Compose service. It runs `python -m fullbook.stores.migrate` before the app starts, and is the only service in a normal start that is given `ADMIN_DATABASE_URL` |
| Demo reset job | `demo-reset`, a one-shot Compose service in the `admin` profile. `make demo-reset` stops the app, runs it, and starts the app again. There is no reset endpoint on the app |
| Trace viewer | `jaeger`, in the `traces` profile, on port 16686. `make traces` starts it and checks that traces arrive |
| Gateways service | `gateways`, port 8100 inside Compose, not published to the host: one MCP server per domain at `/<domain>/mcp` (streamable HTTP, stateless), plus `GET /health` and `POST /admin/reset` (needs the `X-Admin-Secret` header). `compose.debug.yaml` publishes the port on 127.0.0.1 for debugging |
| Postgres | `postgres`, port 5432 inside Compose, published on 5433 |
| Web dev server | Vite on 5173, proxying `/api` to 8000 |

Environment variables. All have working defaults but the two admin credentials, `ADMIN_DATABASE_URL` and `GATEWAYS_ADMIN_SECRET`, which have none in the app's settings:

| Variable | Default | Used by |
|---|---|---|
| `ENVIRONMENT` | `dev` | all. `dev` is a laptop and accepts the public default keys and passwords. With `test`, `staging` or `prod` the app, the gateways and the jobs refuse to start until every key and password they use has been changed. The default is `dev`, so a deployment that leaves the variable out starts on the public defaults. The Postgres superuser password is not part of the check |
| `AS_OF_DATE` | `2026-12-15` | both. "Today" for every date calculation, so the demo is repeatable |
| `SEED` | `20261215` | gateways. Seed for generated data |
| `GATEWAYS_URL` | `http://gateways:8100` | app |
| `DATABASE_URL` | `postgresql://fullbook_app:fullbook_app@postgres:5432/fullbook` | app, and the demo reset job for seeding |
| `ADMIN_DATABASE_URL` | none in the app's settings. Compose gives the two jobs `postgresql://fullbook_owner:fullbook_owner@postgres:5432/fullbook` | the `migrate` job and the `demo-reset` job only. The app container does not receive it. Outside dev the app refuses to start if it is set |
| `MODEL_PROVIDER` | `scripted` | app. `scripted` needs no key; `anthropic` (or any LangChain provider) needs its key |
| `MODEL_NAME` | `claude-sonnet-5-5` | app, when the provider is not scripted |
| `CHECKER_MODEL_NAME` | empty | app. A separate model for the checker, so the model that checks a plan is not the one that wrote it. Empty means the checker uses `MODEL_NAME`. A run forced to the scripted model uses the scripted checker |
| `CHECKER_MODEL_PROVIDER` | empty | app. The provider for `CHECKER_MODEL_NAME`. Empty means `MODEL_PROVIDER` |
| `ANTHROPIC_API_KEY` | empty | app |
| `MODEL_TIMEOUT_SECONDS` | `120` | app. How long one language model call may take |
| `MODEL_MAX_RETRIES` | `2` | app. How many times the model client tries a failed call again |
| `APPROVAL_SIGNING_KEY` | `dev-only-change-me` | app signs approval tokens, drafts gateway verifies them |
| `CALLER_SIGNING_KEY` | `dev-only-caller-key` | app signs a caller token for every tool call, every gateway verifies it. Not the approval key. A public default, for a laptop only |
| `CALLER_TOKEN_LIFETIME_SECONDS` | `60` | app. How long a caller token lasts |
| `GATEWAYS_ADMIN_SECRET` | none in the app's settings. The gateways fall back to `dev-only-admin-secret`, and Compose gives the gateways and the reset job that same value | the demo reset job sends it, the gateways require it on `POST /admin/reset`. The app container does not receive it, so the app process holds no admin secret. Outside dev the app refuses to start if it is set, and the reset job refuses the public value |
| `GATEWAY_URLS` | `{}` | app. JSON map of gateway name to MCP address, for a gateway that is not at `{GATEWAYS_URL}/{name}/mcp` |
| `AGENT_TOOLS_ENABLED` | `true` | app. The kill switch (rule R11). `false` refuses every tool call by an agent. Read when the process starts, like every setting: a change takes a restart, and does not stop a run in flight |
| `DISABLED_TOOLS` | empty | app. Comma-separated catalogue names that nobody may call (rule R11). Read when the process starts |
| `RUN_MAX_TOOL_CALLS` | `0` | app. Lowers the run budget of rule R10. `0` means the rule book's number (60). It cannot raise it. The budget counts attempts, refused and invalid calls included |
| `RUN_MAX_MODEL_CALLS` | `0` | app. The same for model calls (20) |
| `AUTO_SEED` | `1` | app. On start, if no plans exist, run the overnight job with the scripted model |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty | app and jobs. An OTLP over HTTP address, for example `http://jaeger:4318`. Empty means no trace is exported. See "Traces" below |

Every setting above is passed through in `compose.yaml` and listed in `.env.example`. Keys, passwords and
connection strings are secret types in `backend/fullbook/config.py`, so printing the settings never shows
one. `check_settings()` runs first in every entry point (the app, the overnight job, the migration job and
the reset job) and the gateways have the same check in `gateways/fullbook_gateways/config.py`.

### Traces

When `OTEL_EXPORTER_OTLP_ENDPOINT` is set, the app exports OpenTelemetry spans over OTLP on HTTP
(`backend/fullbook/telemetry.py`):

| Span | One for each |
|---|---|
| `plan.run`, `plan.decide`, `ask.run`, `insight.scan` | run of a graph. A plan's decision is a second trace, linked to the first by `fullbook.run_id` |
| `node <graph>.<name>` | pass through a graph node, for example `node plan.check` |
| `tool.call` | tool call that reached the executor, made or refused. Carries the tool, the actor, and the rule or the cause when it did not run |
| `model.call` | model call. Carries the role, the model name and the token counts |

A span carries ids, names and counts only. Tool arguments, tool results, prompts, model replies and
exception messages are never put on a span. The gateways service is not instrumented, and no trace context
is sent to it.

## 2. Tools

Every tool the app can use is one `ToolSpec` in the catalogue, `backend/fullbook/tools/catalogue.py`:
13 gateway tools and 9 local tools. The schemas a model is bound to, the scope check, the executor
and the Controls screen all read that one list. `backend/fullbook/tools/README.md` follows one call
from the model to the audit trail.

### Gateway tools

Every tool returns `{"data": ..., "evidence": [Evidence, ...]}`. Evidence refs are
stable strings a plan can cite. Unknown ids return an MCP tool error. Each server tool has a typed
return (`Envelope[AccountsData]` and so on), so it publishes an output schema. The backend's
conformance test (`backend/tests/test_tool_conformance.py`) builds the real servers and compares
their tool names, argument schemas with defaults and bounds, read-only hints and output schemas
with the catalogue.

| Tool | Arguments | `data` | Evidence refs returned |
|---|---|---|---|
| `banking.get_accounts` | `household_id` | `AccountsData` | `banking:account:<account_id>` per account; `banking:totals:<hh>:liquid_cash`, `:deposits`, `:investments_at_bank`, `:liabilities` |
| `banking.get_cash_flow_summary` | `household_id`, `months=24` | `CashFlowSummary` | `banking:cashflow:<hh>:income`, `:spending`, `:surplus`, `:held_away`; `banking:external_flow:<hh>:<slug of counterparty>` per flow |
| `banking.list_transactions` | `household_id`, `counterparty=None`, `category=None`, `limit=20` | `list[Transaction]`, newest first | `banking:transaction:<transaction_id>` |
| `profile.list_book` | `covered=None` | `list[HouseholdSummary]` | none |
| `profile.get_profile` | `household_id` | `Profile` | `profile:kyc:<hh>`, `profile:risk:<hh>`, `profile:consent:<hh>`, `profile:goal:<goal_id>`, `profile:commitment:<commitment_id>`, `profile:life_event:<event_id>`, `profile:household:<hh>` |
| `planning.project_plan` | `household_id`, `invest_amount`, `portfolio_id=None`, `monthly_contribution=0`, `years=20` | `Projection` | `planning:projection:<projection_id>`; `planning:goal:<projection_id>:<goal_id>` |
| `products.list_portfolios` | none | `list[Portfolio]` (includes one that is off the shelf) | `products:portfolio:<portfolio_id>` |
| `products.get_portfolio` | `portfolio_id` | `Portfolio` | `products:portfolio:<portfolio_id>` |
| `scoring.score_household` | `household_id` | `Score` | `scoring:score:<hh>` |
| `drafts.create_plan_draft` | `plan_id`, `version`, `title`, `body_markdown`, `idempotency_key` | `Draft` | `drafts:draft:<draft_id>` |
| `drafts.create_meeting_invite_draft` | `plan_id`, `version`, `household_id`, `body_markdown`, `idempotency_key` | `Draft` | `drafts:draft:<draft_id>` |
| `drafts.release_draft` | `draft_id`, `approval_token=None` | `Draft` with status `released` | `drafts:draft:<draft_id>` |
| `drafts.get_draft` | `draft_id` | `Draft` | `drafts:draft:<draft_id>` |

Rules for the gateways:

- Tool names inside each server have no prefix (`get_accounts`); the backend adds the domain.
- The same `idempotency_key` returns the same draft and never creates a second one.
- `release_draft` verifies the approval token itself and refuses without a valid one, so a release is impossible even if the app's own check were skipped. Releasing an already released draft returns it unchanged.
- There is no tool to place a trade, move money, send anything to a customer, or change a customer record.
- The planning engine is deterministic: the same inputs and `SEED` give the same projection and the same `projection_id`.
- `scoring` is a transparent scorecard. It stands in for a deployed predictive model.
- Bounds, the same on both sides: `months` 1 to 24, `limit` 1 to 200, `years` 1 to 40, `invest_amount` and `monthly_contribution` at least 0, `version` at least 1. `approval_token` is optional in the schema so that a release without one is refused in words, by rule R5 in the app and by the drafts server itself.
- Every tool call must carry a caller token (below). A call without a valid one is refused by the server, whether it comes over HTTP or from a client in the same process, and the refusal is logged. The caller of every call is logged.
- A tool that writes may be called only by `system:release`. The drafts server checks this itself, from the caller token.

### Caller token

`base64url(json) + "." + base64url(hmac_sha256(json, CALLER_SIGNING_KEY))`, sent in the MCP request's
`_meta` block under `fullbook/caller`. The JSON is `{"actor", "run_id", "household_id", "user_id", "tool", "exp"}`.
`tool` is the one tool the token is for (`banking.get_accounts`), `household_id` is the one household
the call may touch: the one in the arguments, or else the household of the run (null when there is neither), `exp` is a Unix time 60 seconds after signing.
The server checks the signature, the expiry, that the token is for the tool being called, that a
`household_id` argument equals the token's, and that a write is made by `system:release`.
Honest limit: this is a shared-key scheme. The gateway can tell that the app signed the token. It
cannot tell which agent inside the app made the call. Production would use an identity for each agent
and each person from the organisation's identity provider (OAuth 2.1 tokens with a scope per tool, or workload
identities over mutual TLS), checked at an MCP gateway in front of the servers.

### Local tools

Code inside the app. They are in the same catalogue and go through the same executor, so they get the
same scope check, validation and audit rows as a gateway tool.

| Tool | Arguments | `data` | What it does |
|---|---|---|---|
| `plan.propose_recommendation` | `kind`, `amount=None`, `portfolio_id=None`, `rationale` | `ProposalResult` | The policy judges the proposal (R1, R9, R2, R3, R7). A refusal names the rule and `max_allowed` |
| `plan.add_finding` | `text`, `refs`, `inferred=false` | `ToolAck` | Adds a finding to the run's working plan |
| `plan.add_open_question` | `text`, `refs` | `ToolAck` | Adds a question for the advisor to ask |
| `plan.finish` | `summary` | `ToolAck` | Ends the planner's loop |
| `book.get_plan` | `plan_id=None`, `household_id=None` | `Plan` | A stored plan, with its evidence, so an answer can cite it |
| `book.list_queue` | none | `list[QueueItem]` | The advisor's queue |
| `book.list_insights` | `household_id=None` | `list[Insight]` | Insights, with their evidence |
| `catalogue.find_tools` | `query`, `limit=5` | `ToolMatches` | Text search over names and descriptions. Lists only read tools inside the caller's own scope |
| `catalogue.describe_tool` | `name` | `ToolDescription` | The argument schema and the result schema of one such tool |

A model calls a tool by the part after the dot (`project_plan`). A model sends no `title` with a
proposal and no `headline` with `finish`: the tools take neither argument. Unknown arguments are
refused for every tool.

Effects: `read` changes nothing; `run` (the four `plan.*` tools) changes only the working plan of the
run it is called in; `write` (three `drafts.*` tools) changes a record in a gateway. A tool that writes
must declare a guard, or its spec cannot be built.

### The one path of a tool call

`ToolExecutor` (`backend/fullbook/tools/executor.py`) runs these steps in order for every call, from a
model or from code. A call that fails a step does not reach the next one.

1. Budget (R10), at the door. An agent's attempt is counted here, before anything else is known about it. A call that is then refused, or whose arguments are not valid, has still used one.
2. Kill switch (R11), then scope (R6). A tool that is not in the catalogue is refused here, in the same words as a tool outside the caller's scope.
3. Bind: for a caller that works on one household, `household_id` and `plan_id` are taken from the run. Naming another one is refused (R12).
4. Validate the arguments against the tool's argument model.
5. Guards the spec declares: `checked_plan` (R13) on both draft tools, `no_outreach_if_opted_out` (R4) on the invitation, `approval_token` (R5) on the release. The R5 guard reads the stored plan and holds the token to its version. With no stored plan for the run it refuses.
6. `tool.called`.
7. Run: the MCP server, or the local code.
8. Parse the result into the tool's result model.
9. Record the evidence for the run, then `tool.result`.

The order is deliberate. Scope is checked before validation, so a call from outside scope, made
inside the budget, is always recorded as a refusal by R6, even when its arguments are nonsense. The
budget is asked before the scope, so refused and invalid calls are counted too. Once a run's budget
is spent, every further attempt is refused by R10, whatever else is wrong with it, and the run stops.

A refusal by R6 reads the same for a tool outside the caller's scope and for a tool that does not
exist: `<actor> may not call <name>.` The reply to a model repeats the name the model used and lists
the tools it was offered. The `tool.denied` row records which case it was, in `in_catalogue`.

Callers do not pass an actor to each call. Each agent holds a handle made once with
`executor.as_actor("agent:planner")`. The policy is handed a reader that is already bound to
`system:policy`. Honest limit: this is structure inside one process, checked by a test that reads the
source. `as_actor` is public, so any code that holds the executor can make a handle for any name. The
name grants nothing by itself: the scope table and the guards decide. It is not an identity the
gateway can verify.

Transport: one long-lived MCP client for each gateway; a timeout on every call (10 seconds, 20 for the
planning engine); one second try, only for a tool marked safe to retry and only when the gateway could
not be reached or timed out. `drafts.release_draft` is never tried twice. A failed call reports its
cause: `tool`, `refused`, `invalid_arguments`, `bad_result`, `timeout`, `unreachable`, `protocol`,
`client` or `not_implemented`.

### Approval token

`base64url(json) + "." + base64url(hmac_sha256(json, APPROVAL_SIGNING_KEY))` where the JSON is
`{"plan_id", "version", "draft_ids": [...], "approver", "approver_role", "approval_id", "exp"}`.
`approver` is the user id of the person who approved, `approver_role` is `advisor` or `supervisor`,
`approval_id` is the stored approval, and `exp` is a Unix time. The lifetime is `token_lifetime_seconds`
of rule R5 in the rule book (600 seconds).
`release_draft` checks the signature, the expiry, that `draft_id` is in `draft_ids`, and that the
token's plan and version are the draft's own. It needs `plan_id`, `version`, `draft_ids`, `approver`
and `exp`, and ignores `approver_role` and `approval_id`. So it accepts any token signed with the key
that names the draft, its plan and its version.

The app checks the token too, before the gateway is asked (rule R5, the `approval_token` guard). It
checks the signature, the expiry, the draft, the plan of the run, and the version of that plan as it
is in the app's plan store. A token minted for an older version of the plan is refused there.

The app has one way to mint a token: `issue_approval_token` in `backend/fullbook/governance/approvals.py`.
It reads the stored approval for the plan and refuses unless there is one, it is an approval and not a
rejection, and it is for the plan version being released. The approver and the role in the claims come
from that stored record. A test reads the source of the package and fails if anything else signs a token.
Honest limit: the key is shared with the gateways service, so the gateway can tell that the app signed
the token, not that a person approved. An asymmetric key held only by the approval path is production work.

## 3. Generated data

- 60 households, all generated from `SEED`. 40 have `advisor_id = None` (nobody covers them). 24 months of transactions ending on `AS_OF_DATE`.
- Names are invented and varied, and any resemblance to a real person or firm is unintended. Outside investment firms are invented too (for example "Larkspur Securities", "Tidewater Retirement", "Quillmere Invest").
- Portfolios: `MP-CON` Conservative Income, `MP-BAL` Balanced Growth, `MP-GRO` Long-Term Growth, each on the shelf with fee 0.50%, and `MP-THM` Thematic Opportunities, which is **off the shelf** (`on_shelf: false`, growth band).

These households are fixed by hand, because the demo depends on them:

| Household | Set-up | What must happen |
|---|---|---|
| `HH-0007` The Adeyemi-Clarke household | No advisor. Liquid cash $214,000. A $85,000 certificate of deposit maturing 20 Jan 2027. $2,500 a month to "Larkspur Securities" for all 24 months. Spending about $9,800 a month. Commitment: university tuition $48,000 due 15 Aug 2027. Balanced risk. Customer record reviewed 8 Jul 2026. Goals: retirement and education. | The planner first proposes investing $180,000 and is refused by the cash-floor rule (floor $106,800, most allowed $107,200). It re-plans to $105,000. Fast lane. This is the live-demo household. |
| `HH-0019` The Marchetti household | No advisor. Customer record last reviewed 2 Jun 2025 (over 12 months). Idle cash $160,000. | Only a data request may be made. Lane `data_request`, status `needs_data`. |
| `HH-0023` The Lindqvist-Osei household | No advisor. Marketing opt-out is true. Good candidate otherwise. | Plan is prepared, no meeting invitation may be drafted. Lane `hold`, status `held`. |
| `HH-0031` The Baptiste household | No advisor. Conservative risk. Cash $130,000, spending $5,200 a month. | The planner first proposes Long-Term Growth and is refused (suitability), then proposes too much and is refused (cash floor), then passes. Two refusals put it in the full-review lane. Only the supervisor can approve it (rule R8). |
| `HH-0042` The Varga-Whitfield household | No advisor. Liquid cash $690,000 after a property sale (a one-off of +$540,000 three months ago). Growth risk. | Recommended amount above $250,000 puts it in the full-review lane. Only the supervisor can approve it (rule R8). The scripted planner also writes one finding with a wrong figure here, on purpose ($560,000 for the $540,000 one-off). The code check drops it, so the seeded plan shows one dropped statement and a checker verdict that did not pass. No other household has a dropped statement. |
| `HH-0055` The Castellanos household | Covered by `advisor-1`. | Not in the overnight queue (already advised); still answerable in Ask. |

The other households with no advisor should spread across: money leaving for outside firms, deposits maturing within 60 days, idle cash, and nothing notable (low score, not planned).

## 4. Policy rules

Rules live in `backend/fullbook/governance/rules/rules.yaml` with a version on each rule and on the rule book. The rule book is `2026.12.15-4`. R5 is at version 1.2, and R2, R6, R8, R10 and R11 are at 1.1. `decide()` is plain Python.
The policy function reads the customer's records itself through the tool executor as `system:policy`. The governance package imports nothing from the tools package: it is handed a record reader and the scope table. The decisions of one step share their reads, and the approve path makes a new context so that it reads the records as they are now. An amount in a proposal is only ever compared with those records.

The rule book is checked when it is loaded. Each rule has a typed parameter model, unknown keys are refused, every rule must be present once, and `applies_to` may only name a recommendation kind or an action. A misspelt key stops the service at start. For the recommendation rules, `applies_to` is what the code reads to decide which kinds a rule runs for.

Everything the policy can be asked about is one typed action, told apart by its `type` field: `propose_recommendation`, `create_meeting_invite`, `release_draft`, `call_tool`, `approve_plan`, `bind_to_run`, `spend_budget`, `create_draft`. Every decision carries the rule book version (`Decision.rulebook_version`).

| Rule | Applies to | Outcome |
|---|---|---|
| `R1-record-fresh` | any recommendation except `request_data` | refuse if the customer record was reviewed more than 365 days before `AS_OF_DATE` |
| `R9-amount-on-record` | every recommendation | refuse if an amount is zero, negative or not a number; if `invest_cash` or `reinvest_maturing_cd` has no amount; if `request_data` or `schedule_review` carries an amount; if a `reinvest_maturing_cd` amount is more than the certificates of deposit that mature within 60 days (read from `banking.get_accounts`), or there are none; if a `consolidate_held_away` amount is more than the estimate from payments (read from `banking.get_cash_flow_summary`), or there are no such payments. Returns `max_allowed` for the two record checks |
| `R2-shelf-and-suitability` | recommendations with a portfolio; `invest_cash` and `reinvest_maturing_cd` must name one | refuse if no portfolio is named where one is needed, if the portfolio is off the shelf, if its risk band is above the customer's risk tolerance (conservative < balanced < growth), or if the amount is below the portfolio's minimum |
| `R3-cash-floor` | `invest_cash` | refuse if liquid cash after the move is below 6 x monthly spending plus commitments due within 12 months. Returns `max_allowed`, rounded down to the nearest $100 |
| `R7-large-amount` | `invest_cash`, `reinvest_maturing_cd` | outcome `review` (full-review lane) if the amount is above $250,000 |
| `R4-no-outreach-if-opted-out` | creating a meeting invitation, and again at approval | refuse if marketing opt-out is true |
| `R5-approval-token` | releasing a draft | refuse without a valid approval token for this draft, this plan and the stored version of the plan. Refuse if the run's plan is not in the plan store |
| `R6-tool-scope` | every tool call | refuse if the tool is not in the catalogue or the caller's scope does not include it. The message is the same for both. Finding a tool through discovery grants nothing |
| `R8-full-review-approver` | approving a plan | refuse if the plan is in the full-review lane and the approver's role is not `supervisor`. The lane is the one worked out at approval: on the plan after any edits, from the records as they are then. An advisor or a supervisor may approve a plan in the fast lane |
| `R10-run-budget` | every tool call and model call by an agent | refuse when an agent's work on one household in one run has made 60 tool calls or 20 model calls. Every attempt at a tool call counts: one that is refused, or whose arguments are not valid, uses the budget like one that runs. The attempt the budget itself refuses is not counted. The run stops. `RUN_MAX_TOOL_CALLS` and `RUN_MAX_MODEL_CALLS` can lower the numbers, not raise them. Calls by the policy, the release code and people are not counted. Counted in memory, in one process |
| `R11-tools-switched-off` | every tool call, judged before the scope | refuse every call by an agent when `AGENT_TOOLS_ENABLED` is false; refuse any call to a tool named in `DISABLED_TOOLS`. Both settings are read when the process starts. The switch does not cover the policy's reads or the release code |
| `R12-run-binding` | a call by the planner, the checker, the policy or the release code to a tool that takes a household or a plan | refuse if the call names a household or plan that is not the run's own, or the run has none |
| `R13-checked-before-draft` | creating a plan draft or a meeting-invitation draft | refuse unless the stored plan has passed the check step and the draft is for its stored version |

Recommendation rules run in this order and stop at the first refusal: R1, R9, R2, R3, R7.

Lane: `data_request` if R1 fired; `hold` if R4 fired; `full_review` if any `review` outcome, two or more refusals during planning, a vulnerable-customer flag, or a plan the checker did not pass clean (any statement dropped, or no verdict at all); otherwise `fast`. The lane is worked out in the route step and again at every approval. Each time the vulnerable-customer flag is read by the policy from the customer record, not from a copy kept in the run.

The same `decide()` runs on the advisor's edits: an advisor who raises HH-0007's amount to $150,000 is refused by R3, on screen, before approval. An advisor who changes the $85,000 reinvestment to $9,000,000 is refused by R9.

What happens at approval, in this order. Nothing is saved or released until all of it has passed:

1. The plan must be approvable at all: not a data request, not held, and the newest plan for the household.
2. The approval must name the stored plan version and draft ids. If not, it is refused (`approval.denied`, reason `stale`).
3. The policy runs again on every recommendation, with the edits applied. It reads the records now. A refusal on an edited line is `edit.denied`. A refusal on a line nobody edited means the records changed while the plan waited (`approval.denied`, reason `records_changed`).
4. If a meeting invitation was drafted, R4 runs again.
5. The edits are applied in memory and the lane is worked out again, with or without edits: from the rule results stored on the plan, the rule results of step 3, the checker's result and the vulnerable-customer flag read now. An approval can move a plan into full review. It cannot move one out.
6. R8 is judged on that lane and the approver's role (`approval.denied`, reason `forbidden`). When the records moved the plan into full review, the message says so and gives the new reason. Nothing is saved on a refusal, the new lane included.
7. A plan in full review needs an approval note of at least 8 characters.
8. The approval is stored, with the lane of step 5 on the plan. The token is minted from the stored approval. The drafts are released.

Steps 1, 2 and 7 are plain code with no rule id. Steps 3, 4 and 6 are rules in `decide()`.

Scopes (R6). A scope names catalogue entries. "One household" means rule R12 holds the caller to the household and plan of its run:

| Caller | May call | Reads | A model in this role is bound to |
|---|---|---|---|
| `agent:insight` | banking, profile, scoring | whole book | no tools (it only writes card text) |
| `agent:planner` | banking, profile.get_profile, planning, products, scoring, plan.* | one household | a fixed set: `list_portfolios`, `project_plan`, `list_transactions`, `propose_recommendation`, `add_finding`, `add_open_question`, `finish` |
| `agent:checker` | banking, profile.get_profile, planning, products | one household | no tools |
| `agent:ask` | banking, profile, planning, products, scoring, drafts.get_draft, book.*, catalogue.* | whole book | a core set (`get_profile`, `get_accounts`, `get_cash_flow_summary`, `score_household`, `get_plan`, `list_insights`) plus `find_tools` and `describe_tool`. A tool it finds is bound on its next turn |
| `system:policy` | banking, profile.get_profile, products.get_portfolio | one household | not a model |
| `system:release` | drafts (all) | one household | not a model |
| `user:<user_id>` (shown as `user` on the Controls screen) | profile.list_book, profile.get_profile, banking.get_accounts, banking.get_cash_flow_summary, scoring.score_household, drafts.get_draft. Read only. This is the scope a screen reads under | whole book | not a model |

The checker's scope is never used: the check step asks the checker model and makes no tool call as `agent:checker`.

Discovery: `find_tools` and `describe_tool` are in the Ask scope only. They list only read tools inside the caller's own scope, never a tool that writes, and every call is audited with what was found. They change what the model is shown. They do not change what it may call: R6 is checked on every call, found or not. The planner has no discovery because its workflow is fixed.

## 5. The plan run

One LangGraph graph, Postgres checkpointer, `thread_id = run_id`. Nodes, in order:

1. `gather`: read accounts, cash flow, profile and score through the tool executor. Build the balance sheet (held-away money is marked inferred).
2. `plan`: the planner model works in a tool loop. Its tools: `list_portfolios`, `project_plan`, `list_transactions`, `propose_recommendation` (runs `decide()`; a refusal returns the rule and `max_allowed`, and the model must re-plan), `add_finding`, `add_open_question`, `finish`. At most 12 model turns. Every one of these calls goes through the tool executor, so each leaves `tool.called` and `tool.result`. Every recommendation title and the plan headline are built in code (`backend/fullbook/domain/text.py`) from the kind, the amount the policy checked and the names it read from the records. The tools take no `title` and no `headline`: a model that sends one is told the argument does not exist. A refusal by the budget (R10) or the kill switch (R11) ends the run. The planner's statements are not saved to the plan store here. They go to the next step in the graph state, so the plan store, the plan screens and the drafts hold no statement before it is checked, and a run that fails leaves none there. The audit trail is the exception: it keeps each statement as the model wrote it, in rows that are marked as unchecked (section 6).
3. `check`: it fails closed. Code first, for every provider: drop any statement with no refs or with refs this run never read, then drop any statement that quotes a dollar figure its cited records do not contain (`check_figures` in `backend/fullbook/governance/evidence.py`). Then the checker model reads what is left. A statement it refuses is dropped. A statement it gives no verdict on is not confirmed and is dropped too. `CheckerVerdict.passed` is true only when nothing was dropped; `statements_unconfirmed` counts the ones with no verdict. Dropped statements are kept on the plan with the reason. If the checker's reply cannot be read at all, the run fails. The code figure check looks at dollar figures only; dates, names and percentages are for the checker model.
4. `route`: choose the lane and status in code, from the rule results, the checker's verdict and the vulnerable-customer flag the policy reads from the customer record.
5. `draft`: `system:release` creates the plan draft and, unless R4 refuses, the meeting-invitation draft, with idempotency keys. Rule R13 lets a draft be made only of the stored version of a plan that has passed the check step.
6. `await_approval`: `interrupt()`. Nothing with side effects runs in this node before the interrupt.
7. `release`: on approval, run the eight steps in section 4, then call `drafts.release_draft`. On rejection, mark rejected. With edits, the edited version is drafted and released in the same step: the approver saw the version before and typed the edits, and the approval records both `reviewed_version` and `version`.

Every step writes audit events. Approving once writes one set of rows, however often the graph resumes.

Overnight job (`python -m fullbook.jobs.overnight`): run the insight scan over every household with no advisor, score them, and run the plan graph for the top 12 by score, always including the five hand-fixed households with no advisor.

### The scripted model

`MODEL_PROVIDER=scripted` uses a deterministic stand-in that implements the LangChain chat-model interface and drives the same loops through the same tools and the same policy. It needs no key and no network. It exists for tests, for seeded runs that need no key, and as a fallback. It must produce the behaviour in the table in section 3. Plans it writes are labelled "scripted model" in the app.

The scripted Ask role uses discovery for one kind of question, so it can be shown with no key: "What is the chance of meeting this household's goals?" needs the planning engine, which is not in the Ask agent's core set. The script reads the plan and calls `find_tools` on its first turn, calls `project_plan` on its second, and answers on its third, citing the planning engine's evidence.

The scripted planner has one deliberate fault, marked as such in `backend/fullbook/model/scripted/planner.py` (`DELIBERATE_FAULT_HOUSEHOLD`): for HH-0042 it writes one finding whose figure is $20,000 more than the record it cites. It exists so that seeded data shows the evidence check dropping a statement. The scripted checker uses the same figure check as the code check, so it cannot disagree with it. What happens when a checker model refuses a statement or says nothing is proved in the tests with stand-in checkers.

## 6. Audit event kinds

`actor` is an agent id or `user:<user_id>`. `title` is plain English. `user_id` is the person the row belongs to: whoever started the run, asked the question, opened the screen or made the decision. It is empty for work nobody started, such as the overnight job. During an approval every row, including the policy's reads and the release, carries the approver's id.

`run.started`, `step.started`, `tool.called`, `tool.result`, `tool.denied`, `model.called`, `model.denied`,
`recommendation.proposed`, `recommendation.denied`, `recommendation.accepted`, `finding.added`,
`question.added`, `statement.dropped`, `checker.verdict`, `plan.routed`, `draft.created`,
`approval.requested`, `review.opened`, `edit.denied`, `approval.denied`, `approval.recorded`, `draft.released`,
`run.completed`, `run.failed`, `insight.created`, `ask.answered`.

The set is closed. The audit writer refuses any other kind, whether or not a title is passed.

Rows that record a policy decision carry `rulebook_version` in the payload: `recommendation.denied`, `recommendation.accepted`, `tool.denied`, `edit.denied`, `approval.denied`, `approval.recorded`, `plan.routed`. Allowed tool calls are recorded as `tool.called`, not as decisions.

`approval.denied` payload: `reason` (`stale`, `records_changed` or `forbidden`), `rule_id`, `rule_version`, `rulebook_version`, `message`, `user_id`, `user_name`, `user_role`, `result`.
`approval.recorded` payload: `decision`, `approval_id`, `approver_id`, `approver_name`, `approver_role`, `version`, `reviewed_version`, `reviewed_draft_ids`, `lane`, `review_seconds`, `edits`, `reason`, `removed_after_edit`, `opened_refs`, `rule_id`, `rule_version`, `rulebook_version`.
`checker.verdict` payload: `passed`, `statements_checked`, `statements_dropped`, `statements_unconfirmed`, `notes`.
`recommendation.proposed` payload: `kind`, `title` (built in code from the kind, amount and portfolio id), `amount`, `portfolio_id`.
`tool.called` payload: `tool` (catalogue name, local tools included), `arguments` as the caller gave them plus the values bound from the run. For the four `plan.*` tools also `unchecked_model_text: true`, because their arguments hold statements the model wrote.
`tool.result` payload: `tool`, `ok`, `evidence_refs`; on failure `ok: false`, `error` and `cause`. Arguments that do not fit the tool give one `tool.result` row with cause `invalid_arguments` and no `tool.called` row, because nothing was called. For the discovery tools the row also has `tools_found`, the catalogue names that were listed.
`tool.denied` payload: `tool`, `arguments`, `in_catalogue` (whether the tool exists, which the caller is not told), `rule_id` (R10, R11, R6, R12, R4, R5 or R13), `rule_version`, `rulebook_version`, `message`. Also `unchecked_model_text: true` for a `plan.*` tool, and for any call by an agent that carried arguments and was refused before they were validated.
`finding.added` and `question.added` payload: `text`, `statement_id`, `unchecked_model_text: true`.

Unchecked model text. A row that holds a statement a model wrote before any check has read it carries `unchecked_model_text: true`, and its title says "not yet checked". The audit writer sets the mark itself for `finding.added` and `question.added`, and ignores a title passed in for a marked row. The audit trail keeps the text because it is the record of what the model did. Whether the statement was kept is in the `statement.dropped` and `checker.verdict` rows that follow. The run screen and the audit trail show a "Not yet checked" tag on every marked row, and "Later dropped by the check" when a `statement.dropped` row for the same statement is in the list. No screen builds plan content from these rows. The mark covers statements. A row can still hold a short string a model sent, such as a search query, an id or a made-up tool name, with no mark. `portfolio_id` must match `^[A-Z0-9][A-Z0-9-]{1,15}$` on every tool that takes one, so the title of a proposal is built only from a kind, an amount and an id.
`model.called` payload: `role`, `model`, `provider`, `tool_calls`, `turn`; for the Ask agent also `tools_offered`, the catalogue names the model was bound to on that turn.
`model.denied` payload: `role`, `rule_id` (R10), `rule_version`, `rulebook_version`, `message`. Written when a run has used its budget of model calls. The model is not called.

The audit table is insert-only for the app's database role. So is the evidence registry: a ref a run has recorded keeps its first value.

Screen reads: a read for a screen is a tool call made as `user:<user_id>`, under the run id `screen-reads`. Each person's reads are kept in memory, so the audit trail gets one pair of rows for each person and record, not one for each page view.

## 7. API

All under `/api`. JSON. The current user is `advisor-1` when the request has no `X-User` header, and `supervisor-1` with `X-User: supervisor-1`. Any other `X-User` value is refused with 401 on every endpoint except `/health`. This is simulated identity, not authentication.

| Method and path | Body | Returns |
|---|---|---|
| `GET /health` | | `{"status": "ok"}` |
| `GET /status` | | `SystemStatus` |
| `GET /queue` | | `list[QueueItem]`, highest score first |
| `GET /plans/{plan_id}` | | `PlanDetail` |
| `POST /plans/{plan_id}/review-opened` | | `{"ok": true}` (writes `review.opened`) |
| `POST /plans/{plan_id}/edits/validate` | `EditValidationRequest` | `EditValidationResponse` (writes `edit.denied` on refusal) |
| `POST /plans/{plan_id}/approve` | `ApproveRequest`: `plan_version` and `draft_ids` are required and must be the version and the draft ids of the plan as shown (`plan.version`, and `plan.draft_id` with `plan.invite_draft_id` when there is one). Optional: `reason`, `edits`, `review_seconds`, `opened_refs` | `PlanDetail`. 422 if `plan_version` or `draft_ids` is missing. 409 with `detail` if the plan is not the one that was reviewed, cannot be approved, or needs a note. 409 with `detail`, `allowed: false` and `results` if an edit is refused or the customer's records changed. 403 with `detail`, `allowed: false` and `results` (the R8 result) if this user may not approve a plan in this lane |
| `POST /plans/{plan_id}/reject` | `RejectRequest` | `PlanDetail` |
| `GET /plans/{plan_id}/audit` | | `list[AuditEvent]`, oldest first |
| `GET /plans/{plan_id}/draft` | query `kind=plan` (default) or `kind=meeting_invite` | `Draft`: the plan document or the meeting invitation draft |
| `POST /runs` | `{"household_id": "HH-0007"}` | `RunInfo`, with `started_by` set to the user. Starts a plan run in the background. A second run for a household makes a new plan with the next plan id, for example `PLAN-0007-2`. Its version starts at 1 again |
| `GET /runs/{run_id}` | | `RunInfo` |
| `GET /runs/{run_id}/events` | query `replay=1` optional | Server-sent events. `event: audit` with an `AuditEvent` as data, then `event: done`. With `replay=1` stored events are sent again with their original spacing, capped at 1.2 s between events |
| `GET /households` | query `covered` optional | `list[HouseholdSummary]` |
| `GET /households/{household_id}` | | `HouseholdView` |
| `GET /insights` | | `list[Insight]`, highest score first |
| `POST /ask` | `AskRequest` | `AskAnswer`. `tools_used` lists the tools the agent called, in order, and `tools_found` the tools it looked up through discovery and was then given. Both are read from the run's audit rows and the graph state, not from the model |
| `GET /ask/suggestions` | query `household_id`, `plan_id` optional | `list[str]` |
| `GET /audit` | query `limit` (default 200, at most 2000), and optional `actor`, `kind`, `household_id`, `plan_id`, `screen_reads` (default true) | `list[AuditEvent]`, newest first. The filters run over the whole audit trail, before the limit |
| `GET /audit/filters` | | `AuditFilters`: every actor and every kind of event in the audit trail |
| `GET /controls` | | `ControlsView`, with `limits`: the kill switch and the run budget as they are in force now |
| `GET /metrics` | | `Metrics` |

There is no reset endpoint. The demo reset is an admin job: `make demo-reset` stops the app, runs
`python -m fullbook.jobs.reset` in its own one-shot container (the `demo-reset` service, which has the owner
connection and the gateways' admin secret), and starts the app again. The job drops and recreates the
tables, restores the gateways' data, and seeds the queue with the scripted model. The audit table is never
edited in place: the reset replaces it as a whole, so the reset itself leaves no audit row.

The OpenAPI document is at `/api/openapi.json` on a running app, and `python -m fullbook.api.openapi` writes
it with no server.

Notes on the shapes (all in `backend/fullbook/domain/models.py`):

- `Approval` holds `reviewed_version`, `reviewed_draft_ids`, `rule_results` (the R8 result) and `rulebook_version`. `approver` carries the id and the role.
- `Recommendation.rule_results` includes an `R9-amount-on-record` result, and a `request_data` recommendation has one rule result.
- `ControlsView`: thirteen rules, listed by number; seven scope entries; 22 tools from the catalogue. `ToolInfo` has `local`, `effect` (`read`, `run`, `write`), `model_name`, `binds`, `guards` (rule ids), `timeout_seconds` and `retry_safe`; `gateway` is `local` for a local tool. `AgentScope` has `whole_book`, `model_tools` and `discovers`.
- `ControlsView.limits` holds `agent_tools_enabled`, `disabled_tools`, `max_tool_calls` and `max_model_calls`, as the policy would apply them to a call made now.
- A failed tool call behind an endpoint is 502, or 404 for an unknown id. The detail says "did not answer" only when the gateway could not be reached or timed out. Otherwise it names the tool and the failure.
- A plan whose run failed before the check step has empty `summary`, `findings`, `open_questions` and `rationale`.
- `Metrics.policy_denials` counts `approval.denied` rows too.

## 8. What each directory holds

| Directory | Contents |
|---|---|
| `gateways/` | MCP servers, generated data, their tests, their Dockerfile and their pinned `constraints.txt` |
| `backend/fullbook/domain` | Pydantic models and pure text and error helpers. No framework import (an import contract checks it) |
| `backend/fullbook/governance` | the policy, the rule book, approvals and the token, the evidence checks, the lane, the audit writer, the run budget |
| `backend/fullbook/stores` | the store interfaces, the Postgres and in-memory stores, `sql/schema.sql` (the one copy of the schema) and `migrate.py` (run only by the migration job) |
| `backend/fullbook/tools` | the tooling layer: the catalogue, scopes, guards, the executor, the transport and discovery. See its README |
| `backend/fullbook/model` | the model factory, the prompts, the structured-output schemas, and `scripted/`, the scripted model with one module for each role |
| `backend/fullbook/agents` | `plan_graph/` (state, steps, nodes, release, graph, runner), the Ask graph, the insight graph, the model-facing tool handlers, the screen reader |
| `backend/fullbook/api`, `jobs` | the FastAPI app and its OpenAPI writer; the overnight job and the demo reset job |
| `backend/fullbook/config.py`, `telemetry.py` | settings with the start-up check; trace spans |
| `web/` | React app and brand. `src/api/generated.ts` and `src/mock/controls.json` are generated |
| `evals/` | scenarios with known answers, the harness and its report |
| `infra/` | `postgres/init` (roles and database only), `terraform/` (validated, never applied), `scripts/` (the smoke test and the trace check) |
| `compose.yaml`, `compose.debug.yaml`, `Makefile`, `infra/ci/ci.yml`, `README.md`, `.env.example` | the stack, the commands, the CI workflow, the main README |
| `docs/` | `README.md` (the index), `walkthrough.md`, `solution-design.md`, `configuration.md`, `testing.md`, `architecture/`, `adr/` and `images/` |
