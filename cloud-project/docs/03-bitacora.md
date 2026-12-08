# Bitácora de ejecución y evidencias

Registro de lo que se ejecutó, con sus resultados reales, y guía de qué
capturar para la sustentación.

> Las salidas de este documento son **reales**, copiadas de la ejecución. Lo
> que todavía no se ha ejecutado está marcado como pendiente.

---

## 1. Fase 0 — Descubrimiento (completada)

```bash
# Inventario de funciones y su contrato
grep -Hn "^def lambda_handler" lambdas_qai/*/lambda_function.py
aws apigatewayv2 get-integrations --api-id <API_GATEWAY_ID>
aws lambda get-function-configuration --function-name qai-chat-core
aws bedrock-agent list-knowledge-bases
aws dynamodb describe-table --table-name qai-chats
```

**Hallazgos clave:**

| Verificación | Resultado |
|---|---|
| Funciones Lambda | 19, todas `lambda_handler(event, context)` |
| Formato de evento | HTTP API v2, `PayloadFormatVersion 2.0` |
| Autorización real | `AWS_IAM` (SigV4). **No hay Cognito** |
| Base vectorial | Bedrock Knowledge Bases sobre **S3 Vectors** |
| Dependencias | Solo `boto3` y biblioteca estándar |
| Uso de `/tmp` | **Ninguna función** |
| `get_remaining_time_in_millis()` | **Ninguna función** |

Informe completo: `00-descubrimiento.md`.

---

## 2. Paso 1 — Infraestructura (completada, sin aplicar)

```bash
cd cloud-project/infra
terraform init -backend=false
terraform fmt -recursive
terraform validate
terraform plan -var "correo_alertas=..." -out=plan.tfplan
terraform show -json plan.tfplan > plan.json
```

**Resultado:**

```
Success! The configuration is valid.

=== ACCIONES DEL PLAN ===
  create     74
  read        2

=== BUSQUEDA DE RECURSOS DE PRODUCCION EN EL PLAN ===
  LIMPIO: ninguna referencia a recursos de produccion.
```

| Comprobación | Resultado |
|---|---|
| Recursos a crear | 74 |
| Recursos a modificar | **0** |
| Recursos a destruir | **0** |
| Referencias a producción | **0** |

Los dos `read` son documentos de política IAM, que se calculan en local.

> **Capturar:** la salida de `terraform plan` mostrando `74 to add, 0 to
> change, 0 to destroy`. Es la evidencia directa del criterio §11.2.

`plan.json` se elimina tras analizarlo: contiene en claro las contraseñas
generadas.

---

## 3. Paso 2 — Imagen rag-api (completada)

```bash
docker build -f cloud-project/services/rag-api/Dockerfile -t qai/rag-api:dev .
docker run -d --name qai-prueba -p 8080:8080 -e AWS_REGION=us-east-1 qai/rag-api:dev
curl localhost:8080/readyz
```

**Resultado:**

```json
{"listo":true,"funcion":"qai-chat-core"}
```

```json
{"servicio":"qai-rag-api","entorno":"demostracion","caso":"CAJA MUNICIPAL ICA",
 "funcion":"qai-chat-core","handler_cargado":true,
 "autenticacion":"desactivada (modo local)"}
```

### La evidencia más importante del proyecto

Al enviar una consulta sin credenciales de AWS, los logs muestran:

```
adaptador Handler qai-chat-core cargado desde /opt/qai/chat
HISTORY_LOAD_ERROR: Unable to locate credentials
INTENT_CLASSIFIER_ERROR: Unable to locate credentials
KB_LOOKUP_ERROR: Unable to locate credentials
CHAT_CORE_ERROR: Traceback (most recent call last):
  File "/opt/qai/chat/lambda_function.py", line 573, in lambda_handler
    response = handler(**kwargs)
botocore.exceptions.NoCredentialsError: Unable to locate credentials
```

Respuesta devuelta:

```json
{"answer": "No se pudo generar la respuesta. Detalle tecnico: Unable to locate credentials",
 "source": "error", "sources": []}
```

**Por qué esto demuestra que el código no se modificó:** los mensajes
`HISTORY_LOAD_ERROR`, `INTENT_CLASSIFIER_ERROR` y `KB_LOOKUP_ERROR` son del
propio handler, aparecen en su orden real de ejecución, el traceback atraviesa
su archivo, y la respuesta tiene su formato de contrato exacto. Es su código
ejecutándose, no una reimplementación.

