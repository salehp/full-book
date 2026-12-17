# 10. Contract types have one source each, and a check for drift

Status: accepted, 15 Dec 2026

## Context

Before this decision there were three hand-kept copies of the wire types: the Python
models, 518 lines of TypeScript written by hand, and a copy of the tool list
and the rules in the web app's mock. The script that was meant to generate the
TypeScript pointed at an address that returned 404. The design document said
the types were generated. They were not.

## Decision

Each contract has one source, and a check fails when a copy is out of date.

| Contract | Source | Copy | What fails on drift |
|---|---|---|---|
| The API | The Pydantic models in `backend/fullbook/domain` | `web/src/api/openapi.json`, written by `python -m fullbook.api.openapi` with no server, and `web/src/api/generated.ts`, generated from it. `types.ts` only names the generated types | A backend test, `make types-check`, and a CI step |
| What the Controls screen shows in mock mode | `controls_view()` in the backend | `web/src/mock/controls.json` | A backend test and `make types-check` |
| The tools | The catalogue in `backend/fullbook/tools` | What the six MCP servers list | The conformance test, which builds the real servers |
| The tokens | Signed in the app, verified in the gateways | Two small implementations | A test signs in one and verifies in the other |
| Labels for audit kinds, rules and tools | The backend's own lists | `web/src/lib/labels.ts` | A backend test that reads the labels file |

The dependency versions have one source too: each Python project has a
`constraints.txt` that pins every package, and the Dockerfiles, the Makefile
and the CI workflow install from it.

## What was rejected

- **A shared Python package for the gateway shapes and the tokens.** It is the
  cleaner answer. It would couple the two images at build time, and the two
  projects are meant to stand apart, as an enterprise's own systems would. The
  conformance test gives the same guarantee across the boundary.
- **Generating the types at build time and not checking them in.** Someone
  reading the repository would not see the types, and the web build would need
  Python.
- **Marking every response field as required in the OpenAPI document.** It
  needs a setting on every model. The web app wraps response types in one
  helper that says "the server sends every field", which is what happens.

## Consequence

- A change to a response model is a type error in the web app until the
  screens follow it.
- `make types` must be run after a change to an API model, a rule or the
  catalogue. Forgetting it fails a test.
- The gateway result shapes still exist twice, in `gateways/` and in
  `backend/fullbook/domain/gateway_types.py`. The conformance test compares the
  published schemas, so a difference is caught, but the code is not shared.
- The web mock still holds its own copy of the rule logic for the few rules a
  screen can trigger. Its tests tell the contract's story, and the Controls
  data is not a copy.
