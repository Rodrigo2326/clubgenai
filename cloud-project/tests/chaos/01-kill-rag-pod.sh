#!/usr/bin/env bash
#############################################################################
# Prueba de caos 01 — Eliminar un pod de rag-api durante la carga
#
# Que demuestra: el segundo problema del caso. Hoy la caja depende de un
# unico servidor fisico; aqui se destruye una replica a proposito y el
# servicio sigue respondiendo porque hay otras dos, mientras el Deployment
# crea una sustituta.
#
# Ejecutar CON la prueba de carga corriendo en otra terminal:
#   k6 run -e URL=http://<alb> tests/load/k6-chat.js
#
# Riesgo: ninguno. Eliminar un pod es una operacion normal en Kubernetes y el
# PodDisruptionBudget garantiza que queden al menos 2.
#############################################################################
set -euo pipefail

NS=qai
APP=rag-api

echo "============================================================"
echo "PRUEBA DE CAOS 01 — Eliminar un pod de $APP"
echo "============================================================"
echo
echo "QUE OBSERVAR MIENTRAS CORRE:"
echo "  Grafana  -> panel 'Replicas disponibles': baja a 2 y vuelve a 3"
echo "  Grafana  -> panel 'Tasa de error': no debe superar el 5 %"
echo "  k6       -> las peticiones siguen respondiendo sin cortes"
echo

echo "--- Estado inicial ---"
kubectl -n "$NS" get pods -l app="$APP" -o wide
DISPONIBLES=$(kubectl -n "$NS" get deployment "$APP" -o jsonpath='{.status.availableReplicas}')
echo "Replicas disponibles: $DISPONIBLES"
echo

VICTIMA=$(kubectl -n "$NS" get pods -l app="$APP" \
  -o jsonpath='{.items[0].metadata.name}')

echo "--- Eliminando el pod $VICTIMA ---"
INICIO=$(date +%s)
kubectl -n "$NS" delete pod "$VICTIMA" --wait=false
echo

echo "--- Esperando a que el Deployment restablezca las 3 replicas ---"
while true; do
  LISTAS=$(kubectl -n "$NS" get deployment "$APP" -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo 0)
  AHORA=$(date +%s)
  TRANSCURRIDO=$((AHORA - INICIO))

  printf "\r  %2ds  replicas listas: %s/3" "$TRANSCURRIDO" "${LISTAS:-0}"

  if [ "${LISTAS:-0}" = "3" ] && [ "$TRANSCURRIDO" -gt 5 ]; then
    echo
    break
  fi

  if [ "$TRANSCURRIDO" -gt 180 ]; then
    echo
    echo "ERROR: no se recupero en 180 segundos. Revisar eventos:"
    kubectl -n "$NS" get events --sort-by=.lastTimestamp | tail -10
    exit 1
  fi

  sleep 2
done

RECUPERACION=$((  $(date +%s) - INICIO ))

echo
echo "--- Estado final ---"
kubectl -n "$NS" get pods -l app="$APP" -o wide
echo
echo "============================================================"
echo "RESULTADO: recuperado en ${RECUPERACION} segundos, sin intervencion"
echo "============================================================"
echo
echo "Para la bitacora: captura el panel de replicas de Grafana en la ventana"
echo "de los ultimos 5 minutos, donde se ve la caida y la recuperacion."
