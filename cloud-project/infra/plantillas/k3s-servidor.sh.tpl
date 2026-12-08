#!/bin/bash
#############################################################################
# Arranque del nodo servidor de k3s
#
# Instala el plano de control y publica en SSM Parameter Store la direccion
# del cluster y un kubeconfig listo para usar. Los nodos trabajadores leen
# esos parametros al arrancar, de modo que no hace falta pasar secretos por
# variables de Terraform ni dejarlos en el repositorio.
#############################################################################
set -euxo pipefail

exec > >(tee /var/log/arranque-k3s.log) 2>&1

dnf install -y awscli-2 tar >/dev/null 2>&1 || dnf install -y awscli tar

# --- Direccion privada del nodo, via IMDSv2 ---------------------------------
TOKEN_IMDS=$(curl -sX PUT "http://169.254.169.254/latest/api/token" \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
IP_PRIVADA=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN_IMDS" \
  http://169.254.169.254/latest/meta-data/local-ipv4)

# --- Token compartido del cluster -------------------------------------------
TOKEN_K3S=$(aws ssm get-parameter \
  --name "${parametro_token}" --with-decryption \
  --region "${region}" --query 'Parameter.Value' --output text)

# --- Instalacion del plano de control ---------------------------------------
# --write-kubeconfig-mode 644 permite leer el kubeconfig sin ser root, que es
# lo que necesita el paso siguiente para publicarlo.
curl -sfL https://get.k3s.io | \
  INSTALL_K3S_VERSION="${version_k3s}" \
  K3S_TOKEN="$TOKEN_K3S" \
  sh -s - server \
    --node-ip "$IP_PRIVADA" \
    --advertise-address "$IP_PRIVADA" \
    --tls-san "$IP_PRIVADA" \
    --write-kubeconfig-mode 644 \
    --node-label "rol=servidor"

# --- Esperar a que la API responda ------------------------------------------
for _ in $(seq 1 60); do
  if k3s kubectl get nodes >/dev/null 2>&1; then break; fi
  sleep 5
done

# --- Publicar direccion y kubeconfig ----------------------------------------
aws ssm put-parameter \
  --name "${parametro_url}" \
  --value "https://$IP_PRIVADA:6443" \
  --type String --overwrite --region "${region}"

# El kubeconfig que genera k3s apunta a 127.0.0.1; se reescribe a la IP real
# para que sirva desde otra maquina a traves del tunel de Systems Manager.
KUBECONFIG_B64=$(sed "s|127.0.0.1|$IP_PRIVADA|g" /etc/rancher/k3s/k3s.yaml | base64 -w0)
aws ssm put-parameter \
  --name "${parametro_kube}" \
  --value "$KUBECONFIG_B64" \
  --type SecureString --overwrite --region "${region}"

echo "SERVIDOR_K3S_LISTO $IP_PRIVADA"
