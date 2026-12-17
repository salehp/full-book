# 6. The audit table is insert-only and is the record. Traces are separate

Status: accepted, 15 Dec 2026

## Context

"Everything is recorded" is an assertion unless something enforces it. One
option was a cloud tracing console as the place to see what the agent did.
The console would exist only in a hosted copy, while the product runs on a
laptop. A tracing product with short retention is also not an audit trail.

## Decision

Every step of every run writes a row to one audit table: tool calls, policy
refusals, model calls with tokens and cost, dropped statements, approvals and
releases. The database enforces insert-only in two ways. The role the app
runs as has INSERT and SELECT on the table and no UPDATE or DELETE. A trigger
also refuses UPDATE, DELETE and TRUNCATE for every role, the table owner
included. A test asks the database to update and to delete a row and expects
both to be refused. The same rows feed the per-plan timeline, the
live event stream and the replay of a stored run.

The app does not hold the owner role's connection. A one-shot migration job
creates the tables before the app starts, and it alone is given that
connection. So the running app cannot drop or alter the audit table.

Traces are a second, separate thing. When `OTEL_EXPORTER_OTLP_ENDPOINT` is set
the app exports OpenTelemetry spans for each run, node, tool call and model
call. A span carries ids, names and counts, never customer data. Traces show
where the time went. The audit table stays the record.

## What was rejected

- A tracing product as the record. It lives outside the database, keeps data
  for a limited time and can be edited by whoever runs it.
- Append-only by convention in the application code. A bug or a console
  session could still change history.
- A hash chain over the rows. It would detect a table that was dropped and
  rebuilt. It is the next step and is not needed to make the demo's claim true.

## Consequence

- What the advisor sees as the timeline is the audit record, not a copy.
- The owner role can still drop the table. `make demo-reset` uses that on
  purpose: it is an admin job with the owner connection, it replaces the
  table as a whole, and it never edits rows in place. It leaves no audit row
  of its own, because the table it would write to is the one it replaces.
- Monitoring of the hosts (errors, restarts) is not covered here. It belongs
  to whatever platform runs the containers.
