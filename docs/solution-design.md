# Full Book: solution design

This document is the detail behind the [main README](../README.md), mostly
its [Agent setup](../README.md#agent-setup) and
[Infrastructure setup](../README.md#infrastructure-setup) sections. The
README shows four pictures that are not repeated here: the seven steps of a
plan run, the policy layer, the containers today and the proposed layout.
Each section below links back to the one it builds on. The policy layer has
no section here, because the README holds all of it, under
[Policy layer](../README.md#policy-layer).

| Section | What it holds |
|---|---|
| [Agents](#agents) | The planner agent's loop, the Ask agent's loop, the checker and insight agents, why LangGraph fits, and the seven steps of a plan run one by one |
| [Tools](#tools) | The one tool catalogue and the one executor, the tools on each MCP server, and the caller token |
| [Approval](#approval) | The seven approval checks in order, and the approval token |
| [Evaluations, traces and the audit trail](#evaluations-traces-and-the-audit-trail) | Why each matters, what is built, and what an enterprise adds |
| [What runs today](#what-runs-today) | Why each container is the way it is |
| [Proposed layout](#proposed-layout) | Each split in the proposed layout, and why |
| [In an enterprise](#in-an-enterprise) | What each part of the repository becomes in an enterprise |

## Agents

This builds on [Agents](../README.md#agents) in the README, which has the
picture of the seven steps and a one-line summary of each agent.

There are four agents in three LangGraph graphs, in
[backend/fullbook/agents/](../backend/fullbook/agents/). A model is bound to
part of its caller's tool scope; code acting as the same caller may use the
rest, and rule R6 checks every call either way.

The planner agent loops in step 2 of the plan graph. Code builds its brief in
step 1 by reading `profile.get_profile`, `banking.get_accounts`,
`banking.get_cash_flow_summary` and `scoring.score_household` as this agent.
A reply with no tool call gets a reminder and uses a turn.

```mermaid
flowchart TB
  brief(["Step 1, code: the brief<br/>accounts, cash flow,<br/>profile, score, evidence"]) --> pm["Planner model call<br/>sees the brief and the<br/>messages so far, and is<br/>bound to seven tools"]
  pm -- "tool calls,<br/>run in order" --> px{"Executor and<br/>policy function"}
  px -- "a tool message for each:<br/>a result with evidence, or<br/>a refusal with the rule" --> pm
  px -. "allowed,<br/>on MCP servers" .-> pmcp["products.list_portfolios<br/>planning.project_plan<br/>banking.list_transactions"]
  px -. "allowed,<br/>local" .-> plocal["plan.propose_recommendation<br/>plan.add_finding<br/>plan.add_open_question<br/>plan.finish"]
  plocal -- "plan.finish has run" --> out(["The unchecked plan,<br/>to step 3"])
  pm -- "12 turns without<br/>plan.finish" --> fail(["The run fails, naming<br/>the limit or the rule"])
  px -- "run budget R10 or<br/>kill switch R11" --> fail
```

The Ask agent's loop is the whole of the Ask graph. A tool it finds with
`catalogue.find_tools` or `catalogue.describe_tool` is bound on the next
turn, and only if its tool scope holds it.

```mermaid
flowchart TB
  q(["A person asks<br/>the question, the screen's<br/>household id and plan id,<br/>the last four answers"]) --> am["model node<br/>sees the messages so far,<br/>the tools bound this turn"]
  am -- "tool calls,<br/>run in order" ---> at{"tools node<br/>executor and<br/>policy function"}
  at -- "a tool message for each:<br/>a result with evidence, or<br/>a refusal with the rule" ---> am
  am -- "a reply with<br/>no tool call" --> ans(["The answer, with sources<br/>numbered by code"])
  am -- "the sixth reply still<br/>asks for a tool" --> ran(["It says it ran<br/>out of turns"])
  at -. "bound from<br/>the first turn" .-> core["profile.get_profile<br/>banking.get_accounts<br/>banking.get_cash_flow_summary<br/>scoring.score_household<br/>book.get_plan<br/>book.list_insights<br/>catalogue.find_tools<br/>catalogue.describe_tool"]
  at -. "bound the turn<br/>after it is found" .-> found["banking.list_transactions<br/>profile.list_book<br/>planning.project_plan<br/>products.list_portfolios<br/>products.get_portfolio<br/>drafts.get_draft<br/>book.list_queue"]
  at -- "run budget R10 or<br/>kill switch R11" --> stop(["The run fails,<br/>naming the rule"])
```

The other two agents are bound to no tool and do not loop. The checker makes
one typed model call for a plan, and the insight agent one for each signal.

| Agent, and its graph | Starts when, and what the model sees | Tools | It hands on |
|---|---|---|---|
| Checker. Plan graph, step 3 | The evidence check has run. It sees the statements that are left and only the evidence they cite | Its tool scope lists seven read tools that nothing calls today | A verdict for each statement. A statement with no verdict is dropped, and a reply that cannot be read fails the run |
| Insight. Insight graph: `list_book`, `detect`, `write` | Overnight. It sees one signal that code found, as JSON | Code reads `profile.list_book`, then `profile.get_profile`, `banking.get_accounts`, `banking.get_cash_flow_summary` and `scoring.score_household` for each household, as this agent | Insight cards with their evidence, and the scores that choose which households are planned |

LangGraph fits because the work is a graph of fixed steps with one pause for
a person, and its Postgres checkpointer keeps a paused run across a restart.
The planner's loop is a plain loop inside the one plan step, so the graph
checkpoints after the step and not after each turn. The Ask loop is a cycle
in its graph between two nodes, `model` and `tools`. Only the plan graph uses
the checkpointer, because only it pauses; a run that a restart cuts short
before the pause is marked failed. The model works inside the steps and does
not choose their order, and code does the arithmetic and builds each title
and the headline from the amount the policy function checked. No agent's tool
scope holds a tool that writes: the three draft tools belong to the release
code.

### The plan run

The picture of these seven steps is in the README, under
[Agents](../README.md#agents).

| Step | What happens |
|---|---|
| 1 gather | Code in [nodes.py](../backend/fullbook/agents/plan_graph/nodes.py), which holds steps 1 to 6, reads the household's accounts, cash flow, profile and score, and builds the balance sheet |
| 2 plan | The planner agent loops. The policy function judges each proposal. A refusal returns the rule and the most allowed, and the agent plans again |
| 3 check | The evidence check ([evidence.py](../backend/fullbook/governance/evidence.py)) drops any statement with no cited record, with a record the run never read, or with a dollar figure that is not in the record. Then the checker agent reads the rest |
| 4 route | Code picks the lane from the rule results, the refusals, the vulnerable flag and the evidence check. Full review follows an amount above $250,000 (R7), two or more refused proposals, a customer marked vulnerable or a dropped statement |
| 5 draft | The plan document and the meeting invitation are saved as drafts. No invitation is drafted for a customer who opted out |
| 6 await approval | The graph pauses at `interrupt()`. Its state is a LangGraph checkpoint in Postgres, keyed by the run id, so the pause survives a restart. A decision resumes the same thread with `Command(resume=decision)` |
| 7 release | Every approval check in [release.py](../backend/fullbook/agents/plan_graph/release.py) runs, in order. Only then are the drafts released. A refused approval or edit sends the run back to wait |

## Tools

This builds on [Tools](../README.md#tools) in the README.

```mermaid
flowchart TB
  callers["Seven callers<br/>four agents, the policy<br/>function, the release<br/>code, a person"] -- "every call" --> gate
  catalogue["Tool catalogue<br/>22 tools, each<br/>defined once"] -. "scopes, guards, typed<br/>arguments and results" .-> gate
  subgraph exec["One executor, nine steps in a fixed order"]
    gate["1 run budget, R10<br/>2 kill switch R11,<br/>tool scope R6<br/>3 bind to the run, R12<br/>4 validate arguments<br/>5 guards: R4, R5, R13"]
    gate -- "passed" --> runs["6 audit row tool.called<br/>7 run the tool<br/>8 parse the typed result<br/>9 record the evidence,<br/>audit row tool.result"]
  end
  gate -- "refused by a rule,<br/>or not valid" --> denied["Nothing reached the tool<br/>A refusal: audit row<br/>tool.denied, with the rule<br/>Arguments not valid: audit<br/>row tool.result, ok false"]
  runs --> mcp["13 tools on six<br/>MCP servers"]
  runs --> local["9 local tools"]
```

A tool is defined once, in [catalogue.py](../backend/fullbook/tools/catalogue.py),
so what a model is shown and what the executor allows cannot drift apart. A
call from code takes the same path as a call from a model, so no caller has a
way around the checks. The tooling layer's own
[README](../backend/fullbook/tools/README.md) follows one call through the steps.

### The MCP servers and the data behind them

| Server | Tools | In an enterprise | Data here |
|---|---|---|---|
| banking | `get_accounts`, `get_cash_flow_summary`, `list_transactions` | The system of record for accounts and transactions | Generated accounts and 24 months of monthly transaction lines |
| profile | `list_book`, `get_profile` | Customer records, consent and the list of who covers whom | Generated |
| planning | `project_plan` | An existing planning engine | Deterministic code: a yearly projection and 2,000 seeded simulated paths |
| products | `list_portfolios`, `get_portfolio` | The approved product shelf | Four portfolios, one of them off the shelf |
| scoring | `score_household` | A deployed predictive model | A transparent points table |
| drafts | `create_plan_draft`, `create_meeting_invite_draft`, `release_draft`, `get_draft` | A document system | A local store. Release records a status and sends nothing |

Every tool returns its data together with the evidence a plan may cite. Each
server keeps its own SQLite store and checks a caller token on every call
([caller.py](../gateways/fullbook_gateways/caller.py)): signed by the app, good
for one minute, and naming the agent, the run, the household, the person and
the one tool. Details are in [gateways/README.md](../gateways/README.md).

## Approval

This builds on
[Approval and audit trail](../README.md#approval-and-audit-trail) in the
README.

A person approves in the release step, and nothing is saved or released
until seven checks in one ordered function, `_approve` in
[release.py](../backend/fullbook/agents/plan_graph/release.py), have passed.
In order: the plan can still be approved, it is the version and the drafts
that were on screen, the policy function allows every recommendation again
with the edits applied and the records read now, the customer may still be
contacted if an invitation was drafted, the lane is worked out again, this
person may approve in that lane (R8), and a plan in full review has a note.
An approval can move a plan into full review and never out of it.

Then the approval is stored and a token is signed from it
([approvals.py](../backend/fullbook/governance/approvals.py)). The app checks
the token, and the drafts MCP server checks it again on its own side.

## Evaluations, traces and the audit trail

This builds on [Tests and evaluations](../README.md#tests-and-evaluations)
and [Approval and audit trail](../README.md#approval-and-audit-trail) in the
README.

```mermaid
flowchart LR
  change["A change to a model,<br/>a prompt, a tool or a rule"] --> evals{"Evaluation scenarios<br/>built: 17, scripted model<br/>proposed: a real model,<br/>thresholds that block<br/>a release"}
  evals -- "fail" --> change
  evals -- "pass" --> run["A run"]
  run --> trace["Trace:<br/>where the time went<br/>built: opt-in spans from<br/>the app, time and tokens<br/>proposed: always on,<br/>every service"]
  run --> audit[("Audit trail:<br/>what was decided<br/>built: insert-only table<br/>proposed: write-once<br/>archive")]
```

| | Why it matters | Built | Enterprise grade adds |
|---|---|---|---|
| Evaluations | A model's behaviour changes when the model, a prompt or a tool changes, and evaluations are the only regression test for that | `make eval` runs 17 scenarios with known answers through the real plan graph, tools and rules, with the scripted model. One failure fails the command | The scenarios against a real model on every change and on a schedule, with thresholds that block a release |
| Traces | A trace is how an operator explains one run and finds where the time and the cost went | OpenTelemetry spans for a run, each graph step, each tool call and each model call, from the app only. They are off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set, and `make traces` shows them in a local Jaeger. A span carries ids, names and counts, and never a prompt, a reply or a tool result. The cost in dollars is on the audit rows. A plan run is two traces, before the pause and at the decision, joined by the run id | Always-on traces from every service through a collector, so that one trace follows a run across services and links its model calls, tool calls and policy decisions, with metrics, alerts and redaction of personal data |
| Audit trail | It is the record of decisions, which a trace is not | Every tool call, refusal, model call, dropped statement, approval and release is written as audit rows (a tool call that runs writes two, `tool.called` and `tool.result`). The app's database role can insert and read rows and cannot update or delete them ([schema.sql](../backend/fullbook/stores/sql/schema.sql)). There is no hash chain, and the demo reset replaces the table | A hash chain and a write-once archive that the app team cannot administer |

The commands are in [testing.md](testing.md) and
[configuration.md](configuration.md), and the last evaluation
report is [evals/report.md](../evals/report.md).

## What runs today

The picture of the containers is in the README, under
[What runs today](../README.md#what-runs-today).

| Container or boundary | Why it is this way |
|---|---|
| `postgres` | One database holds the plans, the approvals, the audit trail and the LangGraph checkpoints, so a paused run and its record survive a restart together |
| `migrate`, a job that runs first and exits | It alone holds the table owner's credential in a normal start, so the running app cannot alter or drop the audit table |
| `gateways`, with no port on the host | The only way to the data is a call the app signed, which makes the data boundary a network boundary and not a naming convention |
| Six MCP servers in one service | Each server already keeps its own store and checks the caller itself, so one container for each would add five containers to a laptop and no boundary |
| `app`, one process | One process is enough for one machine, and it holds no owner credential and no admin secret |
| `demo-reset`, an admin job | A reset needs the owner credential for the tables and the admin secret for the `gateways` service, so it is a job run on request and the app has no reset endpoint |
| `jaeger`, a Compose profile | Traces are opt-in, so a default start exports nothing |
| Ports on 127.0.0.1 only | The passwords are development defaults, and the only call that leaves the machine goes to the model provider when a key is set |

## Proposed layout

The picture is in the README, under
[Proposed layout](../README.md#proposed-layout).

This layout is proposed and nothing in it has been deployed. It splits the
one `app` process by privilege, not by size.

| Split | Why | On Kubernetes |
|---|---|---|
| `api` with no model key | The only service people reach holds the fewest credentials: a session and read scopes, no model key and no agent identity | A Deployment behind an ingress |
| `approval` on its own | No single service can both decide and release: a worker can ask, and only this service can sign | Its own Deployment, with the signing key in a key service |
| Workers that pull from a run queue | They read customer data, so nothing reaches them from outside, and the batch pool scales to zero while the interactive pool stays on | Two Deployments from one image, the batch one scaled on queue depth |
| The run queue in Postgres | The run row, the audit row and the job are written in one transaction, with nothing new to operate | A job table in the same database |
| Scheduler and event intake | They decide what to plan and only insert on the queue, so all agent work takes one path | A CronJob and an event consumer |
| One MCP server for each system of record, behind an MCP gateway | Each server holds only the credentials for its own system and is owned by that system's team, and the MCP gateway checks the caller's token at one front door | One Deployment for each server |
| Model gateway | One place holds the provider keys, the spend limits and the logging rules | A Deployment, and the only workload with a route to the provider |
| OpenTelemetry collector | It removes prompt text, keeps every trace that has an error, a refusal or an approval, and samples the rest before anything is exported | One on each node, and a pair that exports |
| `migrate` as a job | Nothing else ever holds the owner role | A Job in the release pipeline |

On a managed container service a Deployment becomes a service and the Job a
one-off task. [deployment-architecture.md](architecture/deployment-architecture.md)
has that mapping, the sizing and the cost, and
[system-architecture.md](architecture/system-architecture.md) has the
trust boundaries.

## In an enterprise

The README's [status table](../README.md#built-simulated-proposed) names each
part, gives its status and says what it is in this repository. This table has
the same parts and says what each becomes in an enterprise. Evaluations,
traces and the audit trail have
[their own table](#evaluations-traces-and-the-audit-trail).

| Part | In an enterprise |
|---|---|
| Policy rules, approval checks, evidence check | The same code. The rule book is owned and released by a risk or compliance team |
| Tooling layer | The same, with the budget and the switch in a shared store so they hold across processes |
| The agents and the approval pause | Separate workers that take runs from a queue |
| MCP servers | Each server is owned by the team that owns the system behind it |
| Planning engine | An existing planning engine behind the same tool |
| The organisation and its customers | Existing systems of record, reached only through the MCP servers |
| The walk-through households | Not applicable |
| The dropped statement on HH-0042 | Not applicable |
| The model | A model reached through a model gateway, with an evaluation run before any change of model |
| Scoring | A deployed predictive model behind the same tool, under the organisation's model review |
| Drafts store | An existing document system behind the same tools |
| Sign-on | The organisation's single sign-on. One function, `current_user`, is replaced |
| Caller identity at the MCP servers | An identity for each agent and each person, checked at an MCP gateway in front of the servers |
| The overnight job | A scheduler and event intake that put runs on a queue |
| Cloud deployment | The layout under [Proposed layout](#proposed-layout), which is a separate design. The Terraform mirrors today's two services and not that split |
| CI | The same workflow, switched on, with gates before release |
| Personal data and prompt injection before a model call | The model is sent only what it needs, and free text from records is masked and labelled as data. See [data-architecture.md](architecture/data-architecture.md), section 8.1 |
| Trading, moving money, sending to customers, changing a customer record, declining | Still absent. An approver signs off before a customer sees anything |
