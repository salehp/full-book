# Full Book gateways

One Python project that serves six MCP servers, one per domain, over generated
bank data. The app reaches data only through these servers. The project and
its Compose service are called `gateways`, and the code calls each server a
gateway. The [main README](../README.md) shows where they sit in the design.

Everything here is fictional. Harbourline Bank, every household, every person
and every outside investment firm is invented. Data is generated from a seed.

## What is here

| Domain | Tools | Writes |
|---|---|---|
| banking | `get_accounts`, `get_cash_flow_summary`, `list_transactions` | no |
| profile | `list_book`, `get_profile` | no |
| planning | `project_plan` | no |
| products | `list_portfolios`, `get_portfolio` | no |
| scoring | `score_household` | no |
| drafts | `create_plan_draft`, `create_meeting_invite_draft`, `release_draft`, `get_draft` | drafts only |

Every tool returns `{"data": ..., "evidence": [...]}`. Each evidence item has a
stable `ref`, a label and a value a person can read. Each tool declares its
return type (`Envelope[AccountsData]` and so on), so it publishes an output
schema. There is no tool to place a trade, move money, send anything to a
customer or change a customer record.

## Who may call

Every tool call must carry a caller token in the MCP request's `_meta` block,
under `fullbook/caller`. The app signs one for each call. It names the actor,
the run, the household, the one tool it is for, and expires after a minute.
Each server checks it before the tool runs (`caller.py`):

- no token, a wrong signature or an expired token: refused;
- a token for another tool, or for another household than the one in the
  arguments: refused;
- a tool that writes, called by anyone but `system:release`: refused.

Every call is logged with its caller, and so is every refusal. Listing the
tools needs no token.

This is a shared-key scheme. The server can tell that the app signed the
token. It cannot tell which agent inside the app made the call. A production
build would verify an identity for each agent and each person, issued by the
organisation's identity provider, at an MCP gateway in front of these servers.

`POST /admin/reset` needs the admin secret in the `X-Admin-Secret` header.
Compose does not publish this service's port to the host.

## Layout

```
fullbook_gateways/
  synth/       seeded generator: 60 households, accounts, 24 months of transactions
  calc/        pure calculations: cash flow, the scorecard, the planning engine
  domains/     one module per domain: its SQLite store and its MCP server
  servers.py   build_servers(), reset_all()
  app.py       one ASGI app: /<domain>/mcp, GET /health, POST /admin/reset (needs the admin secret)
  tokens.py    approval tokens: sign_approval(), verify_approval()
  caller.py    caller tokens and the check every server runs before a tool
  shapes.py    the shapes tools return (mirrors the backend's gateway_types.py)
tests/
```

Each domain keeps its own SQLite file under `DATA_DIR`. The files are built
from the generator on first start, and rebuilt if `SEED` or `AS_OF_DATE`
changes. The drafts file starts empty and keeps what is written to it.

## Run

```sh
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/uvicorn fullbook_gateways.app:app --host 0.0.0.0 --port 8100
```

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `./data` | where the SQLite files live |
| `SEED` | `20261215` | seed for the generated data |
| `AS_OF_DATE` | `2026-12-15` | "today" for every date calculation |
| `APPROVAL_SIGNING_KEY` | `dev-only-change-me` | key the drafts server checks approval tokens with |
| `CALLER_SIGNING_KEY` | `dev-only-caller-key` | key every server checks caller tokens with. Must be the app's value |
| `GATEWAYS_ADMIN_SECRET` | `dev-only-admin-secret` | secret `POST /admin/reset` requires. Only the demo reset job holds it. The app does not |
| `ENVIRONMENT` | `dev` | `dev` accepts the three public defaults above. With any other value the service refuses to start until all three are changed, and until the two signing keys differ |

## What is built and simple on purpose

- The planning engine. It is deterministic code: a small yearly projection and
  a seeded simulation of 2,000 paths. Its `method` string says exactly what it
  does and leaves out. It stands where an enterprise's own planning engine would.

## What is simulated

- All data. Balances are set by the generator. Transactions are monthly lines
  per category, not a full ledger, and they do not reconcile to the balances.
- Scoring. It is a points table (`scorecard-v1`). It stands in for a deployed
  predictive model.
- The planning and scoring inputs. An enterprise would feed them nightly from
  other systems. Here the seeding step writes them into each domain's own file.
- Release. `release_draft` checks the approval token and records the draft as
  released. Nothing is sent to anyone.
- Caller identity. The caller token is signed with a key the app and the
  gateways share. It proves the app made the call, not which agent did.
- `POST /admin/reset` is guarded by one shared secret. It exists for the demo
  reset only, and a real deployment would not have it.
