# Network: the account's default VPC and its public subnets.
# Private subnets are not covered. See README.md.

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

locals {
  # Two subnets are enough for the load balancer and the database, and each
  # extra one costs a public address. A default VPC has one subnet per zone,
  # so these two are in different zones.
  subnet_ids = slice(sort(data.aws_subnets.default.ids), 0, 2)
}

# ---- Security groups: one per part, each open only to the part in front ----

resource "aws_security_group" "load_balancer" {
  name_prefix = "${var.name}-lb-"
  description = "Full Book load balancer"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "load_balancer_http" {
  for_each = toset(var.allowed_cidr_blocks)

  security_group_id = aws_security_group.load_balancer.id
  description       = "HTTP from an allowed range"
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_egress_rule" "load_balancer_to_app" {
  security_group_id            = aws_security_group.load_balancer.id
  description                  = "To the app"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

resource "aws_security_group" "app" {
  name_prefix = "${var.name}-app-"
  description = "Full Book app tasks"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "app_from_load_balancer" {
  security_group_id            = aws_security_group.app.id
  description                  = "From the load balancer"
  referenced_security_group_id = aws_security_group.load_balancer.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

# The app calls the model provider, pulls its image and writes logs.
resource "aws_vpc_security_group_egress_rule" "app_out" {
  security_group_id = aws_security_group.app.id
  description       = "Outbound"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_security_group" "gateways" {
  name_prefix = "${var.name}-gateways-"
  description = "Full Book gateways tasks"
  vpc_id      = data.aws_vpc.default.id
}

# Only the app may reach the gateways. This is the data boundary.
resource "aws_vpc_security_group_ingress_rule" "gateways_from_app" {
  security_group_id            = aws_security_group.gateways.id
  description                  = "MCP from the app"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 8100
  to_port                      = 8100
}

# The gateways pull their image and write logs. They call nothing else.
resource "aws_vpc_security_group_egress_rule" "gateways_out" {
  security_group_id = aws_security_group.gateways.id
  description       = "Outbound over HTTPS"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_security_group" "database" {
  name_prefix = "${var.name}-db-"
  description = "Full Book Postgres"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "database_from_app" {
  security_group_id            = aws_security_group.database.id
  description                  = "Postgres from the app"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# ---- Load balancer ---------------------------------------------------------

resource "aws_lb" "app" {
  name               = var.name
  load_balancer_type = "application"
  internal           = false
  subnets            = local.subnet_ids
  security_groups    = [aws_security_group.load_balancer.id]

  # The app holds a server-sent event stream open during a run.
  idle_timeout               = 300
  drop_invalid_header_fields = true
}

resource "aws_lb_target_group" "app" {
  name_prefix = "app-"
  vpc_id      = data.aws_vpc.default.id
  target_type = "ip"
  protocol    = "HTTP"
  port        = 8000

  health_check {
    path                = "/api/health"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 4
  }

  lifecycle {
    create_before_destroy = true
  }
}

# Plain HTTP. TLS needs a domain name and a certificate. See README.md.
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  protocol          = "HTTP"
  port              = 80

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}