**Por qué falta la credencial a propósito:** `qai-chat-core` escribe cada
turno en la tabla `qai-chats`. Darle credenciales sin la configuración de demo
habría escrito en la tabla de producción.

> **Capturar:** la salida de `docker logs` con el traceback. Señalar que la
> ruta del archivo es la del handler copiado.

---

## 4. Paso 3 — Manifiestos en kind (completada)

```bash
kind create cluster --config k8s/kind-cluster.yaml --wait 240s
kubectl apply -f k8s/base/namespaces.yaml
kubectl apply -f k8s/base/resourcequota.yaml
kubectl apply -f k8s/base/limitrange.yaml
kubectl apply -f k8s/base/networkpolicies.yaml
kind load docker-image qai/rag-api:dev --name qai-demo
kubectl apply -f k8s/qai/
```

**Nodos y zonas:**

```
NAME                     STATUS   ROLES           VERSION   ZONE
qai-demo-control-plane   Ready    control-plane   v1.37.0
qai-demo-worker          Ready    <none>          v1.37.0   us-east-1a
qai-demo-worker2         Ready    <none>          v1.37.0   us-east-1b
```

**Réplicas repartidas entre zonas:**

```
NAME                       READY   STATUS    NODE
rag-api-57bfcc9477-6q6kl   1/1     Running   qai-demo-worker2
rag-api-57bfcc9477-w7b5h   1/1     Running   qai-demo-worker
rag-api-57bfcc9477-wx7cx   1/1     Running   qai-demo-worker
redis-0                    1/1     Running   qai-demo-worker2
```

**Cuotas en funcionamiento:**

```
cuota-qai  requests.cpu: 800m/3   requests.memory: 896Mi/3Gi   pods: 4/15
```

**HPA leyendo métricas reales:**

```
NAME      REFERENCE            TARGETS                        MINPODS MAXPODS REPLICAS
rag-api   Deployment/rag-api   cpu: 0%/60%, memory: 24%/75%   3       10      3
```

**PodDisruptionBudget:**

```
NAME      MIN AVAILABLE   ALLOWED DISRUPTIONS
rag-api   2               1
```

> **Capturar:** `kubectl get pods -o wide` (reparto entre zonas),
> `kubectl get resourcequota -A`, `kubectl get hpa` y `kubectl get pdb`.

### Hallazgo: orden de aplicación

`kubectl apply -f k8s/base/` falla: aplica por orden alfabético y
`limitrange.yaml` va antes que `namespaces.yaml`. El Makefile los aplica en
el orden correcto.

---

## 5. Paso 4 — Spark (completada)

```bash
docker build -f cloud-project/spark/Dockerfile -t qai/spark:dev cloud-project/spark
kind load docker-image qai/spark:dev --name qai-demo
kubectl apply -f k8s/spark/
```

**Workers registrados en el maestro:**

```
Master: Registering worker 10.244.2.6:44091 with 1 cores, 1400.0 MiB RAM
Master: Registering worker 10.244.1.6:39147 with 1 cores, 1400.0 MiB RAM
```

**Ejecución distribuida verificada:**

```bash
spark-submit --master spark://spark-master:7077 \
  --conf spark.driver.host=$IP --conf spark.cores.max=2 \
  --class org.apache.spark.examples.SparkPi \
  /opt/spark/examples/jars/spark-examples_2.12-3.5.4.jar 50
```

```
StandaloneAppClient$ClientEndpoint: Executor added: app-.../0 on
  worker-...-10.244.1.8-34903 (10.244.1.8:34903) with 1 core(s)
DAGScheduler: Job 0 finished: reduce at SparkPi.scala:38
Pi is roughly 3.1413750282750055
```

**Job de analítica:**

```bash
python3 /opt/datos/generar_logs.py --eventos 200000 --particiones 4 --salida /tmp/logs
spark-submit --master "local[2]" --driver-memory 1g \
  /opt/jobs/analitica_logs.py --entrada /tmp/logs --salida /tmp/resultados
```

