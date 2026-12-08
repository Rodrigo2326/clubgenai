#############################################################################
# Base de conocimiento propia de la demostracion
#
# Es la opcion A de la §9.1 del enunciado, que el usuario eligio: un indice
# nuevo y aislado en lugar de dar acceso de lectura al de produccion. Asi
# ninguna consulta de la demo toca el indice real.
#
# Mismo diseno que produccion, comprobado con describe sobre la KB existente:
#
#   type            VECTOR
#   almacen         S3_VECTORS
#   modelo          amazon.titan-embed-text-v2:0
#
# S3 Vectors se eligio por costo: no tiene tarifa por hora. OpenSearch
# Serverless, la alternativa habitual, cobra un minimo de 2 OCU incluso en
# reposo, unos 350 USD al mes, que para un entorno de una tarde no tiene
# ningun sentido. Aqui se paga por almacenamiento y por consulta, y con los
# pocos documentos de la demo queda en centimos.
#############################################################################

resource "aws_s3vectors_vector_bucket" "demo" {
  vector_bucket_name = "${local.nombre}-vectores-${random_string.sufijo.result}"

  tags = { Name = "${local.nombre}-vectores" }
}

resource "aws_s3vectors_index" "demo" {
  vector_bucket_name = aws_s3vectors_vector_bucket.demo.vector_bucket_name
  index_name         = "${local.nombre}-normativa"

  # 1024 es la dimension que produce titan-embed-text-v2. Si no coincide con
  # la del modelo, la ingesta falla al escribir el primer vector.
  data_type       = "float32"
  dimension       = 1024
  distance_metric = "cosine"
}

#############################################################################
# Rol que Bedrock asume para leer el bucket e indexar
#############################################################################

data "aws_iam_policy_document" "bedrock_kb_asumir" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["bedrock.amazonaws.com"]
    }

    # Sin estas dos condiciones, cualquier KB de cualquier cuenta podria
    # asumir el rol. Lo atan a esta cuenta y a este servicio.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.actual.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:bedrock:${var.region}:${data.aws_caller_identity.actual.account_id}:knowledge-base/*"]
    }
  }
}

resource "aws_iam_role" "bedrock_kb" {
  name               = "${local.nombre}-bedrock-kb"
  assume_role_policy = data.aws_iam_policy_document.bedrock_kb_asumir.json
}

data "aws_iam_policy_document" "bedrock_kb" {
  # Leer los documentos de demo. Solo ese bucket.
  statement {
    sid       = "LeerDocumentosDeDemo"
    effect    = "Allow"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = [aws_s3_bucket.documentos.arn, "${aws_s3_bucket.documentos.arn}/*"]
  }

  # Generar los embeddings. Solo el modelo que usa esta KB.
  statement {
    sid       = "GenerarEmbeddings"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"]
  }

  # Escribir y consultar el indice. Solo el de la demo.
  statement {
    sid    = "UsarElIndiceDeDemo"
    effect = "Allow"

    actions = [
      "s3vectors:PutVectors",
      "s3vectors:GetVectors",
      "s3vectors:QueryVectors",
      "s3vectors:DeleteVectors",
      "s3vectors:ListVectors",
      "s3vectors:GetIndex",
    ]

    resources = [aws_s3vectors_index.demo.index_arn]
  }
}

resource "aws_iam_role_policy" "bedrock_kb" {
  name   = "${local.nombre}-bedrock-kb"
  role   = aws_iam_role.bedrock_kb.id
  policy = data.aws_iam_policy_document.bedrock_kb.json
}

#############################################################################
# La base de conocimiento y su fuente de datos
#############################################################################

resource "aws_bedrockagent_knowledge_base" "demo" {
  name     = "${local.nombre}-normativa"
  role_arn = aws_iam_role.bedrock_kb.arn

  knowledge_base_configuration {
    type = "VECTOR"

    vector_knowledge_base_configuration {
      embedding_model_arn = "arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"
    }
  }

  storage_configuration {
    type = "S3_VECTORS"

    s3_vectors_configuration {
      index_arn = aws_s3vectors_index.demo.index_arn
    }
  }

  tags = { Name = "${local.nombre}-normativa" }

  # El rol tiene que poder leer el bucket antes de que la KB lo valide.
  depends_on = [aws_iam_role_policy.bedrock_kb]
}

resource "aws_bedrockagent_data_source" "demo" {
  knowledge_base_id = aws_bedrockagent_knowledge_base.demo.id
  name              = "${local.nombre}-documentos"

  data_source_configuration {
    type = "S3"

    s3_configuration {
      bucket_arn = aws_s3_bucket.documentos.arn

      # Solo lo que cuelgue de normativa/. El resto del bucket queda fuera.
      inclusion_prefixes = ["normativa/"]
    }
  }

  vector_ingestion_configuration {
    chunking_configuration {
      chunking_strategy = "FIXED_SIZE"

      fixed_size_chunking_configuration {
        # 150 tokens, no mas. S3 Vectors limita cada valor de metadato a
        # 2048 bytes, y Bedrock guarda el texto del fragmento como metadato.
        # Con 300 tokens, tres de los cuatro documentos fallaron al indexar:
        #
        #   Invalid record: Metadata value is invalid: exceeds 2048 byte
        #   string limit (Service: S3Vectors, Status Code: 400)
        #
        # El castellano con tablas markdown gasta mas bytes por token que el
        # ingles, asi que el margen que uno supone mirando el numero de
        # tokens no existe. Es un limite que OpenSearch Serverless no tiene:
        # parte del precio de elegir S3 Vectors por costo.
        #
        # 150 tokens tambien encaja con el contenido: son documentos
        # articulados y un trozo pequeno rara vez mezcla dos articulos.
        max_tokens         = 150
        overlap_percentage = 20
      }
    }
  }
}
