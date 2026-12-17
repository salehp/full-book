# Full Book: proposed deployment architecture

Status: written on 15 Dec 2026 as a proposal. **None of it has been deployed.** The product today is three long-running containers and a one-shot migration job on one laptop. The Terraform in `infra/terraform` describes two container services, a migration task and one database on AWS. It passes validation and has never been applied. No load test was run. Costs are estimates from public price lists, not from a bill.

The logical design (people, services, trust boundaries, identity, the MCP servers) is in [system-architecture.md](system-architecture.md). This document says how that design would run as distributed services.

| Label | Meaning |
|---|---|
| **built** | Code or configuration in this repository that runs and has tests |
| **simulated** | It runs, but it stands in for something an enterprise would have |
| **proposed** | Design only. Code that is written and has never run for real, such as the Terraform, is proposed too |

The labels were reconciled with the code on 15 Dec 2026.

The design is cloud neutral. Kubernetes is the neutral target. One managed container service (Amazon ECS, because the existing Terraform already targets it) is worked through as a mapping in section 13. Nothing in the app, the tooling layer or the MCP servers depends on either.

Data feeds, Kafka topics, read stores and the predictive model are in [data-architecture.md](data-architecture.md).

## 1. What exists today

| Piece | What it is | Status |
|---|---|---|
| `compose.yaml` | Three long-running containers: `app` (web files, API, approvals, agents, tooling layer, seeding), `gateways` (six MCP servers and their generated data, no port on the host), `postgres`. One job, `migrate`, creates the tables as the owner role and exits before the app starts. Two more start only on request: `demo-reset` (an admin job) and `jaeger` (a trace viewer) | built |
| `infra/terraform` | Two Fargate services with one task each, a migration task definition with its own execution role, one small Postgres, a load balancer on plain HTTP, the default network with public addresses, six secrets, no backups | proposed. Validated, never applied |
| `infra/ci/ci.yml` | Tests, evaluations, lint, import contracts, a type check, a check that generated types are current, the Compose smoke test, Terraform validation | proposed. The file is written and lists the same checks as the Makefile. It is not switched on and has never run on GitHub |
| Scheduler | `make overnight`, and a seeded run when the app starts with no plans | simulated |
| Tracing | The app exports OpenTelemetry spans when an endpoint is set. `make traces` starts a local viewer and checks that spans arrive. The gateways are not instrumented | built in the app |
| Sign-on, backups, scaling, alarms | None | proposed |

The single `app` process is the main thing to change. It serves the web files, answers the API, signs approvals, runs the agents as background tasks and seeds the queue. It does not migrate the database or hold the owner password. The `migrate` job does that. One process holding almost every right is still the opposite of what an enterprise's risk function wants to see.

## 2. Zones

The same system as the context diagram in the system document, drawn as network zones. Arrows are the only allowed paths. Everything else is denied by default.

```mermaid
flowchart LR
  classDef built fill:#e6f4ea,stroke:#2e7d32,color:#111
  classDef simulated fill:#fff4d6,stroke:#b26a00,color:#111,stroke-dasharray:5 3
  classDef proposed fill:#e8ecf8,stroke:#3949ab,color:#111,stroke-dasharray:2 3

  staff["Staff browsers<br/>advisor, supervisor,<br/>compliance, engineer<br/>simulated users"]

  subgraph zedge["Edge zone"]
    cdn["Content network<br/>and web firewall<br/>proposed"]
    ing["Ingress with TLS<br/>proposed"]
  end

  subgraph zapp["App zone"]
    api["API and approval services<br/>built code, proposed split"]
    schedz["Scheduler and event intake<br/>simulated"]
  end

  subgraph zagent["Agent zone. No inbound from users. No internet"]
    wk["Agent workers with the tooling layer<br/>built code, proposed split"]
  end

  subgraph ztool["Tool zone"]
    mgw["MCP gateway<br/>proposed"]
    dsv["Domain MCP servers<br/>built, proposed split"]
  end

  subgraph zdata["Data zone"]
    pg[("Postgres<br/>built, single instance")]
    sor["Systems of record<br/>simulated"]
    arch[("Write-once archive<br/>proposed")]
  end

  subgraph zshared["Shared platform services"]
    idp["Sign-on and tokens<br/>proposed"]
    kv["Secrets and keys<br/>proposed"]
    kaf["Kafka<br/>proposed"]
    obs["Monitoring<br/>proposed"]
    mgate["Model gateway<br/>proposed"]
  end

  prov["Model provider over a private endpoint,<br/>or a self-hosted model<br/>built without the gateway"]

  staff --> cdn --> ing --> api
  api --> pg
  schedz --> pg
  kaf --> schedz
  pg --> wk
  wk --> pg
  wk --> mgw --> dsv --> sor
  wk --> mgate --> prov
  pg --> arch
  pg --> kaf
  idp -.-> api
  idp -.-> wk
  idp -.-> mgw
  kv -.-> api
  wk -.-> obs

  class api,wk,dsv,pg,prov built
  class staff,schedz,sor simulated
  class cdn,ing,mgw,arch,idp,kv,kaf,obs,mgate proposed
```

| Zone | Holds | May receive from | May call | Control |
|---|---|---|---|---|
| Edge | Content network, web firewall, ingress | Staff devices on the corporate network | App zone | TLS, firewall rules, rate limits |
| App | API, approval service, scheduler, event intake | Edge, Kafka | Postgres, token service, MCP gateway for screen reads | Sign-on session, role checks |
| Agent | Workers | Nothing inbound. Workers pull jobs | Postgres, model gateway, MCP gateway, token service | No route to the internet. No route to systems of record |
| Tool | MCP gateway, domain MCP servers | Agent zone and app zone. Through the gateway only, once it is in place | Systems of record, each server to its own | Token and audience checks, mutual TLS |
| Data | Postgres, systems of record, archive | The services that own them | Archive and Kafka, one way | Roles with least privilege, encryption with keys the organisation holds |
| Shared | Sign-on, secrets, Kafka, monitoring, model gateway | As each service defines | Model gateway to the provider | Owned by the organisation's platform teams |

## 3. Target deployment

