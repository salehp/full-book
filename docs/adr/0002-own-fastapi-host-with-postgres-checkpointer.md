# 2. Our own FastAPI host with a Postgres checkpointer

Status: accepted, 15 Dec 2026

## Context

A plan run pauses for an advisor, sometimes for hours. The pause must survive
a restart, and approving once must not repeat work. The agent also needs a
home for its API, its event stream and its audit trail. The options were a
managed agent runtime, serverless functions, the LangGraph Agent Server, or a
plain web host we write ourselves.

## Decision

One FastAPI process hosts the API, the server-sent event stream and the
LangGraph graphs. Run state is stored by `langgraph-checkpoint-postgres` in
the same Postgres database that holds plans, approvals and the audit trail. The
approval pause is a LangGraph `interrupt()` on that durable checkpoint, with
`thread_id` equal to the run id.

## What was rejected

- A managed agent runtime. Its sessions are short-lived, so it still needs an
  outside checkpointer, and its identity and policy wiring is specific to one
  cloud. It could not be shown on a laptop.
- Serverless functions. Python streaming goes through an adapter, state is
  outside the function on every call, and the effort goes into plumbing that
  shows nothing about governance.
- The LangGraph Agent Server. It needs Redis and a licence check at start.
- A second store for audit, such as a document database. One database means
  one backup, one set of roles and one place to look.

## Consequence

- The whole runtime is one container and one database. It runs wherever a
  container and Postgres run.
- We own the event stream and the resume logic. A test approves once and
  counts the audit rows, because code before an interrupt runs again on
  resume.
- The build assumes one app process. Running several behind a load balancer
  has not been tried.