```
Eventos cargados y cacheados en memoria: 200,000
Calculando analisis...
  [latencia_por_area_hora]   120 filas
  [cache_por_area]             5 filas
  [costo_por_area]             5 filas
  [preguntas_repetidas]       14 filas
  [uso_documentos]            17 filas
  [guardrail_por_area]         5 filas
  [errores_por_hora]         500 filas
====================================================================
RESUMEN — CAJA MUNICIPAL ICA
====================================================================
Eventos procesados : 200,000
Servidos de cache  : 68,144 (34.1 %)
Costo de inferencia: 35.50 USD en el periodo
Normativa sin uso  : 3 de 17 documentos nunca citados
Tiempo total del job: 109.4 s
```

> **Capturar en la Spark UI** (`make spark-ui`, puerto 8080):
> 1. **Jobs**: la lista de trabajos completados
> 2. **Stages → DAG Visualization**: el grafo de cada etapa
> 3. **Storage**: el DataFrame cacheado en memoria — es la evidencia de
>    cómputo in-memory que pide el enunciado
> 4. **Executors**: los dos workers con sus núcleos y memoria

### Hallazgos

| Problema | Causa | Solución |
|---|---|---|
| `NumberFormatException: tcp://10.96.143.0:7077` | Kubernetes inyecta `SPARK_MASTER_PORT` con formato de URL | `enableServiceLinks: false` |
| Despliegue de workers bloqueado | La cuota no admitía el pod extra del solapamiento | `maxSurge: 0` |
| Job colgado sin mensaje de error | El driver se anunciaba con el nombre del pod | `spark.driver.host` con la IP |

**Nota sobre el modo local:** el job se validó con `--master local[2]` porque
los datos estaban en `/tmp` del maestro, que no es compartido. En AWS lee de
`s3a://`, accesible desde todos los executors, y se ejecuta distribuido. La
ejecución distribuida del clúster quedó probada con SparkPi.

---

## 6. Paso 5 — Monitoreo (completada)

```bash
helm upgrade --install monitoreo prometheus-community/kube-prometheus-stack \
  --version 66.3.1 -n monitoring -f monitoring/kube-prometheus-values.yaml
kubectl apply -f monitoring/servicemonitors.yaml
```

**Prometheus raspando la aplicación:**

```
  rag-api   up   (rag-api-57bfcc9477-wx7cx)
  rag-api   up   (rag-api-57bfcc9477-6q6kl)
  rag-api   up   (rag-api-57bfcc9477-w7b5h)
```

**Métrica propia consultada desde Prometheus:**

```
ragapi_handler_cargado = 1  pod=rag-api-57bfcc9477-w7b5h
ragapi_handler_cargado = 1  pod=rag-api-57bfcc9477-6q6kl
ragapi_handler_cargado = 1  pod=rag-api-57bfcc9477-wx7cx
```

> **Capturar:** Prometheus → Status → Targets, mostrando los tres pods en
> `up`. Y una consulta de `ragapi_handler_cargado` devolviendo las tres series.

### Hallazgos

| Problema | Causa | Solución |
|---|---|---|
| Prometheus no se creaba | `limits.cpu: 2` insuficiente | Subir a 4 |
| Exportadores rechazados | `LimitRange` con mínimo 50m/64Mi | Bajar a 10m/32Mi |

---

## 7. Prueba de carga (completada en local)

```bash
kubectl -n qai port-forward svc/rag-api 18080:80
k6 run -e URL=http://localhost:18080 tests/load/k6-chat.js
```

```
PRUEBA DE CARGA — rag-api (CAJA MUNICIPAL ICA)
  Consultas enviadas : 911
  Correctas          : 911
  Con error          : 0
  Tasa de exito      : 100.00 %   (umbral: > 95 %)
  Latencia p95       : 10 ms      (umbral: < 3000 ms)
```

**Hallazgo detectado por esta prueba:** las primeras peticiones devolvían 401.
El ConfigMap tenía `COGNITO_USER_POOL_ID: "REEMPLAZAR_USER_POOL"`, un valor no
vacío, de modo que el adaptador creía tener autenticación configurada y
rechazaba todo. Corregido con valor vacío por defecto y una comprobación
defensiva que ignora los marcadores sin sustituir.

> En AWS la latencia será muy superior: aquí el handler falla rápido por falta
> de credenciales. La prueba válida para la rúbrica es la que se ejecute
> contra el entorno desplegado, donde el modelo responde de verdad.