```mermaid
flowchart TB
  classDef built fill:#e6f4ea,stroke:#2e7d32,color:#111
  classDef simulated fill:#fff4d6,stroke:#b26a00,color:#111,stroke-dasharray:5 3
  classDef proposed fill:#e8ecf8,stroke:#3949ab,color:#111,stroke-dasharray:2 3

  users["Staff browsers<br/>simulated users today"]
  cdn["Content network and web firewall<br/>static web files from object storage<br/>proposed"]

  subgraph k8s["Kubernetes cluster, three zones, one region"]
    gwapi["Ingress, Gateway API<br/>proposed"]

    subgraph nsapp["namespace fullbook-app"]
      api["api<br/>Deployment, 3 pods<br/>proposed split"]
      appr["approval<br/>Deployment, 2 pods<br/>proposed split"]
      intake["event-intake<br/>Deployment, 2 pods<br/>proposed"]
      cron["overnight-enqueue<br/>CronJob<br/>proposed"]
      mig["migrate<br/>Job before each release<br/>built as a Compose job,<br/>pipeline step proposed"]
      exp["audit-exporter and verifier<br/>CronJobs<br/>proposed"]
    end

    subgraph nsagent["namespace fullbook-agents"]
      wi["worker-interactive<br/>Deployment, 2 pods or more<br/>proposed split"]
      wb["worker-batch<br/>Deployment, 0 to 10 pods,<br/>scaled on queue depth<br/>proposed split"]
    end

    subgraph nsmcp["namespace mcp"]
      mgw["mcp-gateway<br/>Deployment, 3 pods<br/>proposed"]
      b["banking<br/>built"]
      p["profile<br/>built"]
      pl["planning<br/>built"]
      pr["products<br/>built"]
      sc["scoring<br/>built, model simulated"]
      d["drafts<br/>built"]
    end

    subgraph nsplat["namespace platform"]
      mg["model-gateway<br/>Deployment, 2 pods or more<br/>proposed"]
      otel["otel-collector<br/>one per node, plus 2<br/>proposed"]
    end
  end

  subgraph data["Data services"]
    pg[("Postgres<br/>primary, synchronous standby, replica<br/>proposed")]
    obj[("Object storage<br/>write-once audit archive, backups<br/>proposed")]
  end

  subgraph shared["Shared platform services"]
    idp["Identity provider and token service<br/>proposed"]
    vault["Secrets manager and key service<br/>proposed"]
    kafka["Kafka<br/>proposed"]
    dwh["Warehouse<br/>proposed"]
    monit["Monitoring backend<br/>proposed"]
  end

  sor["Systems of record<br/>simulated today"]
  prov["Model provider<br/>direct call built,<br/>private endpoint proposed"]

  users --> cdn --> gwapi --> api
  api --> appr
  api --> pg
  appr --> pg
  cron --> pg
  intake --> pg
  kafka --> intake
  pg --> wi
  pg --> wb
  wi --> mgw
  wb --> mgw
  wi --> mg
  wb --> mg
  mgw --> b & p & pl & pr & sc & d
  b & p & pl & pr & sc & d --> sor
  mg --> prov
  mig --> pg
  exp --> pg
  exp --> obj
  pg --> obj
  dwh --> sc
  otel --> monit

  class b,p,pl,pr,sc,d,mig,prov built
  class sor,users simulated
  class cdn,gwapi,api,appr,intake,cron,exp,wi,wb,mgw,mg,otel,pg,obj,idp,vault,kafka,dwh,monit proposed
```

The six domain servers and the migration job are marked built because their code exists. Running each server as its own deployment, and the migration as a step in a release pipeline, is proposed.

### Workloads

| Workload | Runs as | Pilot | Production | Scales on | Holds |
|---|---|---|---|---|---|
| Web files | Object storage behind a content network. On premises, the ingress serves them | 1 | 1 | Nothing to scale | Nothing |
| `api` | Deployment. 0.5 CPU, 1 GB each | 2 pods | 3 to 6 pods | Request rate | Session keys. Read scopes for the signed-in person. No model key |
| `approval` | A module in `api` for the pilot, then its own Deployment | In `api` | 2 to 3 pods | Flat | The right to sign with the approval key in the key service |
| `worker-interactive` | Deployment. 1 CPU, 2 GB. About five runs at once in each pod | 2 pods | 3 to 6 pods | Age of the oldest interactive job | Agent identities. A virtual key for the model gateway |
| `worker-batch` | Same image. Deployment scaled by an event-driven scaler (KEDA is one) on the count of queued batch jobs | 0 to 3 pods | 0 to 10 pods | Queue depth, capped by the agreed model rate | Same |
| `overnight-enqueue` | CronJob. Reads the scored book. Inserts jobs. Runs no agent | Nightly | Nightly | | Insert on the queue |
| `event-intake` | Deployment. Kafka consumer group. Turns events into jobs | 1 pod | 2 pods | Consumer lag | Insert on the queue |
| `migrate` | Job in the release pipeline | Each release | Each release | | The owner role. Nothing else ever holds it |
| `audit-exporter`, `audit-verifier` | CronJobs | 5 minutes, daily | 5 minutes, daily | | Read on the ledger. Write only on the archive |
| `mcp-gateway` | Deployment | Optional. Use the organisation's if it has one | 3 pods | Request rate | Its own identity |
| Six domain MCP servers | One Deployment each. 0.25 CPU, 0.5 GB. Each checks the caller's token itself | 2 pods each, one team | 2 to 3 pods each, deployed by the owning team | Request rate | Credentials for its own store or system only |
| `model-gateway` | Deployment | 2 pods | 3 pods | Request rate | Provider keys |
| `otel-collector` | One on each node, plus a pair that exports | | | | Export credentials |
| Postgres | Managed service, or an operator on the cluster | Two zones | Three zones | Vertical | |

Two worker pools run one image. The interactive pool is always on, so an advisor's question or an approval never waits behind the night's batch. The batch pool scales to zero in the day.

## 4. The run queue: Postgres, not a message queue, not Kafka

Workers take runs from a durable queue. Three options were compared.

| Question | Job table in Postgres | Message queue | Kafka |
|---|---|---|---|
| Can the run row, the audit row and the job be written in one transaction? | Yes. Same database | No. Needs an outbox table and a relay | No. Needs an outbox table and a relay |
| New infrastructure to run and to get approved | None | One more service | The cluster exists as the backbone. New topics and new consumer patterns |
| A job takes a minute or two, then pauses for hours | Natural. A lease with a heartbeat | Works. The visibility timeout must be extended while a run is live | Awkward with consumer groups: a slow job holds its partition. Share groups (production ready since Kafka 4.2, February 2026) fix that, give no ordering, and are new |
| Only one job at a time for each run | A unique index | Needs message groups or an outside lock | Needs an outside lock |
| Interactive work before batch work, high scores first | `ORDER BY priority` | Separate queues | Separate topics |
| One plan for each household each day, however often it is queued | A unique key | A short dedupe window, or your own table | Your own table |
| Can an operator see and fix the queue? | SQL | The product's console | Topic tooling |
| Ceiling | Hundreds of jobs a second with care | Very high | Very high |
| Many readers, replay of history | No | No | Yes. This is what Kafka is for |

**Decision: a job table in the same Postgres database, claimed with `FOR UPDATE SKIP LOCKED`.**

Why:

