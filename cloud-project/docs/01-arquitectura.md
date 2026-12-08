# Arquitectura del entorno de demostración

Caso: **CAJA MUNICIPAL ICA** · Región: `us-east-1`

---

## 1. Modelo de despliegue y modelos de servicio

### Modelo de despliegue: nube pública con integración híbrida

El entorno vive íntegramente en AWS, pero conserva una dependencia externa que
lo convierte en híbrido en sentido estricto: **la identidad**. En la
plataforma real la autenticación la resuelve Google OAuth 2.0, un proveedor
ajeno a AWS.

En el entorno de demostración esa pieza se sustituye por un user pool de
Cognito propio, creado solo para la demo. El patrón es el mismo: el cómputo en
la nube, la identidad delegada en un proveedor externo.

### Modelos de servicio presentes

| Capa | Servicio | Modelo | Por qué |
|---|---|---|---|
| Cómputo | EC2 (nodos k3s, instancia NAT) | **IaaS** | Administramos el sistema operativo, los paquetes y la configuración de red. |
| Orquestación | Kubernetes sobre EC2 | **CaaS** | Desplegamos contenedores; la plataforma gestiona su ciclo de vida, no nosotros. |
| Datos | RDS PostgreSQL | **PaaS** | AWS opera el motor, las copias y los parches. |
| Datos | DynamoDB, S3 | **PaaS** | Sin servidores que administrar; se paga por uso. |
| IA | Bedrock + Knowledge Bases | **PaaS** | El modelo y el índice vectorial son servicio gestionado. |
| Identidad | Cognito (demo) / Google OAuth (real) | **SaaS/IdaaS** | Identidad como servicio de terceros. |

Esta variedad no es accidental: la rúbrica pide justificar los modelos de
servicio, y el proyecto los atraviesa de IaaS a SaaS en una sola arquitectura.

---

## 2. Red

```mermaid
flowchart TB
    INTERNET([Internet])

    subgraph VPC["VPC de demostracion · 10.20.0.0/16"]
        direction TB

        subgraph PUB["Subredes PUBLICAS · 10.20.1.0/24 y 10.20.2.0/24"]
            ALB["Balanceador de aplicacion<br/>puerto 80"]
            NAT["Instancia NAT<br/>t4g.nano"]
        end

        subgraph PRIV["Subredes PRIVADAS · 10.20.11.0/24 y 10.20.12.0/24"]
            SRV["Nodo servidor k3s<br/>t3.medium"]
            AG1["Nodo trabajador 1<br/>t3.medium"]
            AG2["Nodo trabajador 2<br/>t3.medium"]
            RDS[("PostgreSQL<br/>db.t4g.micro")]
        end

        EP["Endpoint S3<br/>tipo Gateway · gratuito"]
    end

    subgraph AWS["Servicios gestionados"]
        S3[("S3")]
        DDB[("DynamoDB")]
        BED["Bedrock"]
        COG["Cognito"]
        SSM["Systems Manager"]
    end

    INTERNET -->|"HTTP 80"| ALB
    ALB -->|"puerto 80 de cada nodo"| SRV
    ALB --> AG1
    ALB --> AG2

    SRV -->|"TCP 5432"| RDS
    AG1 --> RDS
    AG2 --> RDS

    AG1 -->|"salida a Internet"| NAT
    AG2 --> NAT
    SRV --> NAT
    NAT --> INTERNET

    AG1 -.->|"sin pasar por NAT"| EP
    EP --> S3

    NAT --> BED
    NAT --> DDB
    NAT --> COG
    SSM -.->|"administracion sin puerto 22"| SRV
```

### Decisiones de red y por qué

**Dos zonas de disponibilidad.** Las subredes se reparten entre dos zonas para
que la caída de una no deje el clúster sin nodos. Es lo que da sentido a los
`topologySpreadConstraints` de los manifiestos.

**Instancia NAT en lugar de NAT Gateway.** Un NAT Gateway cuesta 0,045 USD por
hora; una instancia `t4g.nano` que hace lo mismo cuesta 0,0042. Diez veces
menos por el mismo servicio a esta escala.

> En una implantación real para la caja irían **dos NAT Gateway**, uno por
> zona. Con la instancia única, si cae esa máquina el clúster pierde la salida
> a Internet. Es una decisión de costo consciente para un entorno efímero, no
> una recomendación de arquitectura.

