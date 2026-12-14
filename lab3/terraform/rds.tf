resource "random_password" "db" {
  length           = 24
  special          = true
  override_special = "-_.~"
}

resource "aws_db_subnet_group" "main" {
  name       = "${local.name}-db"
  subnet_ids = aws_subnet.main[*].id
}

resource "aws_db_parameter_group" "main" {
  name   = "${local.name}-pg16"
  family = "postgres16"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
}

resource "aws_db_instance" "main" {
  identifier     = "${local.name}-pg-${local.suffix}"
  engine         = "postgres"
  engine_version = "16"
  instance_class = "db.t4g.micro"

  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  db_name  = "telemetry"
  username = "lab3admin"
  password = random_password.db.result

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  parameter_group_name   = aws_db_parameter_group.main.name
  publicly_accessible    = var.admin_ip != ""
  multi_az               = false

  backup_retention_period = 1
  skip_final_snapshot     = true
  deletion_protection     = false
  apply_immediately       = true
}

locals {
  pg_dsn = join(" ", [
    "host=${aws_db_instance.main.address}",
    "port=${aws_db_instance.main.port}",
    "dbname=${aws_db_instance.main.db_name}",
    "user=${aws_db_instance.main.username}",
    "password=${random_password.db.result}",
    "sslmode=require",
  ])
}
