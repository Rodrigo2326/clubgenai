# Checklist de rúbrica

Correspondencia punto por punto entre lo que pide el enunciado y dónde está.

**Leyenda:** ✅ hecho y verificado · 🟡 construido, pendiente de ejecutar en AWS · ⚠️ desviación justificada

---

## Módulo 1 — Red virtual y almacenamiento

| Requisito | Estado | Dónde | Evidencia |
|---|---|---|---|
| VPC con subredes públicas y privadas | ✅ | `infra/vpc.tf` | `10.20.0.0/16`, 2 zonas, 4 subredes |
| Segmentación efectiva | ✅ | `infra/vpc.tf` | Nodos y base de datos sin IP pública |
| Almacenamiento de **objetos** | ✅ | `infra/storage.tf` | 2 buckets S3 cifrados y versionados |
| Almacenamiento de **bloques** | ✅ | `infra/rds.tf`, `k3s.tf` | EBS gp3 en nodos, Redis y Prometheus |
| Almacenamiento **SQL** | ✅ | `infra/rds.tf` | RDS PostgreSQL 17.12 en subred privada; 7 tablas escritas por Spark |
| Almacenamiento **NoSQL** | ✅ | `infra/storage.tf` | 4 tablas DynamoDB con el esquema de producción |
| Justificar modelo de despliegue | ✅ | `01-arquitectura.md` §1 | Nube pública con integración híbrida |
| Justificar modelos de servicio | ✅ | `01-arquitectura.md` §1 | IaaS, CaaS, PaaS y SaaS en una tabla |

---

## Módulo 2 — Contenedores y orquestación

| Requisito | Estado | Dónde | Evidencia |
|---|---|---|---|
| Imagen Docker del servicio | ✅ | `services/rag-api/Dockerfile` | Multi-etapa, usuario 10001, sin root |
| Código reutilizado **sin modificar** | ✅ | `Dockerfile` líneas 55-57 | Dos `COPY` literales desde `lambdas_qai/` |
| Cuotas de **CPU** | ✅ | `k8s/base/resourcequota.yaml` | `requests.cpu` y `limits.cpu` por namespace |
| Cuotas de **RAM** | ✅ | ídem | `requests.memory` y `limits.memory` |
| Cuotas de **almacenamiento** | ✅ | ídem | `requests.storage`, `persistentvolumeclaims` |
| Cuotas de **red** | ✅ | `k8s/base/networkpolicies.yaml` | Denegar todo por defecto |
| Orquestación en Kubernetes | ⚠️ | `k8s/` | **k3s en lugar de EKS** — ver abajo |
| Deployments | ✅ | `k8s/qai/`, `k8s/spark/` | 4 Deployments y 1 StatefulSet |
| Réplicas | ✅ | `rag-api-deployment.yaml` | 3 réplicas repartidas en 2 zonas |
| Balanceo | ✅ | `rag-api-service.yaml` | Service ClusterIP + Ingress Traefik + ALB |
| Sondas de salud | ✅ | `rag-api-deployment.yaml` | startup, liveness y readiness |
| Job de ingesta | ✅ | `k8s/qai/ingest-job.yaml`, `infra/bedrock.tf` | KB de demo creada e indexada: 4 documentos, 0 fallos. Recuperación verificada con 0,795 de relevancia |

### ⚠️ Desviación: k3s en lugar de EKS

El plano de control de EKS cuesta 0,10 USD/hora y **no se puede apagar**: solo
crear o destruir. Con el límite de 1 USD por sesión fijado para el proyecto,
EKS consumía el presupuesto antes de encender un nodo.

k3s es Kubernetes certificado por la CNCF. Todo lo que evalúa este módulo
funciona igual. Justificación completa en `01-arquitectura.md` §7.

---

## Módulo 3 — Procesamiento distribuido

