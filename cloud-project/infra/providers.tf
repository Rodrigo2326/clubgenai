#############################################################################
# Proveedores y backend
#
# El state vive en local (cloud-project/infra/terraform.tfstate), separado por
# completo de cualquier otro state del proyecto. No hay backend remoto a
# proposito: este entorno se crea y se destruye el mismo dia, y un bucket de
# state seria un recurso mas que pagar y recordar borrar.
#
# IMPORTANTE: este Terraform NO gestiona ningun recurso de produccion de
# clubgenai. No hay un solo "data" source ni "import" que apunte a las Lambdas,
# API Gateway, tablas DynamoDB, buckets o Knowledge Bases existentes.
#############################################################################

terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source = "hashicorp/aws"
      # 6.x es necesaria para los recursos de S3 Vectors y para
      # s3_vectors_configuration en la base de conocimiento: la serie 5
      # no los conoce.
      version = "~> 6.0"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.region

  # Toda la infraestructura de demo queda marcada. Permite localizarla,
  # calcular su costo por separado en Cost Explorer y borrarla sin dudas.
  default_tags {
    tags = {
      proyecto = "cloud-demo"
      curso    = "servicios-cloud"
      entorno  = "demo"
      caso     = "caja-municipal-ica"
      gestion  = "terraform"
    }
  }
}

# Datos de la propia sesion (no de recursos de produccion).
data "aws_caller_identity" "actual" {}
data "aws_region" "actual" {}

# Zonas de disponibilidad reales de la region, para no fijarlas a mano.
data "aws_availability_zones" "disponibles" {
  state = "available"

  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

# Sufijo aleatorio corto para los nombres que deben ser unicos globalmente
# (buckets de S3, sobre todo).
resource "random_string" "sufijo" {
  length  = 6
  lower   = true
  upper   = false
  numeric = true
  special = false
}

locals {
  sufijo = random_string.sufijo.result
  azs    = slice(data.aws_availability_zones.disponibles.names, 0, 2)

  nombre = "qai-demo"

  # Se repiten en recursos que no heredan default_tags (p. ej. los tags de
  # propagacion del Auto Scaling Group).
  etiquetas = {
    proyecto = "cloud-demo"
    curso    = "servicios-cloud"
    entorno  = "demo"
    caso     = "caja-municipal-ica"
  }
}
