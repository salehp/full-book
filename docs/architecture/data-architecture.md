# Full Book: data architecture

Written 15 Dec 2026. This is a design document. Its status marks match the code as it stood on that date, and its outside sources were read on that date, except those that section 12 marks as not verified.

It answers one question: where does the data come from, how fresh is it, how are the services fed, and how do the models and the MCP servers fit around it in a real enterprise.

Every element is marked with one of three words.

| Mark | Meaning |
|---|---|
| **built** | It is in this repository and it runs. A test or a command checks it. |
| **simulated** | It runs, but it stands in for something an enterprise would have. |
| **proposed** | It is design only. Nothing in the repository does it. |

Nothing here was tested against a real enterprise system. No Kafka, change data capture, schema registry, stream job, feature store, model registry, lakehouse, central MCP gateway or private registry exists in the repository. Section 12 says which outside facts were read at the source on 15 Dec 2026 and which were not verified against the source.

Other documents own other parts. [architecture.md](architecture.md) is the software as built. [system-architecture.md](system-architecture.md) places the services and identities. [deployment-architecture.md](deployment-architecture.md) covers where it runs and the run queue. This one owns data, feeds, events, models and MCP on existing systems.

## 1. The short version

1. **Three speeds, not one.** Batch by default. Events where a stale fact could hurt a customer or the organisation. A live read only at the moment a person commits, which is approval and release. This is the main recommendation.
2. **Each domain MCP server owns a read store.** The agent never calls a system of record. The server reads its own store. The store is fed by batch, by change events, or both. The one exception is the drafts server. It is a thin live facade because it writes.
3. **Every fact carries a ref, an as-of time and a source.** The advisor sees how old each fact is. The audit trail keeps it. A policy rule can refuse a fact that is too old.
4. **Arithmetic and rules stay in code with a version.** The language model reads results and writes prose. It never calculates.
5. **A predictive model is one more evidence source.** It sits behind an MCP tool and returns a score, reason codes and a model version. It ranks. It does not decide.
6. **The app's tool catalogue and executor stay the control point.** A central MCP gateway and registry can sit in front of many servers. They add a second check. They do not replace the first.
7. **Kafka is the event backbone, in and out. It is not the work queue.** Change events feed read stores and wake the agent. An outbox publishes approvals and audit events back out. Runs are queued in Postgres with a unique key.
8. **The demo is the batch case.** A seeded generator stands in for the nightly feed. That is honest and it is the right first step. A pilot adds a real nightly load. The re-check at approval is already built. Production adds events.

## 2. Systems of record and who owns them

An enterprise already has these systems. Full Book reads from them and writes to one of them (documents). Owners are typical. A real engagement confirms them in week one.

| Domain server | System of record behind it | Typical business owner | Typical technical owner | In this repository |
|---|---|---|---|---|
| `banking` | Accounts ledger: accounts, balances, postings. Often a mainframe or a vendor system. | Finance | The team that owns the ledger | **simulated**. A SQLite file filled by the generator. Transactions are monthly lines. They do not reconcile to the balances. |
| `profile` | Customer master. The identity verification case system. The consent register. The relationship system (who covers whom, life events). | Chief data officer for the master record. Compliance for the customer verification record. Privacy office for consent. | Customer data team, relationship system team | **simulated**. A SQLite file filled by the generator. |
| `products` | Product governance system: the approved shelf, model portfolios, fees, disclosures. | Product governance committee | Product platform team | **simulated**. Four portfolios, one off the shelf. |
| Market data (no server yet) | Vendor feeds for prices and valuations. Capital market assumptions. | Product governance committee | Market data services team, under vendor licences | **simulated**. Return and volatility numbers sit inside the planning store. There is no market data server. |
| `planning` | The planning engine. It is a calculation service, not a system of record. Its record is each projection it produced. | Planning team. Model risk management validates it. | Quantitative engineering team | **built** as deterministic code. **simulated** as to realism: a small yearly projection and a seeded simulation of 2,000 paths. |
| `scoring` | A feature store and a deployed model. | Analytics team. Model risk management validates it. | Data science and machine learning platform team | **simulated**. A points table, `scorecard-v1`, over features written at seed time. |
| `drafts` | Document management and the records archive for plan documents. The relationship system for meeting tasks. | Operations, records management | Document platform team | **simulated**. A SQLite file. Release records a status. Nothing is sent. |
| (the app) | Full Book's own Postgres: runs, plans, approvals, the evidence registry, the audit trail, checkpoints. Full Book is the system of record for these. | Supervision | The Full Book team | **built** |
| (none yet) | Enterprise warehouse or lakehouse with a semantic layer. | Chief data officer | Data platform team | **proposed** |

Three points matter more than the rest.

- The planning engine and the scoring model are not data sources. They are models with inputs. They need their own controls (section 6).
- The agent has no credentials for any system of record. Only the domain servers do. That is the data boundary. It is **built** as two services, with no port for the servers on the host and a signed caller token on every call that each server checks. The token is a shared-key scheme, so it is **simulated** as an identity: a server knows the app signed it, not which agent did. An identity for each agent from the organisation's identity provider is **proposed**.
- Each domain server is a data product of the team that owns the system behind it. That team owns the feed, the freshness and the contract. The Full Book team owns none of them.

## 3. The evidence model

This is the part of the data design that is already real.

Every tool returns `{"data": ..., "evidence": [...]}`. Each evidence item is one fact a plan may cite.

| Field | Meaning | Status |
|---|---|---|
| `ref` | A stable id: `<domain>:<kind>:<id>[:<field>]`, for example `banking:totals:HH-0007:liquid_cash`. | **built** |
| `label`, `value` | What a person reads on the screen. | **built** |
| `source` | Which domain produced the fact. | **built**. **proposed**: also name the system of record. |
| `as_of` | The date the fact was true. A transaction carries its own date. A customer record carries its review date. A balance carries the data date. | **built** as a date. **proposed**: a timestamp with a time zone. |
| `observed_at` | When the server read the fact. | **proposed** on the item. The app already stores `recorded_at` for each ref in its evidence table (**built**). |
| `fed_through` | How far the read store has caught up with its source. The watermark of the feed. | **proposed** |
| `feed` | The batch id, or the topic, partition and offset, that delivered the fact. | **proposed** |
| `version` | The version of whatever computed the fact: model, rule book, shelf, engine, assumptions. | Partly **built**. The score carries `model_version`. Each projection carries its `method` and `seed`. Each policy decision carries the rule version and the rule book version. **proposed** as one field on every item. |
| `hash` | A hash of the value. It ties an approval to exactly what the person saw. | **proposed**. Today an approval names the plan version and the draft ids that were on screen (**built**), not a hash of the text. |

Why two times. `as_of` says when the fact was true in the world. `observed_at` says when Full Book learned it. A balance that was true at close of business yesterday and read at 02:00 today has both. An auditor asks about both.

How lineage reads end to end:

```
system of record -> feed (batch id or offset) -> read store row -> tool call (audit row)
  -> evidence ref -> plan statement -> plan version -> approval -> released draft
```

The chain from the tool call onward is **built**. Every tool call writes `tool.called` and `tool.result` rows with the evidence refs. Every ref goes into the run's evidence registry, which the app's database role can insert into and never change. A statement that cites a ref the run never read is dropped. So is a statement whose dollar figure is not in the record it cites. The first three links of the chain are **proposed**. For lineage across pipelines the open standard is OpenLineage, which records jobs, runs and datasets. A feed that emits OpenLineage events lets the `feed` field point at a lineage record the organisation already keeps.

What the advisor sees (**built** in part): each statement on the review screen shows the record beside it, with its source and as-of date. **proposed**: a single "data as of" line at the top of the plan, and a warning mark on any fact older than its budget.

