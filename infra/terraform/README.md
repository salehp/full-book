# The cloud path: validated, never applied

Full Book is built to run on one laptop with `docker compose up`. That is the
product. This directory shows how the same two images would run on AWS. It is
real Terraform that passes `terraform fmt` and `terraform validate` through
`make tf-validate`. The CI workflow in `infra/ci/ci.yml` lists the same
command.

**It has never been applied to an AWS account.** No plan has been run and no
credentials are configured anywhere in this repository. Treat it as a design
that the type checker agrees with, not as a tested deployment.

To check it yourself, from the repository root:

```sh
make tf-validate
```

That runs Terraform from its Docker image, so nothing needs installing.

## What it creates

One small root module. About 45 resources.

| Part | Resources | Notes |
|---|---|---|
| Images | Two ECR repositories, `fullbook/app` and `fullbook/gateways` | Tags cannot be overwritten. Images are scanned on push |
| Compute | One ECS cluster. Two Fargate services, one task each. One task definition that is not a service: `migrate` | `app` is 0.5 vCPU and 1 GB. `gateways` is 0.25 vCPU and 0.5 GB. `migrate` runs once and exits |
| Entry point | One application load balancer, HTTP on port 80 | Open only to the address ranges you name in `allowed_cidr_blocks` |
| Service to service | ECS Service Connect | The app calls `http://gateways:8100`, the same address as in Compose |
| Database | One RDS Postgres 17, `db.t4g.micro`, 20 GB, encrypted | Reachable from the app tasks only |
| Secrets | Six in Secrets Manager: model key, approval signing key, caller signing key, the gateways' admin secret, two database connection strings. RDS adds a seventh for the owner password | No secret value is written to the Terraform state. The three keys are generated and handed over through write-only arguments |
| Logs | One CloudWatch log group, 30 days | Both services write to it |
| Access | Four security groups, three IAM roles | The task role has no permissions. Neither image calls an AWS API. Only the migration task's execution role can read the owner connection string. The app's cannot |

The boundary that matters is kept: the gateways have no public route, and a
security group lets only the app reach port 8100.

## Variables

| Variable | Default | Meaning |
|---|---|---|
| `region` | `us-east-1` | Where everything is created |
| `app_image_tag` | none, required | Tag of the app image, for example a git commit id |
| `gateways_image_tag` | none, required | Tag of the gateways image |
| `cpu_architecture` | `ARM64` | `ARM64` or `X86_64`. Must match how the images were built. An image built on an Apple-silicon laptop is ARM64 |
| `allowed_cidr_blocks` | none, required | Who may reach the app. There is no default on purpose, because the app has no sign-on |
| `model_provider`, `model_name` | `anthropic`, `claude-sonnet-5-5` | Passed to the app |
| `as_of_date`, `seed` | `2026-12-15`, `20261215` | The fixed date and the data seed |
| `db_instance_class` | `db.t4g.micro` | Size of the database |
| `log_retention_days` | `30` | How long logs are kept |
| `environment` | `staging` | Passed to both images as `ENVIRONMENT`. Anything but `dev` makes them refuse the public default keys and passwords at start |
| `agent_tools_enabled` | `true` | The kill switch (rule R11). Set to `false` and apply to refuse every tool call by an agent |
| `name` | `fullbook` | Prefix for resource names |

Outputs: `app_url`, `image_repositories`, `cluster_name`, `log_group`,
`database_endpoint`, `database_owner_secret_arn`, `secrets_to_fill`,
`migrate_task_definition` and `migrate_command`.

## What an apply would involve

These steps are written from the documentation. They have not been run.

1. Add a `backend` block to `versions.tf` so the state is kept somewhere
   shared and locked.
2. `terraform apply -target=aws_ecr_repository.app -target=aws_ecr_repository.gateways`,
   then build and push both images. `docker compose build` makes them.
3. `terraform apply` with the two image tags and your address range.
4. Run the SQL file in `infra/postgres/init` once against the database, as
   the owner. It creates the two roles and no table. The owner password is in
   the secret named by `database_owner_secret_arn`. The database has no public
   address, so this needs a one-off task inside the VPC. That task is not
   written here.
5. Fill the three empty secrets listed in `secrets_to_fill` with the AWS CLI.
   Both database passwords must be changed from the ones in the SQL file: the
   images refuse a default password when `ENVIRONMENT` is not `dev`. The three
   keys need nothing: Terraform generates them and hands them to Secrets
   Manager through write-only arguments.
6. Run the migration task once, with the command in the `migrate_command`
   output. It creates the tables as the owner role and exits. Run it again
   before each release that changes the schema.

Until step 5 is done the tasks cannot start, because ECS cannot read an empty
secret. Until step 6 is done the app starts and fails its first query,
because there are no tables.

The app task is not given the owner connection string, and its execution role
cannot read that secret. Only the migration task can.

## Rough cost

Left running all month in `us-east-1`, at public list prices read in December
2026. These are estimates from price lists, not from a bill.

| Item | US dollars a month |
|---|---|
| Fargate, app task (ARM, 0.5 vCPU, 1 GB) | 14 |
| Fargate, gateways task (ARM, 0.25 vCPU, 0.5 GB) | 7 |
| Load balancer, before traffic | 16 |
| RDS `db.t4g.micro` with 20 GB | 14 |
| Four public IPv4 addresses (two tasks, two load balancer nodes) | 15 |
| Seven secrets, logs | 4 |
| **Total** | **about 70** |

That is about 2.50 a day, so a day of testing followed by `terraform destroy`
costs a few dollars. Model usage is billed by the model provider and is not
included. On `X86_64` the two Fargate lines are about a quarter higher.

## What is not covered

- **Sign-on.** The app has two seeded demo users and no login. The only guard
  here is the address range on the load balancer. A real deployment needs the
  organisation's identity provider in front, with the advisor's identity passed into
  the policy function.
- **Private networking.** Tasks run in the default VPC's public subnets with
  public addresses, so that they can pull images and call the model provider
  without a NAT gateway. A real deployment uses private subnets and VPC
  endpoints.
- **TLS.** The listener is plain HTTP. HTTPS needs a domain name and a
  certificate.
- **Backups.** The database keeps no backups and takes no final snapshot. All
  data is generated and can be made again from the seed.
- **Gateway data.** The gateways keep their generated stores on the task's own
  disk. A restarted task builds the same bank again from the seed, but drafts
  created before the restart are gone. A real deployment replaces each gateway
  with the system of record it stands for.
- **Scaling and alarms.** One task per service, no autoscaling, no alarms.
- **The database bootstrap task** in step 4 above, and a release pipeline
  that runs the migration task before it updates the app service.
- **The demo reset.** It is a job for a laptop. Nothing here deploys it.
- **Trace export.** `OTEL_EXPORTER_OTLP_ENDPOINT` is not set here. The app
  would send spans to any OTLP endpoint the platform provides.

## The same two images run on any container platform

Nothing in either image knows about AWS. The app needs four things from its
host: a Postgres database, a URL for the gateways, a few environment
variables, and a way to receive HTTP on port 8000. The gateways need a port
and a writable directory. `compose.yaml` at the repository root supplies those
on a laptop. This module supplies them on ECS. A Kubernetes deployment, a
single virtual machine running the same Compose file, or any managed container
service would do the same job with the same images.