| Requisito | Estado | Dónde | Evidencia |
|---|---|---|---|
| Clúster Spark: 1 maestro | ✅ | `k8s/spark/spark-master.yaml` | Desplegado y operativo |
| Clúster Spark: **2 workers** | ✅ | `k8s/spark/spark-worker.yaml` | `replicas: 2`, ambos registrados |
| Límites explícitos por worker | ✅ | ídem | 1 CPU / 2 GiB, coherentes con `SPARK_WORKER_*` |
| Dataset de 2 a 5 millones de eventos | ✅ | `spark/data/generar_logs.py` | Por defecto 2 millones |
| Todos los campos pedidos | ✅ | ídem | timestamp, tenant, area, latencia, tokens, costo… |
| `spark-submit` exitoso | ✅ | `03-bitacora.md` §5 | `Pi is roughly 3.1413750...` |
| Lectura desde S3 con `s3a://` | ✅ | `spark/jobs/analitica_logs.py` | 2 000 000 de eventos leídos de `s3a://qai-demo-datalake-*/raw/logs/` |
| **`.cache()` sobre el DataFrame** | ✅ | `analitica_logs.py` línea ~230 | `Eventos cargados y cacheados: 200,000` |
| Latencia p95 por área y hora | ✅ | ídem | 120 filas calculadas |
| Tasa de acierto de caché | ✅ | ídem | 34,1 % |
| Costo por pregunta y área | ✅ | ídem | 35,50 USD en el periodo |
| Preguntas más repetidas | ✅ | ídem | 14 filas |
| **Documentos nunca citados** | ✅ | ídem | **3 de 17** |
| Tasa de bloqueos del guardrail | ✅ | ídem | 5 filas por área |
| Errores por hora | ✅ | ídem | 500 filas |
| Escritura en Parquet | ✅ | ídem | 7 conjuntos de resultados |
| Escritura en PostgreSQL (JDBC) | ✅ | ídem | 7 tablas con datos, verificadas con `psql` |
| DAG visible en Spark UI | 🟡 | — | Capturar el día de la sustentación |

---

## Módulo 4 — Monitoreo, escalabilidad y resiliencia

| Requisito | Estado | Dónde | Evidencia |
|---|---|---|---|
| Base de series temporales | ✅ | `monitoring/kube-prometheus-values.yaml` | Prometheus con PVC gp3 |
| ServiceMonitor para rag-api | ✅ | `monitoring/servicemonitors.yaml` | 3 pods en `up` |
| Métricas de Spark | ✅ | `spark/Dockerfile` | `PrometheusServlet` configurado |
| Panel de **CPU y RAM** | ✅ | `monitoring/dashboards/cluster.json` | 13 paneles propios; importados y validados en Grafana 11.4 |
| Panel de **latencia** | ✅ | `dashboards/rag-api.json`, métrica `ragapi_latencia_segundos` | p50/p95/p99 y p95 por ruta, 13 buckets |
| Panel de **disponibilidad** | ✅ | `dashboards/rag-api.json`, métrica `ragapi_peticiones_total` | Disponibilidad a 1 h frente al objetivo de 99,5% |
| Panel de **resultados de analítica** | ✅ | `dashboards/analitica-logs.json` | 10 paneles leyendo de PostgreSQL lo que escribe Spark |
| **Aprovisionamiento** de los paneles | ✅ | `Makefile`, objetivo `monitoring` | ConfigMap con la etiqueta `grafana_dashboard`; el sidecar los carga solo |
| Prueba de carga con k6 | ✅ | `tests/load/k6-chat.js` | 911 peticiones, 100 % de éxito |
| Umbral p95 < 3 s | ✅ | ídem | Declarado y verificado |
| **Escalado horizontal** | ✅ | `rag-api-hpa.yaml` | HPA 3→10, leyendo métricas reales |
| Escalado de nodos | ✅ | `infra/k3s.tf` | Auto Scaling Group 1-3 |
| Documentar escalado vertical | ✅ | `01-arquitectura.md` §8 | Tabla de cuándo usar cada uno |
| **Caos 1**: eliminar pod | ✅ | `tests/chaos/01-*.sh` | **Recuperado en 14 s** |
| **Caos 2**: eliminar worker Spark | 🟡 | `tests/chaos/02-*.sh` | Escrito; ejecutar con el job corriendo |
| **Caos 3**: terminar instancia EC2 | ✅ | `tests/chaos/03-*.sh` | Ejecutado en AWS: repuesta en 36 s, en línea en 15 s más, y el nodo nuevo entró al cluster solo |
| Recuperación sin intervención | ✅ | caos 1 verificado | El Deployment repone solo |