One rule to add (**proposed**): `R14-evidence-fresh`. The rule book holds R1 to R13 today, so R14 is the next free number. Each domain gets a freshness budget (section 4.2). The policy refuses a recommendation that rests on a fact older than its budget, the same way `R1-record-fresh` refuses a stale customer record today. Freshness then stops being a hope and becomes a control with a test.

A note on the protocol. The current MCP revision adds cache hints (`ttlMs` and `cacheScope`) to list results and to resource reads. It adds none to tool results. So the protocol does not say how old a tool's answer is. The evidence item has to.

## 4. How each domain server is fed

### 4.1 The four patterns

| | Pattern | Good at | Bad at |
|---|---|---|---|
| (a) | **Thin facade.** The MCP server calls the existing system's API live. | Always current. Nothing to copy or reconcile. The only honest choice for a write. | Puts agent load on a system built for front-line staff and batch. Core systems are often busy or closed overnight, which is when the agent runs. Latency and failure of the source become the agent's. No history, so no "what did it look like when the plan was made". |
| (b) | **Read store fed by change events.** Change data capture or an outbox publishes to Kafka. The server's store applies the events. | Minutes or seconds behind. The source is protected. The same stream wakes the agent (section 5). Replay rebuilds the store. | The most moving parts: connectors, a schema registry, ordering, duplicates, lag to monitor. Needs a platform team. |
| (c) | **Read store loaded by batch.** A scheduled extract and load, usually nightly. | Simple. Cheap. Matches how an enterprise closes its books. A whole, consistent cut of the day. Easy to reconcile with control totals. | Up to a day behind. A change after the cut is invisible until tomorrow. |
| (d) | **Warehouse or lakehouse with a semantic layer.** | Whole-book questions, metrics, model training, reconciliation. One governed definition of "liquid cash". | Not for per-customer facts at the moment of a decision. It lags, and its grain is analytic, not transactional. |

What the patterns look like in real tools. Each line gives the date its source was read.

- (b) Capture. Debezium is at 3.7 (read on 15 Dec 2026). Its outbox event router reads an outbox table with the columns `id`, `aggregatetype`, `aggregateid`, `type` and `payload`. It routes each row to a topic named from `aggregatetype`, keys the message by `aggregateid`, and puts the event id in a header that the page says can be used "to remove duplicate messages". Log-based capture copies the source's table shape. So raw capture topics stay private to the owning team, and a stream job or an outbox publishes the business event other teams may read.
- (b) Contracts on the stream. A schema registry enforces compatibility. Confluent's default mode is `BACKWARD` (read on 15 Dec 2026, Platform 8.4).
- (b) Delivery. Kafka's design page for 4.4 (read on 15 Dec 2026) says it "guarantees at-least-once delivery by default", keeps a total order inside a partition, and that a consumer can get exactly-once effects by "letting the consumer store its offset in the same place as its output". Section 5.2 uses exactly that.
- (b) served over MCP. Confluent documents a Real-Time Context Engine, "the Model Context Protocol (MCP) interface to Lightning Tables" (read on 15 Dec 2026). A topic becomes a table an agent can query. The page does not state a release status. It is an option, not a need.
- (d) served over MCP. Databricks documents managed MCP servers (read on 15 Dec 2026): Genie One is generally available, the SQL, web search and sandbox servers under `system.ai` are Beta, and the workspace endpoints for Genie, search, SQL and Unity Catalog functions are Public Preview. Snowflake's managed MCP server has been generally available since 4 November 2025 (release note read on 15 Dec 2026). Its page says it serves Cortex Analyst only over semantic views and that "Access to the MCP Server does not give access to the tools". dbt documents an MCP server that gives clients "governed metrics through the Semantic Layer" (read on 15 Dec 2026).

### 4.2 What freshness this use case really needs

The plan is prepared overnight and approved the next morning. Some plans wait days. So there are three moments, and each needs a different answer.

| Moment | Question | Answer | Status |
|---|---|---|---|
| **Plan time** (overnight) | Is yesterday's close good enough to draft from? | Yes, for every domain. One consistent cut of the day is better than a mix of fresher and staler facts. | **simulated**. The fixed `AS_OF_DATE` is the cut. |
| **While the plan waits** | Did something change that makes the plan wrong? | Only a few facts matter. They should arrive as events and mark the plan "needs refresh" or put it on hold. | **proposed** |
| **Approval and release** | Is it still true right now? | Re-read the facts that policy depends on and run `decide()` again. If a rule now refuses, the approval is refused on screen. | **built** as a control. See below. |

Approving a plan re-runs the policy after the pause, with or without edits (**built**). The release step runs the policy again on every recommendation, with the edits applied and the records read at that moment. It then asks again whether the customer may be contacted (rule R4). If a rule now refuses, the approval ends as `records_changed`, an `approval.denied` row is written with the rule, and the advisor is told to prepare a new plan. Two tests in `backend/tests/test_agents_plan_graph.py` change a record while a plan waits and check the refusal (the cash floor, and the marketing opt-out).

What is not real about it: the "read now" goes to the same seeded store the plan was made from. The control is real. The live source behind it is not. In a pilot those reads become live reads of the system of record, or reads of a store that events keep current. That part stays **proposed**.

| Domain | Freshness budget at plan time | Events that matter while waiting | Re-read at approval | What breaks if it is stale |
|---|---|---|---|---|
| Balances | Close of previous business day | Liquid cash falls below the plan's floor plus the proposed amount. A deposit matures or is withdrawn. | Yes. Liquid cash, then rule R3. Maturing deposits, then rule R9. | The plan invests cash that left yesterday afternoon. The cash-floor sum is wrong. A matured deposit is "reinvested" after the customer already moved it. |
| Transactions and 24-month cash flow | Close of previous business day | None | Read again for R3 and R9, but one day moves a 24-month average very little | Small. |
| Customer record: review date, risk tolerance | Previous day | Record reviewed. Risk tolerance changed. | Yes. Rules R1 and R2. | A recommendation above the customer's new risk tolerance. A plan made on a record that is now out of date, or a plan withheld after the record was renewed. |
| Consent and vulnerable-customer flag | Previous day | Opt-out given or withdrawn. Vulnerability flag set. | Yes, at approval. Rule R4. **proposed**: a live read of the consent register itself at release. | An invitation goes to a customer who opted out at 16:00 yesterday. This is the worst stale-data failure in the product. It is small data, low volume and high consequence. |
| Product shelf | Current approved version | A portfolio leaves the shelf. A fee or disclosure changes. | Yes. Rule R2 with the current shelf. | A plan recommends a product withdrawn yesterday, or prints an old fee. |
| Market valuations | Previous close | None | No. Show the as-of date. | Investment balances are off by one day's market move. Acceptable for a 20-year plan if labelled. |
| Planning assumptions | Current approved version | A new version is approved. | No. Flag projections made on the old version. | Two plans for similar customers use different return assumptions. |
| Priority score | Nightly | None | No | A household is ranked a little too high or low. Nobody is harmed. |
| Drafts | Live | Live | Live | Not applicable. It is a write and must be current. |

### 4.3 Recommendation for each domain