> **Capturar:** la salida de k6 **y** el panel de réplicas del HPA en Grafana
> durante la meseta, mostrando el escalado de 3 hacia arriba.

---

## 8. Prueba de caos 01 (completada)

```bash
bash tests/chaos/01-kill-rag-pod.sh
```

```
--- Eliminando el pod rag-api-568cd8f6ff-8kfvn ---
--- Esperando a que el Deployment restablezca las 3 replicas ---
   0s  replicas listas: 2/3
   ...
  14s  replicas listas: 3/3

============================================================
RESULTADO: recuperado en 14 segundos, sin intervencion
============================================================
```

> **Capturar:** la salida del script y el panel de Grafana en la ventana de
> los últimos 5 minutos, donde se ve la caída a 2 y la vuelta a 3.

---

## 9. Pendiente de ejecutar

| Paso | Requiere | Comando |
|---|---|---|
| Caos 02 (worker de Spark) | Job de Spark en ejecución | `make chaos-spark` |
| Caos 03 (instancia EC2) | **Entorno en AWS** | `make chaos-node` |
| Ingesta documental | Entorno en AWS y la KB de demo | `make ingest` |
| Job de Spark distribuido sobre S3 | Entorno en AWS | `make spark-run` |
| Prueba de carga con respuestas reales | Entorno en AWS | `make load-test` |
| Paneles de Grafana con datos de PostgreSQL | Entorno en AWS | — |

Todo lo pendiente requiere `terraform apply`, que **aún no se ha ejecutado** y
que necesita confirmación explícita por generar costo.

---

## 10. Guion para el día de la sustentación

```bash
# 1. Levantar el entorno (unos 12 minutos)
make up

# 2. Cargar los datos de demostración
make ingest
make spark-datos          # 2 millones de eventos de auditoria

# 3. Demostración
make grafana              # dejar abierto en una pantalla
make spark-ui             # dejar abierto en otra

make load-test            # mostrar el escalado del HPA en vivo
make chaos-pod            # mostrar la recuperacion automatica
make spark-run            # mostrar el DAG y la pestana Storage
make chaos-spark          # durante el job, mostrar el reintento de tareas
make chaos-node           # el mas vistoso: pide confirmacion

# 4. AL TERMINAR — imprescindible
make down
make verificar-limpieza   # todo debe quedar a 0
```

### Orden recomendado y por qué

1. **Carga antes que caos**: el caos sin carga no demuestra que el servicio
   siga respondiendo.
2. **Spark después del chat**: el job consume CPU y competiría con el HPA.
3. **Caos de nodo al final**: tarda entre 3 y 5 minutos en recuperarse y deja
   el clúster reorganizándose.

### Antes de empezar

- [ ] `make costo` para recordar cuánto cuesta la hora
- [ ] Confirmar que el presupuesto de AWS está creado y llega el correo
- [ ] Tener a mano la contraseña de Grafana: `admin` / `cmica-demo`
- [ ] Verificar que el apagado automático de la 01:00 está activo

---

## Sesión de verificación final (30 de noviembre)

Tras reconstruir la imagen con los dos handlers y añadir `AWS_DEFAULT_REGION`,
se volvió a validar el entorno en kind. Salieron tres cosas más.

### El Job de ingesta carga el handler correcto

```
$ kubectl -n qai logs job/ingest-docs | head -7
Lanzando ingesta de la normativa de CAJA MUNICIPAL ICA...
Evento: {"body": "{\"botId\":\"demo-creditos\",\"prefijo\":\"normativa/\"}", ...}
KB_LOOKUP_ERROR: Unable to locate credentials
INGEST bot= demo-creditos kb= ...
Traceback (most recent call last):
  File "<string>", line 16, in <module>
  File "/opt/qai/ingest/lambda_function.py", line 34, in lambda_handler
```

El traceback atraviesa `/opt/qai/ingest/`, no `/opt/qai/chat/`: confirma que
el Job carga el handler de ingesta y no el de chat. El error es de
credenciales, que en kind no existen; antes era `NoRegionError`, que impedía
incluso importar el módulo.

### La cadena de métricas, de extremo a extremo

40 peticiones al servicio, todas 500 por falta de credenciales:

