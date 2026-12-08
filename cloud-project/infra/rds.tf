#############################################################################
# Modulo 1 — Almacenamiento SQL y de bloques
#
# PostgreSQL guarda los resultados agregados del job de Spark (§6 del
# enunciado) y sirve de origen de datos para Grafana. NO sustituye a ningun
# componente de QAI: la plataforma real sigue usando su propia base.
#
# Vive en subred privada, sin acceso publico, y solo la alcanza el cluster.
#############################################################################

resource "random_password" "rds" {
  length  = 24
  special = false # evita problemas de escapado en cadenas de conexion JDBC
}

# La contrasena no se escribe en el repositorio: vive en Secrets Manager y los
# pods la leen desde ahi.
resource "aws_secretsmanager_secret" "rds" {
  name                    = "${local.nombre}/rds/credenciales"
  description             = "Credenciales de PostgreSQL del entorno de demostracion"
  recovery_window_in_days = 0 # borrado inmediato con "make down", sin ventana de retencion

  tags = { Name = "${local.nombre}-rds" }
}

resource "aws_secretsmanager_secret_version" "rds" {
  secret_id = aws_secretsmanager_secret.rds.id

  secret_string = jsonencode({
    username = var.rds_usuario
    password = random_password.rds.result
    engine   = "postgres"
    host     = aws_db_instance.analitica.address
    port     = 5432
    dbname   = aws_db_instance.analitica.db_name
  })
}

resource "aws_db_subnet_group" "demo" {
  name       = "${local.nombre}-subredes"
  subnet_ids = aws_subnet.privada[*].id

  tags = { Name = "${local.nombre}-subredes-rds" }
}

resource "aws_security_group" "rds" {
  name        = "${local.nombre}-rds"
  description = "PostgreSQL de demo: solo accesible desde los nodos del cluster"
  vpc_id      = aws_vpc.demo.id

  ingress {
    description     = "PostgreSQL desde el cluster k3s"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.cluster.id]
  }

  tags = { Name = "${local.nombre}-rds" }
}

resource "aws_db_instance" "analitica" {
  identifier = "${local.nombre}-analitica"
  engine     = "postgres"
  # 17.12 es la menor de la serie 17 que RDS ofrece hoy. La 17.4 ya no
  # esta disponible: "Cannot find version 17.4 for postgres". Comprobar
  # con: aws rds describe-db-engine-versions --engine postgres
  engine_version = "17.12"
  instance_class = var.clase_rds

  db_name  = "analitica"
  username = var.rds_usuario
  password = random_password.rds.result

  # Almacenamiento de BLOQUES: gp3 cifrado. Es el tercero de los cuatro tipos
  # que pide la rubrica.
  allocated_storage = var.rds_almacenamiento_gb
  storage_type      = "gp3"
  storage_encrypted = true

  db_subnet_group_name   = aws_db_subnet_group.demo.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  publicly_accessible    = false
  multi_az               = false # entorno de demo; en produccion seria true

  # Entorno efimero: sin copias ni instantanea final, para que "make down"
  # no deje nada cobrando. No hay datos que preservar.
  backup_retention_period = 0
  skip_final_snapshot     = true
  deletion_protection     = false
  apply_immediately       = true

  # Evita que una ventana de mantenimiento encienda la instancia sola.
  auto_minor_version_upgrade = false

  tags = {
    Name    = "${local.nombre}-analitica"
    destino = "resultados agregados del job de Spark"
  }
}