- The need is small. A million plans a year is about 4,000 a night, which is one new job every seven seconds across an eight-hour window. The Postgres manual describes `SKIP LOCKED` for exactly this: several consumers reading a queue-like table.
- The hard part of this system is not throughput. It is exactly-once effects around an approval. One transaction that writes the approval, the audit row and the resume job removes a whole class of failure.
- Every platform this design targets already has Postgres. A queue product would be the first part that differs between a laptop, an enterprise's cluster and a managed service.

**Kafka keeps its own job.** Inbound, it carries change events from the systems of record. The event intake reads them and inserts jobs. Outbound, an outbox table feeds topics for plans, approvals and audit events, which the warehouse and the monitoring system read. Kafka is where many readers and replay matter. The work queue is not.

**Revisit when:** jobs pass about 200 a second for long periods, or the workers stop sharing a database with the API (for example on a managed agent platform), or the organisation requires its standard queue.

A sketch of the table. This is not built.

```sql
CREATE TABLE jobs (
  job_id       UUID PRIMARY KEY,
  kind         TEXT NOT NULL,          -- plan.start, plan.resume, ask, insight.scan
  pool         TEXT NOT NULL,          -- interactive or batch
  dedupe_key   TEXT NOT NULL UNIQUE,   -- for example plan.start:HH-0007:2026-12-15
  thread_id    TEXT,                   -- the LangGraph thread, equal to the run id
  priority     INT  NOT NULL DEFAULT 100,
  payload      JSONB NOT NULL,         -- who asked, the trigger, the trace context
  status       TEXT NOT NULL,          -- queued, running, done, failed, dead
  attempts     INT  NOT NULL DEFAULT 0,
  run_after    TIMESTAMPTZ NOT NULL DEFAULT now(),
  locked_by    TEXT,
  locked_until TIMESTAMPTZ
);
-- Two workers can never run the same thread at once.
CREATE UNIQUE INDEX jobs_one_running_per_thread ON jobs (thread_id) WHERE status = 'running';
```

The `dedupe_key` is the idempotent trigger key described in [data-architecture.md](data-architecture.md), section 5.2. It can be this column or a separate trigger table written in the same transaction.

A worker claims the best queued job for its pool, sets a two-minute lease and renews it every 30 seconds. A job whose lease has expired goes back to queued. After five attempts it is marked dead and raises an alert. Postgres `LISTEN` and `NOTIFY` wake an idle worker, so an approval is picked up in well under a second.

Three rules keep a Postgres queue healthy. They are design notes, not tested here.

- The claim is one short transaction: select with `SKIP LOCKED`, mark the row running, commit. The agent work happens outside any transaction. A run that takes ninety seconds must never hold a row lock or an open transaction for ninety seconds.
- Finished jobs are deleted or moved out on a schedule, so the table stays small and vacuum keeps up.
- The batch pool's scaler reads one number from one query: how many batch jobs are queued. KEDA's PostgreSQL scaler does exactly that.

### The scheduler

| Trigger | Runs as | What it does |
|---|---|---|
| Overnight | A CronJob at a fixed local time | Reads the day's scores from the warehouse. Inserts one job for each household worth planning, with a dedupe key. Stops when the night's budget is reached |
| A business event | The `event-intake` consumer | Reads a Kafka topic. Applies a rule ("deposit over a set size", "deposit matures within 60 days", "record refreshed after a data request"). Inserts a job. Commits the offset after the insert |
| A person | The API | Inserts a job in the interactive pool |

The scheduler never runs an agent. It only decides and inserts. That keeps one execution path for all agent work.

## 5. The tooling layer and the MCP gateway

| Part | Pilot | Production | Move when |
|---|---|---|---|
| Tooling layer (scope, policy, budgets, evidence, audit) | A library inside each worker | The same library, or a tool and policy service that speaks MCP | The agents run on a managed platform, or a second team or language needs the same tools, or the risk function wants to release rules on its own schedule |
| MCP gateway | Optional. In the pilot each server checks the caller's token itself, and network policy lets only the workers and the API reach the servers | The organisation's shared MCP gateway, with a private registry of approved servers | The servers are deployed by more than one team, or the organisation already runs a gateway |
| Domain MCP servers | Six deployments from this repository | Each deployed by the team that owns the system behind it | When that team is ready to own it |

What the MCP gateway must do, as a list of capabilities, not a product:

- Act as an OAuth resource server: check the token's signature, issuer, audience and expiry, and publish protected resource metadata.
- Decide for each tool and caller. Hide tools a caller may not use from the tool list.
- Get a token for the target server. Never forward the caller's token.
- Limit rate for each agent and each server. Break the circuit when a server fails.
- Emit traces and carry the trace context in the request's `_meta` field.
- Serve one address for many servers, so a new server is a catalogue entry and not a network change.

One open-source example is agentgateway, an Apache 2.0 project under the Linux Foundation's Agentic AI Foundation. Its documents, read on 15 Dec 2026, describe a resource-server mode with token checks and metadata, rules written as expressions over the tool name and token claims, and removal of forbidden tools from the list. Three limits to design around. Its authorization rules cannot read tool arguments. The page points to a separate guardrail step for that, so "this caller may read this household" stays in the tooling layer and in each server unless that step is proven. Its sign-on model checks the token when the client connects and reuses it for the session, which does not match a new short-lived token for each run. And the page describes passing requests through to a server that does its own OAuth. It does not describe getting a new token for the server. That must be confirmed before it is chosen. No MCP gateway product was run for this document.

## 6. Identity in the deployment

| Need | Kubernetes | Note |
|---|---|---|
| People sign on | The API is an OpenID Connect client of the organisation's identity provider. Authorization code with PKCE. Tokens stay on the server. The browser holds a cookie that script cannot read | Roles come from group claims: advisor, supervisor, compliance reviewer, platform engineer |
| Services prove themselves to each other | Workload identity from the platform: a short-lived certificate for each service account, rotated without people, used for mutual TLS | SPIFFE is the neutral standard for this. A service mesh or the cloud's own workload identity can supply it |
| Network policy matches identity | Default deny in every namespace. Allow rules name the calling service account | A worker can never reach a system of record. Once the gateway is in place it cannot reach a domain server directly either |
| Agents have their own identity | Each agent is a client at the token service, with a version | Six today: planner, checker, ask, insight, policy, release |
| Person and agent on one token | The API gets a run grant from the token service when a person starts a run. The job carries the grant, never the session. The tooling layer exchanges it (RFC 8693): subject the person named in the grant, actor the agent, audience the MCP gateway or the server, five-minute life, cached for each run and audience | Overnight there is no person. The agent uses client credentials and a claim that names its book |
| Gateway to server | The gateway exchanges again for the server's audience | Required by the MCP rule against passing tokens through |
| Server to system of record | The server's own service account, read only except drafts | The person's token never reaches a system of record |
| Approval | The approval service signs with a private key held in the key service. The drafts server checks with the public key | Replaces the shared secret used today |

