#############################################################################
# Modulo 2 — Cluster Kubernetes (k3s sobre EC2)
#
# Un nodo servidor (plano de control, tambien ejecuta pods) y un Auto Scaling
# Group de nodos trabajadores. Todos en subredes privadas, sin IP publica, y
# administrados por AWS Systems Manager.
#
# Por que k3s y no EKS: el plano de control de EKS cuesta 0,10 USD/hora y no
# admite apagado — solo crear o destruir. Con el limite de 1 USD por sesion
# fijado para este proyecto, EKS se come el presupuesto antes de encender un
# solo nodo. k3s es Kubernetes certificado por la CNCF: mismos Deployments,
# ReplicaSets, Services, Ingress, HPA, NetworkPolicy y ResourceQuota.
#
# El Auto Scaling Group no es decorativo: es lo que permite la prueba de caos
# del enunciado (terminar una instancia y ver que el grupo la repone y el nodo
# se reincorpora solo al cluster).
#############################################################################

data "aws_ssm_parameter" "al2023_x86" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

#############################################################################
# Grupo de seguridad del cluster
#############################################################################

resource "aws_security_group" "cluster" {
  name        = "${local.nombre}-cluster"
  description = "Nodos k3s: trafico entre nodos y entrada desde el balanceador"
  vpc_id      = aws_vpc.demo.id

  egress {
    description = "Salida a Internet por la instancia NAT (imagenes, APIs de AWS)"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${local.nombre}-cluster" }
}

# Trafico libre entre nodos del cluster: k3s necesita 6443 (API), 8472/UDP
# (red flannel), 10250 (kubelet) y los NodePort. Se permite todo dentro del
# propio grupo en lugar de enumerar puertos, que es lo habitual en k3s.
resource "aws_security_group_rule" "cluster_interno" {
  type                     = "ingress"
  from_port                = 0
  to_port                  = 0
  protocol                 = "-1"
  security_group_id        = aws_security_group.cluster.id
  source_security_group_id = aws_security_group.cluster.id
  description              = "Trafico entre nodos del cluster"
}

# El Ingress de k3s (Traefik) se publica con ServiceLB, que ocupa el puerto 80
# de cada nodo. El balanceador reparte hacia ahi.
resource "aws_security_group_rule" "cluster_http_desde_alb" {
  type                     = "ingress"
  from_port                = 80
  to_port                  = 80
  protocol                 = "tcp"
  security_group_id        = aws_security_group.cluster.id
  source_security_group_id = aws_security_group.alb.id
  description              = "HTTP: entrada desde el balanceador hacia Traefik"
}

# Rango NodePort, por si algun servicio se expone directamente sin Ingress
# (util durante las pruebas).
resource "aws_security_group_rule" "cluster_nodeport_desde_alb" {
  type                     = "ingress"
  from_port                = 30000
  to_port                  = 32767
  protocol                 = "tcp"
  security_group_id        = aws_security_group.cluster.id
  source_security_group_id = aws_security_group.alb.id
  description              = "NodePort: entrada desde el balanceador"
}

#############################################################################
# Parametros compartidos
#
# El servidor publica aqui su token y su direccion; los agentes los leen al
# arrancar. Evita tener que pasar secretos por variables o por el repositorio.
#############################################################################

resource "random_password" "token_k3s" {
  length  = 48
  special = false
}

resource "aws_ssm_parameter" "token_k3s" {
  name        = "/${local.nombre}/k3s/token"
  description = "Token de union al cluster k3s de demostracion"
  type        = "SecureString"
  value       = random_password.token_k3s.result

  tags = { Name = "${local.nombre}-token" }
}

#############################################################################
# Nodo servidor
#############################################################################

resource "aws_instance" "k3s_servidor" {
  ami                    = data.aws_ssm_parameter.al2023_x86.value
  instance_type          = var.tipo_instancia_servidor
  subnet_id              = aws_subnet.privada[0].id
  vpc_security_group_ids = [aws_security_group.cluster.id]
  iam_instance_profile   = aws_iam_instance_profile.nodo.name

  user_data = templatefile("${path.module}/plantillas/k3s-servidor.sh.tpl", {
    version_k3s     = var.version_k3s
    region          = var.region
    parametro_token = aws_ssm_parameter.token_k3s.name
    parametro_url   = "/${local.nombre}/k3s/url"
    parametro_kube  = "/${local.nombre}/k3s/kubeconfig"
  })

  metadata_options {
    http_tokens   = "required"
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_size = var.disco_nodo_gb
    volume_type = "gp3"
    encrypted   = true
  }

  tags = {
    Name = "${local.nombre}-k3s-servidor"
    rol  = "k3s-servidor"
  }

  depends_on = [
    aws_route_table_association.privada,
    aws_instance.nat,
  ]
}

#############################################################################
# Nodos trabajadores (Auto Scaling Group)
#############################################################################

resource "aws_launch_template" "k3s_agente" {
  name_prefix   = "${local.nombre}-agente-"
  image_id      = data.aws_ssm_parameter.al2023_x86.value
  instance_type = var.tipo_instancia_agente

  vpc_security_group_ids = [aws_security_group.cluster.id]

  iam_instance_profile {
    name = aws_iam_instance_profile.nodo.name
  }

  user_data = base64encode(templatefile("${path.module}/plantillas/k3s-agente.sh.tpl", {
    version_k3s     = var.version_k3s
    region          = var.region
    parametro_token = aws_ssm_parameter.token_k3s.name
    parametro_url   = "/${local.nombre}/k3s/url"
  }))

  metadata_options {
    http_tokens   = "required"
    http_endpoint = "enabled"
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_size           = var.disco_nodo_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  tag_specifications {
    resource_type = "instance"
    tags = merge(local.etiquetas, {
      Name = "${local.nombre}-k3s-agente"
      rol  = "k3s-agente"
    })
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_autoscaling_group" "k3s_agentes" {
  name                = "${local.nombre}-agentes"
  vpc_zone_identifier = aws_subnet.privada[*].id

  min_size         = var.agentes_minimos
  desired_capacity = var.agentes_deseados
  max_size         = var.agentes_maximos

  health_check_type         = "EC2"
  health_check_grace_period = 180

  launch_template {
    id      = aws_launch_template.k3s_agente.id
    version = "$Latest"
  }

  # Reparte los nodos entre las dos zonas, que es lo que da sentido a los
  # topologySpreadConstraints de los manifiestos.
  dynamic "tag" {
    for_each = merge(local.etiquetas, { Name = "${local.nombre}-k3s-agente" })

    content {
      key                 = tag.key
      value               = tag.value
      propagate_at_launch = true
    }
  }

  depends_on = [aws_instance.k3s_servidor]

  lifecycle {
    # desired_capacity cambia cuando se escala a mano durante la demo; que
    # Terraform no lo revierta en el siguiente plan.
    ignore_changes = [desired_capacity]
  }
}
