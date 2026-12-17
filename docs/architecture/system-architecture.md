# Full Book: system architecture

Status: written on 15 Dec 2026 as a design. It describes the logical system: who uses it, which services exist, who trusts whom, and how identity, data and evidence move. The physical side (clusters, zones, sizing, cost, phases) is in [deployment-architecture.md](deployment-architecture.md).

Nothing in this document was deployed or load tested. The repository today is three long-running containers and a one-shot migration job on one laptop. Every element below carries one of three labels.

| Label | Meaning |
|---|---|
| **built** | Code in this repository that runs and has tests |
| **simulated** | Something stands in for the real thing: seeded users, generated data, a scripted model, a make command in place of a scheduler |
| **proposed** | Design only. Code that is written and has never run for real, such as the Terraform, is proposed too |

The labels were reconciled with the code on 15 Dec 2026. What is built is recorded in [architecture.md](architecture.md) and [contracts.md](contracts.md). Check the code if in doubt.

Data feeds, freshness, events and the predictive model are covered in depth in [data-architecture.md](data-architecture.md). This document only places them. [architecture.md](architecture.md) describes what is built. This document describes the target. Where the two disagree about what is built, architecture.md is right.

## 1. Three things that were all called "gateway"

In the code one word, "gateway", names more than one thing. The Compose service that holds the six MCP servers is called `gateways`, and the code calls each server a gateway. This document uses three names, and the other documents follow it where they describe the target.

| Name here | What it is | Where it is today |
|---|---|---|
| **Tooling layer** | The one door every tool call goes through inside the agent process. It checks scope and policy, records evidence, writes the audit rows | `backend/fullbook/tools` (class `ToolExecutor`, and the catalogue of every tool). built |
| **MCP gateway** | A shared network service in front of all MCP servers. It checks who is calling, filters tools, limits rate and records traffic | Does not exist. proposed |
| **Domain MCP servers** | One MCP server for each business domain. Each one sits on top of a system of record and returns data with evidence | `gateways/` (six FastMCP servers in one service, over generated data). built, data simulated |

## 2. System context

The diagram shows people, channels, the app's services, the tooling layer, the MCP servers, the systems of record, the model, and the organisation's shared services. Each box is a trust zone. A call that crosses a box edge must prove who is calling.

```mermaid
flowchart TB
  classDef built fill:#e6f4ea,stroke:#2e7d32,color:#111
  classDef simulated fill:#fff4d6,stroke:#b26a00,color:#111,stroke-dasharray:5 3
  classDef proposed fill:#e8ecf8,stroke:#3949ab,color:#111,stroke-dasharray:2 3

  subgraph z0["Zone 0. People on managed devices"]
    adv["Advisor<br/>reviews, edits, approves<br/>simulated"]
    sup["Supervisor<br/>signs off full review<br/>simulated"]
    comp["Compliance reviewer<br/>reads audit and controls<br/>proposed"]
    plat["Platform engineer<br/>deploys, operates, stops agents<br/>proposed"]
  end

  subgraph z1["Zone 1. Channels"]
    web["Web app, React<br/>built"]
    cdn["Content network and web firewall<br/>proposed"]
    opsui["Operations and audit views<br/>audit screen built, rest proposed"]
  end

  subgraph z2["Zone 2. Full Book app"]
    api["API service<br/>built, one process today"]
    appr["Approval service<br/>signs approvals<br/>built as a module"]
    sched["Scheduler and event intake<br/>simulated by a make command"]
    queue[("Run queue<br/>proposed")]
  end

  subgraph z3["Zone 3. Agents"]
    work["Agent workers<br/>plan, ask and insight graphs<br/>built, inside the API process today"]
    tool["Tooling layer<br/>scope, policy, evidence, audit<br/>built, in process"]
    pol["Policy function<br/>rules in code<br/>built"]
  end

  subgraph z4["Zone 4. Tools"]
    mgw["MCP gateway<br/>caller check, scopes, limits<br/>proposed"]
    srv["Six domain MCP servers<br/>banking, profile, planning,<br/>products, scoring, drafts<br/>built in one service"]
  end

  subgraph z5["Zone 5. Systems of record"]
    sor["Accounts ledger, customer records,<br/>planning engine, product shelf,<br/>document system, model serving<br/>simulated by generated data"]
  end

  subgraph z6["Zone 6. Shared platform services"]
    idp["Sign-on and token service<br/>proposed"]
    sec["Secrets and keys<br/>proposed"]
    mon["Monitoring<br/>proposed"]
    bus["Event backbone, Kafka<br/>proposed"]
    dwh["Warehouse and feature tables<br/>proposed"]
    worm["Write-once audit archive<br/>proposed"]
    mgate["Model gateway<br/>proposed"]
  end

  subgraph z7["Zone 7. Outside the organisation"]
    prov["Model provider<br/>built through a factory,<br/>scripted model by default"]
  end

  pg[("Postgres<br/>runs, plans, checkpoints, audit<br/>built")]

  adv --> web
  sup --> web
  comp --> opsui
  plat --> opsui
  web --> cdn --> api
  opsui --> api
  api --> appr
  api --> queue
  sched --> queue
  bus --> sched
  queue --> work
  work --> tool
  tool --> pol
  tool --> mgw --> srv --> sor
  work --> mgate --> prov
  api --> pg
  work --> pg
  appr --> pg
  pg --> worm
  pg --> bus
  sor --> bus --> dwh --> srv
  idp -. "tokens" .-> api
  idp -. "tokens" .-> tool
  idp -. "tokens" .-> mgw
  sec -. "keys" .-> appr
  work -. "traces and metrics" .-> mon

  class web,api,appr,work,tool,pol,srv,pg,prov built
  class adv,sup,sched,sor simulated
  class comp,plat,cdn,opsui,queue,mgw,idp,sec,mon,bus,dwh,worm,mgate proposed
```