| Domain | Demo today | Pilot | Production | Why |
|---|---|---|---|---|
| `banking` | (c) **simulated** by the generator | (c) nightly load from the warehouse or a ledger extract, plus (a) one live balance read at approval | (b) change events from the ledger into Kafka into the banking read store. Aggregates by stream job or nightly job. | Balances drive rule R3 and the wake events. Never point the overnight agent at the ledger: it is the ledger's own batch window, and on a mainframe every call costs money. |
| `profile` | (c) **simulated** | (c) nightly, plus (a) a live read of consent, review date and risk tolerance at approval and release | (b) change events. Volume is low, so streaming is cheap here. | Consent is the fact that must never be stale at release. |
| `products` | (c) **simulated** | (c) publish on change, with a version and an effective date | (c) the same, plus one `shelf.changed` event | The shelf changes at committee speed. It needs versions, not speed. |
| Market data | **simulated** inside the planning store | (c) end-of-day valuations. Assumptions as versioned reference data. | (c) the same. (a) a vendor's own MCP server only for advisor research in Ask, at third-party trust (section 7.3). | A long-horizon plan does not need ticks. Real-time market data adds licence cost and no value here. |
| `planning` | **built** engine over a **simulated** input snapshot | The engine reads its inputs by household id from the banking and profile read stores, at the run's cut. Assumptions by (c). | The same, as its own service with a version, under model risk management. | The model must never pass numbers into the engine. Today the engine looks them up itself by household id (**built**). Keep that. |
| `scoring` | **simulated** scorecard over seeded features | The scorecard, or a first model, batch-scored nightly into the scoring read store | A feature store, a registry, a deployed endpoint, monitoring (section 6.2) | Nightly ranking is a batch job. Real-time scoring is only needed for event-triggered runs. |
| `drafts` | (a) over a **simulated** store | (a) a thin facade over the document system's API, with the idempotency key that is already **built** | (a) the same, plus the archive | A write has to be live, and it has to be safe to repeat. |
| Whole-book questions | The Ask agent loops over tools. The insight scan makes a few tool calls for each household. | The same | (d) the lakehouse semantic layer, through vetted measures, for the Ask agent and the nightly ranking | "How many households with no advisor have a deposit maturing in 60 days" is an analytic question. It should not be 40,000 tool calls. |

One more rule (**proposed**): **one cut per run.** Every tool call in a run reads the same as-of cut, named by a snapshot id. Otherwise the projection can be computed on one set of balances while the plan quotes another. In the demo the fixed `AS_OF_DATE` plays this role, and each store records the seed and date it was built from (**built**, **simulated**). The approval re-check is the one deliberate exception: it reads the newest cut on purpose.

### 4.4 Data flow

Green is built. Amber is simulated. Dashed blue is proposed.

```mermaid
flowchart LR
  classDef built fill:#d9f2e3,stroke:#1c7c45,color:#0b3d22
  classDef sim fill:#fff1cc,stroke:#a36b00,color:#4d3300
  classDef prop fill:#e6ecf7,stroke:#3b5b9a,color:#16264a,stroke-dasharray: 4 3

  subgraph SOR["Systems of record, owned by the organisation"]
    core["Accounts ledger<br/>(proposed)"]:::prop
    cust["Customer, identity verification, consent and<br/>relationship records<br/>(proposed)"]:::prop
    shelf["Product governance<br/>(proposed)"]:::prop
    mkt["Market data and assumptions<br/>(proposed)"]:::prop
    dms["Document management and archive<br/>(proposed)"]:::prop
  end

  gen["Seeded generator<br/>stands in for the nightly feed<br/>(simulated)"]:::sim

  subgraph MOVE["Data movement"]
    cdc["Change data capture and<br/>outbox connectors<br/>(proposed)"]:::prop
    kafka["Kafka topics and schema registry<br/>(proposed)"]:::prop
    stream["Stream jobs: signals and aggregates<br/>(proposed)"]:::prop
    etl["Nightly batch load<br/>with control totals<br/>(proposed)"]:::prop
    lake["Lakehouse and semantic layer<br/>(proposed)"]:::prop
  end

  subgraph SERVE["Domain MCP servers, each with its own read store"]
    banking["banking<br/>(built server, simulated data)"]:::sim
    profile["profile<br/>(built server, simulated data)"]:::sim
    products["products<br/>(built server, simulated data)"]:::sim
    planning["planning engine<br/>(built, deterministic)"]:::built
    scoring["scoring<br/>(simulated scorecard)"]:::sim
    drafts["drafts<br/>(built server, simulated release)"]:::sim
  end

  subgraph APP["Full Book app"]
    intake["Event intake<br/>(proposed)"]:::prop
    jobs["Run queue with a unique key<br/>(proposed)"]:::prop
    night["Overnight job<br/>(built)"]:::built
    agents["Agents: insight, planner, checker, ask<br/>(built)"]:::built
    recheck["Approval: the policy reads<br/>the records again<br/>(built)"]:::built
    exec["Tool catalogue and executor:<br/>scope, binding, guards, budget, audit<br/>(built)"]:::built
    pg["Postgres: plans, approvals, evidence,<br/>audit trail, checkpoints<br/>(built)"]:::built
    outbox["Outbox table<br/>(proposed)"]:::prop
  end

  llm["Model provider<br/>(built, scripted model by default)"]:::built
  mon["Monitoring, warehouse, archive<br/>(proposed)"]:::prop

  gen -- "seed on start" --> banking & profile & products & planning & scoring
  core -- "changes" --> cdc
  cust -- "changes" --> cdc
  cdc --> kafka
  kafka -- "apply events" --> banking & profile
  kafka --> stream
  stream -- "wake and invalidate events" --> intake
  intake -- "insert once" --> jobs
  jobs -- "workers claim" --> agents
  night -- "runs the top households" --> agents
  core & cust & shelf & mkt -- "nightly extract" --> etl
  etl --> banking & profile & products & planning
  etl --> lake
  lake -- "features and scores" --> scoring
  agents -- "every tool call" --> exec
  recheck -- "reads as the policy" --> exec
  exec -- "MCP over HTTP, caller token" --> banking & profile & products & planning & scoring & drafts
  drafts -- "live write with approval token" --> dms
  cust -. "live consent read at release" .-> profile
  agents -- "prompt" --> llm
  agents --> pg
  pg --> outbox
  outbox -- "outbox connector" --> kafka
  kafka -- "plan, approval and audit events" --> mon
```

## 5. Event-driven operation

The overnight batch stays. Events are added beside it, for the cases where waiting until tomorrow loses the moment or risks a mistake. All of this section is **proposed** unless a line says otherwise.

### 5.1 Two kinds of event

| Kind | Event | Comes from | What Full Book does |
|---|---|---|---|
| **Wake** | A large deposit: a credit above a threshold, or several times the household's usual monthly income | Ledger postings through change data capture, filtered by a stream job | Start a plan run for the household. This is the "money in motion" signal while it is still in motion. |
| **Wake** | A certificate of deposit nearing maturity (60, 30 and 7 days out) | A daily job. Nothing changes in the ledger on those days, so no change event exists. The job publishes to the same topic so there is one way in. | Start or refresh a plan run. |
| **Wake** | A customer record passing its review date | The same daily job | Create a data request, not a plan (rule R1). |
| **Wake** | A customer record renewed | Identity verification system through change events | Re-run the household that was held as a data request. |
| **Wake** | A life event: a new address, a marriage, a new dependant, a retirement date, a death notification | Relationship system through change events or its outbox | Start a run. Some events also set the vulnerable-customer flag, which forces full review. |
| **Invalidate** | Consent changed | Consent register | Put any waiting plan for the household on hold. Do not start a run. |
| **Invalidate** | Liquid cash fell below the plan's floor plus the proposed amount | Ledger balances through a stream job | Mark the waiting plan "needs refresh". The advisor sees why. |
| **Invalidate** | A portfolio left the shelf, or the assumptions changed | Product governance | Mark every waiting plan that uses it. |

Wake events start work. Invalidate events stop a person from approving something that is no longer true. The second kind is the cheaper and more valuable half. The re-check at approval (**built**) is the safety net behind it: even with no invalidate event, a stale plan is refused when the advisor clicks approve. Events only make the advisor find out sooner.