**Endpoint de S3 de tipo Gateway.** El tráfico hacia S3 —imágenes, documentos
y el data lake de Spark— es el de mayor volumen. Enrutarlo por un endpoint
evita que atraviese la instancia NAT, que es el cuello de botella. El endpoint
de tipo Gateway no tiene costo.

**Nodos sin IP pública.** Ni los nodos del clúster ni la base de datos son
alcanzables desde Internet. La administración se hace por Systems Manager, de
modo que no hay ningún puerto 22 expuesto y cada acceso queda registrado.

---

## 3. Componentes

```mermaid
flowchart TB
    subgraph PRES["Presentacion"]
        WEB["Cliente web / k6"]
    end

    subgraph ING["Entrada"]
        ALB2["Balanceador"]
        TRF["Traefik<br/>Ingress de k3s"]
    end

    subgraph APP["Aplicacion · namespace qai"]
        ADAPT["Adaptador HTTP<br/>FastAPI · CODIGO NUEVO"]
        HANDLER["lambda_function.py<br/>COPIADO SIN CAMBIOS"]
        REDIS[("Redis<br/>PVC gp3")]
    end

    subgraph PROC["Procesamiento · namespace spark"]
        SM["Spark maestro"]
        SW1["Worker 1"]
        SW2["Worker 2"]
    end

    subgraph OBS["Observabilidad · namespace monitoring"]
        PROM["Prometheus"]
        GRAF["Grafana"]
    end

    subgraph DATOS["Persistencia"]
        S3B[("S3<br/>objetos")]
        DDB2[("DynamoDB<br/>NoSQL")]
        PG[("PostgreSQL<br/>SQL")]
        EBS[("EBS gp3<br/>bloques")]
    end

    subgraph IA["Inteligencia artificial"]
        BEDROCK["Bedrock<br/>modelos Claude y Nova"]
        KB["Knowledge Base<br/>S3 Vectors"]
    end

    WEB --> ALB2 --> TRF --> ADAPT
    ADAPT -->|"handler(evento, contexto)"| HANDLER
    ADAPT --> REDIS
    HANDLER --> BEDROCK
    HANDLER --> KB
    HANDLER --> DDB2
    HANDLER --> S3B

    SM --> SW1
    SM --> SW2
    SW1 --> S3B
    SW2 --> S3B
    SW1 --> PG
    SW2 --> PG

    PROM -->|"/metrics"| ADAPT
    PROM --> SM
    PROM --> SW1
    GRAF --> PROM
    GRAF --> PG

    REDIS -.-> EBS
    PROM -.-> EBS
```

### La pieza central: el adaptador

Es lo único que se escribió de nuevo en la capa de aplicación, y su diseño
condiciona todo el cumplimiento de la restricción *"no modificar la lógica de
negocio"*.

```
   Peticion HTTP
        │
        ▼
   ┌─────────────────────────────────────────┐
   │ ADAPTADOR  (codigo nuevo)               │
   │                                         │
   │  1. Valida el JWT de Cognito            │
   │  2. Construye el evento de API Gateway  │
   │     formato payload 2.0                 │
   │  3. Crea un contexto de Lambda simulado │
   │  4. Invoca handler(evento, contexto) ───┼──▶  lambda_function.py
   │  5. Traduce statusCode/headers/body     │◀───  COPIADO SIN TOCAR
   │  6. Registra metricas de Prometheus     │
   └─────────────────────────────────────────┘
        │
        ▼
   Respuesta HTTP
```

El formato del evento no se supuso: se determinó inspeccionando la API real en
la Fase 0. Los campos que el código lee son tres —`body`, `pathParameters` y
`requestContext.http.method`— y el adaptador los construye todos, más los de
payload 1.0 por si acaso.

> **Evidencia de que funciona sin tocar el código:** al ejecutar la imagen, los
> logs muestran los propios mensajes del handler (`HISTORY_LOAD_ERROR`,
> `INTENT_CLASSIFIER_ERROR`, `KB_LOOKUP_ERROR`) en su orden real, y el
> traceback atraviesa `/opt/qai/chat/lambda_function.py`. Es su código
> ejecutándose, no una reimplementación.

---

## 4. Despliegue