Two paths are shorter today than the diagram shows. The tooling layer calls the servers directly, with a signed caller token on each call, because there is no MCP gateway. The app calls the model provider with its own key, because there is no model gateway. A local trace viewer can be started with one command. The organisation's monitoring is proposed.

## 3. People and channels

| Person | What they do | Channel | Status |
|---|---|---|---|
| Advisor | Opens the morning queue. Reads each plan with its evidence. Edits, approves or rejects. Asks questions | Web app | simulated. One seeded user. The current user is a request header |
| Supervisor | Second sign-off on the full-review lane. Sees team review times and approval rates | Web app, same screens with a supervisor view | simulated. One seeded user. Rule R8 checks the role at approval: a plan in full review needs the supervisor (built). The identity behind the role is still a header |
| Compliance reviewer | Reads the audit trail, the rule book and its versions, and the controls screen. Exports records. Cannot change anything | Audit and controls views, read only. Scheduled exports from the audit archive | Audit and controls screens built. The role is proposed |
| Platform engineer | Deploys, watches cost and health, changes limits, uses the kill switch | Operations views, the release pipeline, the monitoring system | proposed |
| Customer | Receives nothing from the agent. An advisor sends the released plan through the organisation's own outreach system | None | Out of scope by design. No tool can send to a customer |

Two channels are not people. The scheduler starts the overnight job. The event intake turns business events (a large deposit lands, a deposit is about to mature, a customer record is refreshed) into plan runs. Both are simulated today by `make overnight` and by a seeded run at start.

## 4. Services and what each one owns

Today the API service, the approval logic, the agent workers, the tooling layer and the policy function are one Python process. The target splits them by what they are allowed to hold.

| Service | Job | Credentials it may hold | Today |
|---|---|---|---|
| Web app | Screens. Talks only to the API | None. A session cookie that script cannot read | built |
| API service | Sign-on session, typed endpoints, the event stream, screen reads on behalf of the signed-in person. Puts work on the queue. Runs no model call | Its own service identity. Read scopes on behalf of the person | built, and also runs the agents today |
| Approval service | The only place that records an approval and signs the approval token | The private half of the approval signing key | built as a module inside the app. The key is one shared secret today |
| Scheduler and event intake | Decide what to plan and when. Put jobs on the queue. Run no agent | Its own identity. Insert on the queue only | simulated |
| Run queue | Holds jobs until a worker takes one. One job per run at a time | None | proposed. Today a run is a background task in the API process |
| Agent workers | Run the three graphs. Pause at the approval step. Resume on a decision | Agent identities. A key for the model gateway, not for the provider | built, inside the API process |
| Tooling layer | The one door for tool calls: scope, policy, budgets, evidence, audit | It asks the token service for a token for each run and audience | built as a library. It signs a one-minute caller token for each tool call with a shared key. No token service today |
| Policy function | `decide()`. Plain code. Reads records itself as `system:policy`. Never trusts a number from the model | Read scopes only | built |
| Migration job | Creates and changes tables. Runs before a release and exits | The owner role. Nothing else holds it | built as a one-shot Compose job and as a Terraform task definition |
| Model gateway | One internal address for every model. Keys, limits, fallback, logging rules | Provider keys | proposed. Today the app holds the provider key |
| MCP gateway | Front door for every MCP server. Checks the token and audience, filters the tool list, limits rate | Its own identity. No business data | proposed |
| Domain MCP servers | Typed tools over one system of record each. Return `{data, evidence}`. Check the caller a second time | Each holds only the credentials for its own system | built in one service. Each server checks a caller token signed with a shared key. That proves the app signed the call, not which agent made it |
| Audit trail and archive | Insert-only table, then a write-once copy outside the app's reach | The exporter can read the table and write the archive. Nothing can delete | Table built. Archive proposed |

Two rules shape the split.

1. **No single service can both decide and release.** The worker can ask for a release. Only the approval service can sign one. Only the drafts server can perform one, and it checks the signature itself.
2. **The agent zone holds customer data and has no open door.** A worker reads private records. So it gets no web access, no free-form SQL and no outbound channel other than the model gateway and the MCP gateway. This keeps the agent out of the dangerous mix of private data, untrusted content and a way to send data out.

## 5. Trust boundaries

