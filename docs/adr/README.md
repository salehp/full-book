# Decision records

Ten decisions carry the architecture. Each record has the same four parts:
the context, the decision, what was rejected, and the consequence.
The architecture as built is in [../architecture/architecture.md](../architecture/architecture.md).
Every record is dated 15 Dec 2026, and records 3 and 4 were amended on that
day. The index of all documents is [../README.md](../README.md).

| # | Decision |
|---|---|
| [1](0001-compose-on-a-laptop-is-the-product.md) | Docker Compose on a laptop is the product. The cloud path is Terraform that is validated and never applied. |
| [2](0002-own-fastapi-host-with-postgres-checkpointer.md) | Our own FastAPI host with a Postgres checkpointer. |
| [3](0003-controls-in-code-at-three-points.md) | Controls are enforced in code, by one policy function called at five points. The file name still says three. |
| [4](0004-data-only-through-mcp-gateways.md) | Data is reached only through MCP servers in their own service, `gateways`. |
| [5](0005-plain-langgraph-and-a-scripted-model.md) | Plain LangGraph graphs, with a scripted model for tests and seeded runs. |
| [6](0006-insert-only-audit-table.md) | The audit table is insert-only and is the record. Traces are separate. |
| [7](0007-one-tool-catalogue-and-one-executor.md) | One tool catalogue and one executor. No SQL, web or sandbox tool yet. |
| [8](0008-simulated-identity-behind-one-seam.md) | Identity is simulated, behind one seam that sign-on would replace. |
| [9](0009-a-discovery-tool-scoped-to-read-tools.md) | A discovery tool, scoped to read tools in the caller's own scope. |
| [10](0010-contract-types-have-one-source.md) | Contract types have one source each, and a check for drift. |