Topic design in one paragraph. One topic per business event type, named like `accounts.deposit.posted.v1`. The key is the household id, so one household's events stay in order inside a partition. Schemas live in the registry. State topics (latest balance, latest consent) are compacted, and Kafka's page says compaction keeps "at least the last known value for each message key". Raw capture topics are private to the team that owns the source.

### 5.2 Starting a run exactly once

Kafka delivers at least once by default, so the same event can arrive twice. The event intake makes that harmless.

1. **Partition by household id.** Events for one household arrive in order.
2. **Derive an idempotency key**: household id, trigger kind, and the business date or the source event id. For example `plan.start:HH-0007:2026-12-15`.
3. **Insert the key with a unique constraint, in the same transaction that queues the run.** This is the `dedupe_key` column of the run queue in the deployment document, or a separate `run_triggers` table written in the same transaction. A second delivery hits the constraint and is dropped. Then commit the Kafka offset. The offset and the effect are stored together, which is the pattern Kafka's own design page describes.
4. **Derive the run id from the key.** The run id is the LangGraph thread id, so a redelivery resumes the same thread. The plan graph is already safe to resume: approving once writes one approval, one release of each draft and one set of audit rows (**built** and tested).
5. **Debounce.** Several events for one household inside a short window become one run.
6. **Apply trigger policy before any model call.** At most one new plan per household in a set number of days. Never for a covered household. The run budget (rule R10) and the kill switch (rule R11) are **built**, and they apply to every run however it starts.
7. **Send poison messages to a dead-letter topic** and raise an alert. Never block the partition.

The overnight job becomes one more producer of run requests, a "scheduled sweep". Then there is one path into the agent, with one set of limits.

What exists today: `python -m fullbook.jobs.overnight` and `POST /api/runs` (**built**). A second run for a household makes a new plan version. There is no trigger table, no queue and no dedupe. The run budget is counted in memory in one process, so the build assumes one app process.

### 5.3 Publishing the audit trail and approvals back out

The audit table is insert-only in Postgres (**built**). An enterprise needs the same facts in its monitoring, its warehouse and its records archive.

- **Use an outbox.** In the transaction that writes an audit row or an approval, write one row to an `outbox` table. A connector reads the table's changes and publishes to Kafka. No dual write, so the database and the stream cannot disagree.
- **Publish a contract, not the table.** Topics such as `fullbook.plan.lifecycle.v1`, `fullbook.approval.v1` and `fullbook.audit.v1`, with schemas in the registry. Events carry ids, refs, rule ids, versions and hashes. They do not carry customer values. A consumer that needs the value looks it up with its own rights.
- **Consumers.** Security monitoring. The warehouse, for supervision reports and the value measures. The records archive. The relationship system, to show the advisor's task. Model monitoring, which needs outcomes as labels (section 6.2).
- **Traces are separate.** The app writes trace spans for runs, graph steps, tool calls and model calls, and exports them when an endpoint is set (**built**, `make traces`). The MCP specification now documents trace context keys in `_meta` (`traceparent`, `tracestate`, `baggage`), so one trace can run from the agent through an MCP server to the data. The app does not pass a trace context to the servers yet, and the servers write no spans. One trace across services is **proposed**.

A simpler first step for a pilot: capture changes from the insert-only audit table directly. It is already an event log. The cost is that the public events then have the table's shape and its payloads.

## 6. Deterministic and predictive models

### 6.1 What must stay deterministic and versioned

| Thing | Where it is | Version it carries | Status |
|---|---|---|---|
| Policy rules | `governance/rules/rules.yaml` plus `decide()` in Python | A rule book version (`2026.12.15-4`) and a version on each of the thirteen rules, R1 to R13. Every refusal, every accepted recommendation and every approval records the rule, its version and the rule book version. | **built** |
| Cash-flow summary: income, spending, surplus, money sent to outside firms, the cash floor | `calc/cashflow.py` in the gateways project | Code version | **built** |
| Projection and simulation | `calc/projection.py` | A fixed seed and 2,000 paths. The same inputs and seed give the same projection and the same `projection_id`. Each result carries `method` and `seed`. | **built**. **proposed**: an engine version, an assumptions version and an inputs hash as fields. |
| Priority scorecard | `calc/scorecard.py` | `scorecard-v1`, returned as `model_version` | **built** as code. **simulated** as a stand-in for a predictive model. |
| Lane routing, the evidence check, titles and headline amounts | `governance/lane.py`, `governance/evidence.py`, and code that builds titles from records | Code version | **built** |

Why the language model never does arithmetic.

- **It cannot be reproduced.** The same prompt can give a different number tomorrow. A regulator asking "why did you tell this customer $105,000" needs the same answer every time.
- **It cannot be validated.** A projection engine can be tested against known cases and reviewed by model risk management. A paragraph of model reasoning cannot.
- **It fails quietly.** A slipped digit or a monthly figure read as yearly looks fluent. Code fails loudly or not at all.
- **It keeps the evidence chain whole.** Every figure on a plan traces to a tool result with a ref. If the model computed it, the chain ends at the model.

So the split is: code computes, tools return, the model selects and explains, policy checks the proposal against records it reads itself, and a person approves. The demo shows the split working. For HH-0007 the model proposes $180,000. The cash-floor rule works out the floor from the records, refuses, and states the most that would pass. The model plans again at $105,000. No number in that exchange came from the model's own sums.

This split also lines up with how model risk is commonly scoped in regulated industries. A model is a quantitative method that applies statistical, economic or financial theory to turn input data into estimates. Simple arithmetic and deterministic rule-based software are not models in that sense. Generative and agentic models often sit outside that scope, and the organisation's own risk management and governance practices set the controls for them. That gives three tiers, each with a different control:

| Tier | In Full Book | Control |
|---|---|---|
| Deterministic rules and sums | Policy rules, cash floor, lane routing | Software change control, tests, a version on every decision |
| Quantitative models | The simulation, a propensity model | Model risk management: validation, ongoing monitoring, outcomes analysis, benchmarks. Vendor models are covered too. |
| The language model | Planner, checker, Ask | Outside that scope. Governed by the app's own controls: no arithmetic, evidence on every statement, a run budget, evaluations, human approval. |

Two honest notes. The simulation is deterministic for a given seed, but it rests on return assumptions, so it is a model in that sense and belongs in the second tier. Whether a hand-set points table counts as a model is for the organisation's model risk team to decide. The sensible course is to register it at the lowest tier and move on.

### 6.2 How a predictive model is trained and served

The scorecard stands in for a model such as propensity to engage, next best action, attrition risk or an estimate of assets held elsewhere. All of this section is **proposed** except the tool shape, which is **built**.

```mermaid
flowchart LR
  classDef built fill:#d9f2e3,stroke:#1c7c45,color:#0b3d22
  classDef sim fill:#fff1cc,stroke:#a36b00,color:#4d3300
  classDef prop fill:#e6ecf7,stroke:#3b5b9a,color:#16264a,stroke-dasharray: 4 3

  subgraph DATA["Features and labels"]
    bf["Batch features from the lakehouse:<br/>24-month flows, tenure, holdings<br/>(proposed)"]:::prop
    sf["Stream features from Kafka:<br/>deposit in last 7 days, days to maturity<br/>(proposed)"]:::prop
    lab["Outcome labels from Full Book's outbox:<br/>approved, meeting held, assets moved<br/>(proposed)"]:::prop
    fs["Feature store:<br/>offline for training, online for serving<br/>(proposed)"]:::prop
  end

  subgraph BUILD["Build and approve"]
    train["Training with point-in-time correct data<br/>(proposed)"]:::prop
    reg["Model registry: version, data snapshot,<br/>validation report<br/>(proposed)"]:::prop
    mrm["Model risk review and sign-off<br/>(proposed)"]:::prop
  end

  subgraph RUN["Serve and watch"]
    champ["Champion: nightly batch scoring<br/>and an endpoint for event runs<br/>(proposed)"]:::prop
    chal["Challengers, scored in shadow<br/>(proposed)"]:::prop
    card["scorecard-v1: baseline and fallback<br/>(simulated stand-in today)"]:::sim
    tool["MCP tool scoring.score_household:<br/>score, reason codes, model version<br/>(built shape)"]:::built
    mon["Monitoring: drift, accuracy,<br/>fairness, service health<br/>(proposed)"]:::prop
  end

  ev["Evidence on the plan and in the audit trail<br/>(built)"]:::built

  bf --> fs
  sf --> fs
  lab --> fs
  fs -- "training set" --> train
  train --> reg
  reg --> mrm
  mrm -- "approved version" --> champ
  reg --> chal
  fs -- "features at scoring time" --> champ
  champ --> tool
  card -- "fallback if the model is down" --> tool
  tool --> ev
  champ -- "requests and predictions" --> mon
  chal -- "shadow predictions" --> mon
  lab -- "actuals" --> mon
  mon -- "drift or decay: retrain" --> train
  mon -- "promote or roll back, with approval" --> champ
```