The question to ask the organisation first: does its identity provider support token exchange with an actor claim? If not, the fallback is a small token service inside the app zone that issues signed run tokens. That is the shape of the caller token. A first form is built: the app signs a one-minute caller token for each tool call with a shared key, and each server checks it.

## 7. State and resilience

### What breaks today with more than one process

From a reading of the code on 15 Dec 2026.

| What | Where | What goes wrong with two processes, or on a restart | Target |
|---|---|---|---|
| A run is a background task in the API process | `agents/plan_graph/runner.py`, `PlanRunner.start` | A restart loses every run in flight. None is resumed from its checkpoint | Runs are jobs. A worker that takes over resumes from the last checkpoint |
| On start, every run marked running is set to failed | `PlanRunner.fail_interrupted_runs`, called from `api/main.py` | Right for one process. With two, a replica that starts or restarts marks runs that are live on the other replica as failed | Only the lease decides. A run fails when its attempts are used up, never by a sweep at start |
| The run budget is counted in memory | `governance/budget.py`, `RunBudget` | Each process counts on its own. A restart, or a resume on another worker, sets the count back to zero, so the limit of rule R10 can be passed | Counters kept with the run in the database, updated with the audit row |
| The kill switch is a setting read once at start | `config.py`, `AGENT_TOOLS_ENABLED` and `DISABLED_TOOLS` | Turning it needs a restart of every replica. Until the last one restarts, some agents still call tools | A flag in a shared store that every tool call reads, with an audit row when it is turned |
| A new plan id is the household's plan count plus one | `stores/postgres.py`, `next_plan_id` | Two replicas that start a run for one household at the same moment can be given the same plan id, and the second save would replace the first | The dedupe key on the job, so only one start exists for a household and day |
| The approval lock is a dictionary in memory | `PlanRunner._locks` | Two replicas can resume the same run at the same moment | One running job for each thread, by a unique index |
| Audit rows are made single by reading, then writing | `agents/plan_graph/steps.py`, `_once` | Two resumes can both write the row | An idempotency key column with a unique index, and insert that does nothing on conflict |
| The planner's whole model loop is one graph step | The `plan` node | A crash loses every model turn of that plan | One checkpoint for each model turn |
| Seeding runs at start | `api/main.py` | Each replica sees no plans and seeds | Seeding is a job with a dedupe key |
| Migration is a one-shot job, not a step at start | `stores/migrate.py`, the `migrate` job in Compose | Nothing. A one-shot job creates the tables as the owner role. The app holds no owner credential and cannot drop a table | The same job, run by the release pipeline. No service holds the owner role |
| The screen-read cache is in memory | `agents/book.py` | Replicas can show different data. A person's reads are logged under that person's name, once for each record, not once for each page view | Reads logged for each person. A short shared cache or none |
| The event stream | `api/events.py` | Nothing. It polls the audit table, so any replica can serve any run | Keep it. Add `NOTIFY` to cut the polling |
| The drafts server keeps drafts in a local SQLite file | `gateways/fullbook_gateways/domains/drafts.py` | The servers cannot run as two replicas. A draft made on one would not be found on the other, and a restart on a new disk loses drafts | Drafts live in the document system, or in a database the drafts team owns |
| One MCP client for each server is kept for the life of the process | `tools/transport.py` | Nothing. Each process keeps its own, and the servers are stateless | Keep it |

This table was reconciled with the code on 15 Dec 2026. Two replicas were not started to prove any row. Each is a reading of the code.

### The checkpointer with several workers

- The Postgres checkpointer is safe for many processes as long as each run (thread) has one writer at a time. The unique index on running jobs gives that.
- The installed LangGraph (1.3.3) accepts a `durability` setting of `sync`, `async` or `exit`. Its default is `async`: the checkpoint is written while the next step already runs. The plan graph does not set it today. It should run with `sync`, so a checkpoint is on disk before the next step starts.
- After a crash, the next worker calls the graph with no input and the same thread id. LangGraph continues from the last checkpoint. The step that was in flight runs again. So every step must be safe to repeat.
- Safe to repeat means: tool writes carry idempotency keys (built for drafts), audit rows carry idempotency keys (proposed), and a repeated model call costs money but changes nothing.
- The checkpoint tables are created by the migration job, never by a worker. This is built.
- Checkpoints are pruned when a plan is closed. The plan, its evidence and its audit rows are the record. The checkpoint is working state.

### Postgres

| Topic | Proposal |
|---|---|
| Topology | A primary and a synchronous standby in a second zone, with automatic failover. A third instance for reads and as a spare. A managed service gives this. On the organisation's own cluster, an operator or its Postgres platform does |
| Commit | Synchronous for the transactions that record approvals and audit rows. An approval that was shown as recorded cannot be lost to a zone failure |
| Roles | `owner` (migration job only), `app` (API), `worker`, `exporter` (read the ledger), `readonly` (compliance queries). The audit table stays insert-only for all of them |
| Connections | Pods times pool size must stay under the server's limit. Put a pooler in front when the count passes a few hundred |
| Growth | Measured on the 12 seeded plans, up to the approval pause: about 84 audit rows, 7 checkpoints and 100 evidence rows a plan. On disk that is near 50 kB of audit, 45 kB of evidence and 55 kB of checkpoints for each plan. A million plans is about 50 GB of audit and 45 GB of evidence a year, and as much again in checkpoints if they are never pruned. Partition audit and evidence by month. Prune checkpoints when a plan closes |
| Version | The repository pins Postgres 17. The current major version is 19. Plan the upgrade. It is not urgent |
| Draft store | The drafts server keeps drafts in a local file today. From the pilot they live in the document system, or in a database the drafts team owns |

### Backups and recovery objectives

These are proposals to agree with the organisation, not measured results.

| What | Recovery time objective | Recovery point objective | How |
|---|---|---|---|
| Review screens and approvals: loss of a pod or a zone | Minutes, automatic | Zero | Replicas in three zones. Synchronous standby |
| Review screens and approvals: loss of the region | 4 hours | 5 minutes | Continuous log shipping to a second region. Warm standby database. Infrastructure code to rebuild the rest |
| Overnight batch | Queue ready by 07:00. A failed night can be run again in the morning | Not applicable. Plans are derived and can be made again | Jobs are durable. Runs resume from checkpoints |
| Audit records | Not applicable | Export lag under 15 minutes | Write-once archive in a second account, copied to a second region |
| Loss of the model provider | 15 minutes to fail over | Not applicable | Second route in the model gateway. If none, the batch pauses and resumes |
| Domain MCP servers | Follows the system of record behind each | Theirs | Owned by each team |

Point-in-time recovery for 35 days. A restore test each quarter, with the result written down. A backup that was never restored is not a backup.

### A tamper-evident audit store

Today the audit table is insert-only by grant and by trigger. That stops the app from editing a row. It does not stop a database administrator, and nothing would show if rows were removed. The target has three layers.

