# 7. One tool catalogue and one executor

Status: accepted, 15 Dec 2026

## Context

Before this decision a tool was described in up to six files. The
schema a model saw, the code that ran it, the allow list, the result shape and
the real tool on the MCP server were kept in step by hand. Seven tools that a
model could call did not pass the governed path at all, and three of them left
no audit row. The flags that said "this tool writes" were for display: adding
a write tool would have added no check. A second question was whether the
product should also have a SQL tool, a web tool and a code sandbox.

## Decision

A tool is defined once, as a `ToolSpec` in one catalogue
(`backend/fullbook/tools/catalogue.py`). The spec holds the name, whether the
tool runs on a gateway or inside the app, what it may change, its argument
and result models, the values taken from the run, the guards that must pass,
its timeout and whether it may be tried again. The schemas a model is bound to
are generated from the catalogue.

One `ToolExecutor` runs every call, from a model or from code, in a fixed
order: budget, kill switch and scope, bind to the run, validate, guards,
audit, run, parse, evidence. The budget comes first, so that a refused or
invalid call is counted too. The executor knows no tool by name. A tool that
writes cannot be defined without a guard. A caller holds a handle bound to one actor, and a call takes
no actor, so a call site cannot name another for that call. Making a handle is
open to any code that holds the executor. The name grants nothing: the scope
table and the guards decide.

A conformance test builds the six real MCP servers and compares what they list
with the catalogue: names, argument schemas, read-only hints and output
schemas.

## What was rejected

- **A SQL tool, a web tool and a code sandbox now.** No agent needs them. The
  six domain servers are narrow, typed and return evidence, which is the safer
  form of a data tool for an enterprise. A free-form SQL tool would break the
  evidence model. Web access would put private data, untrusted content and an
  outbound channel in one agent. Each can be added later as one more server
  behind the same executor with its own policy action.
- **LangChain's agent with tool middleware.** It is the current practice for
  the model and tool loop, and it is the right production step. Moving two
  loops to it was left for later. The executor is the same choke point,
  written by hand.
- **Letting the model list tools from the MCP servers at run time.** The
  catalogue is a closed list on purpose. A tool a server adds is not callable
  until someone writes its spec and names it in a scope.

## Consequence

- Adding a tool is three edits in one package, and the conformance test says
  whether it matches the server.
- The Controls screen is fed from the catalogue, so it cannot show a tool
  that does not exist or miss one that does.
- A local tool gets the same scope check, validation and audit rows as a
  gateway tool. A plan's timeline is longer for it.
- Attaching a third-party MCP server is half built. A server can have its own
  address (`GATEWAY_URLS`). The transport still expects this app's result shape and sends this
  app's caller token. A result adapter and real credentials are not written.
- The caller token is a shared-key scheme. A server knows the app signed the
  call, not which agent made it.