The steps in words.

1. **Features come from two speeds.** Slow features (24-month flows, tenure, products held) are computed in batch from the lakehouse. Fast features (a deposit in the last seven days, days until a deposit matures) come from the stream. A feature store keeps one definition for both training and serving. Feast, the open-source example, describes an offline store for training and batch scoring, an online store that "powers low-latency feature serving", and "point-in-time correct feature sets to ensure no future data leaks into model training" (read on 15 Dec 2026). The five features the scorecard reads today are a small, honest version of this: one row for each household, written by the seeding step "the way a feature store would be filled by a nightly job".
2. **Labels come from Full Book itself.** The outbox says which plans were approved and which meetings happened. The ledger says whether assets moved. That closes the loop. One warning: only households that were planned get an outcome. Keep a small random slice of households in every run so the model can learn about the ones it would have skipped.
3. **A registry holds each version** with its training data snapshot and validation report. Model risk management signs off before deployment.
4. **Serving is batch first.** The nightly ranking is a batch scoring job that writes scores into the scoring read store. A real-time endpoint is needed only when an event wakes the agent for one household.
5. **The MCP tool returns evidence, not a bare number.** Score, band, reason codes with their contributions, model version. The tool shape is already this (**built**): `Score(household_id, score, band, reason_codes, model_version)`, with the ref `scoring:score:<household>`. **proposed** additions: a deployment id, the time the features were current, the time of scoring, and the version inside the ref.
6. **Monitoring** watches feature drift against the training data, accuracy once outcomes arrive (weeks later for this use case), and service health. It also checks that no protected attribute or close proxy drives the ranking.
7. **Champion and challenger.** Challengers score the same requests in shadow. Promotion is a controlled replace with approval. The transparent scorecard stays as a permanent benchmark and as the fallback when the model is down. When the fallback is used, the evidence says so.

Where each of the four model ideas sits:

| Model | What it would do | What still decides |
|---|---|---|
| Propensity to engage | Rank which households with no advisor to plan first. This is what the scorecard does today. | The policy rules. The score never changes a recommendation. |
| Next best action | Suggest which kind of recommendation to try first | `decide()`. A suggestion that breaks a rule is refused like any other proposal. |
| Attrition risk | Raise priority for a household that is moving money out | The advisor. It is a reason to look, shown with its reason codes. |
| Held-away estimate | Estimate assets at other firms. Today this is a plain sum of payments on record, and rule R9 caps a recommendation at that sum. | Keep the deterministic sum as the cap. A model's estimate may inform the advisor. It may not raise the cap. |

The score only ranks which households are planned first. It decides nothing about a customer. That keeps the model's use low-stakes and is worth saying to a model risk team early.

### 6.3 Where a model platform fits

Nothing in this repository calls a model platform. No platform account was used and nothing was run on one. This section is **proposed**.

A predictive model platform would cover the build and watch parts of section 6.2: registered model versions and deployments, reason codes on each score, challengers scored in shadow, monitoring for drift, accuracy and fairness, and the documentation a model risk review asks for.

Two ways to wire the scoring tool, both **proposed**:

1. **Keep the `scoring` server and have it call the deployment's prediction API.** The server maps the prediction and its explanations into the evidence envelope. This keeps the tool name, the ref format and the conformance test. This is the recommended way.
2. **Attach the platform's own MCP server in the tool catalogue**, where it offers one, at partner trust (section 7.3), with an adapter that turns its result into evidence. Fewer parts, but the tool surface is then the vendor's.

What a model platform is not in this design: it is not the Kafka platform, not the change data capture layer, not a system of record, and not the policy engine. The feature store is treated as the lakehouse's own or an open-source one. The fit is narrow: the platform governs the predictive model (registry, explanations, monitoring, challengers, documentation), and the agent uses that model's score as one more piece of evidence.

## 7. MCP on top of existing systems

### 7.1 The current protocol, in the parts that matter here

The current MCP specification is revision **2026-07-28**. It is the largest change since launch. Every point below was read on the specification site on 15 Dec 2026.

- **Stateless.** Protocol sessions and the start-up handshake are gone. Every request carries its protocol version and client capabilities in `_meta`. A server behind a load balancer needs no sticky sessions. The demo's servers run stateless over streamable HTTP (**built**). The installed MCP library (2.3.0) reports 2026-07-28 as its latest protocol version. That constant was read. The wire was not captured.
- **`server/discover`.** Every server must implement it to advertise versions, capabilities and identity.
- **Routing headers.** `Mcp-Method` and `Mcp-Name` are required on each HTTP request, so a gateway can route and apply policy without reading the body. A tool can also mark an argument to be copied into a header. The specification warns servers not to do that for personal data, because "header values are visible to network intermediaries". A household id is a pseudonym, but treat it with the same care.
- **Typed results.** A tool may declare an `outputSchema`. Then "Servers MUST provide structured results that conform to this schema" and clients should validate. This is the data contract at the tool boundary. The six servers publish output schemas, and a test compares them with the app's catalogue (**built**).
- **Tool lists may vary by caller.** The list "MAY vary by the authorization presented on the request", so a server can show each agent only its own tools. It must not vary by connection.
- **Annotations are not trusted.** "Clients MUST consider tool annotations to be untrusted unless they come from trusted servers." The app ignores them for enforcement. Its own catalogue says what a tool may change (**built**).
- **Authorization.** OAuth 2.1. The MCP server is a resource server and "MUST validate that access tokens were issued specifically for them as the intended audience". It "MUST NOT accept or transit any other tokens". So a facade never forwards the agent's token to the system behind it. It exchanges it or uses its own service identity.
- **Enterprise-Managed Authorization** is published as a stable extension. The organisation's identity provider decides which MCP servers a person or client may reach, in one place, and revokes in one place. The page lists Okta and Ping Identity among products that issue and accept the grant, and says FastMCP 4.0 and later accepts it as a beta feature. The demo's servers run on FastMCP 4, so this is a short step for a pilot. It is **proposed**.
- **Server duties.** Servers "MUST" validate inputs, implement access controls, rate limit and sanitize outputs. Clients "SHOULD" validate results before passing them to the model, set timeouts and log tool use. The executor validates, times out and logs every call (**built**). The servers do not rate limit (**proposed**).

### 7.2 Patterns for putting MCP in front of what an enterprise already has

