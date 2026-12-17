# 8. Identity is simulated, behind one seam

Status: accepted, 15 Dec 2026

## Context

An enterprise's risk function looks first for who did what. Before this
decision the supervisor role was never checked, the audit trail could not say
which person looked at which household, and an unknown user silently
became the advisor. Building sign-on against a real identity provider is days
of work and cannot be shown on a laptop with no account anywhere.

## Decision

Identity stays simulated, and it says so on the screen and in the README.
There are two seeded users, an advisor and a supervisor. The browser names one
in the `X-User` header. Nothing proves it.

What is built for real is everything behind one function. `current_user` in
`backend/fullbook/api/deps.py` is the only place a request becomes a person.
From there the person is carried by the code, not by trust in the caller:

- Rule R8 reads the role: a plan in full review can be approved only by the
  supervisor. An edit cannot move a plan out of full review.
- The approval record names the approver and the role, and the approval token
  is minted from that record.
- Every audit row written while a person acts carries that person's id.
- A screen read is a tool call made as that person, in a read-only scope.
- The caller token on a tool call names the person.
- An unknown header value is refused with 401 on every endpoint but health.

A production build replaces `current_user` with a check of a signed token from
the organisation's sign-on. Nothing behind it changes.

## What was rejected

- **A login page with passwords for the two demo users.** It would look like
  authentication and prove nothing more than the header does.
- **An identity provider in the Compose stack.** A second product to run and
  explain, for a demo whose point is the governance of the agent.
- **Leaving the role unchecked until sign-on exists.** The rule and its tests
  are what matter. They hold whatever supplies the identity.

## Consequence

- Separation of duties is enforced by a rule and tested. The identity it
  judges is asserted, not proved. Anyone who can reach the app can act as
  either user. The Terraform path therefore has no default for who may reach
  the load balancer.
- A missing header is still the advisor, so the app opens with no setup.
- Agent identities are names in a scope table inside one process. A model
  cannot choose its own name, but the MCP servers cannot tell one agent from
  another. A per-agent credential is production work.
- Review time and the list of records opened come from the browser. They are
  recorded and not trusted for any decision.
