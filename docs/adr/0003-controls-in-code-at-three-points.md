# 3. Controls are enforced in code, by one policy function

Status: accepted, 15 Dec 2026. Amended the same day: the function is called at five points, not three, and holds thirteen rules. The file name keeps the first count so that links stay valid.

## Context

The agent proposes moving a customer's money into an investment portfolio. A
control that lives in a prompt is a request, and the model can ignore a
request. A control that the model can skip is not a control. The rules also
have to hold when a person edits the plan, not only when the agent writes it.

## Decision

One deterministic function, `decide()`, holds every rule. The rules and their
numbers are in a versioned YAML file with a typed model for each rule's
parameters, so a mistake in the file stops the service at start. The function
reads the customer's records itself, through a reader the tooling layer hands
it. It never trusts a number quoted by the model. Each decision carries the
version of the rule book that made it. It is called at five points:

1. In the tool executor, on every tool call: the kill switch, the caller's
   scope, the run's own household, the tool's guards and the run's budget.
2. On every recommendation the planner proposes. A refusal returns the rule
   that fired and the agent must plan again.
3. On every edit the advisor makes before approving.
4. At approval: the policy runs again on every recommendation with the
   records read now, and rule R8 decides who may approve a plan in its lane.
5. At release, which needs an approval token minted from the stored approval.
   The drafts MCP server checks the token again on its side.

There is no tool to trade, to send anything to a customer, or to decline a
customer anything. A test lists every tool to prove it.

## What was rejected

- Rules written into the system prompt. They cannot be tested and cannot be
  shown to have run.
- A cloud policy service as the only enforcement point. The laptop demo could
  not show it. It stays on the production path as a second layer.
- A policy language such as Cedar in the request path. Unexecuted policy files
  in a repository invite the question "does it parse?".

## Consequence

- Every refusal on screen names a rule id and version, and the same rule
  refuses the agent and the advisor.
- The refusal in the demo comes from seeded data and code, so it happens
  every time.
- New rules are a YAML entry and a Python branch. That is fine for thirteen
  rules and would need a rule engine for a hundred.