```mermaid
flowchart TB
    subgraph CLIENTE["Nodo cliente"]
        NAV["Navegador / k6"]
    end

    subgraph REGION["AWS us-east-1"]
        subgraph VPCD["VPC 10.20.0.0/16"]
            subgraph Z1["Zona us-east-1a"]
                ALB3["Balanceador"]
                NATI["NAT t4g.nano"]
                N1["EC2 t3.medium<br/>k3s servidor<br/>+ pods"]
            end
            subgraph Z2["Zona us-east-1b"]
                N2["EC2 t3.medium<br/>k3s trabajador<br/>+ pods"]
                RDSI[("RDS PostgreSQL<br/>db.t4g.micro gp3")]
            end
        end

        GEST["Servicios gestionados<br/>S3 · DynamoDB · Bedrock<br/>Cognito · ECR · SSM"]
    end

    NAV -->|HTTPS| ALB3
    ALB3 --> N1
    ALB3 --> N2
    N1 <-->|"red del cluster"| N2
    N1 --> RDSI
    N2 --> RDSI
    N1 --> NATI
    NATI --> GEST
```

| Nodo | Especificación | Software |
|---|---|---|
| Servidor k3s | EC2 t3.medium, 20 GB gp3, subred privada | k3s v1.31.4, Traefik, contenedores de aplicación |
| Trabajadores | EC2 t3.medium en Auto Scaling Group (1-3) | k3s agent |
| NAT | EC2 t4g.nano, subred pública | Amazon Linux 2023 con reenvío e iptables |
| Base de datos | RDS PostgreSQL 17.4, db.t4g.micro, 20 GB gp3 | Resultados del job de Spark |
| Balanceador | ALB en subredes públicas | Reparte hacia el puerto 80 de cada nodo |

---

## 5. Los cuatro tipos de almacenamiento

La rúbrica los exige todos. Aquí cada uno cumple una función real, no
decorativa:

| Tipo | Implementación | Qué guarda | Por qué ese tipo |
|---|---|---|---|
| **Objetos** | S3: `qai-demo-docs`, `qai-demo-datalake` | Normativa de la caja; logs de auditoría y resultados en Parquet | Archivos grandes, acceso secuencial, coste mínimo por GB |
| **Bloques** | EBS gp3: discos de nodos y PVC de Redis y Prometheus | Sistema de archivos de los nodos, caché y series temporales | Acceso aleatorio de baja latencia que un sistema de archivos necesita |
| **SQL** | RDS PostgreSQL | Resultados agregados del job de Spark | Grafana los consulta con SQL; hay relaciones entre tablas |
| **NoSQL** | DynamoDB: 4 tablas de demo | Configuración de bots y conversaciones | Acceso siempre por clave, volumen creciente, esquema flexible |

Las tablas DynamoDB replican el **esquema** de las de producción —claves e
índices verificados con `describe-table` en la Fase 0— pero son tablas nuevas
y vacías. Eso permite que el handler funcione sin modificarlo y que ningún
dato real quede expuesto.

---

## 6. Seguridad

### Capas

```
Internet
   │  Grupo de seguridad del balanceador: solo puerto 80
   ▼
Balanceador
   │  Grupo de seguridad del cluster: solo desde el balanceador
   ▼
Nodos (subredes privadas, sin IP publica)
   │  NetworkPolicy: denegar todo, abrir lo imprescindible
   ▼
Pods
   │  Rol de instancia acotado por ARN a recursos de demo
   ▼
Servicios de AWS
```

### Medidas aplicadas

| Medida | Dónde |
|---|---|
| Sin IP pública en nodos ni base de datos | `vpc.tf` |
| Administración por SSM, sin puerto 22 | `iam.tf` |
| IMDSv2 obligatorio | `k3s.tf`, `vpc.tf` |
| Contenedores sin root, sistema de archivos de solo lectura | manifiestos de `k8s/` |
| Todas las capacidades de Linux retiradas | `securityContext` de cada pod |
| NetworkPolicy de denegación por defecto | `k8s/base/networkpolicies.yaml` |
| Secretos en Secrets Manager y Parameter Store | `rds.tf`, `k3s.tf` |
| Cifrado en reposo: S3, EBS y RDS | toda la infraestructura |
| Permisos acotados por ARN a recursos de demo | `iam.tf` |

### Desviación consciente: IRSA

El enunciado pide roles por *service account* (IRSA o Pod Identity). **IRSA es
una funcionalidad de EKS que k3s no ofrece de forma nativa.**

El mínimo privilegio se aplica en el rol de instancia: los permisos de
DynamoDB nombran únicamente las tablas `qai-demo-*`, los de S3 los dos buckets
nuevos, y los de Bedrock se limitan a invocar modelos. En ningún punto de la
política aparece un recurso de producción.