| Boundary | What crosses | How the caller is proven | What is enforced there | Today |
|---|---|---|---|---|
| Person to API | Requests from the browser | Single sign-on with the organisation's identity provider. Session cookie | Role and book entitlement on every endpoint | simulated. A header names the user |
| API to queue to worker | A job with the run, the trigger and the requesting person | Database role with insert only (API) and claim only (worker) | A worker cannot invent a job for a person. The job row carries who asked | proposed |
| Worker to tooling layer | A tool call from a graph node or from the model | In process. Each agent gets a handle bound to its own name | Scope, household binding, policy, budgets, audit | built. Each caller holds a handle made once with its own name. That is structure inside one process, not an identity a server can verify |
| Tooling layer to MCP gateway | MCP over HTTPS | A short-lived token: who the person is, which agent acts, which audience | Token and audience check, tool filter, rate limit | proposed. Today the call is plain HTTP inside Compose, straight to the servers, with a shared-key caller token |
| MCP gateway to domain server | MCP over mutual TLS | Workload identity plus a token for that server only | The server checks scope and resource again. It trusts no one upstream | proposed. A first form is built: each server checks the shared-key caller token (signature, expiry, tool, household, and that only the release code writes) |
| Domain server to system of record | The system's own API or SQL | The server's own service account. Read only, except drafts | Least privilege at the source | simulated. Local files |
| Worker to model gateway | Prompts and replies | Workload identity and a virtual key for each agent | Model allow list, spend and rate limits, logging rules | proposed |
| Model gateway to provider | Prompts and replies | Provider key or cloud role over a private endpoint | Region pinning. No training on the organisation's data by contract | built without the gateway |
| Approval service to drafts server | A signed approval token, carried by the worker | Signature checked with the public key | Plan id, version, content hash, approver, expiry | built with a shared secret and no content hash. Asymmetric key and content hash proposed |
| App to audit archive | Audit rows, one way | Exporter identity with write only | Write-once storage in an account the app team cannot administer | proposed |

## 6. The tooling layer: a library now, a service when a trigger is met

The question is where policy and tool control should live: inside the agent process as a library, or in a separate policy and tool gateway service.

**Decision.** Keep the tooling layer as an in-process library through the pilot. From the pilot, every domain server checks the caller's token itself. Put the MCP gateway in front when the servers are deployed by more than one team, or sooner if the organisation already runs one. Move the tooling layer into its own service only when one of the triggers below is met. A first form of the server check is built today: each server checks a caller token that the app signs with a shared key.

Reasons:

- The rules that matter need run state. "Two refusals means full review" and "this ref was read in this run" are facts about one run. They are cheap in process and awkward over a network.
- A library is one hop less on every tool call. A plan records about 26 tool calls before it waits for the advisor. About 15 of them reach an MCP server and about 11 are local plan-building tools (measured on the 12 seeded plans).
- The risk a library cannot cover is a compromised or buggy worker. The check inside each server covers that from the pilot. The MCP gateway adds a shared check of identity and volume in production. That gives three checks with three owners: the tooling layer decides with the run's context, the gateway checks who is calling and how often, and each server protects its own data.

Move the tooling layer into a **tool and policy service** when any of these is true:

| Trigger | Why it forces the move |
|---|---|
| The agents run on a managed agent platform | The platform runs the agent loop. A library inside our worker is no longer in the path. The tooling layer must be reachable by URL |
| A second team or a second language calls the same tools | A Python library cannot be shared. Copies drift |
| The risk function wants to own and release the rule book on its own schedule | Policy must deploy without an agent release |
| More than about three agent applications share the servers | One place for budgets, kill switch and audit beats three copies |

When it moves, it speaks MCP on both sides. Agents see one MCP address. Behind it sits the same `decide()`, the same catalogue, the same evidence registry and the same audit writer. Nothing in the rules or the servers changes. That is the seam that makes a managed platform possible (section 15). The import contracts in CI already keep the tools and governance packages free of any import from the agents or the API, so the code can be lifted out as it stands.

## 7. Domain MCP servers on top of existing systems

The six servers in this repository sit on generated data. In an enterprise each one sits on a system that already exists and is owned by another team. The design treats each server as a product of that team.

| Server | System of record behind it | How it is fed (detail in [data-architecture.md](data-architecture.md), section 4.3) | Write tools | Typical owner | Today |
|---|---|---|---|---|---|
| Banking | The accounts ledger and the transaction store | The server's own read store. A nightly load in the pilot. Change events from Kafka in production. One live balance read at approval | None | The team that owns the ledger | built over generated data |
| Profile | Customer records: identity verification, risk tolerance, consent, goals | The server's own read store, nightly then by change events. Consent, review date and risk tolerance are read live at approval and release | None | Customer data team | built over generated data |
| Planning | The planning engine. Deterministic arithmetic. The model does no sums | The engine looks up its own inputs by household id. Assumptions are versioned reference data | None | Planning team | built |
| Products | The approved shelf and disclosures | Published when the shelf changes, with a version | None | Product governance | built over generated data |
| Scoring | The organisation's deployed propensity model | Scored in batch each night. In production a deployed model sits behind the same tool | None | Data science and model risk | simulated. A transparent scorecard stands in for a deployed model |
| Drafts | The document and outreach system | A thin live facade, because it writes | Create a draft. Release with a signed approval only | Advisor desktop team | built over a local store |

### The contract a server must meet

| # | Rule | Today |
|---|---|---|
| 1 | Streamable HTTP, stateless. This matches the current MCP revision (2026-07-28), which removed sessions and the start-up handshake | built. The six servers run stateless. Which protocol revisions the installed FastMCP answers was not tested |
| 2 | Every tool returns `{data, evidence}`. Each evidence item has a stable ref that a plan can cite | built |
| 3 | Every tool publishes an input schema and an output schema | built |
| 4 | Writes take an idempotency key. The same key never creates a second record | built for the two draft tools. A repeated release returns the same result |
| 5 | The server checks the caller's token itself: audience, scope and, where a household is named, the caller's right to that household | built in a first form with a shared-key token: tool, household, and who may write. Real tokens with an audience are proposed |
| 6 | A conformance test in the release pipeline compares what the server serves with the catalogue the agents were approved against | built: names, argument schemas, read-only hints and output schemas, against the six real servers |

### Putting a server on an existing system

