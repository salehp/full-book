# A small managed Postgres for checkpoints, plans and the audit log.

resource "aws_db_subnet_group" "main" {
  name_prefix = "${var.name}-"
  subnet_ids  = local.subnet_ids
}

resource "aws_db_instance" "main" {
  identifier_prefix = "${var.name}-"
  engine            = "postgres"
  engine_version    = "17"
  instance_class    = var.db_instance_class

  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  db_name  = "fullbook"
  username = "fullbook_owner"
  # AWS creates the owner password and keeps it in Secrets Manager.
  # It never appears in this configuration or in the state file.
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.database.id]
  publicly_accessible    = false

  # Backups are not covered. All data is generated and can be made again.
  backup_retention_period = 0
  skip_final_snapshot     = true
  deletion_protection     = false
}
