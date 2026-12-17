# 9. A discovery tool, scoped to read tools in the caller's own scope

Status: accepted, 15 Dec 2026

## Context

With 22 tools the Ask agent does not need every definition on every turn, and
a real enterprise would have hundreds of tools across many MCP servers. The
question was whether a "discovery" tool, one that lets the model find tools,
is worth having or too wide. The risk is real: a discovery tool that lists everything
tells a model, and anyone who can steer it, what exists and how to call it,
including the tools that write.

## Decision

Discovery is two local read tools, `find_tools` and `describe_tool`, given to
the Ask agent only.

- They list only tools that read, and only inside the caller's own scope.
- They give the same answer for a write tool, a tool outside the scope and a
  tool that does not exist. Discovery does not reveal what it will not offer.
- Finding a tool grants nothing. A found tool is bound to the model on its
  next turn, and the executor still checks the scope on every call.
- Every discovery call is an audited tool call, and the row says what was
  found. The answer the advisor reads says when the agent looked a tool up.
- The planner has no discovery. Its workflow is fixed, so its seven tools are
  fixed.

The Ask agent starts with six core tools and the two discovery tools. The
scripted model uses discovery for one question, so it can be seen with no key:
"What is the chance of meeting this household's goals?" needs the planning
engine, which is not in the core set.

## What was rejected

- **No discovery.** Binding every tool on every turn works at 22 tools and not
  at 200. It also hides nothing: the model sees every schema.
- **Discovery over the MCP servers' own tool lists.** That would make the
  servers, not the catalogue, the source of what an agent can do.
- **Discovery for the planner.** A plan is a fixed workflow with a pause for a
  person. A planner that picks up new tools half way is harder to reason about
  and gains nothing.
- **Discovery that includes write tools "for information".** The agent that
  can search is also the agent that reads free text from records.

## Consequence

- The Ask agent's tool list on a turn is small, and the audit trail shows
  exactly which tools it was offered and which it found.
- Discovery is a word match over names and descriptions. There is no semantic
  search. At a few hundred tools that would need replacing.
- A language model has not been run, so only the scripted model has been seen to
  use discovery.