La diferencia práctica es que todos los pods de un nodo comparten esos
permisos, en lugar de tenerlos por service account. Para un entorno de
demostración con un único equipo es aceptable; para un clúster compartido
entre equipos, IRSA seguiría siendo lo correcto.

---

## 7. Por qué k3s y no EKS

Es la desviación más visible respecto del enunciado y conviene justificarla
bien, porque es una decisión de ingeniería, no un atajo.

| | EKS | k3s sobre EC2 |
|---|---|---|
| Plano de control | Gestionado por AWS | Un proceso en una instancia EC2 |
| Costo del plano de control | **0,10 USD/hora** | 0 (va dentro del nodo) |
| ¿Se puede apagar? | **No.** Solo crear o destruir | Sí, como cualquier EC2 |
| Costo por sesión de 4 h | ~1,26 USD con IGV | **~0,79 USD con IGV** |
| Si se olvida encendido un mes | 73 USD solo el plano de control | Se apaga solo a la 01:00 |
| Deployments, HPA, PDB, cuotas, NetworkPolicy | Sí | Sí, idéntico |
| IRSA | Sí | No |
| Reposición automática de nodos | Managed node group | Auto Scaling Group |

El factor decisivo fue el límite de 1 USD por sesión fijado para este
proyecto. **EKS no tiene estado apagado**: el plano de control factura las 24
horas desde que se crea hasta que se destruye, y eso rompía el presupuesto
antes de encender un solo nodo.

k3s es Kubernetes certificado por la CNCF. Todo lo que la rúbrica evalúa del
módulo 2 —Deployments, réplicas, balanceo, cuotas, políticas de red— funciona
igual. Lo que se pierde es el plano de control gestionado y IRSA.

El Auto Scaling Group recupera además la prueba de caos del enunciado: al
terminar una instancia, el grupo lanza otra que instala k3s y se une al
clúster sola mediante su `user-data`.

---

## 8. Escalabilidad

### Horizontal

**A nivel de pods (HPA).** Entre 3 y 10 réplicas de `rag-api`, con objetivo
del 60 % de CPU y 75 % de memoria. La ventana de estabilización al subir es de
15 segundos —para que el escalado se vea durante la demostración— y de 180 al
bajar, para no quedarse corto si la carga vuelve.

**A nivel de nodos (ASG).** Entre 1 y 3 nodos trabajadores. Si el HPA pide más
réplicas de las que caben, se añade un nodo.

### Vertical

Cambiar el tipo de instancia o los límites del contenedor. Cuándo tiene
sentido cada uno:

| Situación | Escalado |
|---|---|
| Muchas consultas concurrentes | **Horizontal**: más réplicas |
| Una consulta concreta agota la memoria | **Vertical**: subir `limits.memory` |
| El job de Spark tarda demasiado | **Horizontal**: más workers |
| Un worker de Spark se queda sin memoria al cachear | **Vertical**: subir el worker a 4 GiB |

Un detalle que se aprendió construyendo esto: `SPARK_WORKER_MEMORY` debe ser
**menor** que el límite del contenedor. Si se le dice a Spark que dispone de
más memoria de la que Kubernetes permite, el kernel mata el proceso y Spark
solo informa de que "el executor se perdió", que es un error desconcertante de
diagnosticar.

---

## 9. Hallazgos de la validación local

Estos problemas se detectaron **ejecutando** el entorno en kind, no leyendo
los manifiestos. Se documentan porque explican decisiones del código:

| Hallazgo | Causa | Solución |
|---|---|---|
| El maestro de Spark no arrancaba: `NumberFormatException: tcp://10.96.143.0:7077` | Kubernetes inyecta `SPARK_MASTER_PORT` por el Service homónimo, y Spark lo lee como entero | `enableServiceLinks: false` |
| El despliegue de los workers se quedaba bloqueado | La cuota `limits.cpu: 3` no admitía el pod adicional de una actualización progresiva | `maxSurge: 0` en la estrategia |
| Prometheus no se creaba | La cuota de `monitoring` era demasiado baja | Subir `limits.cpu` a 4 |
| Los exportadores de métricas eran rechazados | El `LimitRange` exigía mínimo 50m/64Mi y ellos piden 30m/48Mi | Bajar el mínimo a 10m/32Mi |
| Todas las peticiones devolvían 401 | El ConfigMap tenía `COGNITO_USER_POOL_ID: "REEMPLAZAR_USER_POOL"`, un valor no vacío | Valor vacío por defecto y comprobación defensiva en el código |
| El job de Spark se colgaba sin error | El driver se anunciaba con el nombre del pod, irresoluble para los executors | `spark.driver.host` con la IP del pod |
| El job de ingesta no arrancaba: `NoRegionError` | botocore resuelve la región por `AWS_DEFAULT_REGION`, no por `AWS_REGION`. Lambda define ambas; Kubernetes, solo la que se declare | Declarar las dos en el Deployment y en el Job |
| El operador rechazaba el ServiceMonitor de Grafana | Su `scrapeTimeout` por defecto es 30 s, mayor que el `scrapeInterval` global de 15 s que fijamos | `grafana.serviceMonitor.scrapeTimeout: 10s` |
| `helm install` terminaba en `failed` con todo funcionando | Los Jobs del webhook de admisión no traen `resources`; con un `LimitRange` reciben el límite máximo por defecto (1 Gi cada uno) y la cuota de `monitoring` no tenía sitio | Dar `resources` explícitos a esos Jobs y a los sidecar |


El último merece comentario, porque es el tipo de diferencia que hace fallar
una migración de Lambda a contenedores y no se ve leyendo el código:

```python
>>> botocore.configprovider.BOTOCORE_DEFAUT_SESSION_VARIABLES['region']
('region', 'AWS_DEFAULT_REGION', None, None)
```

`qai-chat-core` sobrevive porque crea sus clientes con `region_name=REGION`
explícito. `qai-ingest-docs` escribe `boto3.client("bedrock-agent")` a secas y
depende del entorno. En Lambda funciona porque el runtime de AWS exporta
`AWS_REGION` **y** `AWS_DEFAULT_REGION`; fuera de Lambda, solo existe lo que
uno declare. Se corrigió en la configuración del pod, no en el handler.

Los dos últimos comparten raíz y merece la pena verla, porque es un efecto
de segundo orden del propio gobierno de recursos:

| Contenedor | Límite antes | Por qué | Límite ahora |
|---|---|---|---|
| `config-reloader` de Prometheus | 1 Gi | heredado del `LimitRange` | 64 Mi |
| `grafana-sc-dashboard` | 1 Gi | heredado del `LimitRange` | 128 Mi |
| `grafana-sc-datasources` | 1 Gi | heredado del `LimitRange` | 128 Mi |

Tres procesos que copian ficheros consumían 3 de los 6 Gi de la cuota. El
`LimitRange` existe para que ningún pod se quede sin límites, pero cuando el
chart no los declara, el valor que reciben es el **máximo**, no uno razonable.
Con la cuota al 95 % ya no cabía ningún pod más, y los Jobs del webhook de
admisión se quedaban en `FailedCreate` indefinidamente:

```
Error creating: pods "monitoreo-admission-create-..." is forbidden:
exceeded quota: cuota-monitoring, requested: limits.memory=1Gi,
used: limits.memory=5856Mi, limited: limits.memory=6Gi
```

Helm esperaba al hook, agotaba el plazo y daba la instalación por fallida
aunque Prometheus y Grafana estuvieran sirviendo. Tras poner límites
explícitos, el mismo Job pasa de llevar horas bloqueado a completarse en 5
segundos, el uso de la cuota baja de 5 856 Mi al 95 % a 3 360 Mi al 55 %, y
`helm install` termina en `deployed`.

La lección no es que la cuota fuera pequeña: era que estaba mal gastada.

---

## 9 bis. Lo que cambió al desplegar en AWS de verdad

kind valida los manifiestos; no valida la nube. Al desplegar en AWS
aparecieron diez fallos más, todos recogidos en `03-bitacora.md`. Tres
afectan al diseño y merecen estar aquí.

### El precio real de no tener IRSA

En §7 se justificó k3s en lugar de EKS por costo, anotando que se perdía
IRSA. Esa pérdida tiene una consecuencia concreta que no se ve en kind:

La política de red bloqueaba `169.254.169.254` siguiendo la buena práctica de
EKS, donde el pod recibe su propio rol por un token proyectado y el acceso a
los metadatos se cierra a propósito. En k3s **no hay IRSA**, así que esa
dirección es la única fuente de credenciales del pod. Resultado: el handler
respondía `Unable to locate credentials` con el rol correctamente asignado al
nodo.

