# Full Book: settings and commands

What to do if the stack does not start, and how to change a setting, run a
language model, reset the demo, see traces and run one part outside its
container. The [main README](../README.md#app-setup) has the quickstart. A first run
that starts needs nothing here.

## If it does not start

| Symptom | What to do |
|---|---|
| `Cannot connect to the Docker daemon` | Start Docker and run `make up` again |
| macOS asks for access to the folder that holds the repository | Allow it. No container starts until you answer |
| A port is already in use | Another program holds 8000 or 5433. Stop it, then run `make up` again |
| The page opens and the queue is empty | The overnight job has not finished. Wait a moment and reload |
| `make up` ends with an unhealthy service | Run `make ps` to see which one, then `make logs` |

## Settings

Every setting has a working default, so no `.env` file is needed. To change
one, copy the example file and edit the copy:

```sh
cp .env.example .env
```

The seven settings a reader is most likely to change:

| Setting | Default | Meaning |
|---|---|---|
| `ENVIRONMENT` | `dev` | `dev` is a laptop, and the only place the public default keys and passwords are accepted. With any other value the app, the MCP servers and the jobs refuse to start until every key and password has been changed |
| `MODEL_PROVIDER` | `scripted` | `scripted` needs no key. `anthropic` uses a language model |
| `MODEL_NAME` | `claude-sonnet-5-5` | The model id, when the provider is not scripted |
| `ANTHROPIC_API_KEY` | empty | The key for the `anthropic` provider |
| `CHECKER_MODEL_PROVIDER`, `CHECKER_MODEL_NAME` | empty | A separate model for the checker agent, so the model that checks a plan is not the one that wrote it. Empty means the checker uses `MODEL_NAME` |
| `AGENT_TOOLS_ENABLED` | `true` | The kill switch (R11). `false` refuses every tool call by an agent. Read at start, so a change needs a restart |
| `AUTO_SEED` | `1` | On start, if no plans exist, run the overnight job with the scripted model. `0` starts empty |

The rest:

| Setting | Default | Meaning |
|---|---|---|
| `AS_OF_DATE` | `2026-12-15` | "Today" for every date calculation. Fixed so the demo is repeatable |
| `SEED` | `20261215` | Seed for the generated data. The same seed gives the same data |
| `MODEL_TIMEOUT_SECONDS`, `MODEL_MAX_RETRIES` | `120`, `2` | How long one model call may take, and how many times it is tried again |
| `DISABLED_TOOLS` | empty | Tools that nobody may call, comma separated (R11) |
| `RUN_MAX_TOOL_CALLS`, `RUN_MAX_MODEL_CALLS` | `0` | The run budget (R10). `0` means the rule book's numbers, 60 and 20. A number here can only lower them |
| `APPROVAL_SIGNING_KEY` | a public dev value | Signs the approval token. The app and the `gateways` service must hold the same value |
| `CALLER_SIGNING_KEY` | a public dev value | Signs the caller token on every tool call. It must differ from the approval key |
| `CALLER_TOKEN_LIFETIME_SECONDS` | `60` | How long a caller token lasts |
| `GATEWAYS_ADMIN_SECRET` | a public dev value | What the data reset on the `gateways` service requires. Only the demo reset job is given it |
| `GATEWAYS_URL`, `DATABASE_URL` | Compose addresses | Where the app reaches the MCP servers and its database |
| `ADMIN_DATABASE_URL` | Compose address | The role that owns the tables. Only the `migrate` and `demo-reset` jobs are given it. The app never is |
| `GATEWAY_URLS` | empty | A JSON map for an MCP server that lives at another address |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty | Where to send traces. Empty means none are exported |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | `postgres` | The superuser of the local Postgres container. The app does not use it |

[.env.example](../.env.example) has the full comments.
[contracts.md](architecture/contracts.md), section 1, says which service
reads each setting.

## Running a language model

```sh
cp .env.example .env
```

In `.env` set:

- `MODEL_PROVIDER=anthropic`
- `ANTHROPIC_API_KEY` to your key
- `MODEL_NAME` to a model id your key can use

Then start the stack again:

```sh
make up
```

What changes:

- The seeded queue stays as it is. Plans written by the scripted model are labelled as such in the app.
- A run you start with **Prepare a plan now** uses the language model.
- `make overnight` prepares the whole queue again with the model you set. `make seed` does the same with the scripted model.
- To give the checker agent a different model from the planner agent, set `CHECKER_MODEL_NAME`.

Know these before you try it:

- No language model has been run against this build. Treat the first live run as a test.
- With a language model, one dropped statement moves a plan into full review. Expect fewer plans in the fast lane than the scripted model gives.
- Only the Anthropic package is installed in the image. The model factory passes any other provider name to LangChain, but that provider's package and key would have to be added to the backend project and to `compose.yaml`.
- `make eval` runs on your machine, not in a container, and reads the same `.env`. With a language model it scores the rule outcomes. The checks that depend on the scripted model's choices are shown and not scored.

## Commands

Run `make` on its own to list every command.

| Command | What it does |
|---|---|
| `make up` | Builds and starts the stack, and waits until it is healthy |
| `make down` | Stops the stack and keeps its data |
| `make clean` | Stops the stack and deletes its data volumes |
| `make ps`, `make logs` | Shows the services and their health. Follows the logs |
| `make smoke` | Starts the stack and runs nine checks on it |
| `make seed` | Runs the overnight job with the scripted model |
| `make overnight` | Runs the overnight job with the model set in `.env` |
| `make demo-reset` | Clears plans, runs, the audit table and drafts, then seeds the queue again |
| `make traces` | Starts the stack with a local trace viewer and checks that spans arrive |
| `make test`, `make eval`, `make lint` | The tests and checks. See [testing.md](testing.md) |
| `make tf-validate` | Checks the Terraform formatting and validates it. Nothing is applied |
| `make types` | Writes the OpenAPI document and the TypeScript types generated from it |
| `make lock` | Writes the two pinned constraints files again |

### Reset the demo

```sh
make demo-reset
```

This stops the app, runs a one-shot job that drops and recreates the tables,
restores the generated data and seeds the queue again, then starts the app.
It is an admin job on purpose. The app cannot do it: it holds no owner
credential and has no reset endpoint.

### See traces

```sh
make traces
```

Then open http://localhost:16686 in a browser and pick the service
`fullbook-app`. The command starts the same stack with a local Jaeger and
with trace export switched on, and checks that spans arrive. A plan run is
two traces, one up to the pause and one for the decision, each with a span
for each step, tool call and model call.

### Work on one part outside its container

Run `make down` first, because the `app` container holds port 8000. You need
Python 3.12, and Node 22.13 or later, or Node 24.

```sh
docker compose -f compose.yaml -f compose.debug.yaml up --detach --wait postgres gateways
make migrate-local     # creates the tables, as the owner role
make dev-backend       # the API on port 8000, as the app role
make dev-web           # the Vite dev server on http://localhost:5173
```

`make dev-backend` and `make dev-web` each keep running, so give each its own
terminal. The web app can also run with no backend at all: `npm run dev:mock`
in `web/`. See [web/README.md](../web/README.md).