1. **A hash chain in the ledger.** One chain for each run. Each row stores its sequence number in the chain, the hash of the row before it, and its own hash. Rows are inserted through one database function that locks the chain head, so two writers cannot fork a chain. A missing or changed row breaks the chain.
2. **A write-once copy.** Every five minutes the exporter writes the new rows as a file to object storage with an object lock in compliance mode, in an account the app team cannot administer. Each file has a manifest: first and last row, count, chain heads, the file's hash and the hash of the previous manifest. The manifest is signed with a key from the key service.
3. **A daily check.** The verifier rebuilds every chain from the archive and compares it with the ledger. A mismatch pages the on-call engineer and the compliance reviewer.

The hash chain shows tampering. It does not prevent it. The write-once copy prevents deletion. Putting the copy under another owner means no one person can change both.

The archive is fed straight from the ledger, not through Kafka. The legal copy should not depend on the event platform being up or on a topic's retention. Kafka carries the same events for the warehouse and for security monitoring.

Records rules in regulated industries commonly accept either write-once storage or a system with an audit trail that can recreate an original record. Whether a plan or an approval is a record under such a rule is for the organisation's compliance team to decide. The design supports either answer. It does not claim compliance.

## 8. Model access

| Part | Proposal |
|---|---|
| Model gateway | A deployment in the platform namespace. The only workload with a route to the provider. Workers reach it with their workload identity and a virtual key for each agent |
| Private path | A private endpoint to the provider's service in the organisation's cloud network. Where the first-party API is used, an egress proxy that allows one host |
| Limits | Tokens and dollars for each run (refuse the next call), for each agent and for each night (stop queuing). A kill switch that the platform engineer can use |
| Rate | Workers are capped by a concurrency setting, so the gateway never asks for more than the rate agreed with the provider |
| Fallback | The same model on a second route first. A named smaller model for insight text only. Never a silent change for the planner or the checker. Every plan records the model id that wrote it |
| Logging | Traces carry model, sizes, cost, latency and a hash. Prompt and reply text is written only to the organisation's encrypted store, with reads logged, and kept as the records policy says. A plan must be explainable later, so the text is kept. It is kept inside the organisation's perimeter |
| Residency | In-region inference where offered. On the provider price list read on 15 Dec 2026 that costs 1.1 times the standard price, and regional endpoints on the two large clouds carry a ten percent premium. Otherwise a model served inside the organisation's perimeter |
| Batch interface | The provider's price list, read on 15 Dec 2026, gives 50 percent off for requests sent as an asynchronous batch. It fits calls that stand alone, such as insight text. It does not fit the planner as built, because each planner turn waits for a tool result. Not assumed in the cost below |
| Self-hosted model | An open-weight model on the organisation's own accelerators, served behind the same gateway. A setting, not a code change. Each role moves only after the evaluation gate passes on that model |

The gateway can be one of several products, or the model gateway of a managed platform. The need is the list above.

## 9. Observability, alerts and release gates

### Pipeline

- Each service carries the OpenTelemetry SDK. The web app sends the `traceparent` header. The job row stores it. The tooling layer puts it in the MCP request's `_meta` field. One trace runs from a click to a tool call.
- A collector runs on each node. A second pair removes any prompt text, keeps every trace that has an error, a refusal or an approval, samples the rest, and exports over OTLP to the organisation's monitoring backend. No backend is named, on purpose.
- Business measures are computed from the audit trail, which already stores tokens, cost and duration for each step. A small job turns them into metrics. The numbers on a dashboard and the numbers in the audit trail are then the same numbers.
- The OpenTelemetry conventions for generative AI and for MCP are still marked Development. Pin the version.

### Alerts

| Alert | Rule | Goes to |
|---|---|---|
| A release with no approval row | Any. Must be zero | Page, and compliance |
| Audit chain check failed | Any | Page, and compliance |
| Audit export lag | Over 15 minutes | Page |
| Night batch at risk | Under 80 percent planned by 05:00 | Page |
| Oldest interactive job | Over 60 seconds in office hours | Page |
| Dead jobs | Any | Ticket |
| Cost for each plan | Over twice the 7-day median | Ticket, and the kill switch if it keeps rising |
| Night budget | 80 percent used | Notice. At 100 percent queuing stops |
| Refusal rate by rule | Moves by more than half against the 28-day level | Ticket. The data or the model changed |
| Drop rate | Over a set share of statements | Ticket. The signal for invented content |
| Tool errors for a server | Over 2 percent for 10 minutes | Page the owning team |
| Model errors or fallbacks | Over 5 percent for 10 minutes | Page |
| Database replication lag | Over 30 seconds | Page |
| Reviews faster than a floor, again and again | A weekly report, not an alert | Supervisor |

### Service objectives (proposed)

| Objective | Target |
|---|---|
| Review screens available in office hours | 99.9 percent |
| Queue ready by 07:00 | 99 percent of working days |
| Approve to released | 95 percent under 10 seconds |
| Audit export lag | 99 percent under 15 minutes |

### Evaluation gates in the release pipeline

A release is an image digest plus a rule book version, a prompt version, a tool catalogue version and a model id. Any of them changing is a release.

| Gate | Passes when | Status |
|---|---|---|
| 1. Static checks | Lint, types, the import-direction rule | built: ruff, four import contracts, and a type check on the domain, governance and tools packages. The agents, the API and the stores are not type checked yet |
| 2. Control tests | Every control has a test that fails when the control is removed | built |
| 3. Contract tests | The tool catalogue matches what the servers serve | built. A conformance test builds the real servers and compares tool names, argument schemas and output schemas with the catalogue |
| 4. Scripted evaluations | The fixed households behave exactly as specified. 100 percent | built. `make eval` fails when a scenario fails. The CI workflow lists it, and that workflow has never run on GitHub |
| 5. Language-model evaluations | On a golden set: same lanes and refusals as expected, no statement without evidence, no release without approval, cost for each plan within 20 percent of the baseline | proposed. Required when the prompt, model, catalogue or rules change |
| 6. Supply chain | Image scanned, bill of materials made, image signed | proposed |
| 7. Test environment | The whole stack starts. One synthetic household is planned, approved and released | proposed. A first form is built for the laptop: `make smoke` starts the Compose stack and checks health, the migration job, twelve seeded plans, that the app role cannot drop a table and that the servers refuse a call with no token. It does not approve or release a plan |
| 8. Shadow run in production | The new version plans a sample in shadow. Lane mix, refusal rate, drop rate and cost are compared with the live version. A person signs off a model change | proposed |

## 10. Security, secrets, supply chain, environments

### Secrets and keys

