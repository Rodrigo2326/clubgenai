#############################################################################
# Balanceador de carga
#
# Punto de entrada publico al cluster. Reparte el trafico entre los nodos, que
# estan en subredes privadas y no son alcanzables directamente. En cada nodo
# responde Traefik, el controlador de Ingress que trae k3s, y es Traefik quien
# enruta hacia el Service de rag-api.
#
#   Internet -> ALB (subredes publicas) -> nodo:80 (Traefik) -> Service -> pods
#
# Costo: 0,0225 USD/hora. Por una sesion de 4 horas son 9 centavos, y a cambio
# da la URL publica que necesita la prueba de carga con k6.
#############################################################################

resource "aws_security_group" "alb" {
  name        = "${local.nombre}-alb"
  description = "Balanceador del entorno de demostracion"
  vpc_id      = aws_vpc.demo.id

  egress {
    description = "Hacia los nodos del cluster"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.cidr_vpc]
  }

  tags = { Name = "${local.nombre}-alb" }
}

# Si se indica mi_ip_cidr, solo esa direccion alcanza el balanceador. Si se
# deja vacio queda abierto, que es lo necesario cuando la sustentacion se hace
# desde una red distinta a la del desarrollo.
resource "aws_security_group_rule" "alb_entrada" {
  type              = "ingress"
  from_port         = 80
  to_port           = 80
  protocol          = "tcp"
  security_group_id = aws_security_group.alb.id
  cidr_blocks       = [var.mi_ip_cidr == "" ? "0.0.0.0/0" : var.mi_ip_cidr]
  description       = var.mi_ip_cidr == "" ? "HTTP abierto (revisar antes de la sustentacion)" : "HTTP solo desde la IP autorizada"
}

resource "aws_lb" "demo" {
  name               = "${local.nombre}-alb"
  load_balancer_type = "application"
  internal           = false
  subnets            = aws_subnet.publica[*].id
  security_groups    = [aws_security_group.alb.id]

  # Entorno efimero: que "make down" no se bloquee.
  enable_deletion_protection = false
  idle_timeout               = 120 # las respuestas del modelo pueden tardar

  tags = { Name = "${local.nombre}-alb" }
}

resource "aws_lb_target_group" "traefik" {
  name     = "${local.nombre}-traefik"
  port     = 80
  protocol = "HTTP"
  vpc_id   = aws_vpc.demo.id

  # Los destinos son las instancias del cluster: Traefik ocupa el puerto 80 de
  # cada nodo a traves de ServiceLB.
  target_type = "instance"

  health_check {
    enabled             = true
    path                = "/healthz" # lo expone el adaptador de rag-api
    port                = "traffic-port"
    protocol            = "HTTP"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 15
    matcher             = "200-404" # 404 tambien prueba que Traefik responde
  }

  deregistration_delay = 30 # acelera las pruebas de caos

  tags = { Name = "${local.nombre}-traefik" }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.demo.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.traefik.arn
  }
}

#############################################################################
# Registro de destinos
#
# Los nodos trabajadores se adjuntan por el grupo de escalado, de modo que al
# reponerse una instancia durante la prueba de caos se registra sola. El nodo
# servidor se adjunta aparte porque no pertenece al grupo.
#############################################################################

resource "aws_autoscaling_attachment" "agentes" {
  autoscaling_group_name = aws_autoscaling_group.k3s_agentes.name
  lb_target_group_arn    = aws_lb_target_group.traefik.arn
}

resource "aws_lb_target_group_attachment" "servidor" {
  target_group_arn = aws_lb_target_group.traefik.arn
  target_id        = aws_instance.k3s_servidor.id
  port             = 80
}
