#############################################################################
# Presupuesto y control de gasto
#
# Primera linea de defensa contra el riesgo real de este proyecto: olvidar el
# entorno encendido. El enunciado pide avisos a 15 y 30 USD; se anade un
# tercero al 50 % del primero para enterarse antes de llegar al limite.
#
# El presupuesto filtra por la etiqueta proyecto=cloud-demo, de modo que no
# mezcla este gasto con el de clubgenai ni con el de SCL.
#############################################################################

resource "aws_budgets_budget" "demo" {
  name         = "${local.nombre}-mensual"
  budget_type  = "COST"
  limit_amount = tostring(var.umbral_presupuesto_alto)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:proyecto$cloud-demo"]
  }

  # Aviso temprano: la mitad del primer umbral.
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = (var.umbral_presupuesto_bajo / 2 / var.umbral_presupuesto_alto) * 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.correo_alertas]
  }

  # Umbral bajo del enunciado (15 USD por defecto).
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = (var.umbral_presupuesto_bajo / var.umbral_presupuesto_alto) * 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.correo_alertas]
  }

  # Umbral alto del enunciado (30 USD por defecto).
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.correo_alertas]
  }

  # Aviso por proyeccion: avisa antes de que el gasto llegue, no despues.
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.correo_alertas]
  }
}

#############################################################################
# Red de seguridad: apagado automatico
#
# Los avisos de presupuesto llegan con horas de retraso y no detienen nada.
# Esta regla apaga el cluster todos los dias de madrugada, de modo que un
# olvido cueste unas horas y no un mes.
#
# Apaga EC2 (nodos y NAT); la base de datos se detiene aparte porque la accion
# es distinta. El grupo de escalado se lleva a cero para que no reponga los
# nodos que se acaban de apagar.
#############################################################################

data "aws_iam_policy_document" "asumir_scheduler" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.actual.account_id]
    }
  }
}

resource "aws_iam_role" "apagado" {
  name               = "${local.nombre}-apagado"
  assume_role_policy = data.aws_iam_policy_document.asumir_scheduler.json
  description        = "Apaga el entorno de demostracion cada madrugada"
}

data "aws_iam_policy_document" "apagado" {
  statement {
    sid       = "LlevarGrupoACero"
    effect    = "Allow"
    actions   = ["autoscaling:UpdateAutoScalingGroup"]
    resources = [aws_autoscaling_group.k3s_agentes.arn]
  }

  statement {
    sid    = "ApagarInstancias"
    effect = "Allow"

    actions = ["ec2:StopInstances"]

    resources = [
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.actual.account_id}:instance/*",
    ]

    # Acotado por etiqueta: no puede tocar nada que no sea de este proyecto.
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/proyecto"
      values   = ["cloud-demo"]
    }
  }

  statement {
    sid       = "ApagarBaseDeDatos"
    effect    = "Allow"
    actions   = ["rds:StopDBInstance"]
    resources = [aws_db_instance.analitica.arn]
  }
}

resource "aws_iam_role_policy" "apagado" {
  name   = "apagar-entorno"
  role   = aws_iam_role.apagado.id
  policy = data.aws_iam_policy_document.apagado.json
}

locals {
  # 01:00 y 01:05 hora de Peru, el mismo criterio que ya usa la cuenta para
  # clubgenai, para no tener dos convenios distintos de apagado.
  zona_horaria = "America/Lima"
}

# 1. Llevar el grupo de escalado a cero para que no reponga los nodos.
resource "aws_scheduler_schedule" "apagar_grupo" {
  name                         = "${local.nombre}-apagar-grupo"
  description                  = "Lleva a cero los nodos trabajadores del entorno de demostracion"
  schedule_expression          = "cron(0 1 * * ? *)"
  schedule_expression_timezone = local.zona_horaria

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = "arn:aws:scheduler:::aws-sdk:autoscaling:updateAutoScalingGroup"
    role_arn = aws_iam_role.apagado.arn

    input = jsonencode({
      AutoScalingGroupName = aws_autoscaling_group.k3s_agentes.name
      MinSize              = 0
      DesiredCapacity      = 0
    })

    retry_policy {
      maximum_retry_attempts = 0
    }
  }
}

# 2. Apagar el nodo servidor y la instancia NAT.
resource "aws_scheduler_schedule" "apagar_instancias" {
  name                         = "${local.nombre}-apagar-instancias"
  description                  = "Apaga el nodo servidor de k3s y la instancia NAT"
  schedule_expression          = "cron(2 1 * * ? *)"
  schedule_expression_timezone = local.zona_horaria

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ec2:stopInstances"
    role_arn = aws_iam_role.apagado.arn

    input = jsonencode({
      InstanceIds = [
        aws_instance.k3s_servidor.id,
        aws_instance.nat.id,
      ]
    })

    retry_policy {
      maximum_retry_attempts = 0
    }
  }
}

# 3. Apagar la base de datos.
resource "aws_scheduler_schedule" "apagar_rds" {
  name                         = "${local.nombre}-apagar-rds"
  description                  = "Apaga PostgreSQL del entorno de demostracion"
  schedule_expression          = "cron(5 1 * * ? *)"
  schedule_expression_timezone = local.zona_horaria

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = "arn:aws:scheduler:::aws-sdk:rds:stopDBInstance"
    role_arn = aws_iam_role.apagado.arn

    input = jsonencode({
      DbInstanceIdentifier = aws_db_instance.analitica.id
    })

    retry_policy {
      maximum_retry_attempts = 0
    }
  }
}
