# 1. Docker Compose on a laptop is the product

Status: accepted, 15 Dec 2026

## Context

Full Book is a demo that is read cold and shown live. A reader who clones
the repository has no cloud account for it and no model key. One option was
to deploy the same image to a managed container service. That adds a cloud
account, a load balancer and a sign-in to everything that can fail during a
demo, and it shows nothing about how the agent is governed.

## Decision

The product is `docker compose up` on one laptop: three long-running
services (`app`, `gateways`, `postgres`) and a one-shot `migrate` job that
creates the tables before the app starts. Nothing in the critical path is
specific to a cloud. The cloud path is written as Terraform in
`infra/terraform`. It is formatted and validated by `make tf-validate`. It is
never applied, and the repository says so wherever it is mentioned.

## What was rejected

- A hosted copy on a managed container service. It adds a day of risk and
  shows nothing about the governance design.
- Cloud infrastructure code with no check at all. Unchecked code in a
  repository that experts read invites the question "does it run?".
- Applying the Terraform once and recording the result. It needs a paid
  account kept alive for as long as anyone might look at it.

## Consequence

- The demo cannot fail because of a cloud account, a load balancer or an
  expired sign-in. The only call that leaves the laptop is to the model
  provider, and the scripted model removes even that.
- The claim "the same two images run on any container platform" is argued,
  not proven. The Terraform is the argument.
- Sign-on, private networking and backups are named as not covered.
