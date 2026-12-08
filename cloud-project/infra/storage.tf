#############################################################################
# Modulo 1 — Almacenamiento de objetos y NoSQL
#
# Cubre dos de los cuatro tipos de almacenamiento que pide la rubrica:
#
#   Objetos -> S3 (documentos de demo y data lake del job de Spark)
#   NoSQL   -> DynamoDB (mismo esquema que produccion, datos distintos)
#
# Los otros dos:
#   Bloques -> EBS, en rds.tf y en los discos de los nodos (ver k3s.tf)
#   SQL     -> RDS PostgreSQL, en rds.tf
#
# IMPORTANTE: estas tablas son NUEVAS. Replican el esquema de claves e indices
# de las de produccion para que el codigo de las Lambdas funcione sin tocarlo,
# pero no contienen ni un solo dato real de usuario.
#############################################################################

#############################################################################
# Objetos — S3
#############################################################################

resource "aws_s3_bucket" "documentos" {
  bucket        = "qai-demo-docs-${local.sufijo}"
  force_destroy = true # entorno efimero: "make down" debe poder vaciarlo

  tags = {
    Name      = "qai-demo-docs"
    contenido = "normativa ficticia de CAJA MUNICIPAL ICA"
  }
}

resource "aws_s3_bucket" "datalake" {
  bucket        = "qai-demo-datalake-${local.sufijo}"
  force_destroy = true

  tags = {
    Name      = "qai-demo-datalake"
    contenido = "logs de auditoria sinteticos y resultados de Spark"
  }
}

# Cifrado, bloqueo de acceso publico y versionado en ambos buckets.
locals {
  buckets = {
    documentos = aws_s3_bucket.documentos.id
    datalake   = aws_s3_bucket.datalake.id
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "buckets" {
  for_each = local.buckets
  bucket   = each.value

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "buckets" {
  for_each = local.buckets
  bucket   = each.value

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "buckets" {
  for_each = local.buckets
  bucket   = each.value

  versioning_configuration {
    status = "Enabled"
  }
}

# Con versionado activo, "make down" dejaria versiones antiguas cobrando si no
# se limpian. Esta regla las caduca sola.
resource "aws_s3_bucket_lifecycle_configuration" "buckets" {
  for_each = local.buckets
  bucket   = each.value

  rule {
    id     = "caducar-versiones-antiguas"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 1
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.buckets]
}

#############################################################################
# NoSQL — DynamoDB
#
# Esquema copiado de produccion (claves e indices), verificado con
# describe-table durante la Fase 0. Ver docs/00-descubrimiento.md §8.
#
# Modo PAY_PER_REQUEST: sin capacidad aprovisionada, no cuesta nada en reposo.
#############################################################################

locals {
  tablas_demo = {
    bots = {
      clave_particion = "botId"
      clave_orden     = null
    }
    chats = {
      clave_particion = "chatId"
      clave_orden     = null
    }
    kb_folders = {
      clave_particion = "pk"
      clave_orden     = "sk"
    }
    session_attachments = {
      clave_particion = "pk"
      clave_orden     = "sk"
    }
  }
}

resource "aws_dynamodb_table" "demo" {
  for_each = local.tablas_demo

  name         = "qai-demo-${replace(each.key, "_", "-")}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = each.value.clave_particion
  range_key    = each.value.clave_orden

  attribute {
    name = each.value.clave_particion
    type = "S"
  }

  dynamic "attribute" {
    for_each = each.value.clave_orden == null ? [] : [each.value.clave_orden]

    content {
      name = attribute.value
      type = "S"
    }
  }

  # La tabla de chats necesita el indice por sesion: qai-chat-core consulta el
  # historial de la conversacion por sessionId ordenado por createdAt.
  #
  # createdAt es NUMERO, no cadena. El handler guarda una marca de tiempo
  # epoch y la tabla de produccion lo declara como N. Declararlo como S hacia
  # que cada turno fallara al guardarse:
  #
  #   SAVE_CHAT_ERROR: ValidationException: Type mismatch for Index Key
  #   createdAt Expected: S Actual: N
  #
  # Y no se notaba en la respuesta: el handler atrapa el error, lo imprime y
  # devuelve 200. Solo aparecio al contar los registros de la tabla.
  dynamic "attribute" {
    for_each = each.key == "chats" ? { sessionId = "S", createdAt = "N" } : {}

    content {
      name = attribute.key
      type = attribute.value
    }
  }

  dynamic "global_secondary_index" {
    for_each = each.key == "chats" ? [1] : []

    content {
      name            = "sessionId-createdAt-index"
      hash_key        = "sessionId"
      range_key       = "createdAt"
      projection_type = "ALL"
    }
  }

  tags = {
    Name = "qai-demo-${replace(each.key, "_", "-")}"
    # Sin comas: DynamoDB solo admite letras, numeros, espacios y
    # + - = . _ : / @ en el valor de una etiqueta. Con la coma, CreateTable
    # devuelve ValidationException y la tabla no llega a crearse.
    espejo = "esquema de la tabla de produccion - sin sus datos"
  }
}
