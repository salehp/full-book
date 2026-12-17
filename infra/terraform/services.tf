# The two images as two ECS services on Fargate, and one task that is run by
# hand or by a release pipeline. The app sits behind the load balancer. The
# gateways have no public route: the app reaches them by name
# (http://gateways:8100) through ECS Service Connect. The migration task
# creates the tables and is the only thing given the owner connection.

# ---- Image repositories ----------------------------------------------------

resource "aws_ecr_repository" "app" {
  name                 = "${var.name}/app"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "gateways" {
  name                 = "${var.name}/gateways"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

# ---- Logs ------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "main" {
  name              = "/${var.name}"
  retention_in_days = var.log_retention_days
}

# ---- Roles -----------------------------------------------------------------

data "aws_iam_policy_document" "assume_by_tasks" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# Used by ECS to pull images, write logs and read the secrets of the two
# services. It cannot read the owner connection string.
resource "aws_iam_role" "execution" {
  name_prefix        = "${var.name}-execution-"
  assume_role_policy = data.aws_iam_policy_document.assume_by_tasks.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "read_secrets" {
  statement {
    actions = ["secretsmanager:GetSecretValue"]
    resources = [
      aws_secretsmanager_secret.model_key.arn,
      aws_secretsmanager_secret.database_url.arn,
      aws_secretsmanager_secret.approval_signing_key.arn,
      aws_secretsmanager_secret.caller_signing_key.arn,
      aws_secretsmanager_secret.gateways_admin_secret.arn,
    ]
  }
}

resource "aws_iam_role_policy" "read_secrets" {
  name_prefix = "read-secrets-"
  role        = aws_iam_role.execution.id
  policy      = data.aws_iam_policy_document.read_secrets.json
}

# Used by ECS to start the migration task only. It is the one role that can
# read the owner connection string, so the app's tasks never can.
resource "aws_iam_role" "migrate_execution" {
  name_prefix        = "${var.name}-migrate-"
  assume_role_policy = data.aws_iam_policy_document.assume_by_tasks.json
}

resource "aws_iam_role_policy_attachment" "migrate_execution" {
  role       = aws_iam_role.migrate_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "read_owner_secret" {
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.admin_database_url.arn]
  }
}

resource "aws_iam_role_policy" "read_owner_secret" {
  name_prefix = "read-owner-secret-"
  role        = aws_iam_role.migrate_execution.id
  policy      = data.aws_iam_policy_document.read_owner_secret.json
}

# The role the containers run as. It has no permissions, because neither
# image calls an AWS API.
resource "aws_iam_role" "task" {
  name_prefix        = "${var.name}-task-"
  assume_role_policy = data.aws_iam_policy_document.assume_by_tasks.json
}

# ---- Cluster ---------------------------------------------------------------

resource "aws_ecs_cluster" "main" {
  name = var.name
}

resource "aws_service_discovery_http_namespace" "main" {
  name        = var.name
  description = "Names the Full Book services use to reach each other"
}

locals {
  log_configuration = {
    for stream in ["app", "gateways", "migrate"] : stream => {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.main.name
        "awslogs-region"        = var.region
        "awslogs-stream-prefix" = stream
      }
    }
  }
}

# ---- Gateways service ------------------------------------------------------

resource "aws_ecs_task_definition" "gateways" {
  family                   = "${var.name}-gateways"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }

  container_definitions = jsonencode([
    {
      name      = "gateways"
      image     = "${aws_ecr_repository.gateways.repository_url}:${var.gateways_image_tag}"
      essential = true

      portMappings = [
        { name = "mcp", containerPort = 8100, protocol = "tcp", appProtocol = "http" }
      ]

      environment = [
        { name = "ENVIRONMENT", value = var.environment },
        { name = "AS_OF_DATE", value = var.as_of_date },
        { name = "SEED", value = tostring(var.seed) },
      ]

      secrets = [
        { name = "APPROVAL_SIGNING_KEY", valueFrom = aws_secretsmanager_secret.approval_signing_key.arn },
        { name = "CALLER_SIGNING_KEY", valueFrom = aws_secretsmanager_secret.caller_signing_key.arn },
        { name = "GATEWAYS_ADMIN_SECRET", valueFrom = aws_secretsmanager_secret.gateways_admin_secret.arn },
      ]

      healthCheck = {
        command     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=2)"]
        interval    = 10
        timeout     = 5
        retries     = 6
        startPeriod = 30
      }

      logConfiguration = local.log_configuration["gateways"]
    }
  ])
}

