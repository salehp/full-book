# Secrets. Terraform creates the containers. No secret value is ever written
# to the state file.

# The model provider key. Empty after apply. Set it with the AWS CLI.
resource "aws_secretsmanager_secret" "model_key" {
  name_prefix             = "${var.name}/model-key-"
  description             = "API key for the model provider"
  recovery_window_in_days = 7
}

# Two database connection strings. Both are empty after apply. Set them after
# running the SQL in infra/postgres/init once, which creates the two roles.
#
# The app runs as fullbook_app, which cannot update or delete audit rows.
resource "aws_secretsmanager_secret" "database_url" {
  name_prefix             = "${var.name}/database-url-"
  description             = "Connection string for the role the app runs as"
  recovery_window_in_days = 7
}

# The owner role creates the tables. Only the migration task reads this
# secret, through its own execution role. The app's tasks cannot read it.
resource "aws_secretsmanager_secret" "admin_database_url" {
  name_prefix             = "${var.name}/admin-database-url-"
  description             = "Connection string for the role that owns the tables"
  recovery_window_in_days = 7
}

# The key that signs approval tokens. The app signs with it and the drafts
# gateway verifies with it. Nobody needs to know it, so it is generated here
# and passed straight to Secrets Manager through a write-only argument.
resource "aws_secretsmanager_secret" "approval_signing_key" {
  name_prefix             = "${var.name}/approval-signing-key-"
  description             = "HMAC key for approval tokens"
  recovery_window_in_days = 7
}

ephemeral "random_password" "approval_signing_key" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret_version" "approval_signing_key" {
  secret_id        = aws_secretsmanager_secret.approval_signing_key.id
  secret_string_wo = ephemeral.random_password.approval_signing_key.result
  # Raise this number to rotate the key.
  secret_string_wo_version = 1
}

# The key that signs the caller token on every tool call from the app to the
# gateways. It is a different key from the approval key. Generated here, like
# the approval key.
resource "aws_secretsmanager_secret" "caller_signing_key" {
  name_prefix             = "${var.name}/caller-signing-key-"
  description             = "HMAC key for the caller token on tool calls"
  recovery_window_in_days = 7
}

ephemeral "random_password" "caller_signing_key" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret_version" "caller_signing_key" {
  secret_id                = aws_secretsmanager_secret.caller_signing_key.id
  secret_string_wo         = ephemeral.random_password.caller_signing_key.result
  secret_string_wo_version = 1
}

# What the gateways' admin reset must carry. Outside dev the gateways refuse to
# start on the public default, so a value is generated. Nothing here is given
# it, because the demo reset job is not deployed.
resource "aws_secretsmanager_secret" "gateways_admin_secret" {
  name_prefix             = "${var.name}/gateways-admin-secret-"
  description             = "Secret for the gateways' admin reset, which nothing here calls"
  recovery_window_in_days = 7
}

ephemeral "random_password" "gateways_admin_secret" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret_version" "gateways_admin_secret" {
  secret_id                = aws_secretsmanager_secret.gateways_admin_secret.id
  secret_string_wo         = ephemeral.random_password.gateways_admin_secret.result
  secret_string_wo_version = 1
}
