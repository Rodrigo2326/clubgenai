#!/bin/bash
#############################################################################
# Arranque de un nodo trabajador de k3s
#
# Espera a que el servidor haya publicado su direccion en SSM y se une al
# cluster. La espera importa: el Auto Scaling Group puede lanzar un nodo antes
# de que el servidor termine de instalarse, y tambien lo hace al reponer una
# instancia terminada durante la prueba de caos.
#############################################################################
set -euxo pipefail

exec > >(tee /var/log/arranque-k3s.log) 2>&1

dnf install -y awscli-2 tar >/dev/null 2>&1 || dnf install -y awscli tar

TOKEN_IMDS=$(curl -sX PUT "http://169.254.169.254/latest/api/token" \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
IP_PRIVADA=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN_IMDS" \
  http://169.254.169.254/latest/meta-data/local-ipv4)

# --- Esperar a que el servidor publique su direccion ------------------------
# Hasta 10 minutos. Si no aparece, el arranque falla de forma ruidosa y la
# instancia queda marcada como no saludable en el grupo de escalado.
URL_K3S=""
for _ in $(seq 1 120); do
  URL_K3S=$(aws ssm get-parameter --name "${parametro_url}" \
    --region "${region}" --query 'Parameter.Value' --output text 2>/dev/null || true)
  if [ -n "$URL_K3S" ] && [ "$URL_K3S" != "None" ]; then break; fi
  sleep 5
done

if [ -z "$URL_K3S" ] || [ "$URL_K3S" = "None" ]; then
  echo "ERROR: el servidor de k3s no publico su direccion en SSM" >&2
  exit 1
fi

TOKEN_K3S=$(aws ssm get-parameter \
  --name "${parametro_token}" --with-decryption \
  --region "${region}" --query 'Parameter.Value' --output text)

# --- Unirse al cluster ------------------------------------------------------
curl -sfL https://get.k3s.io | \
  INSTALL_K3S_VERSION="${version_k3s}" \
  K3S_URL="$URL_K3S" \
  K3S_TOKEN="$TOKEN_K3S" \
  sh -s - agent \
    --node-ip "$IP_PRIVADA" \
    --node-label "rol=trabajador"

echo "AGENTE_K3S_UNIDO $IP_PRIVADA -> $URL_K3S"