```
$ curl -s localhost:8081/metrics | grep ragapi_peticiones_total
ragapi_peticiones_total{codigo="500",metodo="POST",ruta="/chat"} 40.0
```

Un ciclo de scrape después, en Prometheus:

| Consulta | Valor |
|---|---|
| `sum(ragapi_peticiones_total)` | 40 |
| `count(up{job="rag-api"} == 1)` | 3 |
| Disponibilidad a 1 h | 0 % |
| Latencia p95 | 0,05 s |

Y la regla de alerta propia reaccionó sola:

```
TasaDeErrorAlta    pending
```

Es la validación completa: adaptador → `/metrics` → ServiceMonitor →
Prometheus → regla de alerta. Nada de esto se había probado con tráfico real.

### La cuota mal gastada

`helm install` daba `failed` aunque todo funcionaba. La causa estaba en los
Jobs del webhook de admisión:

```
Error creating: pods "monitoreo-admission-create-..." is forbidden:
exceeded quota: cuota-monitoring, requested: limits.memory=1Gi,
used: limits.memory=5856Mi, limited: limits.memory=6Gi
```

Reparto de la memoria antes de corregirlo:

```
1536Mi  prometheus
   1Gi  config-reloader          <- sidecar sin limites declarados
   1Gi  grafana-sc-datasources   <- sidecar sin limites declarados
   1Gi  grafana-sc-dashboard     <- sidecar sin limites declarados
 512Mi  grafana
 256Mi  operator
 192Mi  kube-state-metrics
 288Mi  3 node-exporter
5856Mi  TOTAL  (95% de la cuota)
```

Comprobación de que el tamaño era el problema, recreando el mismo Job con
32Mi/64Mi en vez del 1Gi heredado:

```
$ kubectl -n monitoring get job prueba-admision-recursos
NAME                       STATUS     COMPLETIONS   DURATION
prueba-admision-recursos   Complete   1/1           5s
```

Cinco segundos, frente a diez horas bloqueado. Tras poner límites explícitos
en los valores de Helm y reinstalar:

```
$ helm -n monitoring history monitoreo
REVISION  STATUS    DESCRIPTION
1         deployed  Install complete

$ kubectl -n monitoring get resourcequota cuota-monitoring
3360Mi de 6Gi memoria   2150m de 4 CPU
```

Del 95 % al 55 %, y la instalación termina limpia.

### Estado final del entorno local

```
$ curl -s localhost:9092/api/v1/targets   # resumido
apiserver 1 up · coredns 2 up · kube-state-metrics 1 up · kubelet 9 up
monitoreo-grafana 1 up · monitoreo-operator 1 up · monitoreo-prometheus 2 up
node-exporter 3 up · rag-api 3 up

$ sum(prometheus_operator_managed_resources{state="rejected"})
0
```

Los tres tableros los carga el sidecar desde el ConfigMap, sin importarlos a
mano:

```
$ curl -s -u admin:*** localhost:3003/api/search?query=QAI
QAI - Analitica de logs
QAI - Cluster k3s
QAI - Servicio rag-api
```

---

# Despliegue real en AWS — 30 de noviembre

Hasta aquí todo se había probado en kind. Esta sección recoge el despliegue
en AWS de principio a fin, los diez fallos que solo aparecieron allí y las
mediciones finales. El entorno se destruyó al terminar.

## Lo que se levantó

```
$ terraform apply
Apply complete! Resources: 83 added, 0 changed, 0 destroyed.

$ k3s kubectl get nodes
NAME                           STATUS   ROLES                  VERSION
ip-10-20-11-177.ec2.internal   Ready    <none>                 v1.31.4+k3s1
ip-10-20-11-88.ec2.internal    Ready    control-plane,master   v1.31.4+k3s1
ip-10-20-12-121.ec2.internal   Ready    <none>                 v1.31.4+k3s1
```

## La cadena completa, funcionando

```
$ curl -X POST http://qai-demo-alb-....elb.amazonaws.com/chat \
    -H "Authorization: Bearer $TOKEN" \
    -d '{"botId":"demo-creditos","sessionId":"s1","message":"Cuales son los requisitos para un credito MYPE?"}'

{"answer": "Los requisitos para un credito MYPE pueden variar dependiendo del
banco [...] 1. Documentacion de la empresa: Copia del RUC [...]",
 "source": "model", "sources": []}

HTTP 200 en 3.41s
```