| Pattern | How | Products that ship it | Use it for | Watch for |
|---|---|---|---|---|
| **Wrap an OpenAPI or gRPC service** | A gateway turns each API operation into an MCP tool | Azure API Management exposes "any REST API managed in API Management as an MCP server" (read on 15 Dec 2026, page dated 20 Oct 2026). Amazon Bedrock AgentCore Gateway "supports OpenAPI, Smithy, and Lambda as tool input types" and combines MCP targets into one virtual MCP server (read on 15 Dec 2026). | Reach. Getting an existing service in front of an agent in days. | Generated tools copy the API's shape. They are too fine-grained, return raw payloads and carry no evidence. Azure notes it supports MCP tools but not resources or prompts. |
| **A database through vetted queries** | Named, parameterised queries as tools. No free SQL. | Databricks Unity Catalog functions as MCP tools (Public Preview). Snowflake's managed server over semantic views. The six demo servers are this pattern (**built**). | Per-customer facts with a stable shape. | Free-form SQL breaks the evidence model and widens what the model can read. |
| **A vendor's own MCP server** | Attach the vendor's hosted server | Databricks, Snowflake, dbt and Confluent for their platforms (all read on 15 Dec 2026). LSEG for licensed market data, where its page says existing licences govern access (from a search summary, not verified against the page). | Data the organisation licenses, not owns. Platform features the organisation already pays for. | Entitlements and licence terms. The vendor can change tool descriptions. Results are outside text, not customer evidence. |
| **A mainframe through an integration layer** | Expose existing transactions as APIs, then as tools. Or replicate changes off the mainframe into a read store and serve that. | IBM z/OS Connect 3.0.98 and later can enable API operations as MCP tools with the feature `zosconnect:mcp-1.0` (from a search summary, not verified against the page). | Balances and postings that live in CICS or IMS programs. | The same search summary quoted IBM's release notes as saying security was not yet available for that feature and advising against production use. Confirm the current state before relying on it. Replication into a read store is the safer default: it keeps agent load off the mainframe. |
| **A stream as a table** | A topic is materialised and served over MCP | Confluent's Real-Time Context Engine (read on 15 Dec 2026) | Fresh state without building a read store by hand | Ties the read path to one vendor's serving layer. |

The rule that keeps these honest (**proposed**): **generated tools give reach, curated tools give evidence.** A tool is citable on a plan only if it returns the evidence envelope and passes the conformance test. A generated tool with no envelope can inform the advisor in Ask, marked as uncited. It can never support a recommendation.

What the repository can do today, exactly. A server can be given its own address in the `GATEWAY_URLS` setting, and only the tools written into the catalogue can be called, whatever else a server offers (**built**). The transport still expects the `{data, evidence}` shape and sends this app's caller token. A third-party server needs a small result adapter and real credentials for that server. Neither exists (**proposed**). So attaching an existing MCP server is half built, and the missing half is small and well defined.

### 7.3 Trust levels

| Level | What | Example | May return citable customer evidence | May receive customer identifiers | How it is admitted |
|---|---|---|---|---|---|
| 0 | Local tools inside the app | The planner's plan-building tools, the reads of the app's own stores, the two discovery tools | Not applicable | Yes | Code review. They pass through the same executor as every other tool (**built**, ADR 0007). |
| 1 | First-party domain servers | The six demo servers | Yes | Yes | Owned by the product team. Conformance test against the catalogue in the test suite (**built**). |
| 2 | Other teams' servers inside the organisation | A payments team's server | Only after the envelope conformance test passes | Yes, with a per-hop token | Listed in the organisation's private registry. Reviewed. Tool list pinned by hash. |
| 3 | Vendor or partner servers | Market data, a predictive platform | No, unless an adapter the organisation owns builds the evidence | Only under a data agreement | Pinned URL and tool list. Results labelled as outside content. |
| 4 | Open-world servers | Web search | Never | Never | Not attached to any agent that holds customer data and a write tool. None exists today, which is a strength. |

The demo has levels 0 and 1 only (**built**). A trust-level field on each tool's spec is **proposed**. The spec today records where a tool runs and what it may change, not who is trusted to run it.

### 7.4 A central gateway and registry, and why the app stays the control point

When many teams publish servers, an enterprise adds two shared parts (**proposed**).

- **A central MCP gateway.** One entry point. It checks who is calling, exchanges credentials for each backend, routes, rate-limits, logs and can apply tool-level policy. AgentCore Gateway describes this set, and adds search across tools so an agent can "use thousands of tools while minimizing prompt size". Azure API Management applies its policies to every tool of an MCP server. Databricks routes its `system.ai` servers through a gateway with grants and policies.
- **A private registry.** The catalogue of approved servers. The official MCP Registry is in preview and "does not support private servers". Its page says "we recommend that you host your own private MCP registry" and publishes an OpenAPI interface that private registries can implement. Azure API Center is one product sold for this.

Neither replaces the app's own tool catalogue and executor. The reason is context. A shared gateway knows the caller and the tool. Only the app knows the run: which household this run is for, which agent is acting, whether a person has approved, how many refusals have happened, what the run has already read. The controls that matter most use that context:

| Control | Enforced by the app's executor | Enforced by a central gateway | Enforced inside the domain server |
|---|---|---|---|
| Allow list per caller | Yes (**built**, rule R6). A tool that is not in the catalogue of 22 tools cannot be called. | Yes, coarsely, by client identity (**proposed**) | Optional, through a tool list that varies by caller (**proposed**) |
| This run may read only its own household | Yes (**built**, rule R12). The household is taken from the run, not from the model. | No. It does not know the run. | Yes, in a first form (**built**): the server refuses a household that is not the one the caller token names |
| Release needs a person's approval | Yes (**built**, rule R5 as a guard on the tool) | No | Yes (**built**): the drafts server checks the approval token itself |
| Evidence capture and the audit row | Yes (**built**) | Access log only (**proposed**) | A log line that names the caller of every call (**built**) |
| Timeouts, call budgets, kill switch | Yes (**built**: a timeout on every spec, the run budget in rule R10, the kill switch in rule R11). The budget is counted in one process. | Rate limits (**proposed**) | Rate limits (**proposed**) |
| Caller identity on the hop | Signs a one-minute token naming actor, run, household and tool (**built**, shared key, so **simulated** as an identity) | Validates and exchanges a real token (**proposed**) | Checks signature, expiry, tool, household and write rights (**built**). Audience-bound tokens from an identity provider are **proposed**. |
| Result fits the contract | Yes (**built**): every result is parsed into the tool's result model | Optional schema check (**proposed**) | Publishes the output schema (**built**) |

So the layers are: the executor decides in context, the gateway checks identity and volume, and the server protects its own data. Three checks, three owners. Today the first is real. The third is real in a first form: every server checks a shared-key caller token, and the drafts server also checks the approval token. The central gateway does not exist.

### 7.5 Discovery, including a "discovery" tool for the model

Discovery has two meanings. They need opposite answers.

- **Discovery for the build.** In the test suite, the app lists the tools of every server and compares the result with the catalogue: names, argument schemas with defaults and bounds, read-only hints and output schemas. A mismatch fails the build. This catches a server whose tool quietly changed. It is **built** (`backend/tests/test_tool_conformance.py`). **proposed**: run the same check at start-up, and pin a hash of each description, because a description is text the model will read.
- **Discovery for the model.** A "discovery" tool can be too wide. It is not, if it is narrow. With about twenty tools a model can read them all, so discovery adds little. It earns its place at hundreds of tools, which is what gateway products built it for. A narrow version is now **built** for the Ask agent only: `find_tools` and `describe_tool`. They list only read tools already inside the caller's scope. They give the same answer for a write tool, a tool outside the scope and a tool that does not exist. The planner has none, because its workflow is fixed. See [ADR 0009](../adr/0009-a-discovery-tool-scoped-to-read-tools.md).

The rule for both: **discovery can narrow, never widen.** A search returns only tools already in the calling agent's scope, and the scope is checked again on every call. Finding a server in a registry never admits it. A person adds it to the catalogue, with a trust level, and the conformance test must pass.