| Secret | Where it lives | Who can use it |
|---|---|---|
| Database passwords | The organisation's secrets manager, synced into the cluster. Short-lived where the database supports it | One role for each service. Owner for the migration job only |
| Provider keys | Secrets manager | Model gateway only |
| Approval signing key | Key service. An asymmetric key that never leaves it | Sign: approval service. Verify: anyone, with the public key |
| Manifest signing key | Key service | Audit exporter |
| Data encryption keys | Key service, held by the organisation | Database, object storage, the prompt store |
| Session keys | Secrets manager | API |

No secret in an image, a repository or a Compose default. The service refuses to start outside development with a default key. That check is built. Compose still carries public defaults, for a laptop only.

### Supply chain

- A lock file for each Python project. Base images pinned by digest. The pinned constraints files are built. The base images are pinned by tag today, not by digest.
- One build. The same digest is promoted through every environment.
- A bill of materials and a vulnerability scan for each image. A failed scan stops the release.
- Images signed in the pipeline with the pipeline's own identity. The cluster admits only signed images from the organisation's registry.
- MCP servers are part of the supply chain. Tool names, descriptions and schemas are pinned in the catalogue. A change is a reviewed difference, because a description is text the model reads.

### Environments

| Environment | Data | Model | Sign-on | Purpose |
|---|---|---|---|---|
| Laptop | Generated | Scripted | Seeded users | Development and the demo. built |
| Pipeline | Generated | Scripted | Seeded users | Gates 1 to 4 |
| Test | Generated, full size | Live, in region | The organisation's test identity provider | Gates 5 to 7. Load tests |
| Pilot and production | Real, through the domain servers | Live, in region | The organisation's identity provider | Real work |

Configuration lives in a repository and is applied by a controller that reports drift. Schema changes go out before the code that needs them, and come back out after.

### Infrastructure as code

Today: one flat Terraform module for AWS, never applied.

Proposed layout:

```
infra/
  terraform/
    modules/        network, cluster, postgres, object-store, secrets, edge, observability
    live/
      aws/          pilot, prod      the worked mapping, grown from today's module
      onprem/       prod             the same modules against the organisation's own platform
  postgres/         roles and grants
deploy/
  base/             Kubernetes manifests for every workload, cloud neutral
  overlays/         pilot, prod      replicas, limits, addresses
  ecs/              the same workloads as task definitions, for the worked mapping
policy/             rules checked in the pipeline: no public address, encryption on, no default keys
```

The cloud-specific part is the modules. The workloads are the same manifests everywhere.

## 11. Scale and cost

A rough sizing for a book of one million households, each planned once a year. The token figures are estimates. The scripted model reports no tokens, so they were not measured.

| Quantity | Value | Basis |
|---|---|---|
| Plans a night | 4,000 | 1,000,000 over 250 working nights |
| Batch window | 8 hours | 22:00 to 06:00 |
| Model calls a plan | 7 | Measured: 7.3 on the 12 seeded plans |
| Tool calls a plan | 26 recorded, 15 of them to an MCP server | Measured up to the approval pause. The other 11 are local plan-building tools, which leave audit rows too. The policy's reads within one step share one read |
| Time for one plan with a language model | 90 seconds | Estimate |
| Runs in flight at once | 13, so plan for 25 | 4,000 times 90 seconds over 28,800 seconds, doubled |
| Batch worker pods | 5 to 6 | Five runs a pod |
| Tokens a plan | 70,000 in, 7,000 out | Estimate |
| Model rate needed | About 600,000 input tokens and 60,000 output tokens a minute, sustained | From the rows above. Must be agreed with the provider |
| Calls to MCP servers a night | 60,000, about 2 a second | Measured rate times volume |
| Audit rows a night | About 340,000, 12 a second | 84 rows a plan, measured |

The cluster is small. Twenty-five runs in flight need a handful of pods. Compute is not where the money goes.

### Where the cost goes

| Line | Each plan | A year at 1,000,000 plans | Note |
|---|---|---|---|
| Model, a mid-size model at USD 2 in and 10 out a million tokens, no caching | USD 0.21 | USD 210,000 | List price read on 15 Dec 2026. It is the price of the repository's default model |
| The same with prompt caching | USD 0.12 | USD 120,000 | Assumes 70 percent of input is read from cache, at a twentieth of the input price. Writing to the cache costs a quarter more than plain input, which adds about a cent |
| A larger model at USD 4 in and 20 out, with caching | USD 0.24 | USD 240,000 | For comparison |
| In-region inference | Add 10 percent | | Price list read on 15 Dec 2026 |
| Retries, re-plans and advisor questions | Add about 15 percent | | Estimate |
| Platform: containers, database, storage, network, monitoring, for production and test | | USD 40,000 to 100,000 | Estimate. Not from a quote |

Model calls are the largest line and the only one that grows with every plan. The platform is mostly a fixed cost.

The cost that dwarfs both is people's time. At 4,000 plans a day and five minutes a review, the organisation needs about 330 hours of review each day. That is 55 advisors doing nothing else. The size of the nightly batch should be set by how many plans advisors can review, not by how many the cluster can make. The lanes, the evidence beside each line and the review-time measure exist to move that number.

### What to cache, and what not to

| Cache | Where | Why |
|---|---|---|
| The prompt prefix: system prompt, tool definitions, the household picture | The provider's prompt cache, through the model gateway | Cached input costs a twentieth of fresh input on the model priced above. Tool lists must be in a stable order for this to work |
| Reads inside one run | The tooling layer | The policy reads the same records again for each decision. A cache hit still writes an audit row |
| Product shelf and rule book | Each worker, by version | They change rarely. Pinned for the life of a run |
| Scores | The warehouse, once a night | Scoring a million households is a batch job, not an agent loop |
| Projections | The planning server, by input hash | The engine is deterministic |
| Tokens and signing keys | The tooling layer and the gateway, until expiry | One exchange for each run and audience, not for each call |
| Tool lists and server discovery | The MCP gateway and clients | The current MCP revision adds a time-to-live to these results |
| Web files | The content network | |

Do not cache across runs: balances, the customer record date, consent. Their freshness is a control, and they are read again at approval. Do not cache model replies across households.

The largest saving is not a cache. It is not planning a household whose inputs did not change. Event-driven runs do that.

## 12. The path from the laptop

