#############################################################################
# Estado de Terraform
#
# El estado vive en local, en este mismo directorio, y NO entra al
# repositorio: .gitignore excluye *.tfstate porque contiene en claro la
# contrasena de RDS, las de los tres usuarios de Cognito y el token de k3s.
#
# Por que local y no S3:
#
#   El enunciado pide "state propio", no remoto. Un backend en S3 necesita
#   un bucket y una tabla de bloqueo creados ANTES de este Terraform, es
#   decir un segundo despliegue que hay que mantener y destruir aparte. Para
#   un entorno que se levanta y se destruye el mismo dia, y que gestiona una
#   sola persona, eso añade piezas sin resolver ningun problema real: no hay
#   concurrencia que bloquear ni equipo con quien compartir el estado.
#
#   El estado local tiene una pega que conviene decir en voz alta: si se
#   borra el archivo con recursos vivos, Terraform pierde la pista y hay que
#   limpiarlos a mano. Por eso "make down" existe y por eso
#   "make verificar-limpieza" cuenta lo que queda despues.
#
# Cuando SI tocaria mover a S3: mas de una persona aplicando, o un entorno
# que sobreviva a la maquina donde se ejecuto. En ese caso basta con
# descomentar el bloque de abajo y ejecutar "terraform init -migrate-state".
#############################################################################

terraform {
  # required_version y required_providers estan en providers.tf, para que
  # haya un unico sitio donde mirar las versiones.

  # Backend local explicito. Terraform lo usaria igualmente por defecto, pero
  # declararlo deja constancia de que es una decision y no un descuido.
  backend "local" {
    path = "terraform.tfstate"
  }

  # backend "s3" {
  #   bucket       = "qai-demo-tfstate-<sufijo>"
  #   key          = "cloud-project/terraform.tfstate"
  #   region       = "us-east-1"
  #   encrypt      = true
  #   use_lockfile = true # bloqueo nativo de S3: ya no hace falta DynamoDB
  # }
}
