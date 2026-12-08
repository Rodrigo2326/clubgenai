#!/usr/bin/env bash
#############################################################################
# Prueba de caos 02 — Eliminar un worker de Spark a mitad del job
#
# Que demuestra: la tolerancia a fallos del procesamiento distribuido. Spark
# detecta que perdio un executor, reasigna sus tareas al worker superviviente
# y el job termina igual. Kubernetes, en paralelo, repone el pod.
#
# Ejecutar CON el job corriendo en otra terminal:
#   make spark-run
#
# Riesgo: ninguno. Si el job estuviera escribiendo resultados, Spark reintenta
# las tareas perdidas; no hay corrupcion porque la escritura es atomica por
# particion.
#############################################################################
set -euo pipefail

NS=spark

echo "============================================================"
echo "PRUEBA DE CAOS 02 — Eliminar un worker de Spark"
echo "============================================================"
echo
echo "QUE OBSERVAR MIENTRAS CORRE:"
echo "  Spark UI (:8080)  -> el worker pasa a DEAD y aparece uno nuevo"
echo "  Spark UI del job  -> tareas marcadas como fallidas y reintentadas"
echo "  Grafana           -> executors activos: baja a 1 y vuelve a 2"
echo

echo "--- Workers actuales ---"
kubectl -n "$NS" get pods -l componente=worker -o wide
echo

ACTIVOS=$(kubectl -n "$NS" get pods -l componente=worker --no-headers | grep -c Running || true)
if [ "$ACTIVOS" -lt 2 ]; then
  echo "AVISO: hay $ACTIVOS workers activos. La prueba tiene sentido con 2."
  echo "       Ejecuta: kubectl -n $NS scale deployment spark-worker --replicas=2"
  exit 1
fi

VICTIMA=$(kubectl -n "$NS" get pods -l componente=worker \
  -o jsonpath='{.items[0].metadata.name}')

echo "--- Eliminando el worker $VICTIMA ---"
INICIO=$(date +%s)
kubectl -n "$NS" delete pod "$VICTIMA" --wait=false
echo

echo "--- Esperando a que Kubernetes reponga el worker ---"
while true; do
  LISTOS=$(kubectl -n "$NS" get deployment spark-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo 0)
  TRANSCURRIDO=$(( $(date +%s) - INICIO ))

  printf "\r  %2ds  workers listos: %s/2" "$TRANSCURRIDO" "${LISTOS:-0}"

  if [ "${LISTOS:-0}" = "2" ] && [ "$TRANSCURRIDO" -gt 5 ]; then
    echo; break
  fi

  if [ "$TRANSCURRIDO" -gt 240 ]; then
    echo
    echo "ERROR: no se repuso en 240 segundos."
    kubectl -n "$NS" get events --sort-by=.lastTimestamp | tail -10
    exit 1
  fi

  sleep 2
done

RECUPERACION=$(( $(date +%s) - INICIO ))

echo
echo "--- ¿Se volvio a registrar en el maestro? ---"
sleep 8
kubectl -n "$NS" logs -l componente=master --tail=30 2>/dev/null \
  | grep -i "registering worker" | tail -2

echo
echo "============================================================"
echo "RESULTADO: worker repuesto en ${RECUPERACION} segundos"
echo "============================================================"
echo
echo "Comprueba en la salida del job que termino pese a perder un executor."