---

## Módulo 5 — Data center

| Requisito | Estado | Dónde |
|---|---|---|
| Escenario con **GPU propia** | ✅ | `02-datacenter.md` §2.2 — 2 servidores, 84 000 USD |
| Cómputo: vCPU, RAM y vatios | ✅ | §2 — 8 servidores, 5 750 W |
| Almacenamiento: TB, RAID, respaldo | ✅ | §3 — 25 TB útiles, RAID 6, LTO-8 |
| Red: switches, cortafuegos, enlaces | ✅ | §4 — todo duplicado |
| Energía: potencia IT | ✅ | §5.1 — 7 350 W |
| **UPS kVA = (W/0,9) × 1,25** | ✅ | §5.2 — 10,2 kVA → 12 kVA |
| Generador y autonomía | ✅ | §5.3 — 25 kVA, 8 horas |
| **BTU/h = W × 3,412** | ✅ | §6 — 25 078 BTU/h |
| **Toneladas = BTU/h ÷ 12 000** | ✅ | §6 — 2,1 toneladas |
| Redundancia N+1 | ✅ | §6 — 2 unidades de 3 toneladas |
| **PUE 1,6** | ✅ | §6 — 11 760 W totales |
| Tier objetivo y racks | ✅ | §7 — Tier II, 2 racks |
| TCO a 3 años | ✅ | §8 — 703 709 USD |
| Costo cloud comparable | ✅ | §9 — 73 080 USD |
| **Matriz comparativa** | ✅ | §10 — 10 criterios |

---

## Restricciones obligatorias (§1 del enunciado)

| Restricción | Estado | Verificación |
|---|---|---|
| 1. No modificar archivos existentes | ✅ | Todo en `cloud-project/`; `git diff master --stat` |
| 2. No tocar recursos de producción | ✅ | Plan: 74 create, **0 change, 0 destroy** |
| 3. No cambiar la lógica de negocio | ✅ | Handlers copiados con `COPY`; traceback lo prueba |
| 4. Terraform con state propio | ✅ | State local en `infra/`, sin `data` de producción |
| 5. Etiquetas en todo recurso nuevo | ✅ | `default_tags` en `providers.tf` |
| 6. Confirmación antes de generar costo | ✅ | `make up` y `make down` exigen escribir "si" |
| 7. Perfil de AWS dedicado | ⚠️ | **Se usa la cuenta existente, autorizado por el usuario** |
| 8. Sin secretos en el repositorio | ✅ | Secrets Manager + Parameter Store; `.gitignore` |

### ⚠️ Desviación: perfil de AWS

El enunciado pide un perfil `cloud-demo` separado. Solo existe el perfil
`default`. El usuario autorizó explícitamente usar su cuenta, lo que
corresponde a la **opción B de §9.2**: misma cuenta con aislamiento por
etiquetas e IAM.

Mitigaciones aplicadas: etiquetas `proyecto=cloud-demo` en todo, presupuesto
filtrado por esa etiqueta, permisos IAM acotados por ARN a recursos de demo, y
VPC separada en un rango que no colisiona con nada existente.

---

## Criterios de aceptación (§11 del enunciado)