resource "aws_ecs_service" "gateways" {
  name            = "gateways"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.gateways.arn
  launch_type     = "FARGATE"
  # One task. The gateways keep their generated stores on the task's own disk.
  desired_count = 1

  network_configuration {
    subnets         = local.subnet_ids
    security_groups = [aws_security_group.gateways.id]
    # Needed to pull the image from a public subnet with no NAT gateway.
    assign_public_ip = true
  }

  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.main.arn

    service {
      port_name      = "mcp"
      discovery_name = "gateways"

      client_alias {
        dns_name = "gateways"
        port     = 8100
      }
    }
  }

  # The keys must have a value before a task can start.
  depends_on = [
    aws_secretsmanager_secret_version.approval_signing_key,
    aws_secretsmanager_secret_version.caller_signing_key,
    aws_secretsmanager_secret_version.gateways_admin_secret,
  ]
}

# ---- Migration task --------------------------------------------------------
# Not a service. It is the app image run once with another command: it creates
# or updates the tables as the owner role and exits. Run it before the first
# start of the app and before each release that changes the schema:
#
#   aws ecs run-task --cluster <cluster_name> --launch-type FARGATE \
#     --task-definition <migrate_task_definition> \
#     --network-configuration <the app's subnets and security group, public IP on>
#
# The command is printed by the `migrate_command` output. A release pipeline
# would run it and wait for exit code 0 before it updates the app service.
# That pipeline is not written here.

resource "aws_ecs_task_definition" "migrate" {
  family                   = "${var.name}-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.migrate_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }

  container_definitions = jsonencode([
    {
      name      = "migrate"
      image     = "${aws_ecr_repository.app.repository_url}:${var.app_image_tag}"
      essential = true
      command   = ["python", "-m", "fullbook.stores.migrate"]

      environment = [
        { name = "ENVIRONMENT", value = var.environment },
      ]

      secrets = [
        { name = "ADMIN_DATABASE_URL", valueFrom = aws_secretsmanager_secret.admin_database_url.arn },
      ]

      logConfiguration = local.log_configuration["migrate"]
    }
  ])
}

# ---- App service -----------------------------------------------------------

resource "aws_ecs_task_definition" "app" {
  family                   = "${var.name}-app"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }

  container_definitions = jsonencode([
    {
      name      = "app"
      image     = "${aws_ecr_repository.app.repository_url}:${var.app_image_tag}"
      essential = true

      portMappings = [
        { name = "http", containerPort = 8000, protocol = "tcp", appProtocol = "http" }
      ]

      environment = [
        { name = "ENVIRONMENT", value = var.environment },
        { name = "AS_OF_DATE", value = var.as_of_date },
        { name = "GATEWAYS_URL", value = "http://gateways:8100" },
        { name = "MODEL_PROVIDER", value = var.model_provider },
        { name = "MODEL_NAME", value = var.model_name },
        { name = "AGENT_TOOLS_ENABLED", value = tostring(var.agent_tools_enabled) },
        { name = "AUTO_SEED", value = "1" },
      ]

      # The app runs as the app role. It is not given the owner connection or
      # the gateways' admin secret.
      secrets = [
        { name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn },
        { name = "ANTHROPIC_API_KEY", valueFrom = aws_secretsmanager_secret.model_key.arn },
        { name = "APPROVAL_SIGNING_KEY", valueFrom = aws_secretsmanager_secret.approval_signing_key.arn },
        { name = "CALLER_SIGNING_KEY", valueFrom = aws_secretsmanager_secret.caller_signing_key.arn },
      ]

      logConfiguration = local.log_configuration["app"]
    }
  ])
}

resource "aws_ecs_service" "app" {
  name            = "app"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.app.arn
  launch_type     = "FARGATE"
  desired_count   = 1

  # On first start the app answers at once and prepares the overnight queue in
  # the background. The tables must exist first: run the migration task before
  # the app can start.
  health_check_grace_period_seconds = 180

  network_configuration {
    subnets          = local.subnet_ids
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "app"
    container_port   = 8000
  }

  # A client only: it can call the gateways by name and publishes nothing.
  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.main.arn
  }

  depends_on = [
    aws_lb_listener.http,
    aws_ecs_service.gateways,
    aws_db_instance.main,
  ]
}
