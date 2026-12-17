# 4. Data is reached only through MCP servers in their own service

Status: accepted, 15 Dec 2026

## Context

The claim "the agent only sees data through governed tools" is easy to make
and hard to believe. One option was to mount the MCP servers inside the
app's own process. An agent that can import the tool functions directly does
not really go through a server, and a policy layer in front of the servers
needs them to have their own address.

A note on names. The code and the Compose file call the service `gateways`
and call each of its six MCP servers a gateway. This record keeps those names
where it names code. An "MCP gateway" in the other documents is a different
thing: a shared network service in front of many MCP servers. None exists
here.

## Decision

The MCP servers run in a separate `gateways` service, one server per domain,
each at its own URL path. The app reaches them over HTTP at `GATEWAYS_URL`
and holds no credentials for their stores. Every tool returns its data
together with the evidence records a plan may cite. Only the drafts gateway
can write, and its release tool checks the approval token itself.

Amended on 15 Dec 2026: every tool call carries a caller token signed by the
app, and each server checks it before the tool runs and logs the caller.
Compose does not publish the gateways' port on the host. The token is a
shared key: a server knows the app signed the call, not which agent made it.

## What was rejected

- MCP servers mounted in the app process. Cheaper to run, but the data
  boundary would be a naming convention.
- Direct database access from the agent with read-only credentials. It gives
  no per-tool scope, no evidence records and no place to refuse a call.
- One service for each MCP server. It is the right shape at scale and five
  more containers on a laptop.

## Consequence

- The data boundary is a network boundary. In the Terraform it is a security
  group rule: only the app may reach port 8100.
- Each MCP server can be put on top of a real system of record without
  touching the agents.
- Every call to one of the 13 tools on these servers costs a network hop. On
  a laptop that cost does not show.
