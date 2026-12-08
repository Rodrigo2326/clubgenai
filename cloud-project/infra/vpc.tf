#############################################################################
# Modulo 1 — Red virtual segmentada
#
# Dos zonas de disponibilidad, subredes publicas y privadas separadas:
#
#   Publicas  (10.20.1.0/24, 10.20.2.0/24)  -> instancia NAT, puerta de enlace
#   Privadas  (10.20.11.0/24, 10.20.12.0/24) -> nodos k3s y base de datos
#
# Los nodos del cluster y la base de datos NO tienen IP publica: salen a
# Internet por la instancia NAT y se administran por AWS Systems Manager.
#
# Decision de costo: se usa una INSTANCIA NAT (t4g.nano, 0,0042 USD/hora) en
# lugar de un NAT Gateway (0,045 USD/hora). Son 10 veces menos por el mismo
# servicio a esta escala. En produccion real irian dos NAT Gateway, uno por
# zona, por alta disponibilidad; aqui uno solo basta y se documenta la
# diferencia (ver docs/01-arquitectura.md).
#############################################################################

resource "aws_vpc" "demo" {
  cidr_block           = var.cidr_vpc
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${local.nombre}-vpc" }
}

resource "aws_internet_gateway" "demo" {
  vpc_id = aws_vpc.demo.id
  tags   = { Name = "${local.nombre}-igw" }
}

#############################################################################
# Subredes
#############################################################################

resource "aws_subnet" "publica" {
  count = length(var.subredes_publicas)

  vpc_id                  = aws_vpc.demo.id
  cidr_block              = var.subredes_publicas[count.index]
  availability_zone       = local.azs[count.index]
  map_public_ip_on_launch = true

  tags = {
    Name = "${local.nombre}-publica-${local.azs[count.index]}"
    tipo = "publica"
  }
}

resource "aws_subnet" "privada" {
  count = length(var.subredes_privadas)

  vpc_id                  = aws_vpc.demo.id
  cidr_block              = var.subredes_privadas[count.index]
  availability_zone       = local.azs[count.index]
  map_public_ip_on_launch = false

  tags = {
    Name = "${local.nombre}-privada-${local.azs[count.index]}"
    tipo = "privada"
  }
}

#############################################################################
# Instancia NAT
#
# Amazon Linux 2023 sobre ARM (t4g.nano) con reenvio de paquetes y
# enmascaramiento activados por user-data. Hay que desactivar la comprobacion
# origen/destino o el trafico reenviado se descarta.
#############################################################################

data "aws_ssm_parameter" "al2023_arm" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_security_group" "nat" {
  name        = "${local.nombre}-nat"
  description = "Instancia NAT: acepta trafico de las subredes privadas"
  vpc_id      = aws_vpc.demo.id

  ingress {
    description = "Todo el trafico originado dentro de la VPC"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.cidr_vpc]
  }

  egress {
    description = "Salida a Internet"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${local.nombre}-nat" }
}

resource "aws_instance" "nat" {
  ami                         = data.aws_ssm_parameter.al2023_arm.value
  instance_type               = "t4g.nano"
  subnet_id                   = aws_subnet.publica[0].id
  vpc_security_group_ids      = [aws_security_group.nat.id]
  associate_public_ip_address = true
  source_dest_check           = false
  iam_instance_profile        = aws_iam_instance_profile.nodo.name

  user_data = <<-EOT
    #!/bin/bash
    set -euxo pipefail

    # Amazon Linux 2023 no trae iptables ni nft: hay que instalarlos, y tiene
    # que ser lo PRIMERO, porque con 'set -e' la primera llamada a iptables
    # abortaria el script y la instancia quedaria enrutando sin enmascarar.
    #
    # Y antes hace falta swap. Esta instancia tiene 412 MB utiles, y "dnf
    # install" descarga 91 MB de metadatos del repositorio de AL2023 y se
    # queda sin memoria:
    #
    #   /var/lib/cloud/instance/scripts/part-001: line 9: 2041 Killed
    #     dnf install -y iptables-nft iptables-services
    #
    # El sintoma es identico al de no tener iptables, pero la causa es otra, y
    # cuesta verlo porque cloud-init solo deja el "Killed" en su log. Con 768
    # MB de swap el install termina sin problema.
    dd if=/dev/zero of=/swap bs=1M count=768 status=none
    chmod 600 /swap
    mkswap /swap >/dev/null
    swapon /swap
    echo "/swap none swap sw 0 0" >> /etc/fstab

    dnf install -y iptables-nft iptables-services

    # Reenvio de paquetes entre interfaces.
    echo "net.ipv4.ip_forward = 1" > /etc/sysctl.d/99-nat.conf
    sysctl -p /etc/sysctl.d/99-nat.conf

    # Enmascaramiento del trafico que viene de la VPC hacia Internet.
    IFACE=$(ip route show default | awk '/default/ {print $5; exit}')
    iptables -t nat -A POSTROUTING -s ${var.cidr_vpc} -o "$IFACE" -j MASQUERADE
    iptables -A FORWARD -s ${var.cidr_vpc} -j ACCEPT
    iptables -A FORWARD -d ${var.cidr_vpc} -m state --state ESTABLISHED,RELATED -j ACCEPT

    # Persistir las reglas entre reinicios.
    iptables-save > /etc/sysconfig/iptables
    systemctl enable --now iptables
  EOT

  metadata_options {
    http_tokens   = "required" # IMDSv2 obligatorio
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_size = 8
    volume_type = "gp3"
    encrypted   = true
  }

  tags = {
    Name = "${local.nombre}-nat"
    rol  = "nat"
  }
}

#############################################################################
# Tablas de rutas
#############################################################################

resource "aws_route_table" "publica" {
  vpc_id = aws_vpc.demo.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.demo.id
  }

  tags = { Name = "${local.nombre}-rt-publica" }
}

resource "aws_route_table_association" "publica" {
  count = length(aws_subnet.publica)

  subnet_id      = aws_subnet.publica[count.index].id
  route_table_id = aws_route_table.publica.id
}

resource "aws_route_table" "privada" {
  vpc_id = aws_vpc.demo.id

  # La salida a Internet de las subredes privadas pasa por la interfaz de red
  # de la instancia NAT, no por una puerta de enlace.
  route {
    cidr_block           = "0.0.0.0/0"
    network_interface_id = aws_instance.nat.primary_network_interface_id
  }

  tags = { Name = "${local.nombre}-rt-privada" }
}

resource "aws_route_table_association" "privada" {
  count = length(aws_subnet.privada)

  subnet_id      = aws_subnet.privada[count.index].id
  route_table_id = aws_route_table.privada.id
}

#############################################################################
# Endpoint de S3 (gratuito)
#
# El trafico hacia S3 — imagenes, documentos de demo y el data lake de Spark —
# es el de mayor volumen. Enrutarlo por un endpoint de tipo Gateway evita que
# atraviese la instancia NAT: mas rapido y sin costo de transferencia.
#############################################################################

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.demo.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.privada.id, aws_route_table.publica.id]

  tags = { Name = "${local.nombre}-endpoint-s3" }
}
