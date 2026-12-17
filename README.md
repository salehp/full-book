# Full Book

Full Book is a working demo of a governed AI agent, set in a fictional bank.
Overnight it prepares a rule-checked financial plan for each household that
no advisor covers, and in the morning a licensed advisor reviews the evidence
and approves. All data is generated, and the default model is a scripted
stand-in that needs no key:
[Built, simulated, proposed](#built-simulated-proposed) says which part is which.

**Contents**

- [Summary](#summary): what it is and why it is interesting
- [App setup](#app-setup): run it with one command and no key
- [What you will see](#what-you-will-see): eight things to try in five minutes
- [Agent setup](#agent-setup): how an agent is set up and controlled. [Agents](#agents), [Policy layer](#policy-layer), [Tools](#tools), [Approval and audit trail](#approval-and-audit-trail)
- [Infrastructure setup](#infrastructure-setup): one machine today, and a design. [What runs today](#what-runs-today), [Proposed layout](#proposed-layout)
- [Tests and evaluations](#tests-and-evaluations): how it is checked
- [Built, simulated, proposed](#built-simulated-proposed): what is real and what is not, with the [Limits](#limits)
- [Go deeper](#go-deeper): where to read next, by question

With two minutes, read Summary and App setup. With ten, read to the end. No
section depends on the one before it. A **More** line under a section says
where its detail is, and a word you do not know is in the
[glossary](docs/README.md#names).

## Summary

Harbourline Bank is a fictional retail bank. It has more affluent customers
than its licensed advisors can call, so most of them never get a financial
plan. The agent prepares one overnight for every household that no advisor
covers. In the morning an advisor opens a queue, reads the evidence beside
each statement, edits what they disagree with, and approves.

![The advisor's morning queue](docs/images/queue.png)

*The morning queue: 12 plans prepared overnight, each with the reason it is there.*

The agent supports a decision. It does not make one. It cannot place a trade,
move money, send anything to a customer, change a customer record or decline a
customer, because no tool for any of those exists. Every policy rule is code
that runs outside the model. Every step is written to an audit trail that the
app cannot edit. The pattern is not tied to this setting:
[an agent proposes](#agents), [a policy layer in code judges](#policy-layer),
[a person approves](#approval-and-audit-trail), and
[the record is kept](#approval-and-audit-trail).

The stack is FastAPI, Pydantic, LangGraph with a Postgres checkpointer,
FastMCP, React with Vite, Postgres 17, Docker Compose and Terraform. It is a
demo, not a product in service.

## App setup

One command starts everything. You need Docker with Compose version 2, and
`make`. You do not need a model key, Python or Node. The stack was last
checked with Docker 27.3 and Compose 2.29 on macOS.

```sh
make up
```

Then open http://localhost:8000 in a browser. `make up` returns when every
service is healthy. The first start builds two images, which takes a few
minutes.

| Question | Answer |
|---|---|
| What starts | Postgres, a one-shot `migrate` job that creates the tables, the `gateways` service (six MCP servers) and the `app` service (API, agents and the web app) |
| What you see | The morning queue with 12 plans, none approved. On first start the app runs the overnight job with the scripted model, so the queue fills a moment after the app is healthy. The app's date is fixed at 15 Dec 2026, so the demo repeats |
| Who you are | Maya Okafor, an advisor, one of two seeded users. The other is Daniel Reyes, the supervisor, and **Act as the supervisor** at the bottom left switches to him. There is no sign-in |
| Ports | 8000 for the app and 5433 for Postgres, both on 127.0.0.1 only. The `gateways` service publishes no port. The trace viewer, when you ask for it, also opens 16686 |
| Stop and reset | `make down` keeps the data. `make clean` deletes it, and the next `make up` builds it again from the seed. `make demo-reset` puts the demo back as it was at first start |

If it does not start, see [docs/configuration.md](docs/configuration.md#if-it-does-not-start).

A language model is a setting. The default is the scripted model, a
deterministic stand-in that drives the same graphs, tools and rules, and
every setting has a working default, so it needs no `.env` file. For a
language model, run `cp .env.example .env`, set `MODEL_PROVIDER=anthropic`,
`ANTHROPIC_API_KEY` and `MODEL_NAME` in it, and run `make up` again. The
seeded queue stays as the scripted model wrote it and is labelled so. A run
you start with **Prepare a plan now** uses the language model. None has been
run against this build, so treat the first live run as a test.

More: every setting, every command and what to know before a live run in [docs/configuration.md](docs/configuration.md). The code is [compose.yaml](compose.yaml), the [Makefile](Makefile) and [.env.example](.env.example).

## What you will see

Eight things to try in about five minutes, with no key. They show what the
running app proves, before any design. Approving changes the demo data, and
`make demo-reset` puts it back.

Four terms first:

- A **statement** is one sentence of a plan, and its **evidence** is the records it cites.
- A **lane** is where a plan goes after it is checked. Of the 12 seeded plans, 7 are in the fast lane (an advisor may approve), 3 in full review (only the supervisor may approve), 1 is a data request (the customer record is out of date) and 1 is on hold (the customer opted out of contact).
- A **flagged item** is an inference, a refusal or an open question on a plan. The reviewer must open each one before approving.

| # | Do this | What it shows |
|---|---|---|
| 1 | Open the first row of the morning queue, HH-0007, and select any statement | The Evidence tab shows the record the statement cites |
| 2 | Read the first recommendation | Overnight the agent proposed investing $180,000. The rule `R3-cash-floor` refused it and gave the most allowed, $107,200. The agent planned again at $105,000 |
| 3 | Choose **Edit this recommendation** and raise the amount to $150,000 | The same rule refuses you, before you can approve |
| 4 | Put the amount back. Open the seven flagged items, then choose **Review and approve** and **Approve and release** | The approval is stored, a short-lived token is signed from it, and only then are the two drafts released. Nothing is sent to the customer. The Audit trail tab shows every step |
| 5 | Open HH-0042 | Only a supervisor can approve it: the amount is above $250,000, and the evidence check, which is code, dropped one statement that its records do not support. **Act as the supervisor**, at the bottom left, switches user |
| 6 | On a plan, choose **Ask about this plan** and ask: What is the chance of meeting this household's goals? | The Ask agent looks up a tool it did not start with, calls it, and says so |
| 7 | On the morning queue choose **Prepare a plan now**, then **Start the run** | A live run: each tool call, proposal and refusal, shown one at a time so it can be read |
| 8 | Open **Controls** | The limits in force, the 13 policy rules, each caller's tool scope, the tool catalogue and the five actions no tool exists for, read from the running code |

![A plan with its evidence and rule results](docs/images/plan-review.png)

*A plan in review: each statement carries numbers that point to the records behind it.*

More: the same steps in full, with the control to press at each one and more screenshots, in [docs/walkthrough.md](docs/walkthrough.md).

## Agent setup

An agent here is set up from four things, each with a subsection below: the
[agents](#agents) and the fixed steps they work inside, the
[policy layer](#policy-layer) that judges every action, the [tools](#tools)
that are the only way to read or do anything, and the
[approval with its audit trail](#approval-and-audit-trail). The policy layer
is described in full here. The detail behind the other three is in
[docs/solution-design.md](docs/solution-design.md).

### Agents

There are four agents in three LangGraph graphs: the planner agent and the
checker agent in the plan graph, the insight agent, and the Ask agent. A plan
run is the seven steps below: five run with no person, and two wait for one.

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

- **The model works inside fixed steps** and does not choose their order. Code does the arithmetic.
- **Step 3 is two checks.** The evidence check, which is code, drops a statement its records do not support. Then the checker agent reads the rest.
- **Code picks the lane in step 4**, from the rule results, the refusals, the vulnerable flag and the evidence check.
- **Step 6 is the one pause for a person.** It is a LangGraph checkpoint in Postgres, so it survives a restart.
- **No agent can write.** An agent's tool scope is the list of tools it may use, and none holds a tool that writes: the three draft tools belong to the release code.

| Agent | Graph and step | How it runs | Tools bound to the model |
|---|---|---|---|
| Planner | Plan graph, step 2 | Loops, for up to 12 turns | Seven |
| Checker | Plan graph, step 3 | One typed model call for a plan | None |
| Insight | Insight graph, overnight | One model call for each signal that code found | None |
| Ask | Ask graph, when a person asks | Loops, for up to six replies | Eight from the first turn. A tool it finds in the tool catalogue is bound on the next turn, and only if its tool scope holds it |

More: both loop pictures, the checker and insight agents and the seven steps one by one in [docs/solution-design.md](docs/solution-design.md#agents). The code is in [backend/fullbook/agents/](backend/fullbook/agents/). The decisions are records [0002](docs/adr/0002-own-fastapi-host-with-postgres-checkpointer.md) and [0005](docs/adr/0005-plain-langgraph-and-a-scripted-model.md).

### Policy layer

A prompt asks a model to follow a rule. A policy layer is ordinary code that
sits between what is proposed and what happens, and it decides. Here it is 13
rules in a versioned rule book, judged by one function, `decide()`, at five
points.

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

<details>
<summary>The 13 rules, one line each</summary>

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

</details>

More: the rule book is [rules.yaml](backend/fullbook/governance/rules/rules.yaml) and `decide()` is in [policy.py](backend/fullbook/governance/policy.py). The exact wording of each rule is in [contracts.md](docs/architecture/contracts.md), section 4, and the decision is record [0003](docs/adr/0003-controls-in-code-at-three-points.md). The Controls screen shows the same rules, read from the running code.

### Tools

**The catalogue.** A tool is the only way an agent can read or do anything.
There are 22, each defined once in one tool catalogue: 13 on six MCP servers
and 9 inside the app. Three of them write, and only drafts. A caller is
whoever makes a tool call: one of the four agents, the policy function, the
release code, or a person using the app. Each caller has a tool scope, the
list of tools it may use.

**The executor.** Every call, from a model or from code, goes through one
executor, in nine steps in a fixed order: the run budget, the kill switch and
the tool scope, binding to the run, argument checks and guards, then an audit
row, the tool itself, its typed result, and the evidence with a second audit
row. No caller has a way around the checks. The catalogue and the executor
together are the tooling layer.

**The MCP servers.** An MCP server offers tools over the Model Context
Protocol. Six of them hold the demo's data, one for each domain, in a service
named `gateways`. Each keeps its own store and checks a caller token on every
call: signed by the app, good for one minute, and naming the one tool. Every
tool returns its data together with the evidence a plan may cite.

| Server | In an enterprise | Data here |
|---|---|---|
| banking | The system of record for accounts and transactions | Generated accounts and 24 months of monthly transaction lines |
| profile | Customer records, consent and the list of who covers whom | Generated |
| planning | An existing planning engine | Deterministic code: a yearly projection and 2,000 seeded simulated paths |
| products | The approved product shelf | Four portfolios, one of them off the shelf |
| scoring | A deployed predictive model | A transparent points table |
| drafts | A document system | A local store. Release records a status and sends nothing |

More: the executor picture and the tools on each server in [docs/solution-design.md](docs/solution-design.md#tools). One call followed step by step is in [backend/fullbook/tools/README.md](backend/fullbook/tools/README.md), the servers are in [gateways/README.md](gateways/README.md), and the decision is record [0007](docs/adr/0007-one-tool-catalogue-and-one-executor.md).

### Approval and audit trail

**Approval.** A person approves in the release step, and nothing is saved or
released until seven checks in one ordered function have passed. In one of
them the policy function allows every recommendation again, with the edits
applied and the records read at that moment. An approval can move a plan into
full review and never out of it. Then the approval is stored and a
short-lived token is signed from it. The app checks the token, and the drafts
MCP server checks it again on its own side. A release marks a draft as
approved for the advisor to use. Nothing is sent to the customer.

**Audit trail.** Every tool call, refusal, model call, dropped statement,
approval and release is written as audit rows. The app's database role can
insert and read rows and cannot update or delete them. There is no hash
chain, and the demo reset replaces the table. A trace says where the time
went. The audit trail says what was decided.

More: the seven checks in order in [docs/solution-design.md](docs/solution-design.md#approval), and what an enterprise adds to the audit trail [in the same document](docs/solution-design.md#evaluations-traces-and-the-audit-trail). The code is [release.py](backend/fullbook/agents/plan_graph/release.py), [approvals.py](backend/fullbook/governance/approvals.py) and [schema.sql](backend/fullbook/stores/sql/schema.sql), and the decision is record [0006](docs/adr/0006-insert-only-audit-table.md).

## Infrastructure setup

There are two pictures. One runs today and is Built. The other is a design
and is Proposed. This page keeps them apart.

### What runs today

Built: Docker Compose on one machine. A normal start runs `postgres`,
`migrate`, `gateways` and `app`. `jaeger` and `demo-reset` run only on
request.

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

- **`migrate` runs first and exits.** It alone holds the table owner's credential in a normal start, so the running app cannot alter or drop the audit table.
- **`gateways` has no port on the host.** The only way to the data is a call the app signed.
- **Every published port is on 127.0.0.1 only.** The passwords are development defaults, and the only call that leaves the machine goes to the model provider when a key is set.
- **Traces are opt-in.** `make traces` starts the stack with a local trace viewer, and a default start exports nothing.

More: why each container is the way it is in [docs/solution-design.md](docs/solution-design.md#what-runs-today). The services and their credentials are in [architecture.md](docs/architecture/architecture.md), section 2, and traces are in [docs/configuration.md](docs/configuration.md#see-traces). The code is [compose.yaml](compose.yaml) and [infra/postgres/](infra/postgres/).

### Proposed layout

Proposed: nothing in this layout has been deployed. It splits the one `app`
process by privilege, not by size. The `api` service is the only one people
reach, and it holds no model key. The `approval` service alone can sign an
approval. The workers pull runs from a queue, and nothing reaches them from
outside.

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

The Terraform in `infra/terraform` is validated and has never been applied.
It mirrors today's two services, `app` and `gateways`, and not this split.
The CI workflow in `infra/ci/ci.yml` is not switched on in this repository
and has never run on GitHub.

More: each split and why in [docs/solution-design.md](docs/solution-design.md#proposed-layout). Sizing and cost are in [deployment-architecture.md](docs/architecture/deployment-architecture.md), the trust boundaries in [system-architecture.md](docs/architecture/system-architecture.md), and the Terraform in [infra/terraform/README.md](infra/terraform/README.md).

## Tests and evaluations

Four commands check the build. No test calls a model provider.

| Command | What it runs | Needs |
|---|---|---|
| `make test` | 765 tests: 156 gateways, 475 backend, 134 web | Python 3.12, Docker, and Node 22.13 or later, or Node 24 |
| `make eval` | 17 evaluation scenarios with known answers, through the real plan graph, tools and rules, with the scripted model. One failure fails the command | Python 3.12 |
| `make smoke` | Starts the stack, prints nine checks on it and ends with `Smoke test passed.` | Docker and `curl` |
| `make lint` | Every static check | Python 3.12, and Node 22.13 or later, or Node 24 |

The tests are there to prove ten claims, among them that a release without
an approval token is refused twice, that the database refuses UPDATE and
DELETE on the audit table, and that no tool can do any of the five absent
actions.

Evaluations are the regression test for agent behaviour. A model's behaviour
changes when the model, a prompt or a tool changes, and nothing else tests
for that. An enterprise adds the scenarios against a real model on every
change and on a schedule, with thresholds that block a release.

More: all ten claims, every suite and what has never been run in [docs/testing.md](docs/testing.md#what-the-tests-prove). The last evaluation report is [evals/report.md](evals/report.md).

## Built, simulated, proposed

Every part carries one of three labels. A fourth marks what was left out on
purpose.

- **Built**: code in this repository that runs and has tests.
- **Simulated**: it runs, but it stands in for something an enterprise would have.
- **Proposed**: design only. Code that is written and has never run for real, such as the Terraform, is proposed too.
- **Absent by design**: left out on purpose. No tool for it exists.

Three things have not happened:

- No language model has been run against this build.
- The Terraform is validated and has never been applied.
- The CI workflow in `infra/ci/ci.yml` is not switched on and has never run on GitHub.

| Part | Status | In this repository |
|---|---|---|
| Policy rules, approval checks, evidence check | Built | Enforced on every run and covered by tests |
| Tooling layer | Built | One tool catalogue, one executor, tool scopes, guards, a run budget and a kill switch |
| The agents and the approval pause | Built | LangGraph graphs with a Postgres checkpointer, inside the API process |
| MCP servers | Built | Six MCP servers in their own service. The data behind them is generated |
| Planning engine | Built | Deterministic code with a fixed seed, simple on purpose |
| The organisation and its customers | Simulated | 60 generated households, 40 of them with no advisor, and 24 months of transactions. The names of people and firms are invented, and any resemblance to a real person or firm is unintended |
| The walk-through households | Simulated | Six households are fixed by hand. The five with no advisor are always planned, so that each lane and each refusal can be shown |
| The dropped statement on HH-0042 | Simulated | On purpose. The scripted planner writes one wrong figure for this one household. It is marked in [planner.py](backend/fullbook/model/scripted/planner.py) |
| The model | Simulated | A scripted model drives the same graphs, tools and rules. It proves the controls, not the quality of the writing |
| Scoring | Simulated | A points table |
| Drafts store | Simulated | A local store. Release records a status and sends nothing |
| Sign-on | Simulated | Two seeded users. The browser names one in a header and nothing proves it. The rule that only a supervisor approves a plan in full review is built and tested |
| Caller identity at the MCP servers | Simulated | A token signed with one shared key. A server knows the app signed the call, not which agent made it |
| The overnight job | Simulated | It runs at first start, or when you run `make overnight`. There is no scheduler |
| Cloud deployment | Proposed | Terraform in `infra/terraform` that mirrors today's two services, not the [proposed layout](#proposed-layout). Validated, never applied |
| CI | Proposed | A GitHub Actions workflow in `infra/ci/ci.yml` that lists the same checks as the Makefile. It is not switched on in this repository and has never run on GitHub |
| Personal data and prompt injection before a model call | Proposed | Not built. Today the planner agent is sent the whole household record, free text included. The agents have no web access |
| Trading, moving money, sending to customers, changing a customer record, declining | Absent by design | No tool for any of them exists |

More: what each part becomes in an enterprise in [docs/solution-design.md](docs/solution-design.md#in-an-enterprise).

### Limits

Four limits the table does not state. The full list is in
[architecture.md](docs/architecture/architecture.md), section 9.

- **The evidence check covers dollar figures only.** Dates, names and percentages are left to the checker agent. Ask answers and insights are not checked statement by statement.
- **One app process is assumed.** The run budget and the approval lock are kept in memory, and an audit row is made single by reading and then writing, which two processes could both pass.
- **The kill switch is a setting read at start.** It takes effect at a restart and does not stop a run in flight.
- **The data is simple.** Transactions are monthly lines for each category and do not reconcile to the balances. The projection leaves out inflation and tax.

## Go deeper

[docs/README.md](docs/README.md) is the index of every document, and its
[Names](docs/README.md#names) table is the glossary.

| You want to | Read |
|---|---|
| See it step by step in the running app | [docs/walkthrough.md](docs/walkthrough.md), a ten-minute walk-through |
| Read the detail behind this page | [docs/solution-design.md](docs/solution-design.md): the agent loops, the executor, the approval checks, why each container is as it is, and what each part becomes in an enterprise |
| Check a claim against the code | [docs/architecture/architecture.md](docs/architecture/architecture.md): the software as built, with the test behind each claim and the full list of what is not done |
| Find an exact name or value | [docs/architecture/contracts.md](docs/architecture/contracts.md): tools, rules, settings, audit events and the API |
| Know why it is built this way | [docs/adr/](docs/adr/README.md): ten decision records |
| See the target system in an enterprise | [system-architecture.md](docs/architecture/system-architecture.md) for services, trust boundaries and identity. [data-architecture.md](docs/architecture/data-architecture.md) for where the data would come from, how fresh it is, and how each MCP server is fed. [deployment-architecture.md](docs/architecture/deployment-architecture.md) for zones, sizing, cost and phases |
| Run it another way, or check it | [docs/configuration.md](docs/configuration.md): every setting, a language model, traces, the other commands, and what to do if the stack does not start. [docs/testing.md](docs/testing.md): the ten claims the tests prove, every suite and check, and how long each takes |
| Read about one part | [gateways/README.md](gateways/README.md), [backend/fullbook/tools/README.md](backend/fullbook/tools/README.md), [web/README.md](web/README.md), [infra/terraform/README.md](infra/terraform/README.md) |