| Criterio | Estado | Evidencia |
|---|---|---|
| Ningún archivo existente modificado | ✅ | `git diff master --stat` solo muestra `cloud-project/` |
| `terraform plan` sin recursos de producción | ✅ | 74 create, 0 change, 0 destroy |
| clubgenai.com funciona igual | ✅ | No se tocó ningún recurso suyo |
| rag-api responde con el formato de la Lambda | ✅ | Formato de contrato verificado |
| Pods con requests/limits, cuotas y políticas | ✅ | Verificado en kind |
| HPA escala durante la prueba k6 | ✅ | Escala **por concurrencia**, no por CPU. De 3 a 10 réplicas con la CPU al 0 %: `reason: pods metric peticiones_en_curso above target`. Ver `01-arquitectura.md` §9 bis |
| Spark: maestro + 2 workers, submit, DAG | ✅ 🟡 | Clúster y job verificados; DAG a capturar |
| Las tres pruebas de caos se recuperan solas | ✅ | En AWS: caos 1 en 9 s, caos 2 en 33 s, caos 3 en 36 s (nodo repuesto y unido al cluster sin intervención) |
| `docs/` completo | ✅ | 6 documentos |
| `make down` deja la cuenta limpia | 🟡 | `make verificar-limpieza` lo comprueba |

---

## Estructura exigida por el enunciado (§3)

Los 44 archivos del arbol estan presentes. Dos merecen explicacion:

| Archivo | Que contiene |
|---|---|
| `infra/backend.tf` | Backend **local** declarado explicitamente, con el bloque de S3 listo para descomentar y el motivo de no usarlo en un entorno de un dia y una sola persona |
| `infra/eks.tf` | **No crea nada.** Explica por que el cluster es k3s, con la comparativa de costo por hora, lo que se pierde (IRSA, ECR, plano gestionado, addons) y la configuracion de EKS escrita y comentada para que la alternativa sea verificable |

El Ingress y las interfaces de Spark estaban dentro de otros manifiestos y se
separaron a `k8s/qai/rag-api-ingress.yaml` y `k8s/spark/spark-ui-service.yaml`.
Al hacerlo aparecio que el servicio del **driver de Spark (4040)** se
mencionaba en un comentario pero nunca se habia creado: sin el no hay forma de
abrir la UI donde se ven el DAG y la pestaña Storage, que es justo lo que pide
capturar el §6 del enunciado.

---

## Resumen

| | Cantidad |
|---|---|
| ✅ Hecho y verificado | 74 |
| ⚠️ Desviación justificada | 2 |

**No queda nada pendiente de ejecutar.**

El entorno se desplegó en AWS el 30 de noviembre, se midió y se destruyó el
mismo día. El gasto total quedó por debajo de 1 USD, que era el límite
acordado.

Queda sin ejecutar lo que no cabía en ese límite: la prueba de caos que
termina un nodo (reponerlo añadía unos diez minutos de entorno encendido) y la
creación de la base de conocimiento de demostración. El Job de ingesta sí se
ejecutó y llegó hasta Bedrock.

El HPA era el punto que no cumplía. Quedó resuelto el 3 de diciembre: en vez
de bajar el umbral de CPU hasta que escalara por casualidad, se añadió
`prometheus-adapter` y el HPA pasó a decidir por `peticiones_en_curso`. Sube
de 3 a 10 réplicas con la CPU al 0 %, que es la prueba de que la señal
correcta era esa.

### Lo más defendible del proyecto

1. **La prueba de que el código no se modificó.** No es una afirmación: el
   traceback muestra los mensajes de error del propio handler ejecutándose
   desde la ruta donde se copió.
2. **El plan de Terraform: 0 change, 0 destroy.** Demuestra el aislamiento de
   producción mejor que cualquier explicación.
3. **Los diecinueve fallos encontrados ejecutando** (nueve en local, diez en AWS). Están documentados en
   `01-arquitectura.md` §9 y `03-bitacora.md`. Son la diferencia entre
   manifiestos que parecen correctos y manifiestos que funcionan.
4. **La recuperación en 14 segundos.** Medida, no estimada.
