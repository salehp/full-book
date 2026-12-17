# Full Book

Full Book is a working demo of a governed AI agent. Its setting is a
fictional retail bank, Harbourline Bank, which has more affluent customers
than its licensed advisors can call, so most of them never get a financial
plan.

Overnight, the agent builds a rule-checked financial plan for every household
that no advisor covers. In the morning a licensed advisor opens a queue,
reads the evidence beside each statement, edits what they disagree with, and
approves.

The agent supports a decision. It does not make one. It cannot place a trade,
move money, send anything to a customer, change a customer record or decline a
customer, because no tool for any of those exists. Every policy rule is code
that runs outside the model. Every step is written to an audit trail that the
app cannot edit. The pattern is not tied to this setting: an agent proposes,
a policy layer in code judges, a person approves, and the record is kept.

This is not a product in service. All data is generated. The default model is
a scripted stand-in that needs no key.
[What is built, simulated and proposed](#what-is-built-simulated-and-proposed)
says which part is which.

![The advisor's morning queue](docs/images/queue.png)

*The morning queue: 12 plans prepared overnight, each with the reason it is there.*

## Quickstart

You need Docker with Compose version 2, and `make`. You do not need a model
key, Python or Node. The stack was last checked with Docker 27.3 and Compose
2.29 on macOS.

```sh
make up
```

Then open http://localhost:8000 in a browser. `make up` returns when every
service is healthy. The first start builds two images, which takes a few
minutes.

| Question | Answer |
|---|---|
| What starts | Postgres, a one-shot `migrate` job that creates the tables, the `gateways` service (six MCP servers) and the `app` service (API, agents and the web app) |
| What you see | The morning queue with 12 plans, none approved. You act as Maya Okafor, an advisor, one of two seeded users. There is no sign-in. The app's date is fixed at 15 Dec 2026, so the demo repeats |
| Where the plans come from | On first start the app runs the overnight job with the scripted model. The queue fills a moment after the app is healthy |
| Ports | 8000 for the app and 5433 for Postgres, both on 127.0.0.1 only. The `gateways` service publishes no port. `make traces` also opens 16686 for the trace viewer |
| How to stop | `make down` keeps the data. `make clean` deletes it, and the next `make up` builds it again from the seed |
| How to check it | `make smoke` starts the stack, prints nine checks and ends with `Smoke test passed.` |

If it does not start, see [docs/configuration.md](docs/configuration.md#if-it-does-not-start).

## What you will see

Eight things to try in about five minutes, with no key. [Terms](#terms)
defines the words and [docs/walkthrough.md](docs/walkthrough.md) is the full
walk-through. Approving changes the demo data, and `make demo-reset` puts it back.

| # | Do this | What it shows |
|---|---|---|
| 1 | Open the first row of the morning queue, HH-0007, and select any statement | The Evidence tab shows the record the statement cites |
| 2 | Read the first recommendation | Overnight the agent proposed investing $180,000. The rule `R3-cash-floor` refused it and gave the most allowed, $107,200. The agent planned again at $105,000 |
| 3 | Choose **Edit this recommendation** and raise the amount to $150,000 | The same rule refuses you, before you can approve |
| 4 | Put the amount back. Open the seven flagged items, then choose **Review and approve** and **Approve and release** | The approval is stored, a short-lived token is signed from it, and only then are the two drafts released. Nothing is sent to the customer. The Audit trail tab shows every step |
| 5 | Open HH-0042 | Only a supervisor can approve it: the amount is above $250,000, and the evidence check dropped one statement. **Act as the supervisor**, at the bottom left, switches user |
| 6 | On a plan, choose **Ask about this plan** and ask: What is the chance of meeting this household's goals? | The Ask agent looks up a tool it did not start with, calls it, and says so |
| 7 | On the morning queue choose **Prepare a plan now**, then **Start the run** | A live run: each tool call, proposal and refusal, shown one at a time so it can be read |
| 8 | Open **Controls** | The limits in force, the 13 policy rules, each caller's tool scope, the tool catalogue and the five actions no tool exists for, read from the running code |

![A plan with its evidence and rule results](docs/images/plan-review.png)

*A plan in review: each statement carries numbers that point to the records behind it.*

![A run, replayed](docs/images/run.png)

*A run, replayed: what the agent reads, what it proposes, what a rule refuses and how it plans again.*

![The rules, tools and limits in force](docs/images/controls.png)

*Controls: the limits, rules, tool scopes and absent actions, read from the running code.*

## Terms

| Term | Meaning here |
|---|---|
| Household | The customers of one home, planned together. Ids look like `HH-0007` |
| Statement | One sentence of a plan, with the records it cites |
| Evidence | A record a tool returned, with a stable reference such as `banking:totals:HH-0007:liquid_cash` |
| Evidence check | Code that drops a statement its records do not support |
| Policy rule | One of 13 checks, for example `R3-cash-floor`. A rule can refuse, or send a plan to full review |
| Policy layer | The policy function `decide()`, which judges all 13 rules, and the rule book it reads, the versioned file `rules.yaml` |
| Lane | Where a plan goes after it is checked. Fast lane: an advisor may approve. Full review: only the supervisor may approve. Data request: the customer record is out of date. On hold: the customer opted out of contact |
| Flagged item | An inference, a refusal or an open question on a plan. The reviewer must open each one before approving |
| Tooling layer | The tool catalogue, which lists every tool, and the one executor that every tool call goes through. A tool is the only way an agent can read or do anything |
| Caller | Whoever makes a tool call: one of the four agents, the policy function, the release code, or a person using the app. Each has a tool scope, the list of tools it may use |
| MCP server | A server that offers tools over the Model Context Protocol. Six of them hold the demo's data, in a service named `gateways` |
| Scripted model | A deterministic stand-in for a language model. It drives the same graphs, tools and rules |
| Release | Marks a draft as approved for the advisor to use. Nothing is sent to the customer |

## Solution design

### At a glance

| Fact | Value |
|---|---|
| Stack | FastAPI, Pydantic, LangGraph with a Postgres checkpointer, FastMCP, React with Vite, Postgres 17, Docker Compose, Terraform |
| Agents | Four, in three LangGraph graphs: the planner agent and the checker agent (the plan graph), the insight agent and the Ask agent |
| Tools | 22 in one tool catalogue: 13 on the MCP servers and 9 inside the app. Three of them write, and only drafts |
| MCP servers | Six, one for each domain: banking, profile, planning, products, scoring, drafts |
| Policy rules | 13, in one rule book, judged by one policy function |
| Generated data | 60 households, 40 of them with no advisor, and 24 months of transactions |
| Seeded queue | 12 plans: 7 in the fast lane, 3 in full review, 1 data request, 1 on hold |
| Tests | 765: 156 gateways, 475 backend, 134 web |
| Evaluations | 17 scenarios with known answers |
| Model | Scripted by default. A language model is a setting |

### The containers today

```mermaid
flowchart TB
  browser["Browser<br/>React app"] --> app
  app -. "prompts, only<br/>with a key" .-> provider["Model provider"]
  subgraph compose["Docker Compose on one machine"]
    jaeger["jaeger, on request,<br/>127.0.0.1:16686<br/>trace viewer"]
    app["app, 127.0.0.1:8000<br/>API, graphs, tooling<br/>layer, policy function"]
    gateways["gateways, no host port<br/>six MCP servers,<br/>one store for each"]
    postgres[("postgres, 127.0.0.1:5433<br/>plans, approvals,<br/>audit trail,<br/>LangGraph checkpoints")]
    migrate["migrate, a job that exits<br/>table owner's credential"]
    reset["demo-reset, on request<br/>owner credential,<br/>admin secret"]
  end
  app -. "spans" .-> jaeger
  app -- "MCP over HTTP,<br/>signed caller token" --> gateways
  app -- "as the app role:<br/>no table changes" --> postgres
  gateways ~~~ reset
  migrate -- "creates<br/>the tables" --> postgres
  reset -. "drops and recreates<br/>the tables, reseeds" .-> postgres
  reset -. "restores the data,<br/>with the admin secret" .-> gateways
```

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

### Why a policy layer

A prompt asks a model to follow a rule. A policy layer is ordinary code that
sits between what is proposed and what happens, and it decides.

```mermaid
flowchart LR
  agent["An agent proposes"] -- "1 every tool call<br/>2 every proposal" --> policy
  person["A person proposes"] -- "3 every edit<br/>4 the approval<br/>5 the release that follows" --> policy
  policy{{"Policy layer<br/>decide(), 13 rules in a<br/>versioned rule book,<br/>reads the customer's<br/>records itself"}}
  policy -- "allowed" --> done["It happens<br/>the tool runs, the proposal<br/>stands, the approval is<br/>stored, the draft is released"] --> audit[("Audit trail")]
  policy -- "refused" --> refused["Refusal<br/>the rule, the reason and<br/>the most allowed go back<br/>to whoever proposed"] --> audit
```

- **A prompt is a request**, which a model can ignore or be talked out of and code cannot, so the planner's prompt explains the rules only to save turns.
- **The same rule gives the same answer every time**, so a rule can be tested, and every recorded decision names the rule, its version and the rule book version.
- **It binds people as well as agents**: the rule that refuses the agent's $180,000 also refuses the advisor's $150,000, and it runs again at approval with the records read at that moment.
- **It trusts no number from the model**, because the policy function reads the customer's records itself before each decision.
- **It changes without a model change**: a limit is a typed parameter in the rule book, so changing one touches no prompt and needs no retraining.

### The policy rules

The rule book is [rules.yaml](backend/fullbook/governance/rules/rules.yaml),
`decide()` is in [policy.py](backend/fullbook/governance/policy.py), and the
exact wording of each rule is in [contracts.md](docs/architecture/contracts.md), section 4.

| Rule | What it does | When it runs |
|---|---|---|
| `R1-record-fresh` | Refuses advice when the customer record was last reviewed more than 365 days ago. Only a request for details is allowed | Every recommendation except a request for details |
| `R2-shelf-and-suitability` | Refuses a portfolio that is off the approved shelf, above the customer's risk tolerance, or below its minimum | A recommendation that names a portfolio |
| `R3-cash-floor` | Refuses an investment that would leave less cash than six months of spending plus commitments due within 12 months | Investing cash |
| `R4-no-outreach-if-opted-out` | Refuses a meeting invitation for a customer who opted out of marketing contact | Drafting an invitation, and again at approval |
| `R5-approval-token` | Refuses a release without a valid token for this draft and this plan version | Release |
| `R6-tool-scope` | Refuses a tool outside the caller's tool scope, or not in the tool catalogue | Every tool call |
| `R7-large-amount` | Sends a plan to full review when an amount is above $250,000 | Investing or reinvesting |
| `R8-full-review-approver` | Lets only the supervisor approve a plan in full review | Approval |
| `R9-amount-on-record` | Refuses an amount that is missing, not positive, or larger than the records support | Every recommendation |
| `R10-run-budget` | Stops a run after 60 tool calls or 20 model calls for one household | Every tool call and model call by an agent |
| `R11-tools-switched-off` | The kill switch. Refuses every tool call by an agent, or any call to a named tool | Every tool call |
| `R12-run-binding` | Refuses a call that names a household or plan other than the run's own | A call by a caller that works on one household |
| `R13-checked-before-draft` | Refuses a draft of a plan that has not passed the check step | Creating a draft |

### The agents and their loops

There are four agents in three LangGraph graphs, in
[backend/fullbook/agents/](backend/fullbook/agents/). A model is bound to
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

### The seven steps of a plan run

```mermaid
flowchart TB
  subgraph prepare["Steps 1 to 5 run with no person"]
    direction LR
    gather["1 gather<br/>code"] --> plan["2 plan<br/>planner agent,<br/>a loop"] --> check["3 check<br/>code, then the<br/>checker agent"] --> route["4 route<br/>code"] --> draft["5 draft<br/>code"]
  end
  subgraph decide["Steps 6 and 7 wait for a person"]
    direction LR
    wait{{"6 await approval<br/>the graph pauses,<br/>checkpoint in Postgres"}} -. "a person decides,<br/>the graph resumes" .-> release["7 release<br/>code"]
    release -. "approval or<br/>edit refused" .-> wait
  end
  prepare --> decide
```

| Step | What happens |
|---|---|
| 1 gather | Code in [nodes.py](backend/fullbook/agents/plan_graph/nodes.py), which holds steps 1 to 6, reads the household's accounts, cash flow, profile and score, and builds the balance sheet |
| 2 plan | The planner agent loops. The policy function judges each proposal. A refusal returns the rule and the most allowed, and the agent plans again |
| 3 check | The evidence check ([evidence.py](backend/fullbook/governance/evidence.py)) drops any statement with no cited record, with a record the run never read, or with a dollar figure that is not in the record. Then the checker agent reads the rest |
| 4 route | Code picks the lane from the rule results, the refusals, the vulnerable flag and the evidence check. Full review follows an amount above $250,000 (R7), two or more refused proposals, a customer marked vulnerable or a dropped statement |
| 5 draft | The plan document and the meeting invitation are saved as drafts. No invitation is drafted for a customer who opted out |
| 6 await approval | The graph pauses at `interrupt()`. Its state is a LangGraph checkpoint in Postgres, keyed by the run id, so the pause survives a restart. A decision resumes the same thread with `Command(resume=decision)` |
| 7 release | Every approval check in [release.py](backend/fullbook/agents/plan_graph/release.py) runs, in order. Only then are the drafts released. A refused approval or edit sends the run back to wait |

### One catalogue and one executor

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

A tool is defined once, in [catalogue.py](backend/fullbook/tools/catalogue.py),
so what a model is shown and what the executor allows cannot drift apart. A
call from code takes the same path as a call from a model, so no caller has a
way around the checks. The tooling layer's own
[README](backend/fullbook/tools/README.md) follows one call through the steps.

### The approval

A person approves in the release step, and nothing is saved or released
until seven checks in one ordered function, `_approve` in
[release.py](backend/fullbook/agents/plan_graph/release.py), have passed.
In order: the plan can still be approved, it is the version and the drafts
that were on screen, the policy function allows every recommendation again
with the edits applied and the records read now, the customer may still be
contacted if an invitation was drafted, the lane is worked out again, this
person may approve in that lane (R8), and a plan in full review has a note.
An approval can move a plan into full review and never out of it.

Then the approval is stored and a token is signed from it
([approvals.py](backend/fullbook/governance/approvals.py)). The app checks
the token, and the drafts MCP server checks it again on its own side.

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
([caller.py](gateways/fullbook_gateways/caller.py)): signed by the app, good
for one minute, and naming the agent, the run, the household, the person and
the one tool. Details are in [gateways/README.md](gateways/README.md).

### Evaluations, traces and the audit trail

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
| Audit trail | It is the record of decisions, which a trace is not | Every tool call, refusal, model call, dropped statement, approval and release is written as audit rows (a tool call that runs writes two, `tool.called` and `tool.result`). The app's database role can insert and read rows and cannot update or delete them ([schema.sql](backend/fullbook/stores/sql/schema.sql)). There is no hash chain, and the demo reset replaces the table | A hash chain and a write-once archive that the app team cannot administer |

The commands are in [docs/testing.md](docs/testing.md) and
[docs/configuration.md](docs/configuration.md), and the last evaluation
report is [evals/report.md](evals/report.md).

### Proposed infrastructure

This layout is proposed and nothing in it has been deployed. It splits the
one `app` process by privilege, not by size.

```mermaid
flowchart TB
  subgraph target["Proposed. Nothing here has been deployed"]
    direction TB
    users["Staff browsers"] --> api["api<br/>no model key"]
    idp["Identity provider"] -. "sign-on" .-> api
    api --> approval["approval<br/>alone can sign an approval"] --> pg
    api -- "puts runs on the queue" --> pg[("Postgres<br/>run queue, plans,<br/>checkpoints, audit trail")]
    sched["scheduler and event intake<br/>run no agent"] -- "put runs on the queue" --> pg
    migrate["migrate job<br/>owner role"] --> pg
    pg -- "workers pull runs" --> workers["workers<br/>interactive and batch<br/>pools, nothing inbound"]
    pg --> archive[("Write-once<br/>audit archive")]
    workers --> mcpgw["MCP gateway"] --> servers["One MCP server for each<br/>system of record"]
    workers --> modelgw["Model gateway<br/>holds the provider keys"] --> provider["Model provider"]
    workers -. "spans, as from<br/>every service" .-> otel["OpenTelemetry<br/>collector"] --> monitoring["Monitoring"]
  end
```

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
one-off task. [deployment-architecture.md](docs/architecture/deployment-architecture.md)
has that mapping, the sizing and the cost, and
[system-architecture.md](docs/architecture/system-architecture.md) has the
trust boundaries.

### What the tests prove

The 765 tests are there to prove ten claims, among them that a release
without an approval token is refused twice, that the database refuses UPDATE
and DELETE on the audit table, and that no tool can do any of the five absent
actions. [docs/testing.md](docs/testing.md#what-the-tests-prove) lists all
ten and every check.

## What is built, simulated and proposed

| Label | Meaning |
|---|---|
| **Built** | Code in this repository that runs and has tests |
| **Simulated** | It runs, but it stands in for something an enterprise would have |
| **Proposed** | Design only. Code that is written and has never run for real, such as the Terraform, is proposed too |
| **Absent by design** | Left out on purpose. No tool for it exists |

Evaluations, traces and the audit trail have
[their own table](#evaluations-traces-and-the-audit-trail), which says what
is built and what an enterprise adds.

| Part | Status | In this repository | In an enterprise |
|---|---|---|---|
| Policy rules, approval checks, evidence check | Built | Enforced on every run and covered by tests | The same code. The rule book is owned and released by a risk or compliance team |
| Tooling layer | Built | One tool catalogue, one executor, tool scopes, guards, a run budget and a kill switch | The same, with the budget and the switch in a shared store so they hold across processes |
| The agents and the approval pause | Built | LangGraph graphs with a Postgres checkpointer, inside the API process | Separate workers that take runs from a queue |
| MCP servers | Built | Six MCP servers in their own service. The data behind them is generated | Each server is owned by the team that owns the system behind it |
| Planning engine | Built | Deterministic code with a fixed seed, simple on purpose | An existing planning engine behind the same tool |
| The organisation and its customers | Simulated | 60 generated households. The names of people and firms are invented, and any resemblance to a real person or firm is unintended | Existing systems of record, reached only through the MCP servers |
| The walk-through households | Simulated | Six households are fixed by hand. The five with no advisor are always planned, so that each lane and each refusal can be shown | Not applicable |
| The dropped statement on HH-0042 | Simulated | On purpose. The scripted planner writes one wrong figure for this one household. It is marked in [planner.py](backend/fullbook/model/scripted/planner.py) | Not applicable |
| The model | Simulated | A scripted model drives the same graphs, tools and rules. It proves the controls, not the quality of the writing. A language model is a setting, and none has been run against this build | A model reached through a model gateway, with an evaluation run before any change of model |
| Scoring | Simulated | A points table | A deployed predictive model behind the same tool, under the organisation's model review |
| Drafts store | Simulated | A local store. Release records a status and sends nothing | An existing document system behind the same tools |
| Sign-on | Simulated | Two seeded users. The browser names one in a header and nothing proves it. The rule that only a supervisor approves a plan in full review is built and tested | The organisation's single sign-on. One function, `current_user`, is replaced |
| Caller identity at the MCP servers | Simulated | A token signed with one shared key. A server knows the app signed the call, not which agent made it | An identity for each agent and each person, checked at an MCP gateway in front of the servers |
| The overnight job | Simulated | It runs at first start, or when you run `make overnight`. There is no scheduler | A scheduler and event intake that put runs on a queue |
| Cloud deployment | Proposed | Terraform in `infra/terraform`. Validated, never applied | The layout under [Proposed infrastructure](#proposed-infrastructure) |
| CI | Proposed | A GitHub Actions workflow in `infra/ci/ci.yml` that lists the same checks as the Makefile. It is not switched on in this repository and has never run on GitHub | The same workflow, switched on, with gates before release |
| Personal data and prompt injection before a model call | Proposed | Not built. Today the planner agent is sent the whole household record, free text included. The agents have no web access | The model is sent only what it needs, and free text from records is masked and labelled as data. See [data-architecture.md](docs/architecture/data-architecture.md), section 8.1 |
| Trading, moving money, sending to customers, changing a customer record, declining | Absent by design | No tool for any of them exists | Still absent. An approver signs off before a customer sees anything |

### Limits

Four limits the table does not state. The full list is in
[architecture.md](docs/architecture/architecture.md), section 9.

- **The evidence check covers dollar figures only.** Dates, names and percentages are left to the checker agent. Ask answers and insights are not checked statement by statement.
- **One app process is assumed.** The run budget and the approval lock are kept in memory, and an audit row is made single by reading and then writing, which two processes could both pass.
- **The kill switch is a setting read at start.** It takes effect at a restart and does not stop a run in flight.
- **The data is simple.** Transactions are monthly lines for each category and do not reconcile to the balances. The projection leaves out inflation and tax.

## Running a language model

Every setting has a working default, so the scripted model needs no `.env`
file. For a language model, run `cp .env.example .env`, set
`MODEL_PROVIDER=anthropic`, `ANTHROPIC_API_KEY` and `MODEL_NAME` in it, and
run `make up` again.

- The seeded queue stays as it is, labelled as written by the scripted model. A run you start with **Prepare a plan now** uses the language model, and `make overnight` prepares the whole queue again with it.
- Treat the first live run as a test. The model row in the table above says why.
- Expect fewer plans in the fast lane: one dropped statement moves a plan into full review.

[docs/configuration.md](docs/configuration.md) lists every setting and what
else to know before a live run.

## Commands

Run `make` on its own to list every command.

| Command | What it does |
|---|---|
| `make up` | Builds and starts the stack, and waits until it is healthy |
| `make smoke` | Starts the stack and runs nine checks on it |
| `make demo-reset` | Puts the demo back as it was at first start |
| `make test` | Runs the 765 tests. Needs Python 3.12, Docker, and Node 22.13 or later, or Node 24 |
| `make eval` | Runs the 17 evaluation scenarios |
| `make traces` | Starts the stack with a local trace viewer and checks that spans arrive |
| `make lint` | Runs every static check |
| `make down`, `make clean` | Stops the stack. `make clean` also deletes its data |

## Further reading

[docs/README.md](docs/README.md) is the index of every document.

| Document | What it is for |
|---|---|
| [docs/walkthrough.md](docs/walkthrough.md) | The ten-minute walk-through of the app |
| [docs/configuration.md](docs/configuration.md) | Every setting, a language model, traces, the other commands, and what to do if the stack does not start |
| [docs/testing.md](docs/testing.md) | The ten claims the tests prove, every suite and check, and how long each takes |
| [docs/architecture/architecture.md](docs/architecture/architecture.md) | The software as built, with the test behind each claim and the full list of what is not done |
| [docs/architecture/contracts.md](docs/architecture/contracts.md) | The reference: tools, rules, settings, audit events and the API |
| [docs/architecture/system-architecture.md](docs/architecture/system-architecture.md) | The target system in an enterprise: services, trust boundaries, identity |
| [docs/architecture/data-architecture.md](docs/architecture/data-architecture.md) | Where the data would come from, how fresh it is, and how each MCP server is fed |
| [docs/architecture/deployment-architecture.md](docs/architecture/deployment-architecture.md) | How the target would run: zones, sizing, cost, phases |
| [docs/adr/](docs/adr/README.md) | Ten decision records |
| [gateways/README.md](gateways/README.md), [backend/fullbook/tools/README.md](backend/fullbook/tools/README.md), [web/README.md](web/README.md), [infra/terraform/README.md](infra/terraform/README.md) | One README for each part |
