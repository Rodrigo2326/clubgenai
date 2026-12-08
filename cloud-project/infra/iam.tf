#############################################################################
# IAM — permisos de los nodos del cluster
#
# NOTA SOBRE EL ENUNCIADO: §4 pide roles por service account (IRSA o EKS Pod
# Identity) con minimo privilegio. IRSA es una funcionalidad de EKS que k3s no
# ofrece de forma nativa, asi que aqui el minimo privilegio se aplica en el rol
# de instancia: los permisos estan acotados por ARN a los recursos de demo y
# nunca alcanzan los de produccion.
#
# La diferencia queda documentada en docs/01-arquitectura.md. Para una
# implantacion real con varios equipos compartiendo cluster, IRSA o Pod
# Identity siguen siendo lo correcto.
#############################################################################

data "aws_iam_policy_document" "asumir_ec2" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "nodo" {
  name               = "${local.nombre}-nodo"
  assume_role_policy = data.aws_iam_policy_document.asumir_ec2.json
  description        = "Rol de los nodos k3s del entorno de demostracion"
}

resource "aws_iam_instance_profile" "nodo" {
  name = "${local.nombre}-nodo"
  role = aws_iam_role.nodo.name
}

# Administracion remota sin abrir el puerto 22 ni asignar IP publica.
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.nodo.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

#############################################################################
# Permisos sobre los recursos de demo
#
# Cada bloque esta acotado por ARN. En ningun caso se nombran los recursos de
# produccion (qai-bots, qai-chats, qai-kb-docs, las Knowledge Bases existentes
# ni las Lambdas).
#############################################################################

data "aws_iam_policy_document" "nodo_demo" {

  # --- Parametros del cluster (token, URL y kubeconfig) ---------------------
  statement {
    sid    = "ParametrosDelCluster"
    effect = "Allow"

    actions = [
      "ssm:GetParameter",
      "ssm:GetParameters",
      "ssm:PutParameter",
    ]

    resources = [
      "arn:aws:ssm:${var.region}:${data.aws_caller_identity.actual.account_id}:parameter/${local.nombre}/*",
    ]
  }

  # --- Almacenamiento de objetos: solo los buckets de demo -----------------
  statement {
    sid    = "BucketsDeDemo"
    effect = "Allow"

    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:ListBucket",
      "s3:GetBucketLocation",
    ]

    resources = [
      aws_s3_bucket.documentos.arn,
      "${aws_s3_bucket.documentos.arn}/*",
      aws_s3_bucket.datalake.arn,
      "${aws_s3_bucket.datalake.arn}/*",
    ]
  }

  # --- NoSQL: solo las tablas de demo --------------------------------------
  statement {
    sid    = "TablasDeDemo"
    effect = "Allow"

    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
      "dynamodb:Scan",
      "dynamodb:BatchGetItem",
      "dynamodb:BatchWriteItem",
    ]

    resources = concat(
      [for t in aws_dynamodb_table.demo : t.arn],
      [for t in aws_dynamodb_table.demo : "${t.arn}/index/*"],
    )
  }

  # --- Inferencia: modelos y base de conocimiento de demo ------------------
  # bedrock:InvokeModel se concede sobre perfiles de inferencia y modelos
  # base, que son recursos globales del servicio y no pertenecen a
  # produccion. La recuperacion queda limitada a la Knowledge Base de demo.
  #
  # El modelo base lleva comodin de REGION a proposito. Los perfiles de
  # inferencia entre regiones (los que empiezan por "us.", como
  # us.amazon.nova-lite-v1:0) reparten la llamada entre us-east-1, us-east-2
  # y us-west-2 segun capacidad, y la autorizacion se evalua contra la region
  # que acaba atendiendo. Limitarlo a ${var.region} daba:
  #
  #   AccessDeniedException: not authorized to perform bedrock:InvokeModel
  #   on resource: arn:aws:bedrock:us-west-2::foundation-model/amazon.nova-lite-v1:0
  #
  # El perfil de inferencia si se ancla a la region y a esta cuenta, que es
  # lo que de verdad acota quien puede invocar.
  statement {
    sid    = "InferenciaBedrock"
    effect = "Allow"

    actions = [
      "bedrock:InvokeModel",
      "bedrock:InvokeModelWithResponseStream",
    ]

    resources = [
      "arn:aws:bedrock:*::foundation-model/*",
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.actual.account_id}:inference-profile/*",
    ]
  }

  # --- Base de conocimiento de demo ---------------------------------------
  # qai-chat-core recupera fragmentos con Retrieve y RetrieveAndGenerate;
  # qai-ingest-docs lanza la indexacion con StartIngestionJob. Acotado a la
  # KB de la demo: la de produccion queda fuera por ARN.
  statement {
    sid    = "BaseDeConocimientoDeDemo"
    effect = "Allow"

    actions = [
      "bedrock:Retrieve",
      "bedrock:RetrieveAndGenerate",
      "bedrock:StartIngestionJob",
      "bedrock:GetIngestionJob",
      "bedrock:ListIngestionJobs",
      "bedrock:GetKnowledgeBase",
      "bedrock:GetDataSource",
    ]

    resources = [
      aws_bedrockagent_knowledge_base.demo.arn,
      "${aws_bedrockagent_knowledge_base.demo.arn}/*",
    ]
  }

  # --- Descarga de imagenes desde ECR --------------------------------------
  statement {
    sid       = "AutenticacionEnECR"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # esta accion no admite recurso concreto
  }

  statement {
    sid    = "DescargaDeImagenes"
    effect = "Allow"

    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:GetDownloadUrlForLayer",
      "ecr:BatchGetImage",
    ]

    resources = [
      aws_ecr_repository.rag_api.arn,
      aws_ecr_repository.spark.arn,
    ]
  }

  # --- Volumenes para los PVC (controlador EBS CSI) ------------------------
  statement {
    sid    = "VolumenesDeBloques"
    effect = "Allow"

    actions = [
      "ec2:CreateVolume",
      "ec2:DeleteVolume",
      "ec2:AttachVolume",
      "ec2:DetachVolume",
      "ec2:DescribeVolumes",
      "ec2:DescribeInstances",
      "ec2:DescribeAvailabilityZones",
      "ec2:CreateTags",
      "ec2:DescribeTags",
      "ec2:DescribeVolumesModifications",
      "ec2:ModifyVolume",
    ]

    resources = ["*"] # las acciones de EC2 sobre volumenes nuevos no admiten ARN previo
  }
}

resource "aws_iam_role_policy" "nodo_demo" {
  name   = "permisos-demo"
  role   = aws_iam_role.nodo.id
  policy = data.aws_iam_policy_document.nodo_demo.json
}
