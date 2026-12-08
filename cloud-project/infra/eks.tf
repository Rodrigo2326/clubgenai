#############################################################################
# EKS — por que este archivo no crea nada
#
# El enunciado (§4) pide EKS con un managed node group. El cluster de este
# proyecto es k3s sobre EC2, definido en k3s.tf. Este archivo existe para que
# quien busque "eks.tf" encuentre la razon aqui y no tenga que deducirla.
#
# ---------------------------------------------------------------------------
# El motivo: el plano de control de EKS no se puede apagar
# ---------------------------------------------------------------------------
#
# EKS cobra 0,10 USD por hora por cluster, y esa tarifa corre desde que se
# crea hasta que se destruye. No hay "stop": o existe o no existe. El limite
# acordado con el usuario para este proyecto es 1 USD por sesion.
#
#   Concepto                              EKS        k3s sobre EC2
#   ------------------------------------  ---------  -------------
#   Plano de control                      0,100/h    0,042/h (t3.medium)
#   2 nodos trabajadores (t3.medium)      0,083/h    0,083/h
#   Instancia NAT / NAT Gateway           0,045/h    0,004/h (t4g.nano)
#   Balanceador                           0,023/h    0,023/h
#   ------------------------------------  ---------  -------------
#   Total por hora                        0,251/h    0,152/h
#   Sesion de 4 horas                     1,00 USD   0,61 USD
#
# Con EKS, una sola sesion de sustentacion agota el presupuesto entero antes
# de contar RDS, S3 y Bedrock. Con k3s cabe la sustentacion y ademas las
# pruebas previas.
#
# ---------------------------------------------------------------------------
# Que se conserva y que se pierde
# ---------------------------------------------------------------------------
#
# k3s esta certificado por la CNCF: es Kubernetes conforme, no un sucedaneo.
# Todo lo que evalua la rubrica funciona igual y se verifico ejecutandolo en
# AWS el 30 de noviembre (ver docs/03-bitacora.md): Deployment, Service,
# Ingress, HPA, PodDisruptionBudget, ResourceQuota, LimitRange,
# NetworkPolicy, StatefulSet con PVC y el grupo de escalado reponiendo nodos.
#
# Lo que se pierde, y costo caro descubrirlo:
#
#   1. IRSA. En EKS cada pod recibe su propio rol por un token proyectado, y
#      lo correcto es bloquear el acceso a los metadatos de la instancia. En
#      k3s no existe: la unica fuente de credenciales del pod es IMDS. La
#      politica de red tuvo que abrir 169.254.169.254 y, a cambio, la
#      politica de IAM de iam.tf esta acotada por ARN a los recursos de la
#      demo. Un pod comprometido obtiene lo mismo que el nodo, no la cuenta.
#
#   2. Autenticacion contra ECR. El kubelet de EKS se autentica solo; el de
#      k3s devuelve "no basic auth credentials". Hace falta un secreto de
#      registro que ademas caduca a las 12 horas. Aceptable para un entorno
#      que vive una tarde; no para uno permanente.
#
#   3. Plano de control gestionado. Aqui el maestro es una instancia que hay
#      que parchear y que no tiene alta disponibilidad. En produccion esto
#      solo seria defendible con varios servidores k3s y un almacen etcd
#      externo, y a esa altura EKS ya sale a cuenta.
#
#   4. Addons gestionados (vpc-cni, aws-ebs-csi-driver, Load Balancer
#      Controller). k3s trae flannel, local-path y Traefik. Por eso el ALB
#      de alb.tf apunta al puerto 80 de los nodos, donde escucha Traefik, en
#      lugar de ser creado por el controlador a partir del Ingress.
#
# Analisis completo en docs/01-arquitectura.md §7 y §9 bis.
#
# ---------------------------------------------------------------------------
# Como seria con EKS
# ---------------------------------------------------------------------------
#
# Si se levanta el limite de costo, esto sustituye a k3s.tf. Se deja escrito
# para que la alternativa sea verificable y no una afirmacion.
#
# module "eks" {
#   source  = "terraform-aws-modules/eks/aws"
#   version = "~> 20.31"
#
#   cluster_name    = local.nombre
#   cluster_version = "1.31"
#
#   vpc_id     = aws_vpc.demo.id
#   subnet_ids = aws_subnet.privada[*].id
#
#   cluster_endpoint_public_access       = true
#   cluster_endpoint_public_access_cidrs = [var.mi_ip_cidr]
#
#   # Da IRSA, que es justamente lo que se pierde con k3s.
#   enable_irsa = true
#
#   cluster_addons = {
#     vpc-cni                = { most_recent = true }
#     coredns                = { most_recent = true }
#     kube-proxy             = { most_recent = true }
#     aws-ebs-csi-driver     = { most_recent = true }
#     metrics-server         = { most_recent = true }
#   }
#
#   eks_managed_node_groups = {
#     demo = {
#       instance_types = ["t3.large"]
#       min_size       = 2
#       desired_size   = 3
#       max_size       = 4
#       subnet_ids     = aws_subnet.privada[*].id
#     }
#   }
#
#   tags = local.etiquetas
# }
#
# Con EKS cambiarian ademas tres cosas fuera de este archivo:
#
#   - iam.tf pasaria de un rol de instancia a roles por service account.
#   - networkpolicies.yaml volveria a bloquear 169.254.169.254.
#   - alb.tf desapareceria: el AWS Load Balancer Controller crearia el ALB a
#     partir de las anotaciones de k8s/qai/rag-api-ingress.yaml.
#############################################################################