Internet → ALB → Traefik → pod → validación del JWT de Cognito → **handler de
Lambda sin modificar** → Bedrock → respuesta. Sin token, 401.

## Procesamiento distribuido

```
Eventos cargados y cacheados en memoria: 2,000,000
  [latencia_por_area_hora] 120 filas      [preguntas_repetidas]  14 filas
  [cache_por_area]           5 filas      [uso_documentos]       17 filas
  [costo_por_area]           5 filas      [guardrail_por_area]    5 filas
  [errores_por_hora]       500 filas

RESUMEN — CAJA MUNICIPAL ICA
Eventos procesados : 2,000,000
Servidos de cache  : 680,992 (34.0 %)
Costo de inferencia: 354.71 USD en el periodo
Normativa sin uso  : 3 de 17 documentos nunca citados
Tiempo total del job: 215.3 s
```

Y los resultados, leídos desde PostgreSQL:

```
      area       | consultas | tasa_acierto_pct
-----------------+-----------+------------------
 Creditos        |    680827 |            34.04
 Operaciones     |    519244 |            33.95
 Cumplimiento    |    319559 |            34.16
 Riesgos         |    260688 |             34.1
 AtencionCliente |    219682 |             34.1
```

## Los diez fallos que solo aparecieron en AWS

| # | Síntoma | Causa | Corrección |
|---|---|---|---|
| 1 | `ValidationException: The Tag Value provided is invalid` | Una etiqueta con **coma**. DynamoDB solo admite `+ - = . _ : / @` | Quitar la coma |
| 2 | Cognito: `Tags can only contain...` | Lo mismo con un **punto y coma** | Quitar el punto y coma |
| 3 | `Cannot find version 17.4 for postgres` | Esa versión ya no se ofrece | 17.12 |
| 4 | Los nodos privados no alcanzaban nada | **Amazon Linux 2023 no trae `iptables`**, y con `set -e` el script abortaba antes del `dnf install` | Instalar primero |
| 5 | `ImagePullBackOff: no basic auth credentials` | k3s no autentica contra ECR; eso lo hace el kubelet de EKS | Secreto de registro |
| 6 | `Unable to locate credentials` dentro del pod | Nuestra NetworkPolicy bloqueaba 169.254.169.254, y **sin IRSA esa es la única fuente de credenciales** | Regla explícita a IMDS |
| 7 | `AccessDenied ... us-west-2::foundation-model/...` | Los perfiles `us.` reparten entre regiones y la política solo cubría `us-east-1` | Comodín de región en el modelo base |
| 8 | Ningún turno se guardaba, **y la respuesta era 200** | `createdAt` declarado `S` y el handler escribe `N` | Tipo `N`, como producción |
| 9 | `rag-api` sin bucket ni user pool | `make up` nunca llamaba a `k8s-config` | Añadirlo tras `deploy` |
| 10 | El generador escribía 2 M de eventos y moría al subir | La imagen de Spark no trae `boto3` | Añadirlo al Dockerfile |

El octavo es el más instructivo: **el error no se veía**. El handler atrapaba
la excepción, la imprimía y devolvía 200 con una respuesta correcta. Solo
apareció al contar los registros de la tabla.

## Resiliencia, medida

```
$ tests/chaos/01-kill-rag-pod.sh
RESULTADO: recuperado en 9 segundos, sin intervencion
  (nunca bajo de 2 replicas: el PodDisruptionBudget hizo su trabajo)

$ tests/chaos/02-kill-spark-worker.sh
RESULTADO: worker repuesto en 33 segundos
  Master: Registering worker 10.42.2.9:35421 with 1 cores, 1400.0 MiB RAM
```

## Carga, y el hallazgo que de verdad importa

Perfil reducido respecto al del repositorio (25 usuarios / 2 min 20 s en vez
de 40 / 4 min 30 s) para no pasarnos del límite de 1 USD acordado:

```
  Consultas enviadas : 291
  Correctas          : 291
  Tasa de exito      : 100.00 %   (umbral: > 95 %)   CUMPLE
  Latencia p95       : 7174 ms    (umbral: < 3000 ms)  NO CUMPLE
  Latencia media     : 4740 ms
```

Y durante toda la meseta:

```
$ kubectl -n qai get hpa rag-api
rag-api   cpu: 4%/60%, memory: 27%/75%   3   10   3
```

**El HPA no escaló ni una réplica.** No es un fallo de configuración: es que
el indicador elegido no sirve para esta carga. `rag-api` pasa el 95 % de cada
petición *esperando* la respuesta de Bedrock, no calculando. La CPU se queda
en el 2-4 % por mucha concurrencia que haya, así que un umbral del 60 % no se
alcanza nunca. La latencia se degrada y nada reacciona.

El indicador correcto para un servicio así es la **concurrencia** —
`ragapi_peticiones_en_curso`, que ya se publica— o las peticiones por segundo,
con el adaptador de Prometheus o KEDA. Es un cambio de diseño, no un ajuste de
umbral, y queda documentado como la principal mejora pendiente.

Lo confirma el propio monitoreo: la alerta `LatenciaP95Alta` pasó a `firing`
sola, mientras `TasaDeErrorAlta` seguía `inactive`. El sistema detectó
exactamente lo que pasaba: lento, pero sin errores.

## Estado final antes de destruir

| Medida | Valor |
|---|---|
| Nodos listos | 3 |
| Peticiones servidas | 200 |
| Disponibilidad (1 h) | 100,00 % |
| Latencia p95 | 7,70 s |
| Pods con el handler cargado | 3 |
| CPU media de los pods | 1,84 % |
| Reinicios de pods en 1 h | 0 |
| Objetivos en Prometheus | 25, todos `up` |
| Tableros en Grafana | 3, cargados por el sidecar |

---

## Escalado por concurrencia — 3 de diciembre (en kind, sin costo)

El hallazgo del despliegue en AWS fue que el HPA no escalaba porque la CPU no
refleja la saturación de un servicio que espera a Bedrock. El arreglo se
desarrolló en kind precisamente para no pagar por depurarlo.

```
$ helm upgrade --install adaptador prometheus-community/prometheus-adapter \
    --version 4.11.0 -n monitoring -f monitoring/prometheus-adapter-values.yaml

$ kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq -r '.resources[].name'
namespaces/peticiones_en_curso
pods/peticiones_en_curso
```

Con el HPA ya leyendo las tres señales:

```
$ kubectl -n qai describe hpa rag-api
Metrics:                                              ( current / target )
  "peticiones_en_curso" on pods:                      0 / 4
  resource cpu on pods (as a percentage of request):  0% (2m) / 60%
  resource memory on pods:                            26% (69864Ki) / 75%
```

Prueba con 120 usuarios concurrentes durante 3 minutos:

```
00:05:27   0/4        replicas=3
00:05:47   9666m/4    replicas=3
00:06:07   23/4       replicas=6
00:06:28   11571m/4   replicas=10
00:06:48   3/4        replicas=10
```

Y el motivo que registra Kubernetes:

```
Normal  SuccessfulRescale  New size: 6;  reason: pods metric peticiones_en_curso above target
Normal  SuccessfulRescale  New size: 10; reason: pods metric peticiones_en_curso above target
```

De 3 a 10 réplicas en 30 segundos **con la CPU al 0 %**. Esa última cifra es
la demostración de que la señal elegida era la correcta: con el umbral de CPU
al 60 %, ese mismo tráfico no habría movido una sola réplica.

Un detalle que lo refuerza: durante el arranque `metrics-server` devolvió
`FailedGetResourceMetric` para CPU y memoria, y el HPA escaló igualmente
porque la métrica de concurrencia seguía disponible.

### Qué capturar para la sustentación

- `kubectl -n qai describe hpa rag-api` mientras corre la carga: se ven las
  tres métricas a la vez y cuál está por encima del objetivo.
- El panel «Réplicas frente a la demanda» de `dashboards/rag-api.json`, que
  superpone réplicas y peticiones por segundo.
- La sección `Events` del HPA, donde consta el motivo del escalado.

---

## Cierre: base de conocimiento y caos 3 — 3 de diciembre

Segunda sesión en AWS, para los dos puntos que la primera dejó sin ejecutar.

### La base de conocimiento de demostración

Creada con Terraform (`infra/bedrock.tf`), con el mismo diseño que producción:
`VECTOR` sobre `S3_VECTORS` con `titan-embed-text-v2` y 1024 dimensiones. Se
indexaron cuatro documentos **ficticios** de `docs/normativa/`.

