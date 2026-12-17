# Full Book: documents

This folder holds the documents for Full Book. The
[main README](../README.md) says what the product is, how to run it and how
it is designed. Read that first.

## What to read, in order

| # | Document | What it is for | Read it when |
|---|---|---|---|
| 1 | [../README.md](../README.md) | What it is, the quickstart, the solution design, what is built and what is not. Eight diagrams: the containers, the policy layer, the planner agent's loop, the Ask agent's loop, the plan run, the tool path, evaluations and traces, and the proposed infrastructure | Always first |
| 2 | [walkthrough.md](walkthrough.md) | Ten steps through the running app, with the control to press at each one | You have the app open |
| 3 | [architecture/architecture.md](architecture/architecture.md) | The software as built. Each principle names the code that enforces it and the test that checks it. Section 9 lists everything that is simulated or not done | You want to check a claim against the code |
| 4 | [../backend/fullbook/tools/README.md](../backend/fullbook/tools/README.md) | One tool call followed step by step, from the model to the audit trail | You want to see how a control is applied |
| 5 | [adr/README.md](adr/README.md) | Ten decision records. Each gives the context, the decision, what was rejected and the consequence | You want to know why it is built this way |
| 6 | [architecture/contracts.md](architecture/contracts.md) | The reference: names, ports, settings, the 22 tools, the 13 rules, the audit event kinds and the API | You need an exact name or value |
| 7 | [testing.md](testing.md) | The ten claims the tests prove, every test suite and check, how long it takes, and what has never been run | You want to run the checks |
| 8 | [configuration.md](configuration.md) | What to do if the stack does not start, every setting, how to run a language model, and the other commands | You want to change how it runs |
| 9 | [architecture/system-architecture.md](architecture/system-architecture.md) | The target system in an enterprise: people, services, trust boundaries, identity from end to end | You want to know how the demo becomes a system in service |
| 10 | [architecture/data-architecture.md](architecture/data-architecture.md) | Where the data would come from, how fresh it must be, how each MCP server is fed, and where a predictive model fits | You want to know how each stand-in becomes real |
| 11 | [architecture/deployment-architecture.md](architecture/deployment-architecture.md) | How the target would run: zones, the run queue, resilience, sizing, cost and phases | You want the infrastructure view |

Documents 2 to 8 describe what is in the repository. Documents 9 to 11 are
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

The main README's [Terms](../README.md#terms) table has the rest.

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
| Seeded queue | 12 plans | The morning queue, or `GET /api/queue` |
| Generated households | 60, of which 40 have no advisor | `GET /api/metrics` |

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
