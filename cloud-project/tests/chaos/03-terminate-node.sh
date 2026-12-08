#!/usr/bin/env bash
#############################################################################
# Prueba de caos 03 — Terminar una instancia EC2 del grupo de escalado
#
# Que demuestra: la recuperacion ante la perdida de una MAQUINA entera, no de
# un contenedor. Es el equivalente directo al fallo que hoy dejaria sin
# servicio a la caja: se pierde el servidor fisico.
#
#   1. El Auto Scaling Group detecta que falta una instancia y lanza otra
#   2. La nueva arranca, instala k3s y se une al cluster sola (user-data)
#   3. Kubernetes reprograma en ella los pods que se perdieron
#
# ATENCION: esta prueba SI destruye una instancia EC2 de verdad. Solo
# funciona contra el entorno desplegado en AWS, no contra kind, y pide
# confirmacion antes de ejecutarse, tal como exige el enunciado.
#
# La recuperacion completa tarda entre 3 y 5 minutos: lo que tardan el
# arranque de la instancia y la instalacion de k3s.
#############################################################################
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
GRUPO="${GRUPO_ESCALADO:-qai-demo-agentes}"

echo "============================================================"
echo "PRUEBA DE CAOS 03 — Terminar una instancia EC2"
echo "============================================================"
echo

# --- Comprobacion de entorno ------------------------------------------------
if kubectl config current-context 2>/dev/null | grep -q "kind-"; then
  echo "ERROR: estas conectado a un cluster de kind."
  echo "Esta prueba requiere el entorno real en AWS: no hay grupo de escalado"
  echo "que reponga nada en local."
  exit 1
fi

echo "--- Nodos del cluster ---"
kubectl get nodes -o wide
echo

echo "--- Instancias del grupo $GRUPO ---"
aws autoscaling describe-auto-scaling-groups \
  --auto-scaling-group-names "$GRUPO" --region "$REGION" \
  --query 'AutoScalingGroups[0].Instances[].{Instancia:InstanceId,Estado:LifecycleState,Salud:HealthStatus,Zona:AvailabilityZone}' \
  --output table

VICTIMA=$(aws autoscaling describe-auto-scaling-groups \
  --auto-scaling-group-names "$GRUPO" --region "$REGION" \
  --query 'AutoScalingGroups[0].Instances[0].InstanceId' --output text)

if [ -z "$VICTIMA" ] || [ "$VICTIMA" = "None" ]; then
  echo "ERROR: no se encontraron instancias en el grupo $GRUPO"
  exit 1
fi

# --- Confirmacion explicita -------------------------------------------------
echo
echo "Se va a TERMINAR la instancia: $VICTIMA"
echo "Es una operacion destructiva e irreversible sobre esa maquina."
echo "El grupo de escalado lanzara una sustituta automaticamente."
echo
read -r -p "Escribe 'terminar' para continuar: " RESPUESTA

if [ "$RESPUESTA" != "terminar" ]; then
  echo "Cancelado. No se toco nada."
  exit 0
fi

echo
echo "QUE OBSERVAR MIENTRAS CORRE:"
echo "  kubectl get nodes -w  -> el nodo pasa a NotReady y luego desaparece"
echo "  Grafana               -> nodos disponibles baja y vuelve a subir"
echo "  Grafana               -> los pods se reprograman en los nodos restantes"
echo

INICIO=$(date +%s)
NODOS_ANTES=$(kubectl get nodes --no-headers | grep -c " Ready" || true)

echo "--- Terminando $VICTIMA ---"
aws autoscaling terminate-instance-in-auto-scaling-group \
  --instance-id "$VICTIMA" \
  --should-decrement-desired-capacity false \
  --region "$REGION" \
  --query 'Activity.{Causa:Cause,Estado:StatusCode}' --output table

echo
echo "--- Esperando a que el grupo reponga la instancia y se una al cluster ---"
echo "    (entre 3 y 5 minutos: arranque + instalacion de k3s)"

while true; do
  LISTOS=$(kubectl get nodes --no-headers 2>/dev/null | grep -c " Ready" || echo 0)
  TRANSCURRIDO=$(( $(date +%s) - INICIO ))

  printf "\r  %3ds  nodos Ready: %s (antes habia %s)   " \
    "$TRANSCURRIDO" "$LISTOS" "$NODOS_ANTES"

  if [ "$LISTOS" -ge "$NODOS_ANTES" ] && [ "$TRANSCURRIDO" -gt 60 ]; then
    echo; break
  fi

  if [ "$TRANSCURRIDO" -gt 600 ]; then
    echo
    echo "AVISO: pasaron 10 minutos sin recuperar el numero de nodos."
    echo "Revisar el log de arranque de la instancia nueva:"
    echo "  aws ssm start-session --target <instancia> --region $REGION"
    echo "  sudo cat /var/log/arranque-k3s.log"
    exit 1
  fi

  sleep 5
done

RECUPERACION=$(( $(date +%s) - INICIO ))

echo
echo "--- Estado final ---"
kubectl get nodes -o wide
echo
kubectl -n qai get pods -o wide
echo
echo "============================================================"
echo "RESULTADO: cluster recuperado en ${RECUPERACION} segundos"
echo "           sin ninguna intervencion manual"
echo "============================================================"
