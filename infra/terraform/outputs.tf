output "app_url" {
  description = "Address of the app behind the load balancer."
  value       = "http://${aws_lb.app.dns_name}"
}

output "image_repositories" {
  description = "Where to push the two images."
  value = {
    app      = aws_ecr_repository.app.repository_url
    gateways = aws_ecr_repository.gateways.repository_url
  }
}

output "cluster_name" {
  description = "ECS cluster that runs both services."
  value       = aws_ecs_cluster.main.name
}

output "log_group" {
  description = "CloudWatch log group for both services."
  value       = aws_cloudwatch_log_group.main.name
}

output "database_endpoint" {
  description = "Host and port of the managed Postgres. Reachable from the app tasks only."
  value       = aws_db_instance.main.endpoint
}

output "database_owner_secret_arn" {
  description = "Secret that AWS manages for the database owner password. Needed to run the SQL in infra/postgres/init, which creates the two roles, and to fill admin_database_url."
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "secrets_to_fill" {
  description = "Secrets that are empty after apply. Set each one with the AWS CLI before the app can start."
  value = {
    model_key          = aws_secretsmanager_secret.model_key.arn
    database_url       = aws_secretsmanager_secret.database_url.arn
    admin_database_url = aws_secretsmanager_secret.admin_database_url.arn
  }
}

output "migrate_task_definition" {
  description = "The one-off task that creates the tables. It alone is given the owner connection."
  value       = aws_ecs_task_definition.migrate.arn
}

output "migrate_command" {
  description = "How to run the migration task. Run it before the app's first start and before each release that changes the schema."
  value = join(" ", [
    "aws ecs run-task",
    "--cluster ${aws_ecs_cluster.main.name}",
    "--launch-type FARGATE",
    "--task-definition ${aws_ecs_task_definition.migrate.family}",
    "--network-configuration 'awsvpcConfiguration={subnets=[${join(",", local.subnet_ids)}],securityGroups=[${aws_security_group.app.id}],assignPublicIp=ENABLED}'",
  ])
}