The data document compares the feed patterns (a live facade, a read store fed by change events, a read store loaded in batch, and the warehouse for whole-book questions) and the ways to wrap what an enterprise already has (an existing API, vetted queries on a database, a mainframe through an integration layer, a vendor's own server). It also defines trust levels. See [data-architecture.md](data-architecture.md), sections 4 and 7. Four points matter for the system design.

- **The agent never calls a system of record.** It calls a domain server. The server owns its read store or its facade. A feed can change without the agent changing.
- **Each server is deployed and released by the team that owns the system behind it.** The contract above and the conformance test are what the teams share.
- **The catalogue is the allow list, not the server.** Only a tool written into the catalogue can be called, whatever else a server offers. A tool a server adds is not callable until someone writes its spec and names it in a scope. built.
- **A server the team did not write needs an adapter.** It is attached with an adapter that maps its result into `{data, evidence}` and creates the evidence refs, and with a trust level. Content from an open-world server is marked untrusted, can never be cited as customer evidence, and is never given to an agent that also holds customer data and a write tool. The transport today can give each gateway its own address (`GATEWAY_URLS`). It still expects one result shape and sends this app's own caller token, so the adapter is proposed.

### Discovery, including a discovery tool for the model

A "discovery" tool, one that lets a model find tools, can be too wide. It is not, if it is narrow. Discovery happens at three levels, and only one of them faces the model.

| Level | What it does | Status |
|---|---|---|
| Build time | The conformance test asks the real servers what they serve and compares it with the pinned catalogue. A changed tool description is a reviewed change, because a description is text the model will read | built |
| The model | `find_tools` and `describe_tool`, two local read tools for the Ask agent only. They list only read tools inside the caller's own scope. A write tool, a tool outside the scope and a tool that does not exist get the same answer. Finding a tool grants nothing: the executor checks the scope on every call. The planner has no discovery, because its workflow is fixed. See [ADR 0009](../adr/0009-a-discovery-tool-scoped-to-read-tools.md) | built. A word match, not a semantic search. Seen with the scripted model only |
| The MCP gateway | The gateway offers each caller only the tools its token allows. A tool the caller may not use is not listed. The current MCP revision makes `server/discover` mandatory, asks for tool lists in a stable order, and makes list results cacheable with a time to live | proposed |

At a few hundred tools the word match needs replacing with a search index over the same catalogue. The rule does not change: whatever the model finds must come from the approved, pinned catalogue, never from a server's own list at run time.

## 8. Data, events and the deterministic models

[data-architecture.md](data-architecture.md) is the full treatment. This section only says where each part sits in the system.

- **Three speeds.** Batch by default. Events where a stale fact could hurt a customer or the organisation. A live read only at the moment a person commits, which is approval and release.
- **Systems of record stay where they are.** Each domain server keeps its own read store or facade. The Full Book database holds plans, approvals, evidence snapshots, checkpoints and audit rows. It holds no copy of customer master data.
- **Kafka is the event backbone, in two directions.** Inbound, change events keep the read stores current and wake the event intake ("a deposit of this size landed"). Outbound, Full Book publishes plan, approval and audit events through an outbox for the warehouse and for monitoring. Kafka is not the work queue. That decision is in the deployment document.
- **The warehouse is where whole-book work happens.** Batch jobs compute scores and signals for every household. The overnight scheduler reads the result and queues only the households worth planning.
- **Deterministic models sit behind tools.** The planning engine and the scoring model are plain code or a deployed predictive model. The agent calls them. It never does their job. Each returns evidence with the model version, so a plan can say which model produced a number.
- **Every fact reaches the agent through an MCP tool.** Whatever the feed, the agent sees the same tool and the same evidence shape.

At a million households the insight scan cannot stay a loop of tool calls. On the seeded book it made 161 tool calls and 56 model calls to write 56 cards, about three tool calls and one model call for each household. That work moves into the warehouse as a batch job, and the agent is kept for the plan.

## 9. Identity end to end

Three identities belong on every tool call record: the person, the agent, and the approver if there is one. The bar: every agent has its own identity and its own permissions, and does not borrow a person's credentials.

### Who is who

| Identity | How it is established in the target | Used for | Today |
|---|---|---|---|
| Person (advisor, supervisor, compliance, engineer) | Single sign-on with the organisation's identity provider, OpenID Connect, authorization code with PKCE. The API keeps the tokens. The browser gets a cookie | Every screen and every approval | simulated. Two seeded users, named by the `X-User` header. One function, `current_user`, is the only place a request becomes a person. Everything behind it uses that person: rule R8, the approval record, both tokens, and `user_id` on audit rows |
| Service (API, worker, gateway, each server) | Workload identity from the platform. Short-lived certificates, rotated without people. No shared passwords between services | Mutual TLS between services. Database and secret access | proposed. Today two database roles and three shared secrets |
| Agent (`agent:planner`, `agent:checker`, `agent:ask`, `agent:insight`, `system:policy`, `system:release`) | Each is a registered client at the token service, with a version | Scopes for each tool. The audit trail | simulated. Names in a scope table in one process. A model cannot choose its own name. The servers cannot tell one agent from another |

### What is built today, and what it maps to

The caller token that the tooling layer signs for every call already has the shape of the target token. A shared key stands in for real identity.

| In today's caller token | In the target token | Gap |
|---|---|---|
| `user_id` | `sub`, the person | The value comes from a header that nothing proves |
| `actor` | `act.sub`, the agent | The app asserts it. One key signs for every agent |
| `tool` | `scope`, one tool or a small set | None in shape |
| `household_id` | A claim the server checks against the arguments | None in shape |
| `run_id` | A claim that joins the token to the audit trail | None in shape |
| `exp`, 60 seconds | `exp`, five minutes or less | None |
| No audience. Every server accepts the same token | `aud`, one server | A token for one server would pass on another. The tool name in the token limits the damage |
| HMAC with a shared key | A signature from the token service, checked with its public keys | Anyone who holds the key can sign as anyone |
| Sent in the MCP request's `_meta` block | Sent in the `Authorization` header, as the MCP specification requires | A standard MCP gateway would not look in `_meta` |

### How both identities reach a tool call

```mermaid
sequenceDiagram
  autonumber
  participant P as Person
  participant API as API service
  participant TS as Token service
  participant W as Worker and tooling layer
  participant G as MCP gateway
  participant S as Domain MCP server
  participant R as Read store or system of record

  P->>API: Sign on through the identity provider
  API->>TS: Ask for a run grant. It names the person, the run and the agents that may act
  API->>W: Job carries the run grant, never the session token
  W->>TS: Token exchange. Subject is the run grant. Actor is the agent. Audience is the gateway
  TS-->>W: Token with sub, act, aud, scope, run id. Five minutes
  W->>G: MCP tools/call with the token and trace context
  G->>G: Check signature, audience, scope. Filter and limit
  G->>TS: Exchange again for the server's audience
  G->>S: MCP tools/call with the new token
  S->>S: Check audience, scope and the right to this household
  S->>R: Read with the server's own service account
  R-->>S: Records
  S-->>W: Data and evidence, through the gateway
```

Every step in this diagram is proposed. Today the person is a header and the agent is a name in a scope table inside one process. The servers accept only a call that carries a caller token signed by the app with a shared key. The token names the actor, the run, the household, the person and the tool. Nothing outside the app proves those names.

The run grant is a short-lived signed statement from the token service. It lets a worker act for a person without ever holding that person's session. Token exchange has a claim for exactly this (`may_act`): it names who is allowed to become the actor. In the pilot the gateway steps drop out and the worker asks for a token for each server's audience directly.

Three cases:

| Case | Subject of the token | Actor | Note |
|---|---|---|---|
| Advisor asks a question or starts one plan | The advisor | `agent:ask` or `agent:planner` | Delegation, not impersonation. The token says who acts for whom |
| Overnight job, nobody present | The agent itself, with a claim naming the book it may plan | None | Client credentials. The agent may read only households with no advisor in that book |
| Release after approval | The approver | `system:release` | The call also carries the signed approval token. The drafts server checks both |

### What the MCP specification says about authorization today

Read on 15 Dec 2026 from the current revision, 2026-07-28.

- Authorization is optional. HTTP transports should follow the specification. Local stdio servers should take credentials from the environment.
- A protected MCP server is an OAuth 2.1 resource server. The client is an OAuth 2.1 client. The token travels in the `Authorization` header on every request.
- Servers must publish Protected Resource Metadata (RFC 9728). Clients must use it to find the authorization server.
- Clients must send the `resource` parameter (RFC 8707) naming the server. Servers must check that a token was issued for them.
- A server must not accept or pass on a token meant for something else. If the server calls an upstream API, that call uses a separate token issued for that API. The security page says the server "MUST NOT pass through the token it received from the MCP client".
- Client ID Metadata Documents are the preferred way to register a client. Dynamic client registration is deprecated in this revision and kept for older authorization servers.
- Two authorization extensions are stable. **Enterprise-Managed Authorization** lets the company identity provider decide which MCP servers a person may reach. The client exchanges the person's sign-on for an identity assertion grant (ID-JAG) using token exchange (RFC 8693), then swaps that at the server's authorization server for an access token. **OAuth Client Credentials** covers a client acting for itself. Two more, DPoP and Workload Identity Federation, are experimental.
- The revision also defines how trace context travels in a request's `_meta` field (`traceparent`, `tracestate`, `baggage`).

The extension page lists FastMCP 4.0 and later as a server framework that accepts ID-JAGs, in beta. The servers in this repository run FastMCP 4.2. That path was not tried.

What the specification does not define, and where this design fills in:

| Gap | What the design uses | Maturity |
|---|---|---|
| A token that names both the person and the agent | The `act` claim from OAuth token exchange, RFC 8693 | A published standard |
| Carrying that context from the gateway to each server | A second token exchange for each server's audience | A published standard. Costs one call, cached until the token expires |
| The same, without a call for each hop | Transaction tokens | An IETF working group draft (revision 11, 30 July 2026). Not yet sent to the IESG. Watch, do not depend on it |
| The identity assertion grant behind enterprise-managed authorization | Supported by several identity products. The extension page lists a dozen, each on its own draft revision | An IETF draft. Check the revision each product targets |

## 10. State: what is stored where

| Store | Holds | Writer | Kept for | Today |
|---|---|---|---|---|
| Runs, plans, approvals, insights | The work product and its status | API and workers | Life of the customer relationship, by the organisation's records policy | built, Postgres |
| Run queue | Jobs waiting, running, done or dead | API, scheduler, workers | Days | proposed |
| Checkpoints | LangGraph state for each run, keyed by run id | Workers | Until the plan is closed, then pruned | built, Postgres. Used for the approval pause only |
| Evidence registry | Every fact a tool returned in a run | Tooling layer | As long as the plan | built. Insert-only for the app role |
| Audit trail | One insert-only row for each step | Tooling layer, graphs, API | By the records policy | built. No hash chain yet |
| Audit archive | A write-once copy of the ledger with chain hashes | Exporter | By the records policy. Cannot be shortened | proposed |
| Prompt and reply store | What was sent to and returned by the model, for replay | Model gateway | By the records policy. Encrypted. Reads are logged | proposed. Not recorded today |
| Run budget counters | Tool call attempts and model calls used by each run, for each household. A refused or invalid tool call counts | Tooling layer | Life of the run | built in memory, in one process. A shared store is proposed |
| Domain data | Customer and product records | The systems of record | Theirs | simulated |
| Draft store | Drafts and their release state | Drafts server | Theirs | built as a local SQLite file in the servers' container |
| Telemetry | Traces, metrics, logs. Sampled. No prompt text by default | Every service | Weeks | Traces built in the app: spans for runs, graph nodes, tool calls and model calls, exported when an endpoint is set (`make traces`). Metrics, logs, sampling and traces from the other services are proposed |

The audit trail is the legal record. Telemetry is for operations. They share the run id and the trace id, so one leads to the other, but neither replaces the other.

## 11. Model access

The agents never call a provider directly in the target. They call one internal address, the model gateway.

| Job of the model gateway | Rule | Today |
|---|---|---|
| Hold the provider keys | No provider key in any app or worker | proposed. The app holds the key |
| Allow list | Each agent may call only the models approved for it. A model change is a release, with an evaluation run | Settings pick the model, and the checker can be given its own. built as settings, not as an allow list |
| Limits | Tokens and dollars for each run, each agent and each night. One switch stops all model calls | A count of model calls for each run is built (rule R10, 20 calls). Token and dollar limits are proposed |
| Timeout and retry | Every call has a time limit and a bounded number of tries | built: 120 seconds and two retries by default |
| Fallback | First the same model through a second route or region. Then a named smaller model for the insight text only. The planner and the checker never change model silently. The model id is recorded on every plan | The model id on every plan is built. Fallback is proposed |
| Private path | Provider reached over a private endpoint in the organisation's cloud network, or through an egress proxy with one allowed host | proposed |
| Logging | Telemetry carries sizes, model, cost and a hash. Prompt and reply text goes only to the organisation's own encrypted store | Spans and audit rows carry token counts and cost, never text: built. The text store is proposed |
| Residency | In-region inference where the provider offers it. A self-hosted model where it does not | proposed |

Where a self-hosted or in-region model fits:

- **In-region endpoint.** The first choice for a regulated organisation. On the provider price list read on 15 Dec 2026, inference pinned to one geography costs 1.1 times the standard price, and regional endpoints on the two large clouds carry a ten percent premium.
- **Self-hosted open-weight model inside the organisation's perimeter.** For a country with no in-region endpoint, or for an air-gapped site. It sits behind the same gateway, so it is a setting. Start it on the simpler roles (insight text, checker). Move the planner only after the evaluation gate shows the same policy outcomes.
- **The provider is a setting already.** The model factory in this repository creates the model from three settings: the provider, the model name and the key. The scripted model is the proof that the graphs do not depend on one vendor.

## 12. Observability

One trace follows a click to a tool call and back.

| Hop | What carries the trace | Today |
|---|---|---|
| Browser to API | W3C `traceparent` header from the web app | proposed. The browser sends none |
| API to worker | The job row stores the trace context. The worker's span links to it, because the gap can be hours | proposed. Today a run and the later decision are two traces, joined by the run id on each span |
| Inside the worker | One span for the run, each graph node, each tool call and each model call | built. Ids, names and counts only, never customer data |
| Worker to model gateway | Header. Spans follow the OpenTelemetry generative AI conventions | proposed. Today's spans use the app's own names |
| Tooling layer to MCP gateway to server | `traceparent` in the MCP request's `_meta` field, as the MCP revision describes | proposed. No context is sent and the servers are not instrumented, so a tool span ends at the app's side of the call |
| Server to system of record | The server's own database or HTTP spans | proposed |

Both the generative AI conventions and the MCP conventions in OpenTelemetry are marked Development. Names can change. Pin the version and do not present them as a finished standard.

The measures that matter for this agent:

| Measure | Why |
|---|---|
| Cost for each plan, by lane and model | The main variable cost |
| Refusal rate by rule | A jump means the data or the model changed |
| Drop rate: statements removed by the evidence check or the checker | The signal for invented content |
| Review time, from open to decision, from server clocks | Value to the advisor. Also shows rubber-stamping. Today the browser reports it, so it is recorded and not trusted for any decision |
| Approval, edit and rejection rates by lane | Quality as judged by the people who sign |
| Time to first plan, and plans ready by 07:00 | The overnight promise |
| Queue depth and age of the oldest job | Capacity |
| Tool error rate and latency for each server | Which upstream system is hurting |
| Model errors and fallbacks | Provider health |
| Budget refusals and kill switch refusals | A runaway loop, or a switch someone forgot to turn back |
| Released without an approval row | Must be zero. Checked from the audit trail |

Every one of these can be computed from the audit trail, which already stores the rule, the tokens, the cost and the duration of each step. Turning them into metrics on a dashboard is proposed. Alerts, dashboards and the evaluation gates in the release pipeline are in the deployment document.

## 13. One approved plan across the services

Household HH-0007. The planner asks for $180,000. The cash-floor rule refuses and returns the most allowed, $107,200. The planner asks for $105,000. An advisor approves.

```mermaid
sequenceDiagram
  autonumber
  participant SC as Scheduler
  participant Q as Run queue
  participant W as Agent worker
  participant TL as Tooling layer and policy
  participant MG as Model gateway
  participant GW as MCP gateway and servers
  participant DB as Postgres and audit
  participant API as API service
  participant AD as Advisor
  participant AP as Approval service

  SC->>Q: Queue a plan for HH-0007, one job for each household and day
  W->>Q: Take the job under a lease
  W->>TL: gather: accounts, cash flow, profile, score
  TL->>GW: Four reads as agent:planner
  GW-->>TL: Data and evidence refs
  TL->>DB: Evidence and audit rows
  W->>MG: Planner turn
  MG-->>W: Propose invest 180,000
  W->>TL: propose_recommendation
  TL->>GW: Policy reads the records itself as system:policy
  TL-->>W: Refused by R3 cash floor. Most allowed is 107,200
  W->>MG: Planner turn with the refusal
  MG-->>W: Propose invest 105,000
  TL-->>W: Allowed
  W->>TL: check: drop statements with no evidence, then the checker model
  W->>DB: Route to the fast lane
  W->>GW: Create plan draft and invitation draft, with idempotency keys
  W->>DB: Checkpoint. Pause for approval. Job done
  AD->>API: Open the plan. Read the evidence
  API->>DB: review.opened
  AD->>API: Approve this plan version and content hash
  API->>AP: Record the approval
  AP->>DB: Approval row and audit row
  AP->>Q: Queue the resume, with the signed approval token
  W->>Q: Take the resume job
  W->>TL: Check policy again on current records
  TL->>GW: release_draft on behalf of the approver, with the approval token
  GW-->>TL: Released. The drafts server checked the signature itself
  W->>DB: draft.released, run.completed
  DB-->>API: Events stream to the screen
  DB->>DB: Exporter copies the audit rows to the write-once archive
```

What is built in this sequence: the gather, plan, check, route, draft, pause and release steps, the refusal and re-plan, the evidence check, the policy re-check at approval on current records, the approval token and its second check at the drafts server, and the event stream from the audit rows. What is simulated: the scheduler, the advisor's identity, the records. What is proposed: the queue, the separate approval service, the model gateway, the MCP gateway, the content hash in the approval, and the archive.

## 14. From one process to services

The logical deployment view. The physical one is in the deployment document.

```mermaid
flowchart LR
  classDef built fill:#e6f4ea,stroke:#2e7d32,color:#111
  classDef simulated fill:#fff4d6,stroke:#b26a00,color:#111,stroke-dasharray:5 3
  classDef proposed fill:#e8ecf8,stroke:#3949ab,color:#111,stroke-dasharray:2 3

  subgraph today["Today: three services and a migration job on a laptop"]
    a1["app<br/>web files, API, approvals,<br/>agents, tooling layer, policy,<br/>seeding<br/>built"]
    m1["migrate<br/>one-shot job, owner role<br/>built"]
    g1["gateways<br/>six MCP servers and their data<br/>built, data simulated"]
    p1[("postgres<br/>built")]
    a1 --> g1
    a1 --> p1
    m1 --> p1
  end

  subgraph target["Target: services with one job each"]
    w2["Web files on a content network<br/>proposed"]
    a2["API service<br/>proposed split"]
    ap2["Approval service<br/>proposed split"]
    s2["Scheduler and event intake<br/>proposed"]
    q2[("Run queue in Postgres<br/>proposed")]
    k2["Agent workers,<br/>tooling layer inside<br/>proposed split"]
    m2["Model gateway<br/>proposed"]
    g2["MCP gateway<br/>proposed"]
    d2["Six domain MCP servers,<br/>each deployed by its owner<br/>proposed split"]
    p2[("Postgres, highly available<br/>proposed")]
    x2["Audit exporter and archive<br/>proposed"]
    w2 --> a2 --> q2
    a2 --> ap2 --> q2
    s2 --> q2 --> k2
    k2 --> m2
    k2 --> g2 --> d2
    a2 --> p2
    k2 --> p2
    p2 --> x2
  end

  today ==> target
  class a1,m1,g1,p1 built
  class w2,a2,ap2,s2,q2,k2,m2,g2,d2,p2,x2 proposed
```

## 15. Running the agents on a managed agent platform

The design has four seams. A managed agent platform replaces what is on one side of each seam. The tooling layer, the policy function, the approval service, the audit trail and the domain servers stay as they are.

| Seam | In this design | On a managed agent platform |
|---|---|---|
| Agent runtime | The worker image | The platform runs the container or the graph |
| Tools | One MCP address: the MCP gateway, or the tool and policy service | The platform's agents call an external MCP address |
| Model | The model gateway address | The platform's model gateway |
| Traces | An OpenTelemetry endpoint | The platform's trace store |

The agent on the platform is given one MCP address. Behind that address sit the organisation's own policy, catalogue and audit, so the organisation's controls do not move when the runtime does.

Two conditions must be met first, and neither is met today.

1. The tooling layer must be reachable by URL (section 6). On a managed platform an in-process library is out of the path.
2. The worker must be startable by HTTP or by the platform's own trigger. Today a run starts as a background task.

None of this was tested on any platform. No account was used. Treat the table as a design mapping, not a tested integration.

## 16. Key decisions

| Decision | Choice | Main alternative | Trade-off |
|---|---|---|---|
| Where policy is enforced | Three checks, three owners: business rules in the tooling layer, identity and volume at the MCP gateway, data rights in each server | One enforcement point | Three places to keep in step. In return a compromised worker cannot reach data it has no token for |
| Tooling layer shape | Library until a trigger is met, then a service that speaks MCP | A policy service from day one | A library is simpler and faster now. It cannot serve a managed platform or a second team |
| MCP gateway timing | Token checks inside each server from the pilot. A central gateway when servers have more than one owner | A central gateway from day one | One less moving part in the pilot. The shared tool filter and rate limits arrive later |
| MCP servers | One for each domain, owned by the team that owns the system behind it | One shared server, or free-form SQL and web tools | More deployables and contracts. In return each team controls its own data access and the evidence model holds |
| What an agent may call | A closed catalogue, pinned and reviewed. Servers are checked against it | Let the model list tools from the servers at run time | Adding a tool is a code change. In return a server cannot hand an agent a new power |
| Discovery for the model | Two read-only tools for the Ask agent, inside its own scope | No discovery, or discovery over everything | A small extra surface. In return the tool list on a turn stays small as the catalogue grows |
| Person and agent on one token | OAuth token exchange with an actor claim | Pass the person's token through, or use one service account | Needs a token service. Passing tokens through is forbidden by the MCP specification. One service account loses who asked |
| Approval proof | A token signed by the approval service's private key, bound to plan version and content hash | The shared secret used today | Key management. In return the drafts server's check is independent of the app |
| Audit | Insert-only table, hash chain, write-once archive | The table alone | An exporter to run and storage to pay for. In return an administrator cannot rewrite history unnoticed |
| Model access | Through a model gateway | Provider key in the worker | One more service in the path. In return keys, limits, fallback and logging live in one place |
| Kafka | Event backbone in and out. Not the work queue | Kafka as the queue | See the deployment document |

## 17. Status summary

| Element | Status | Note |
|---|---|---|
| Web app, API, three graphs, tooling layer, policy function, evidence check, approval token, insert-only audit table, Postgres checkpointer, event stream | built | One app process plus one database. A one-shot job migrates the database with the owner role. The app does not hold that role |
| Policy re-check at approval, supervisor rule (R8), run budget (R10), kill switch (R11), run bound to its own household (R12) | built | Thirteen rules in one versioned file |
| Tool discovery for the Ask agent (`find_tools`, `describe_tool`) | built | Read tools in the caller's own scope only. Grants nothing. ADR 0009 |
| Six domain MCP servers, 13 tools | built | One service, no port on the host. Each server checks a shared-key caller token on every call |
| Model access through a provider-neutral factory | built | Direct to the provider. Scripted model by default |
| Advisor and supervisor identities | simulated | Two seeded users, chosen by a header |
| Systems of record | simulated | Generated data in local files |
| Scoring model | simulated | A scorecard stands in for a deployed model |
| Scheduler | simulated | A make command and a seeded run at start |
| Cloud deployment | proposed | Terraform for two container services, a migration task and a database. Validated, never applied |
| Single sign-on, token service, agent identities, token exchange | proposed | |
| Run queue, separate workers, approval service as its own service | proposed | |
| MCP gateway, a per-agent identity checked inside servers, servers deployed one by one | proposed | A shared-key caller token is built. It is not a per-agent identity |
| Model gateway, prompt and reply store, in-region or self-hosted model | proposed | |
| Hash chain and write-once audit archive | proposed | The audit table is insert-only today, with no hash chain |
| Kafka feeds, warehouse feeds, event intake | proposed | |
| OpenTelemetry tracing in the app | built | Spans for runs, graph nodes, tool calls and model calls. Exported only when an endpoint is set. `make traces` checks that they arrive |
| OpenTelemetry metrics, traces from the MCP servers, trace context passed between services | proposed | |
| Compliance reviewer and platform engineer roles | proposed | |
| Managed agent platform mapping | proposed | A design mapping. Not tested on any platform |

## 18. Sources

Every page below was read on 15 Dec 2026, except where marked.

- MCP specification, versioning, current revision 2026-07-28: https://modelcontextprotocol.io/specification/versioning
- MCP authorization: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
- MCP authorization security considerations (no token passthrough): https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations
- MCP key changes in 2026-07-28 (no sessions, no handshake, `server/discover`, cacheable lists, trace context in `_meta`, dynamic client registration deprecated): https://modelcontextprotocol.io/specification/2026-07-28/changelog
- MCP Enterprise-Managed Authorization extension, with its list of products and frameworks: https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization
- MCP authorization extensions repository (two stable, two experimental): https://github.com/modelcontextprotocol/ext-auth
- OAuth 2.0 Token Exchange, RFC 8693 (delegation, `act`, `may_act`): https://www.rfc-editor.org/rfc/rfc8693.html
- OAuth Transaction Tokens, IETF draft, revision 11 of 30 July 2026: https://datatracker.ietf.org/doc/draft-ietf-oauth-transaction-tokens/
- SPIFFE concepts (workload identity, short-lived credentials): https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/
- OpenTelemetry generative AI conventions, status Development, with MCP listed under protocols: https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md
- OpenTelemetry MCP conventions page (not verified against the source): https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/mcp.md
- agentgateway MCP authentication and authorization (an example of an MCP gateway): https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authentication/mcp-authn/ and https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/mcp-authz/
- Claude pricing, including the 1.1 times data residency multiplier: https://platform.claude.com/docs/en/about-claude/pricing
- Measurements on the running demo stack (12 seeded plans and one insight scan, scripted model): read from its Postgres with read-only queries on 15 Dec 2026
