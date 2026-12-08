#############################################################################
# Cognito — user pool EXCLUSIVO de la demostracion
#
# ACLARACION IMPORTANTE (ver docs/00-descubrimiento.md §5):
# clubgenai.com NO usa Cognito. Su autenticacion real es Google OAuth 2.0 en
# el servidor Express, y las Lambdas se protegen con firma SigV4 (AWS_IAM).
# No existe ningun user pool en produccion.
#
# Este user pool es NUEVO y solo sirve al entorno de demostracion: da al
# adaptador HTTP un emisor de JWT contra el que validar, que es lo que pide
# §5.1.3 del enunciado. No toca nada de produccion.
#
# Costo: 0 USD a este volumen (la capa gratuita de Cognito cubre de sobra
# tres usuarios de prueba).
#############################################################################

resource "aws_cognito_user_pool" "demo" {
  name = "${local.nombre}-usuarios"

  # Los usuarios de prueba los crea el equipo; nadie debe poder registrarse.
  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  schema {
    name                = "area"
    attribute_data_type = "String"
    mutable             = true
    required            = false

    string_attribute_constraints {
      min_length = 1
      max_length = 64
    }
  }

  tags = {
    Name  = "${local.nombre}-usuarios"
    scope = "solo-demostracion-produccion-usa-Google-OAuth"
  }
}

resource "aws_cognito_user_pool_client" "demo" {
  name         = "${local.nombre}-cliente"
  user_pool_id = aws_cognito_user_pool.demo.id

  generate_secret = false

  # USER_PASSWORD_AUTH permite que k6 obtenga un token con usuario y
  # contrasena durante la prueba de carga, sin navegador de por medio.
  explicit_auth_flows = [
    "ALLOW_USER_PASSWORD_AUTH",
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  access_token_validity  = 8 # horas: cubre una jornada de sustentacion
  id_token_validity      = 8
  refresh_token_validity = 1 # dia

  token_validity_units {
    access_token  = "hours"
    id_token      = "hours"
    refresh_token = "days"
  }
}

#############################################################################
# Usuarios de prueba
#
# Perfiles de CAJA MUNICIPAL ICA, coherentes con las areas del caso: Creditos,
# Cumplimiento (PLAFT) y Operaciones. Son identidades ficticias creadas para
# la demostracion.
#
# Las contrasenas se generan aqui y quedan en el state de Terraform, que esta
# ignorado por git. Se consultan con "terraform output -json usuarios_demo".
#############################################################################

locals {
  usuarios_demo = {
    "creditos@cmica-demo.pe"     = "Creditos"
    "cumplimiento@cmica-demo.pe" = "Cumplimiento"
    "operaciones@cmica-demo.pe"  = "Operaciones"
  }
}

resource "random_password" "usuarios" {
  for_each = local.usuarios_demo

  length           = 16
  special          = true
  override_special = "!#%*-_"
  min_lower        = 2
  min_upper        = 2
  min_numeric      = 2
}

resource "aws_cognito_user" "demo" {
  for_each = local.usuarios_demo

  user_pool_id = aws_cognito_user_pool.demo.id
  username     = each.key

  attributes = {
    email          = each.key
    email_verified = true
    "custom:area"  = each.value
  }

  password       = random_password.usuarios[each.key].result
  message_action = "SUPPRESS" # no enviar correos: son buzones ficticios
}
