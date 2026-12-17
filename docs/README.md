# Full Book: documents

This folder holds the documents for Full Book. The
[main README](../README.md) says what the product is, how to run it and how
it is set up. Read that first.

## What to read, in order

| # | Document | What it is for | Read it when |
|---|---|---|---|
| 1 | [../README.md](../README.md) | What it is, how to start it, what you will see, how the agents, the policy layer, the tools and the approval are set up, the infrastructure today and proposed, and what is built and what is not. Four diagrams: the plan run, the policy layer, the containers and the proposed layout | Always first |
| 2 | [walkthrough.md](walkthrough.md) | Ten steps through the running app, with the control to press at each one | You have the app open |
| 3 | [solution-design.md](solution-design.md) | The detail behind the main README's Agent setup and Infrastructure setup sections. Four diagrams: the planner agent's loop, the Ask agent's loop, the tool path, and evaluations and traces. Also the approval checks in order, why each container is the way it is, each split in the proposed layout, and what each part becomes in an enterprise | You want more than the README's summary of a part |
| 4 | [architecture/architecture.md](architecture/architecture.md) | The software as built. Each principle names the code that enforces it and the test that checks it. Section 9 lists everything that is simulated or not done | You want to check a claim against the code |
| 5 | [../backend/fullbook/tools/README.md](../backend/fullbook/tools/README.md) | One tool call followed step by step, from the model to the audit trail | You want to see how a control is applied |
| 6 | [adr/README.md](adr/README.md) | Ten decision records. Each gives the context, the decision, what was rejected and the consequence | You want to know why it is built this way |
| 7 | [architecture/contracts.md](architecture/contracts.md) | The reference: names, ports, settings, the 22 tools, the 13 rules, the audit event kinds and the API | You need an exact name or value |
| 8 | [testing.md](testing.md) | The ten claims the tests prove, every test suite and check, how long it takes, and what has never been run | You want to run the checks |
| 9 | [configuration.md](configuration.md) | What to do if the stack does not start, every setting, how to run a language model, and the other commands | You want to change how it runs |
| 10 | [architecture/system-architecture.md](architecture/system-architecture.md) | The target system in an enterprise: people, services, trust boundaries, identity from end to end | You want to know how the demo becomes a system in service |
| 11 | [architecture/data-architecture.md](architecture/data-architecture.md) | Where the data would come from, how fresh it must be, how each MCP server is fed, and where a predictive model fits | You want to know how each stand-in becomes real |
| 12 | [architecture/deployment-architecture.md](architecture/deployment-architecture.md) | How the target would run: zones, the run queue, resilience, sizing, cost and phases | You want the infrastructure view |

Documents 2 to 9 describe what is in the repository. Document 3 also holds
the proposed layout, which is labelled as proposed. Documents 10 to 12 are
designs. Nothing in them has been deployed or load tested. Where a design
document and [architecture.md](architecture/architecture.md) disagree about
what is built, architecture.md is right. Where a document and the code
disagree, the code is right.

`images/` holds the screenshots that the main README and the walk-through
show.

## Three labels

Every document marks each element with one of three labels.

| Label | Meaning |
|---|---|
| **built** | Code in this repository that runs and has tests |
| **simulated** | It runs, but it stands in for something an enterprise would have: seeded users, generated data, a scripted model, a make command in place of a scheduler |
| **proposed** | Design only. Code that is written and has never run for real, such as the Terraform, is proposed too |

The main README's table adds a fourth, "absent by design", for the actions no
tool exists for.

## Names

A few words mean one thing each across the documents.

| Name | What it is |
|---|---|
| Tooling layer | The one tool catalogue and the one executor every tool call goes through, inside the app. `backend/fullbook/tools` |
| MCP server | One of the six servers that hold the demo's data, one for each domain: banking, profile, planning, products, scoring, drafts |
| `gateways` | The Compose service and the Python project that run the six MCP servers. The code, architecture.md and contracts.md also call each server a gateway |
| MCP gateway | A shared network service in front of many MCP servers. It is proposed in the design documents. None exists in the repository |
| Policy layer | The policy function and the rule book together: ordinary code between what is proposed and what happens |
| Policy function | `decide()`, the one function that judges the 13 rules |
| Rule book | The versioned file that holds the 13 rules, `rules.yaml` |
| Scripted model | The deterministic stand-in for a language model. It needs no key |
| Audit trail | The record of every step. Its rows are in the audit table, which the app can add to and cannot change |
| Statement | One sentence of a plan, with the records it cites |
| Household | The customers of one home, planned together. Ids look like `HH-0007` |
| Evidence | A record a tool returned, with a stable reference such as `banking:totals:HH-0007:liquid_cash` |
| Evidence check | Code that drops a statement its records do not support |
| Policy rule | One of 13 checks, for example `R3-cash-floor`. A rule can refuse, or send a plan to full review |
| Lane | Where a plan goes after it is checked. Fast lane: an advisor may approve. Full review: only the supervisor may approve. Data request: the customer record is out of date. On hold: the customer opted out of contact |
| Flagged item | An inference, a refusal or an open question on a plan. The reviewer must open each one before approving |
| Caller | Whoever makes a tool call: one of the four agents, the policy function, the release code, or a person using the app. Each has a tool scope, the list of tools it may use |
| Release | Marks a draft as approved for the advisor to use. Nothing is sent to the customer |

## Facts the documents agree on

| Fact | Value | How to check it |
|---|---|---|
| Tests | 765: 156 gateways, 475 backend, 134 web | `make test` |
| Evaluation scenarios | 17 | `make eval` |
| Policy rules | 13, R1 to R13 | The Controls screen, or `GET /api/controls` |
| Tools | 22: 13 on the MCP servers, 9 inside the app | The Controls screen, or `GET /api/controls` |
| MCP servers | 6 | `gateways/README.md` |
| Agents | 4, in three LangGraph graphs: the planner agent and the checker agent in the plan graph, the insight agent and the Ask agent | The Controls screen |
| Callers with a tool scope | 7: the four agents, the policy function, the release code, a person using the app | The Controls screen |
| Smoke checks | 9 | `make smoke` |
| Seeded queue | 12 plans: 7 in the fast lane, 3 in full review, 1 data request, 1 on hold | The morning queue, or `GET /api/queue` |
| Generated households | 60, of which 40 have no advisor | `GET /api/metrics` |
| Stack | FastAPI, Pydantic, LangGraph with a Postgres checkpointer, FastMCP, React with Vite, Postgres 17, Docker Compose, Terraform | `compose.yaml`, and the project files in `backend/`, `gateways/` and `web/` |

Three things have not happened:

- No language model has been run against this build.
- The Terraform has been validated and never applied.
- The CI workflow in `infra/ci/ci.yml` has never run on GitHub.

## When these were written

The decision records and the architecture documents are dated 15 Dec 2026. The
design documents cite outside pages, such as the MCP specification and
vendors' product pages. Each one lists its sources and says which were read on
that date and which were not verified against the source. Vendor names in
those documents are technology references. The only outside service the code
can call is the model provider, and only when a key is set. No account on any
other platform named in the documents was used.