There is a data side to the same question. With the lakehouse in place, the Ask agent will want to discover what measures exist ("is there a metric for deposits maturing in 60 days?"). That is discovery over a governed semantic layer, not over raw tables, and the same rule applies: the agent may find only measures already granted to it. It is **proposed**.

## 8. Data governance

### 8.1 Personal data minimisation before the model call

This is not done. Today the planner's first message is the whole household picture: names, ages, occupations, accounts and transactions. On generated data that harms nobody. On real data it would not be acceptable. Everything below is **proposed** unless marked.

- **Classify every field in the tool's contract**: public, internal, confidential, restricted. The class travels with the output schema.
- **Split each tool result in two.** A model view and a screen view. The executor sends the model only what it needs to reason: pseudonymous ids such as `HH-0007`, amounts, dates, categories, flags. The advisor's screen shows the full evidence. Names, addresses, account numbers and tax ids do not go to the model. The spec already has a field that says what the model is sent back (the whole envelope or the data alone), so the seam exists (**built**). The split by field class does not.
- **Merge names in code after the model.** The plan document is rendered from a template. The model writes "the household". Code inserts the name. Titles and headline amounts are already built in code, not by the model (**built**).
- **Treat free text from records as both personal and untrusted.** Transaction descriptions and counterparty names can identify people and can carry injected instructions. Mask or generalise them for the model and label what remains as data, not instructions.
- **Minimise by scope.** An agent gets only the tools in its scope, and a run reads only its own household (**built**, rules R6 and R12).
- **Choose the model endpoint by residency and retention.** An in-region endpoint with no retention and no training on inputs, by contract. Or a model hosted inside the organisation's perimeter. The app creates the model through a provider-neutral factory (**built**), so this is a setting, not a rewrite.

### 8.2 Residency

- Keep every store in the customer's jurisdiction: read stores, Postgres, Kafka, the feature store, checkpoints, logs and traces.
- Keep model inference in the same jurisdiction.
- Deploy one cell per jurisdiction. Do not stretch one cluster across borders.
- Outbound events carry ids and hashes, not values, so a global monitoring tool can receive them without moving personal data.

All **proposed**. The demo runs on one laptop and the Terraform has never been applied.

### 8.3 Retention

Periods come from the organisation's records schedule and its regulators, not from this document. The design only has to make each one possible.

| Data | Keep for | Notes | Status |
|---|---|---|---|
| Audit trail, approvals, released documents | The records retention period | Records rules in regulated industries commonly accept either write-once storage or a system whose audit trail can recreate an original record. The insert-only table is the right shape. It still needs an archive copy outside the app. | Table **built**. Archive **proposed**. |
| Evidence registry | The same as the audit trail | It is the record of what the person saw. The source system will have moved on. | **built** in Postgres. Insert-only for the app's role. |
| Model conversations | The same as the audit trail, encrypted | Not recorded today. They contain customer data. | **proposed** |
| Checkpoints | Short: until the plan closes, plus a few days | Working state, not a record. LangGraph's contract for a checkpointer includes a method to "delete all checkpoints and writes for a thread". | Stored **built**. Clean-up **proposed**. |
| Kafka raw change topics | Days | Long enough to replay after an outage. Compacted topics keep the latest state. | **proposed** |
| Read stores | Not a record. Rebuildable. | Rebuilt from the feed. | **simulated** |
| Training sets and model versions | The life of the model plus the review period | Needed to reproduce a past score. | **proposed** |

Erasure requests meet immutable records here. Regulated records are usually exempt while the retention period runs. The organisation's data protection officer decides. Keeping personal values out of the audit payloads, and holding refs and hashes there instead, makes the question smaller.

### 8.4 Encryption

- In transit: TLS everywhere, mutual TLS between services. **proposed**. The demo uses plain HTTP inside Compose, and the servers publish no port on the host.
- At rest: managed keys on every store. **proposed**.
- In Kafka: field-level encryption for restricted fields, so a topic can be read by more consumers than may see the values. **proposed**.
- Checkpoints: LangGraph says checkpointers "can optionally encrypt all persisted state" with an `EncryptedSerializer`. The demo uses the default serializer, unencrypted. **proposed**.
- Signing: the approval token and the caller token each use a shared key. The public default keys are accepted only on a laptop (`ENVIRONMENT=dev`). Anywhere else the services refuse to start with them (**built**). An asymmetric key, with the private half held only by the approval endpoint, is the production answer. **proposed**.

### 8.5 Data contracts and schema change

There are three contract surfaces. Each needs an owner and a compatibility rule.

| Surface | Contract | Compatibility rule | Status |
|---|---|---|---|
| A feed into a read store | A data contract per feed: schema, quality rules, a service level for freshness, owner. The Open Data Contract Standard is one open format with sections for schema, data quality, service levels and team. | Checked on load. A failed check stops the load and keeps yesterday's cut. | **proposed** |
| A Kafka topic | A schema in the registry | `BACKWARD` at least, which is the registry default. `FULL_TRANSITIVE` for topics that are replayed for years. | **proposed** |
| An MCP tool | The input schema and the `outputSchema`, plus the evidence ref grammar | Add optional fields only. A breaking change is a new tool name. A ref never changes meaning. | **built**: every server publishes its output schemas, and the conformance test compares them with the catalogue. The shapes are still written once in each project, with a test between them. |

### 8.6 Reconciliation between read stores and systems of record

- **Control totals on every batch.** Row counts and sums per product, compared with the source's own totals for the same cut. A break stops the publish.
- **A watermark on every store.** `fed_through` says how far the store has caught up. It is exposed on the health endpoint and on evidence.
- **Lag alerts on every stream.** Consumer lag above the domain's budget raises an alert and, past a limit, makes the freshness rule refuse.
- **A daily cross-check for streamed stores.** The nightly batch total is compared with the streamed store's state at the same cut. Streams drift. Batch catches it.
- **Replay.** A streamed store can be rebuilt from Kafka or from a fresh snapshot.

These follow the accuracy and timeliness principles regulated industries already apply to risk data. All **proposed**. In the demo the generated transactions do not reconcile to the balances, and the gateways README says so. Each store does record the seed and the date it was built from, and is rebuilt if either changes (**built**). That is the smallest possible watermark.

### 8.7 What the checkpointer stores

The plan graph uses LangGraph's Postgres checkpointer (**built**).

- It saves the graph state at every step boundary. LangGraph documents a checkpoint as the state values, the next nodes, metadata and the tasks for the step. Writes from nodes that finished are stored separately, so a failed step does not repeat the successful ones.
- For Full Book the state is: run id, plan id, household id, the model provider, who started the run, the planner's brief (the household picture the gather step built: accounts, cash flow, the whole customer record, the score and the evidence), the unchecked plan until the check step has run, refusals, the advisor's decision and the outcome. Every value is plain JSON.
- So the checkpoint tables hold customer financial and personal data. They must be classified and protected like the read stores. Today they are not encrypted and are never cleaned up.
- The checkpoint is working state. It is not the audit record. The audit table is. Do not point an auditor at checkpoints.

Proposed changes: keep the state small by holding refs and ids instead of copies, turn on the encrypted serializer, and delete a thread when its plan closes and the retention margin has passed.

## 9. Real time against batch