| | Demo, today | Pilot | Production |
|---|---|---|---|
| Who | One person at a laptop | 10 advisors, one supervisor, one region | All advisors for the segment |
| Book | 60 generated households | About 3,000 planned households, with a control group of the same size | One million |
| Compute | Three containers and a one-shot migration job under Compose. built | One managed container service, or one namespace on the organisation's cluster. API, two workers, scheduler, six servers | The cluster in section 3, three zones. A warm standby in a second region |
| Queue | A background task | The job table | The job table |
| Database | One container | Managed Postgres in two zones, backups on, restore tested | Three zones, cross-region log shipping |
| Sign-on | A header. simulated | The organisation's identity provider. Roles from groups | The same, with token exchange for person and agent |
| MCP servers | One service over generated data. Each server checks a shared-key caller token | Six deployments. Each checks the caller's token. Read stores loaded nightly, with a live re-check of balance, consent and record date at approval | Each owned and deployed by its team, behind the central MCP gateway. Change events for banking and profile |
| Model | Scripted, or a key in a file | In-region endpoint through a model gateway. Budgets on | Second route. Self-hosted option where residency needs it |
| Audit | Insert-only table | Hash chain and write-once archive | The same, with the daily check wired to compliance |
| Budgets and kill switch | A count of tool calls and model calls for each run, in memory. A kill switch as a setting read at start. built | Counters stored with the run. The switch is a shared flag read on every call | The same, plus token and dollar limits at the model gateway |
| Observability | The audit trail in the app. Traces from the app to a local viewer, on request | Traces and the measures in section 9 in the organisation's backend | Objectives, alerts, on-call |
| Release | By hand | Gates 1 to 7 | Gates 1 to 8 |
| Leave this phase when | The six fixed households behave as specified | Approval rate, review time and cost for each plan are measured. No control failed. A restore was tested. A security test passed | |

The pilot is where three gaps are closed for real: identity, the caller check at the MCP servers and the audit chain. The demo shows them as the known path. It has a first form of the caller check: a shared-key token that every server verifies.

## 13. The same design on one managed container service

Worked through for Amazon ECS on Fargate, because `infra/terraform` already targets it. From the provider's documents. Never applied.

| Neutral element | Kubernetes | ECS mapping | In `infra/terraform` today |
|---|---|---|---|
| A stateless service | Deployment, Service, autoscaler | ECS service on Fargate with service auto scaling | Two services, one task each |
| Queue-scaled workers | Deployment with an event-driven scaler on a Postgres query | ECS service scaled on a custom metric for queue depth | No |
| Scheduled job | CronJob | EventBridge Scheduler starting an ECS task | No |
| Migration | Job in the pipeline | A one-off ECS task started by the pipeline | A task definition with its own execution role. The pipeline that starts it is not written |
| Service identity and encryption | Workload certificates and network policy | Service Connect with TLS: certificates from a private certificate authority, issued and rotated by the service. A security group and a task role for each service. The page describes encryption. It does not describe mutual TLS, so caller identity rests on security groups and tokens | Service Connect without TLS. Security groups: yes |
| Ingress | Gateway API | Application load balancer on HTTPS. It can also sign people on through an OpenID Connect provider | Load balancer on plain HTTP |
| Web files | Object storage and a content network | S3 and CloudFront | Served by the app container |
| Secrets | Synced from the organisation's manager | Secrets Manager, injected into tasks | Yes |
| Postgres | Managed, or an operator | RDS or Aurora across zones, point-in-time recovery | One small instance, backups off |
| Write-once archive | Object storage with object lock | S3 Object Lock in compliance mode, in a second account | No |
| Events | Kafka | The organisation's Kafka, or the managed Kafka service | No |
| Model path | Model gateway to a private endpoint | Model gateway task to the model service over an interface endpoint | Direct, with a key |
| Images | Registry and a signature check at admission | ECR with fixed tags and scanning. The signature check sits in the pipeline, because we know of no admission step in ECS. Not verified against the source | Fixed tags and scanning: yes |

The same roles exist on other platforms: a container apps service, a managed Postgres with zone redundancy and immutable object storage on the other large clouds, and Kubernetes with an object store that supports object lock on premises. Those names are not verified against the source.

### On a managed agent platform

The agents can run on a managed agent platform without changing the tooling layer, the policy function or the domain servers, once the two conditions in the system document are met: the tooling layer is reachable by URL, and a run can be started by the platform.

| What | Moves to the platform | Stays with the organisation's Full Book deployment |
|---|---|---|
| The agent loop | Yes. The worker image, or the graphs | |
| Model calls | Yes. The platform's model gateway | The allow list and budgets as policy |
| Traces | Yes. The platform's trace store | The audit trail and archive |
| Tools | | The tool and policy service, the MCP gateway, the domain servers |
| Approval | | The approval service, the signing key, the review screens |
| State | The platform's session state, if it has one | Plans, approvals, evidence. A durable checkpointer for the pause |

The platform's agents are given one address: the tool and policy service. The organisation's rules, catalogue and audit stay behind that address.

The split is a design statement, not a tested one. Nothing was run on a managed agent platform and no account was used.

## 14. One approved plan across the deployed services

The same plan as in the system document, seen from operations: leases, checkpoints, a worker failure and the keys that make repeats safe.

```mermaid
sequenceDiagram
  autonumber
  participant CR as overnight-enqueue
  participant PG as Postgres
  participant WA as worker-batch A
  participant WB as worker-batch B
  participant MG as model-gateway
  participant GW as mcp-gateway and servers
  participant BR as Browser
  participant API as api
  participant AP as approval
  participant WI as worker-interactive
  participant AR as Archive and Kafka

  CR->>PG: Insert job plan.start for HH-0007. Dedupe key stops a second one
  WA->>PG: Claim with skip locked. Lease two minutes. Heartbeat every 30 seconds
  WA->>GW: Reads, each with a short-lived token and trace context
  WA->>PG: Evidence, audit rows with idempotency keys, checkpoint (sync)
  WA->>MG: Planner turn one
  MG-->>WA: Propose 180,000
  WA->>PG: Refusal R3 recorded. Checkpoint
  Note over WA: Worker A is killed here
  PG-->>WB: Lease expires. Job returns to queued
  WB->>PG: Claim. Attempt two
  WB->>PG: Load the last checkpoint for the thread
  WB->>MG: Planner turn two runs again from the checkpoint
  MG-->>WB: Propose 105,000. Allowed
  WB->>GW: Create drafts. Same idempotency keys, so no second draft
  WB->>PG: Checkpoint at the approval pause. Job done. Plan waits
  BR->>API: Morning. Sign on. Open the plan
  API->>PG: review.opened
  BR->>API: Approve version 1 with its content hash
  API->>AP: Record
  AP->>PG: One transaction: approval row, audit row, job plan.resume
  PG-->>WI: Notify wakes an interactive worker
  WI->>PG: Claim. Load checkpoint. Check policy again
  WI->>GW: release_draft with the approver's token and the signed approval
  GW-->>WI: Released. A repeat returns the same result
  WI->>PG: draft.released. Run completed. Job done
  PG-->>BR: The event stream shows the release
  PG->>AR: Exporter writes the rows to the archive. Outbox publishes to Kafka
```

Built today in this sequence: the graph steps, the refusal and re-plan, the drafts with idempotency keys, the checkpoint at the pause, the approval row that can exist once for each plan, the policy re-check at approval, the release that is safe to repeat, and the event stream. A shared-key caller token on each tool call is also built. Everything about jobs, leases, a second worker, tokens from a token service, gateways, the content hash, the archive and Kafka is proposed.