La corrección es una regla explícita hacia IMDS. El contenido del riesgo
cambia: en EKS un pod comprometido no obtiene nada; en k3s obtiene lo mismo
que el nodo. Por eso la política de `infra/iam.tf` está acotada por ARN a los
recursos de la demo, y no a la cuenta.

Hay un segundo efecto de la misma elección: **k3s no autentica contra ECR**.
El kubelet de EKS lo hace solo; el de k3s devuelve `no basic auth
credentials`. Hace falta un secreto de registro, que además caduca a las 12
horas. Para un entorno que vive una tarde es aceptable; para uno permanente,
no.

### Escalar por CPU no sirve para esta carga

El HPA está configurado al 60 % de CPU. Bajo 25 usuarios concurrentes la CPU
de los pods se quedó en el 2-4 % y **no escaló ni una réplica**, mientras la
latencia p95 subía a 7,2 s contra un objetivo de 3 s.

No es un umbral mal puesto: es el indicador equivocado. `rag-api` pasa casi
toda la petición esperando la respuesta de Bedrock, no calculando. Por mucha
concurrencia que entre, la CPU no se mueve.

| Indicador | ¿Refleja la saturación de este servicio? |
|---|---|
| CPU | No. Trabajo de entrada/salida, no de cálculo |
| Memoria | No. Es plana y no depende de la concurrencia |
| **Peticiones en curso** | **Sí.** Ya se publica como `ragapi_peticiones_en_curso` |
| Peticiones por segundo | Sí, si la latencia es estable |

### Resuelto: el HPA escala por concurrencia

El 3 de diciembre se implanto el cambio. `prometheus-adapter` publica la API
`custom.metrics.k8s.io` a partir de las metricas que Prometheus ya recogia, y
el HPA pasa a tener tres senales, quedandose con la que pida mas replicas:

| Metrica | Objetivo | Papel |
|---|---|---|
| `peticiones_en_curso` | 4 por pod | **La que decide** |
| CPU | 60 % | Red de seguridad |
| Memoria | 75 % | Red de seguridad |

El objetivo de 4 no es arbitrario. Cada llamada al modelo tarda entre 2 y 4
segundos; con cuatro peticiones en vuelo por pod, el cuarto cliente espera ya
unos 3 segundos, que es justo el objetivo de latencia del caso. Pasar de ahi
lo incumple, de modo que ese es el punto donde conviene añadir una replica y
no mas tarde.

Verificado con 120 usuarios concurrentes:

```
$ kubectl -n qai describe hpa rag-api
Metrics:                              ( current / target )
  "peticiones_en_curso" on pods:      23 / 4
  resource cpu on pods:               0% (2m) / 60%

Events:
  SuccessfulRescale  New size: 6;  reason: pods metric peticiones_en_curso above target
  SuccessfulRescale  New size: 10; reason: pods metric peticiones_en_curso above target
```

De 3 a 10 replicas en 30 segundos, **con la CPU al 0 %**. Esa ultima linea es
la demostracion: la senal que disparo el escalado fue la concurrencia, y la
CPU ni se entero.

Hubo ademas un detalle revelador. Durante el arranque, `metrics-server`
devolvio `FailedGetResourceMetric` para CPU y memoria y el HPA se quedo sin
esas dos metricas. Escalo igualmente, porque la que importa seguia
disponible.

### Un error que no se veía

El handler guardaba cada turno en DynamoDB con `createdAt` numérico, y la
tabla de demo lo declaraba como cadena. Ninguna conversación se guardaba, y
**la API seguía devolviendo 200 con la respuesta correcta**: el handler atrapa
la excepción, la imprime y continúa.

Se descubrió contando los registros de la tabla, no mirando las respuestas.
Es el argumento más claro a favor de verificar los efectos y no solo los
códigos de estado.

---

## 10. Trazabilidad con la rúbrica

| Módulo | Dónde está |
|---|---|
| 1. Red y almacenamiento | `infra/vpc.tf`, `storage.tf`, `rds.tf` · §2 y §5 de este documento |
| 2. Contenedores y orquestación | `services/`, `k8s/` · §3 |
| 3. Procesamiento distribuido | `spark/`, `k8s/spark/` |
| 4. Monitoreo y resiliencia | `monitoring/`, `tests/` · §8 |
| 5. Data center | `docs/02-datacenter.md` |
