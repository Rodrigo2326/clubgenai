#############################################################################
# Salidas
#
# Lo que necesitan el Makefile, los manifiestos de Kubernetes y la persona que
# sustenta el proyecto.
#############################################################################

output "url_aplicacion" {
  description = "Punto de entrada publico del entorno. Aqui apunta la prueba de carga con k6."
  value       = "http://${aws_lb.demo.dns_name}"
}

output "id_vpc" {
  description = "Identificador de la VPC de demostracion."
  value       = aws_vpc.demo.id
}

output "subredes_publicas" {
  description = "Subredes publicas (balanceador e instancia NAT)."
  value       = aws_subnet.publica[*].id
}

output "subredes_privadas" {
  description = "Subredes privadas (nodos del cluster y base de datos)."
  value       = aws_subnet.privada[*].id
}

#############################################################################
# Acceso al cluster
#############################################################################

output "id_nodo_servidor" {
  description = "Instancia del nodo servidor. Se usa para abrir el tunel con Systems Manager."
  value       = aws_instance.k3s_servidor.id
}

output "comando_kubeconfig" {
  description = "Descarga el kubeconfig del cluster y lo deja listo para usar."

  value = join(" ", [
    "aws ssm get-parameter --name /${local.nombre}/k3s/kubeconfig",
    "--with-decryption --region ${var.region}",
    "--query Parameter.Value --output text | base64 -d > kubeconfig-demo.yaml",
  ])
}

output "comando_tunel" {
  description = "Abre un tunel local al API de Kubernetes a traves de Systems Manager, sin exponer el puerto 6443."

  value = join(" ", [
    "aws ssm start-session --target ${aws_instance.k3s_servidor.id}",
    "--document-name AWS-StartPortForwardingSession",
    "--parameters '{\"portNumber\":[\"6443\"],\"localPortNumber\":[\"6443\"]}'",
    "--region ${var.region}",
  ])
}

output "grupo_escalado" {
  description = "Grupo de escalado de los nodos trabajadores. Lo usan las pruebas de caos."
  value       = aws_autoscaling_group.k3s_agentes.name
}

#############################################################################
# Almacenamiento
#############################################################################

output "bucket_documentos" {
  description = "Bucket con la normativa ficticia de CAJA MUNICIPAL ICA."
  value       = aws_s3_bucket.documentos.id
}

output "bucket_datalake" {
  description = "Bucket con los logs de auditoria sinteticos y los resultados de Spark."
  value       = aws_s3_bucket.datalake.id
}

output "tablas_dynamodb" {
  description = "Tablas NoSQL de demostracion, con el mismo esquema que produccion."
  value       = { for k, t in aws_dynamodb_table.demo : k => t.name }
}

output "endpoint_postgres" {
  description = "Direccion de PostgreSQL. Solo alcanzable desde dentro de la VPC."
  value       = aws_db_instance.analitica.address
}

output "secreto_postgres" {
  description = "Secreto con las credenciales de PostgreSQL. Los pods lo leen desde ahi."
  value       = aws_secretsmanager_secret.rds.name
}

#############################################################################
# Imagenes e identidad
#############################################################################

output "repositorios_ecr" {
  description = "Repositorios de imagenes."

  value = {
    rag_api = aws_ecr_repository.rag_api.repository_url
    spark   = aws_ecr_repository.spark.repository_url
  }
}

output "cognito" {
  description = "User pool EXCLUSIVO de la demostracion. Produccion no usa Cognito."

  value = {
    user_pool_id = aws_cognito_user_pool.demo.id
    cliente_id   = aws_cognito_user_pool_client.demo.id
    emisor       = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.demo.id}"
  }
}

output "usuarios_demo" {
  description = "Usuarios de prueba y sus contrasenas. Consultar con: terraform output -json usuarios_demo"
  sensitive   = true

  value = {
    for correo, area in local.usuarios_demo :
    correo => {
      area       = area
      contrasena = random_password.usuarios[correo].result
    }
  }
}

#############################################################################
# Costo
#############################################################################

output "costo_estimado" {
  description = "Costo del entorno mientras esta encendido, con los valores por defecto."

  value = {
    por_hora = format("%.3f USD", (
      0.0416 * 1 +                    # nodo servidor t3.medium
      0.0416 * var.agentes_deseados + # nodos trabajadores
      0.0042 +                        # instancia NAT t4g.nano
      0.0225 +                        # balanceador
      0.016                           # PostgreSQL db.t4g.micro
    ))

    sesion_de_4_horas = format("%.2f USD", 4 * (
      0.0416 * 1 +
      0.0416 * var.agentes_deseados +
      0.0042 + 0.0225 + 0.016
    ) * 1.18) # con IGV

    en_reposo = "~0,11 USD/mes (imagenes en ECR y documentos de demo en S3) si se ejecuta 'make down'"

    aviso = "El apagado automatico de la 01:00 (hora de Peru) limita el dano de un olvido, pero no sustituye a 'make down'."
  }
}

output "base_conocimiento" {
  description = "Base de conocimiento de demo. El id alimenta KNOWLEDGE_BASE_ID del ConfigMap."
  value = {
    id         = aws_bedrockagent_knowledge_base.demo.id
    fuente_id  = aws_bedrockagent_data_source.demo.data_source_id
    indice     = aws_s3vectors_index.demo.index_name
    prefijo_s3 = "s3://${aws_s3_bucket.documentos.bucket}/normativa/"
  }
}
