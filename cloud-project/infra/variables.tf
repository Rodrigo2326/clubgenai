#############################################################################
# Variables del entorno de demostracion
#
# Los valores por defecto estan elegidos para que una sesion de 4 horas cueste
# menos de 1 USD. Ver cloud-project/README.md para el desglose.
#############################################################################

variable "region" {
  description = "Region de AWS. La misma que produccion para que Bedrock y los modelos esten disponibles."
  type        = string
  default     = "us-east-1"
}

variable "cidr_vpc" {
  description = "Rango de la VPC de demo. Distinto de cualquier rango existente en la cuenta."
  type        = string
  default     = "10.20.0.0/16"

  validation {
    condition     = can(cidrhost(var.cidr_vpc, 0))
    error_message = "cidr_vpc debe ser un bloque CIDR valido."
  }
}

variable "subredes_publicas" {
  description = "Subredes publicas: alojan la instancia NAT. Una por zona."
  type        = list(string)
  default     = ["10.20.1.0/24", "10.20.2.0/24"]
}

variable "subredes_privadas" {
  description = "Subredes privadas: alojan los nodos k3s y la base de datos. Una por zona."
  type        = list(string)
  default     = ["10.20.11.0/24", "10.20.12.0/24"]
}

#############################################################################
# Cluster k3s
#
# Se eligio k3s sobre EC2 en lugar de EKS por costo: el plano de control de EKS
# cuesta 0,10 USD/hora y NO se puede detener (solo crear o destruir), lo que
# hace inviable el limite de 1 USD por sesion. k3s da el mismo Kubernetes
# (Deployments, replicas, HPA, Services, Ingress, NetworkPolicy, cuotas) sobre
# instancias que si se pueden apagar. La justificacion completa esta en
# docs/01-arquitectura.md.
#############################################################################

variable "tipo_instancia_servidor" {
  description = "Tipo de instancia del nodo servidor de k3s (plano de control, tambien ejecuta pods)."
  type        = string
  default     = "t3.medium" # 2 vCPU, 4 GiB — 0,0416 USD/hora
}

variable "tipo_instancia_agente" {
  description = "Tipo de instancia de los nodos trabajadores de k3s."
  type        = string
  default     = "t3.medium" # 2 vCPU, 4 GiB — 0,0416 USD/hora
}

variable "agentes_deseados" {
  description = "Nodos trabajadores al levantar el entorno. Con 2 hay 6 vCPU totales en el cluster."
  type        = number
  default     = 2
}

variable "agentes_minimos" {
  description = "Minimo del Auto Scaling Group. Con 1 el cluster sigue en pie si cae un nodo."
  type        = number
  default     = 1
}

variable "agentes_maximos" {
  description = "Maximo del Auto Scaling Group. Permite demostrar escalado horizontal de nodos."
  type        = number
  default     = 3
}

variable "version_k3s" {
  description = "Version de k3s a instalar. Fijada para que el entorno sea reproducible."
  type        = string
  default     = "v1.31.4+k3s1"
}

variable "disco_nodo_gb" {
  description = "Tamano del disco de cada nodo. 20 GiB bastan para las imagenes y los volumenes locales."
  type        = number
  default     = 20
}

#############################################################################
# Base de datos (almacenamiento SQL de la rubrica)
#############################################################################

variable "clase_rds" {
  description = "Clase de la instancia RDS que guarda los resultados agregados del job de Spark."
  type        = string
  default     = "db.t4g.micro" # 0,016 USD/hora
}

variable "rds_almacenamiento_gb" {
  description = "Almacenamiento de RDS. 20 GiB es el minimo que admite PostgreSQL."
  type        = number
  default     = 20
}

variable "rds_usuario" {
  description = "Usuario maestro de PostgreSQL."
  type        = string
  default     = "qaidemo"
}

#############################################################################
# Presupuesto
#############################################################################

variable "correo_alertas" {
  description = "Correo que recibe las alertas de presupuesto. Obligatorio: sin el no hay aviso de gasto."
  type        = string

  validation {
    condition     = can(regex("^[^@]+@[^@]+\\.[^@]+$", var.correo_alertas))
    error_message = "correo_alertas debe ser una direccion de correo valida."
  }
}

variable "umbral_presupuesto_bajo" {
  description = "Primer aviso de gasto mensual, en USD."
  type        = number
  default     = 15
}

variable "umbral_presupuesto_alto" {
  description = "Segundo aviso de gasto mensual, en USD."
  type        = number
  default     = 30
}

#############################################################################
# Acceso
#############################################################################

variable "mi_ip_cidr" {
  description = <<-EOT
    Tu IP publica en formato CIDR (ej. "<IP_DEL_ADMINISTRADOR>/32"), unica autorizada a
    alcanzar el Ingress del cluster. Dejar vacio expone el servicio a Internet;
    solo tiene sentido el dia de la sustentacion si se accede desde otra red.
  EOT
  type        = string
  default     = ""
}
