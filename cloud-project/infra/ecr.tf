#############################################################################
# Registro de imagenes
#
# Dos repositorios: la API del chatbot y el job de Spark. Son lo unico del
# entorno que sigue existiendo despues de "make down", y a proposito: volver a
# construir y subir las imagenes son 10 minutos que no interesa repetir el dia
# de la sustentacion.
#
# Costo en reposo: alrededor de 0,10 USD al mes por unos cientos de MB.
#############################################################################

resource "aws_ecr_repository" "rag_api" {
  name                 = "qai/rag-api"
  image_tag_mutability = "MUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }

  tags = {
    Name      = "qai-rag-api"
    contenido = "handler de qai-chat-core sin modificar + adaptador HTTP"
  }
}

resource "aws_ecr_repository" "spark" {
  name                 = "qai/spark"
  image_tag_mutability = "MUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }

  tags = {
    Name      = "qai-spark"
    contenido = "Apache Spark con hadoop-aws y el job de analitica"
  }
}

# Conservar solo las ultimas imagenes evita que el repositorio engorde entre
# iteraciones y que el costo en reposo crezca sin darse cuenta.
locals {
  politica_retencion = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Conservar unicamente las 3 imagenes mas recientes"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 3
      }
      action = { type = "expire" }
    }]
  })
}

resource "aws_ecr_lifecycle_policy" "rag_api" {
  repository = aws_ecr_repository.rag_api.name
  policy     = local.politica_retencion
}

resource "aws_ecr_lifecycle_policy" "spark" {
  repository = aws_ecr_repository.spark.name
  policy     = local.politica_retencion
}
