# Full Book: tests and checks

The ten claims the tests are there to prove, every check in the repository,
and what has never been run.

## What the tests prove

1. A release without an approval token is refused, by the app and again by the drafts MCP server.
2. The database refuses UPDATE and DELETE on the audit table, and the app holds no credential that could drop it.
3. Approving once writes exactly one set of audit rows, however often the run resumes.
4. No tool in the tool catalogue can place a trade, move money, send anything to a customer, change a customer record or decline a customer. Only the three draft tools write.
5. A statement with no evidence, or with a wrong dollar figure, is dropped before it reaches the plan the advisor reviews.
6. The refusal on HH-0007 is triggered by seeded data, not by the model's choice.
7. An advisor cannot approve a plan in full review, and an edit cannot move a plan out of full review.
8. An approval for a plan version or drafts that were not on screen is refused.
9. An MCP server refuses a call with no caller token.
10. With `ENVIRONMENT` set to anything but `dev`, nothing starts on a public default key or password.

## The commands

| Command | What it runs | What it proves | Time |
|---|---|---|---|
| `make test` | All three suites below: 765 tests | | about 2 min 15 s |
| `make test-gateways` | 156 tests | The generated data, the 13 server tools, the caller check, the approval token, a real HTTP round trip, the start-up check | 17 s |
| `make test-backend` | 475 tests, against a throwaway Postgres | The policy rules, approvals, the evidence check, the executor, that the tool catalogue matches the real servers, the graphs, the API, database privileges, settings, traces, import contracts, generated files | 1 min 37 s |
| `make test-web` | 134 tests | Labels, formats, the review logic, and the in-browser mock against the contract | 22 s |
| `make eval` | 17 scenarios | Each runs the real plan graph, tools and rules for one household and compares the result with a known answer. One failing scenario fails the command. The last report is [evals/report.md](../evals/report.md) | 9 s |
| `make lint` | Ruff, four import contracts, mypy, TypeScript, ESLint, generated files | Style, the layer contract, types on the domain, governance and tools packages, and that the checked-in OpenAPI document and TypeScript types are current | 8 s |
| `make smoke` | `make up`, then nine checks on the running stack | See the list below | 3 s after the stack is up |
| `make traces` | The stack with a local trace viewer | Spans for a run, a graph step, a tool call and a model call arrive | not timed |
| `make tf-validate` | `terraform fmt` and `validate`, through Docker | The Terraform is well formed. It says nothing about whether an apply would work | 7 s |

Times are from one run on one laptop on 16 Dec 2026, with the test
environments already installed.

A CI workflow is written in [infra/ci/ci.yml](../infra/ci/ci.yml). It lists
the same checks as the commands above, all but `make traces`. It calls `make`
for the smoke test, the demo reset and the Terraform validation, and runs the
other checks with the commands the Makefile uses. It is not switched on in
this repository: GitHub Actions only runs files in `.github/workflows`, and
copying the file there switches it on.

## What you need

| Command | Needs |
|---|---|
| `make smoke`, `make traces` | Docker and `curl` |
| `make tf-validate` | Docker |
| `make test` | Python 3.12, Docker, and Node 22.13 or later, or Node 24 |
| `make lint` | Python 3.12, and Node 22.13 or later, or Node 24 |
| `make eval` | Python 3.12 |

The test, lint and evaluation commands create their own virtual environments
from the pinned constraints files, which takes a few minutes the first time.
The Makefile calls the interpreter as `python3.12`, and
`make test PYTHON=python3` overrides it.

The backend tests start a throwaway Postgres container on port 5434, with the
same two roles the real stack uses, and remove it afterwards. Run them
through `make test` or `make test-backend`: without a test database the
Postgres tests are skipped, not failed.

No test calls a model provider. They all use the scripted model.

## The nine smoke checks

`make smoke` starts the stack and checks what only a real start can show:

1. The app answers its health endpoint.
2. The `migrate` job created the tables and exited cleanly.
3. The morning queue has 12 plans.
4. The plans were made with the scripted model, with no key.
5. The `app` container holds no owner connection and no admin secret.
6. The app's database role cannot drop, create or empty a table.
7. The `gateways` service publishes no port on the host.
8. An MCP server refuses a call with no caller token.
9. The app has no reset endpoint.

## Removing a control fails a test

The tests are written so that removing a control fails one of them. A
one-off exercise removed 194 controls in the governance and tooling code one
at a time and recorded which tests failed. The suite caught 190 at first.
Three got a new test, and one was an unreachable line that was deleted. The
exercise is not part of the test suite and was not repeated after later
changes.

## What has never been run

- **A language model.** Every test, evaluation and seeded plan uses the scripted model.
- **The Terraform.** It is validated and has never been applied.
- **CI.** The workflow in `infra/ci/ci.yml` has never run on GitHub.

There is also no test in a browser, no test with two app processes and no
coverage measure. The full list of what is not done is in
[architecture.md](architecture/architecture.md), section 9.