## 15. Key decisions

| Decision | Choice | Alternatives | Trade-off | Revisit when |
|---|---|---|---|---|
| Neutral target | Kubernetes, with one managed container service worked as a mapping | A single cloud's agent runtime. Serverless functions | More to operate than a managed runtime. In return the same manifests run in any cloud and on premises, which matters to regulated enterprises | The organisation standardises on a managed agent platform |
| Run queue | Job table in Postgres | Message queue. Kafka | Lower ceiling. In return one transaction for approval, audit and resume, and no new infrastructure | Over about 200 jobs a second, or workers leave the shared database |
| Kafka's role | Event backbone in and out | Kafka as the work queue | Two mechanisms to understand. In return each does the job it is good at | |
| Scheduler | A CronJob and an event consumer that only insert jobs | A workflow engine | No visual workflow tool. In return one execution path | Many multi-step batch flows appear |
| Worker pools | Two pools from one image: interactive and batch | One pool | Slightly more configuration. In return an approval never waits behind the batch | |
| Tooling layer | Library in the worker | A separate tool and policy service now | Policy ships with the agent release for now | A managed platform, a second team, or separate policy releases |
| MCP gateway | Token checks in each server from the pilot. A central gateway in production | A central gateway from the first day | The pilot has no shared tool filter or shared rate limit | Servers get a second owner, or the organisation already runs a gateway |
| Domain servers | Six deployments, each to be owned by its system's team | One shared service | More contracts to keep. In return each team controls access to its own data | |
| Identity on a tool call | Token exchange with subject and actor, exchanged again at the gateway | A shared service account. Passing the person's token through | Needs a token service that supports it | Transaction tokens become a standard |
| Checkpoints | Postgres checkpointer, sync durability, one writer for each thread | A cache-backed or cloud-specific checkpointer | A write on every step. In return a crash loses one step | |
| Budgets and kill switch | Kept in the database with the run and read on every call | In memory and in a setting, as today | One more read on each call. In return a limit holds across workers and a switch works at once | |
| Audit | Hash chain plus write-once archive under another owner | The insert-only table alone. A ledger database product | An exporter and a verifier to run | |
| Database | Managed Postgres across zones, synchronous standby | Self-run Postgres. A distributed SQL database | Managed services differ by cloud. The app uses plain Postgres only | Write volume outgrows one primary |
| Model access | A model gateway on a private path, in-region first | Direct provider key in the worker | One more hop | |
| Approval service | A module in the API for the pilot, its own service in production | Split from day one | In the pilot the API can sign. The worker never can | Before production |

## 16. What is not known

- Nothing here was deployed, on any platform. The Terraform was never applied. No load test was run.
- Token counts for each plan are estimates. The scripted model reports none. Real cost can be twice or half the figure given.
- The platform cost range is an estimate from typical list prices, not a quote.
- Whether the organisation's identity provider supports token exchange with an actor claim is not known. The design has a fallback.
- No MCP gateway product was run. The one example named was read about, not tested. Its pages describe passing a request through to a server, not getting a new token for it, and a sign-on that is checked once for each connection.
- The rows in section 7 about two processes come from reading the code. Two replicas were never started.
- Which MCP protocol revisions the installed FastMCP servers answer was not tested. A gateway that speaks only the 2026-07-28 revision may or may not work with them as they are.
- The Kubernetes Postgres operator and the equivalents on other clouds are named from general knowledge. They are not verified against the source.
- The ID-JAG grant and transaction tokens are IETF drafts. The OpenTelemetry conventions for generative AI and MCP are in Development.
- The recovery objectives and service objectives are proposals.
- The statements about record-keeping rules describe design intent. They are not legal advice and not a compliance claim.
- The split for a managed agent platform in section 13 is a design statement. Nothing was run on such a platform.
- The labels were reconciled with the code on 15 Dec 2026. The measurements in sections 7 and 11 (tool calls, model calls, rows and sizes for each plan) were taken on the same day with read-only queries on the demo database. They come from 12 plans made by the scripted model. A language model will make different numbers of calls.
- The statements about AWS scheduled tasks, the model service's private endpoints and image signature checks are not verified against the source.

## 17. Sources

Read on 15 Dec 2026:

- PostgreSQL manual, `SELECT`, the locking clause and `SKIP LOCKED` (current version 19). It says skipping locked rows "can be used to avoid lock contention with multiple consumers accessing a queue-like table": https://www.postgresql.org/docs/current/sql-select.html
- Apache Kafka 4.2.0 release announcement of 17 February 2026, share groups production ready: https://kafka.apache.org/blog/2026/02/17/apache-kafka-4.2.0-release-announcement/
- Kubernetes releases (1.37.4 of 8 December 2026 is the latest): https://kubernetes.io/releases/
- KEDA PostgreSQL scaler (version 2.21), which scales on the result of a query: https://keda.sh/docs/latest/scalers/postgresql/
- The installed LangGraph package (1.3.3): `durability` of `sync`, `async` or `exit`, default `async`. Read from the package source
- LangGraph durable execution page. The page as served did not describe the durability modes, so the package source above is the source for them: https://docs.langchain.com/oss/python/langgraph/durable-execution
- MCP specification 2026-07-28, authorization, security considerations and key changes: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization and https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations and https://modelcontextprotocol.io/specification/2026-07-28/changelog
- OAuth 2.0 Token Exchange, RFC 8693: https://www.rfc-editor.org/rfc/rfc8693.html
- SPIFFE concepts: https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/
- agentgateway MCP authentication and authorization: https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authentication/mcp-authn/ and https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/mcp-authz/
- Amazon S3 Object Lock, compliance mode: https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html
- OpenTelemetry generative AI conventions, status Development, MCP listed under protocols: https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md
- Claude pricing: models, prompt caching, batch discount, data residency multiplier: https://platform.claude.com/docs/en/about-claude/pricing
- Amazon ECS Service Connect, encryption with TLS: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-connect-tls.html
- Application Load Balancer user authentication (needs an HTTPS listener): https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-authenticate-users.html
- Measurements on the running demo stack (12 seeded plans and one insight scan, scripted model): read from its Postgres with read-only queries on 15 Dec 2026

Not verified against the source:

- agentgateway joins the Agentic AI Foundation: https://aaif.io/blog/agentgateway-joins-aaif-as-an-open-gateway-for-agentic-ai-infrastructure
- Sigstore cosign, verifying signatures: https://docs.sigstore.dev/cosign/verifying/verify/
- OpenTelemetry MCP conventions page: https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/mcp.md
- Amazon ECS Service Connect overview: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-connect.html
- Amazon ECS scheduled tasks with EventBridge Scheduler: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/tasks-scheduled-eventbridge-scheduler.html
- Amazon Bedrock interface endpoints: https://docs.aws.amazon.com/bedrock/latest/userguide/vpc-interface-endpoints.html