| | Batch load (c) | Change events through Kafka (b) | Live facade (a) |
|---|---|---|---|
| **Freshness** | Up to a day | Seconds to minutes | Now |
| **Cost to build** | Low. One job per feed. | High. Connectors, a registry, topics, stream jobs, a store that applies events. | Low per call. High if the source needs new APIs. |
| **Cost to run** | Low. Runs off-peak. | Steady. A platform that is always on. | Paid by the source system, on every agent call. |
| **Complexity** | Low. A full cut is easy to reason about. | High. Ordering, duplicates, late events, schema change, replays. | Low in the facade. The complexity is the source's availability. |
| **Failure modes** | A job fails and the data is a day older. Loud and simple. | Silent lag. A stuck connector. A schema break. Drift from the source. | The source is down or slow, and so is the agent. Batch windows. Rate limits. |
| **Reconciliation** | Easy. Control totals per cut. | Harder. Needs watermarks and a daily cross-check. | None needed. Nothing is copied. |
| **History** | Natural. Keep each cut. | Natural. The log is the history. | None unless the facade records what it saw. |
| **Wakes the agent** | No. Only a schedule. | Yes | No |
| **Team skills** | SQL and scheduling. Every enterprise has them. | Streaming engineers and a platform team. Many enterprises have a central one. Few product teams do. | API integration |
| **Best for here** | Cash-flow history, shelf, valuations, assumptions, features, the nightly ranking | Balances, consent, customer record changes, wake and invalidate events, publishing the audit trail | The re-check at approval and release. The draft write. |

The honest reading: for a plan prepared overnight, batch is the right default and streaming is an upgrade with a price. Streaming pays for itself in two places only. One is the facts that must not be stale when something leaves the organisation (consent, balances). The other is the moments worth acting on the same day (a large deposit).

## 10. Phased recommendation

| | Demo (now) | Pilot (one team, one region) | Production |
|---|---|---|---|
| **Feeds** | A seeded generator fills five SQLite stores. The drafts store starts empty. **simulated** | Nightly batch loads from the warehouse or source extracts into per-domain read stores, with data contracts and control totals | Change events through Kafka for banking and profile. Batch for the rest. Daily cross-check. |
| **Freshness control** | One fixed as-of date. Every evidence item carries `as_of`. The policy runs again at approval on the records the servers hold, and refuses if a rule now fails. **built**, over **simulated** data | The same re-check, reading live from the systems of record for balance, consent, review date, risk tolerance and shelf. A freshness rule (R14) with a test. | The same, plus invalidate events that mark waiting plans |
| **Triggers** | The overnight job and a button. A run budget and a kill switch. **built** | The overnight job, plus the daily maturity and review-date sweep, as run requests through a queue with a unique key | Wake events from the stream. One event intake. Debounce, dead-letter topic. |
| **Audit out** | Insert-only table in Postgres. Trace spans exported when an endpoint is set. **built** | Capture changes from the audit table into the warehouse and security monitoring | An outbox with public event contracts. Archive copy. Outcome labels to model monitoring. |
| **Deterministic models** | Rules, cash flow, projection and scorecard in code. Rule versions on every decision. **built** | Engine and assumptions versions on every evidence item. Engine registered with model risk management. | The same, with the engine as its own governed service |
| **Predictive model** | `scorecard-v1`. **simulated** | The scorecard, or a first propensity model, batch-scored nightly. Outcomes collected from day one. | Feature store, registry, deployed endpoint behind the same MCP tool, drift and accuracy monitoring, champion and challenger, scorecard as fallback |
| **MCP** | Six first-party servers with published output schemas. One catalogue of 22 tools and one executor. A shared-key caller token on every call. A conformance test in the test suite. A scoped discovery tool for Ask. **built** | A real identity for each agent on the hop, checked in each server. Start-up conformance check. A result adapter for servers the team did not write. Trust level in the catalogue. | A central gateway and private registry. Identity-provider-managed access. Vendor servers at partner trust. Lakehouse semantic layer for whole-book Ask. |
| **Governance of data** | Generated data only. No personal data handling. | Field classes, the model view and screen view split, encrypted checkpoints with clean-up, in-region model endpoint | Regional cells, field-level encryption in Kafka, retention by records schedule, reconciliation reporting |

What to do first in a pilot, in order: point the approval re-check at live sources, the nightly load with control totals, the freshness rule, and collecting outcomes. None of the four needs Kafka.

## 11. What this document does not establish

- Nothing proposed here has been built or run. The demo has no Kafka, change data capture, schema registry, stream processing, feature store, model registry, lakehouse, central gateway or private registry.
- No real enterprise system was examined. Owners and source systems in section 2 are typical, not confirmed.
- The approval re-check is real code with tests, but in the demo it re-reads the same seeded stores. It has never read a live system of record.
- The model platform in section 6.3 is a role in the design, not a product that was tried. No platform account was used and nothing was called.
- Two vendor facts come from search summaries of the vendors' own pages, not from the pages themselves: IBM z/OS Connect and LSEG. They are marked in the sources.
- Retention periods and residency rules are named as examples of the kind of rule that applies. They are not legal advice and were not checked for any one jurisdiction.
- The freshness budgets in section 4.2 are a starting proposal. The organisation's compliance and product owners set the real ones.
- The status marks match the code as it stood on 15 Dec 2026. They were checked against the code and the test names. The test suite was not run for this check.

## 12. Sources

Read on 15 Dec 2026:

- MCP specification, revision 2026-07-28: https://modelcontextprotocol.io/specification/latest
- MCP changelog for 2026-07-28 (stateless core, `server/discover`, routing headers, cache hints, trace context): https://modelcontextprotocol.io/specification/2026-07-28/changelog
- MCP authorization (audience validation, no token passthrough): https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
- MCP tools (annotations untrusted, output schema, tool lists by authorization, server and client duties): https://modelcontextprotocol.io/specification/2026-07-28/server/tools
- MCP Enterprise-Managed Authorization extension: https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization
- The MCP Registry (preview, no private servers, private registries recommended): https://modelcontextprotocol.io/registry/about
- Amazon Bedrock AgentCore Gateway: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway.html and its supported targets: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-supported-targets.html
- Azure API Management, MCP servers overview (page dated 20 Oct 2026): https://learn.microsoft.com/en-us/azure/api-management/mcp-server-overview
- Databricks managed MCP servers: https://docs.databricks.com/aws/en/generative-ai/mcp/managed-mcp
- Snowflake-managed MCP server: https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp and its general availability note: https://docs.snowflake.com/release-notes/2025/other/2025-11-04-cortex-agents-mcp
- dbt MCP server: https://docs.getdbt.com/docs/dbt-ai/about-mcp
- Confluent Real-Time Context Engine: https://docs.confluent.io/cloud/current/ai/real-time-context-engine/overview.html
- Confluent Schema Registry, schema evolution and compatibility: https://docs.confluent.io/platform/current/schema-registry/fundamentals/schema-evolution.html
- Debezium 3.7 outbox event router: https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html
- Apache Kafka 4.4 design (delivery semantics, ordering, compaction): https://kafka.apache.org/44/design/design/
- Feast feature store: https://docs.feast.dev/
- OpenLineage: https://openlineage.io/docs/
- Open Data Contract Standard: https://bitol-io.github.io/open-data-contract-standard/latest/
- LangGraph checkpointers: https://docs.langchain.com/oss/python/langgraph/checkpointers

Known only from a search summary of the page, not verified against the page itself:

- IBM z/OS Connect and MCP (community post): https://community.ibm.com/community/user/blogs/andrew-smithson/2025/11/13/supercharge-your-ai-agent-with-live-mainframe-data
- IBM z/OS Connect 3.0 release notes (the security caveat on the MCP feature): https://www.ibm.com/support/knowledgecenter/en/SS4SVW_3.0.0/overview/release_notes.html
- LSEG MCP server: https://www.lseg.com/en/solutions/ai-finance-solutions/lseg-mcp

Inside this repository:

- `docs/architecture/architecture.md` (the software as built) and ADRs 7 to 10
- `docs/architecture/contracts.md` (tools, evidence refs, rules, audit kinds, the six fixed households)
- `gateways/README.md` ("What is simulated") and `backend/fullbook/tools/README.md` (the path of one tool call)