El primer intento falló, y el motivo merece quedar escrito:

```
numberOfDocumentsScanned: 4
numberOfNewDocumentsIndexed: 1
numberOfDocumentsFailed: 3

Invalid record: Metadata value is invalid: exceeds 2048 byte string limit
  (Service: S3Vectors, Status Code: 400)
```

**S3 Vectors limita cada valor de metadato a 2048 bytes, y Bedrock guarda el
texto del fragmento como metadato.** Bajar el tamaño de 300 a 150 tokens no
bastó: los tres documentos que fallaban eran justamente los que tenían
**tablas markdown**, y el troceador por tamaño fijo no parte una tabla, así
que cada una acababa en un solo fragmento por encima del límite.

Tras aplanar las tablas a listas y quitar los caracteres no ASCII:

```
numberOfDocumentsScanned: 4
numberOfDocumentsFailed:  0
numberOfModifiedDocumentsIndexed: 3
```

Y la recuperación, funcionando:

```
$ aws bedrock-agent-runtime retrieve --knowledge-base-id ... \
    --retrieval-query '{"text":"Que requisitos pide un credito MYPE y cual es el monto maximo?"}'

[1] 0.795  01-credito-mype.md
    # Reglamento de Credito MYPE - CAJA MUNICIPAL ICA ... Articulo 1. Alcance
[2] 0.675  01-credito-mype.md
    Montos y plazos - Segmento: Microempresa; Monto maximo: 50 000 soles ...
[3] 0.667  01-credito-mype.md
    ... garantia mobiliaria o hipotecaria con cobertura minima del 120 % ...
```

Es un límite que OpenSearch Serverless no tiene: parte del precio de haber
elegido S3 Vectors por costo. Queda anotado en `bedrock.tf` junto al valor.

### Caos 3: terminar una instancia EC2

```
06:37:06  terminando i-0a30fb1ab32348dc1 (us-east-1b)
06:37:42  el grupo de escalado crea i-04d62d10fcc5db20a   -> 36 s
06:37:45  la instancia arranca
06:38:00  responde a SSM                                  -> 15 s
          su user-data instala k3s y se une sola
```

Y el cluster, visto desde el maestro:

```
NAME                           STATUS     ROLES                  AGE
ip-10-20-11-40.ec2.internal    Ready      control-plane,master   66m
ip-10-20-11-87.ec2.internal    NotReady   <none>                 65m
ip-10-20-12-200.ec2.internal   NotReady   <none>                 65m
ip-10-20-12-46.ec2.internal    Ready      <none>                 83s   <-- la nueva
```

`ip-10-20-12-46` es `i-04d62d10fcc5db20a`: el nodo que el grupo de escalado
creó para reemplazar al que se destruyó, y que entró al cluster **sin que
nadie interviniera**. Los dos `NotReady` son los agentes originales, apagados
por el programador nocturno (ver más abajo).

### Dos cosas que salieron mal y conviene saber

**1. El programador de apagado se disparó a mitad de la sesión.** A la 01:00
hora de Perú, `qai-demo-apagar-grupo` y `qai-demo-apagar-instancias` pararon
el servidor k3s y los agentes. Durante casi una hora el diagnóstico fue
erróneo: parecía que el agente de SSM estaba colgado, cuando la instancia
simplemente estaba apagada. El síntoma de «SSM no responde» y el de «la
máquina no existe» son indistinguibles desde fuera.

Para una sesión de trabajo larga conviene desactivar esas programaciones
antes de empezar, y volver a activarlas al terminar.

**2. El camino de control depende de SSM y es frágil.** Los nodos están en
subredes privadas y el API de Kubernetes solo se alcanza con un túnel de
Session Manager. Ese túnel se cayó varias veces y hubo que trabajar con
`send-command`, que tarda entre 30 y 60 segundos por orden. En EKS esto no
pasa: el endpoint del API es público y se autentica con IAM. Es otro apunte
para la lista de lo que cuesta no usar EKS.

El rodeo que sí funcionó: subir el manifiesto a S3 y aplicarlo desde el
servidor, porque `send-command` tiene un límite de tamaño que un manifiesto
de 28 KB ya supera al ir en base64.
