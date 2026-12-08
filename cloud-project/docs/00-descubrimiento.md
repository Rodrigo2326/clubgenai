# Fase 0 — Reporte de descubrimiento

**Proyecto:** entorno de demostración sobre QAI Chatbot Studio
**Fecha:** 29/11/2026
**Modo:** exploración en solo lectura. No se modificó ningún archivo ni recurso existente.
**Rama:** `feature/servicios-cloud` (creada desde `master`)

---

## 1. Resumen ejecutivo

El código de las Lambdas es **inusualmente portable**: no usa `/tmp`, no consulta el
contexto de Lambda ni lee variables `AWS_LAMBDA_*`, y su única dependencia externa es
`boto3`. Llevarlo a un contenedor es viable con un adaptador fino, tal como plantea el
documento de instrucciones.

Sin embargo, **la arquitectura real difiere de la que asume el enunciado** en tres puntos
que afectan al diseño del adaptador y a la rúbrica. El más importante: **no existe
Cognito**. La autenticación de usuario final la resuelve el servidor Express sobre EC2
con Google OAuth 2.0, y las Lambdas se protegen con firma SigV4 (`AWS_IAM`), no con JWT.

---

## 2. Inventario de funciones Lambda

19 funciones, todas con el mismo patrón: archivo `lambda_function.py`, handler
`lambda_function.lambda_handler`, firma `lambda_handler(event, context)`.

| Función | Líneas | Runtime | Memoria | Timeout | Rol |
|---|---|---|---|---|---|
| `qai-chat-core` | 854 | python3.14 | 1024 MB | 120 s | **Orquestador RAG** |
| `qai-session-process-attachment` | 551 | python3.14 | 256 MB | 120 s | Procesa adjuntos de sesión |
| `qai-kb-folders` | 272 | python3.12 | 128 MB | 15 s | Carpetas de la base de conocimiento |
| `qai-list-bot-files` | 191 | python3.14 | 128 MB | 15 s | Lista documentos de un bot |
| `qai-provision-kb` | 182 | python3.12 | 256 MB | 300 s | **Aprovisiona Knowledge Base** |
| `qai-ws-send-message` | 169 | python3.14 | 128 MB | 60 s | Envía por WebSocket |
| `qai-delete-bot` | 163 | python3.14 | 128 MB | 120 s | Elimina bot |
| `qai-session-get-upload-url` | 134 | python3.14 | 128 MB | 3 s | URL prefirmada (sesión) |
| `qai-get-upload-url` | 128 | python3.14 | 128 MB | 3 s | URL prefirmada (KB) |
| `qai-session-attachments-status` | 122 | python3.14 | 128 MB | 3 s | Estado de adjuntos |
| `qai-session-upload-complete` | 98 | python3.14 | 128 MB | 3 s | Cierra carga de adjunto |
| `qai-create-bot` | 95 | python3.14 | 256 MB | 15 s | Crea bot |
| `qai-ingest-docs` | 76 | python3.14 | 128 MB | 30 s | **Ingesta / indexación** |
| `qai-update-bot` | 48 | python3.14 | 128 MB | 3 s | Actualiza bot |
| `qai-list-bots` | 25 | python3.14 | 128 MB | 3 s | Lista bots |
| `qai-publish-bot` | 23 | python3.14 | 128 MB | 3 s | Publica bot |
| `qai-ws-connect` | 9 | python3.14 | 128 MB | 3 s | Conexión WebSocket |
| `qai-lambdadummy` | 8 | python3.14 | 128 MB | 3 s | Placeholder |
| `qai-ws-disconnect` | 5 | python3.14 | 128 MB | 3 s | Desconexión WebSocket |

**Ruta en el repositorio:** `lambdas_qai/<nombre>/lambda_function.py`

### Orquestador RAG vs ingesta

- **Orquestador del chat:** `qai-chat-core`. Clasifica la intención con Nova Lite,
  recupera de la Knowledge Base del bot, genera con el modelo configurado, persiste el
  turno en DynamoDB y emite la respuesta por WebSocket.
- **Ingesta / indexación:** `qai-ingest-docs` (lanza el job de sincronización),
  `qai-provision-kb` (crea la KB y su data source) y `qai-session-process-attachment`
  (procesa adjuntos efímeros de una conversación, sin tocar la KB del bot).

---

## 3. Dependencias

**No existe ningún `requirements.txt` ni `package.json` en `lambdas_qai/`.**

Los únicos módulos importados en las 19 funciones son:

```
boto3  botocore  decimal  io  json  os  re  time  typing  urllib  uuid  xml  zipfile
```

Es decir: **`boto3` / `botocore` más la librería estándar de Python**. En Lambda, `boto3`
viene incluido en el runtime; al contenerizar habrá que instalarlo explícitamente, y
conviene fijar la versión para evitar diferencias de comportamiento.

---

## 4. Formato de evento (crítico para el adaptador)

### API HTTP

| Dato | Valor |
|---|---|
| API | `qai-http-api`, id `<API_GATEWAY_ID>` |
| Tipo | **HTTP API (API Gateway v2)** |
| Integración | `AWS_PROXY` |
| **PayloadFormatVersion** | **2.0** |
| Autorización de las rutas | **`AWS_IAM`** (firma SigV4) |

### Campos del evento realmente leídos

Medido sobre el código, no supuesto:

| Campo | Usos | Observación |
|---|---|---|
| `event["body"]` | 10 | Principal. Cadena JSON o dict. |
| `event["pathParameters"]` | 7 | Existe igual en payload 1.0 y 2.0. |
| `event["requestContext"]` | 4 | WebSocket (`connectionId`) y método HTTP. |
| `event["httpMethod"]` | 2 | Con **respaldo** a `requestContext.http.method`. |
| `event["Records"]` | 1 | Invocación por evento (S3/SQS), no HTTP. |

Dos funciones (`qai-kb-folders`, `qai-list-bot-files`) ya contemplan ambos formatos de
forma defensiva:

```python
event.get("httpMethod")
or event.get("requestContext", {}).get("http", {}).get("method", "GET")
```

### Contrato mínimo que debe construir el adaptador

```json
{
  "body": "<cuerpo HTTP como cadena JSON>",
  "pathParameters": { "botId": "..." },
  "requestContext": { "http": { "method": "POST" } }
}
```

`qai-chat-core` normaliza la entrada con esta función, lo que simplifica el adaptador:

```python
def parse_event(event):
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body)      # ruta habitual desde API Gateway
    if body is None:
        return event                 # invocación directa
    return body
```

### WebSocket

API `qai-websocket`, id `ukxnw8e93i`, endpoint
`wss://ukxnw8e93i.execute-api.us-east-1.amazonaws.com/dev`. Las funciones
`qai-ws-connect` / `qai-ws-disconnect` / `qai-ws-send-message` leen
`event["requestContext"]["connectionId"]`.

---

## 5. Autenticación: discrepancia con el enunciado

> El enunciado (§0 y §5.1.3) asume Cognito y pide que el adaptador *"valide el JWT contra
> el user pool de demo"*.

**No existe Cognito en este sistema.** Comprobaciones realizadas:

- Cero coincidencias de `authorizer`, `claims` o `cognito` en las 19 Lambdas.
- Todas las rutas del API HTTP declaran `AuthorizationType = AWS_IAM`.
- No hay ningún user pool en la cuenta asociado al proyecto.

El modelo real de seguridad es en dos capas:

1. **Usuario final → servidor:** Google OAuth 2.0 mediante Passport en el BFF Express
   sobre EC2. La sesión se persiste en PostgreSQL (tabla `session`) y el rol del usuario
   vive en la tabla `users`.
2. **Servidor → Lambdas:** el BFF firma las peticiones con **SigV4** y API Gateway las
   valida con `AWS_IAM`. Las Lambdas no inspeccionan identidad de usuario.

**Implicación para el diseño:** el adaptador no puede limitarse a copiar lo que hace hoy
API Gateway, porque hoy no hay JWT que validar. Es una decisión abierta que planteo en §9.

---

## 6. Variables de entorno

### `qai-chat-core`

| Variable | Valor | Apunta a |
|---|---|---|
| `KNOWLEDGE_BASE_ID` | `<KNOWLEDGE_BASE_ID>` | KB de respaldo (Bedrock) |
| `INTENT_MODEL_ID` | `us.amazon.nova-lite-v1:0` | Clasificador de intención |
| `MODEL_ID_MAP_JSON` | 19 perfiles de inferencia | Modelos Claude, Llama, DeepSeek |
| `BOTS_TABLE` *(por defecto)* | `qai-bots` | DynamoDB |
| `CHATS_TABLE` | `qai-chats` | DynamoDB |
| `CHATS_SESSION_INDEX` | `sessionId-createdAt-index` | GSI de DynamoDB |
| `CHAT_HISTORY_TURNS` | `6` | Turnos de contexto |
| `KB_FOLDERS_TABLE` | `qai-kb-folders` | DynamoDB |
| `DOCS_BUCKET` | `qai-kb-docs` | S3 |

### `qai-ingest-docs`

| Variable | Valor |
|---|---|
| `KNOWLEDGE_BASE_ID` | `<KNOWLEDGE_BASE_ID>` |
| `DATA_SOURCE_ID` | `ZE5NGSHOWQ` |

**No se detectó Redis ni ninguna caché externa** en las variables de entorno, pese a que
el enunciado (§5.2) asume su existencia.

---

## 7. Base vectorial

| Dato | Valor |
|---|---|
| Servicio | **Amazon Bedrock Knowledge Bases** |
| Tipo de almacén | **`S3_VECTORS`** |
| Colecciones OpenSearch Serverless | **ninguna** |
| Knowledge Bases existentes | 5, todas `ACTIVE` |

Las cinco KB son: `qai-knowledge-base` (<KNOWLEDGE_BASE_ID>, la de respaldo),
`qai-kb-comercio-internacional`, `qai-kb-comercial-scl`, `qai-kb-academico` y
`kb-chatbot-docs`.

El enunciado menciona OpenSearch Serverless o pgvector como posibilidades. **Ninguna
aplica.** Es un dato económicamente relevante: S3 Vectors no tiene costo mínimo mensual,
mientras que OpenSearch Serverless cobra por OCU aunque esté ocioso.

---

## 8. Región, modelos e IaC

- **Región:** `us-east-1` (toda la infraestructura).
- **Modelos Bedrock:** Nova Lite para intención; familias Claude, Llama y DeepSeek para
  generación, siempre vía *inference profiles* con ARN de la cuenta.
- **IaC existente: ninguna.** No hay Terraform, CDK, SAM ni Serverless Framework en el
  repositorio. La infraestructura actual se creó a mano.
- Sí existe `config/` con exportaciones JSON de referencia: `apigw-routes.json`,
  `apigw-integrations.json`, `lambdas-config.json`, `knowledge-bases.json`,
  `vector-indexes.json`, `iam-policies.json`, `s3-inventario.json`,
  `security-group.json`. Son útiles para **replicar esquemas** en el entorno de demo sin
  tocar producción.

### Esquemas DynamoDB a replicar (sin datos)

| Tabla | Clave de partición | Clave de ordenación | Índice secundario |
|---|---|---|---|
| `qai-bots` | `botId` | — | — |
| `qai-chats` | `chatId` | — | `sessionId-createdAt-index` (`sessionId` + `createdAt`) |
| `qai-kb-folders` | `pk` | `sk` | — |
| `qai-session-attachments` | `pk` | `sk` | — |

Todas en modo **PAY_PER_REQUEST** (sin costo en reposo).

---

## 9. Riesgos de ejecutar el código fuera de Lambda

Esta es la mejor noticia del descubrimiento. Comprobado por búsqueda directa:

| Riesgo buscado | Resultado |
|---|---|
| Uso de `/tmp` | **ninguna función** |
| `context.get_remaining_time_in_millis()` | **ninguna función** |
| Variables `AWS_LAMBDA_*` | **ninguna función** |
| Capas (Lambda Layers) con código propio | no se detectaron en el repositorio |
| Dependencias nativas compiladas | ninguna |

Quedan tres consideraciones reales, ninguna bloqueante:

1. **Credenciales.** En Lambda las entrega el rol de ejecución. En Kubernetes habrá que
   usar IRSA o EKS Pod Identity. `boto3` resolverá las credenciales igual.
2. **Respuesta por WebSocket.** `qai-chat-core` publica la respuesta llamando a
   `apigatewaymanagementapi` con `connectionId`, `domainName` y `stage`. Fuera del flujo
   WebSocket esos valores no existen. El adaptador HTTP debe invocar la ruta que
   **devuelve** la respuesta (`statusCode` / `body`), que el código ya contempla, y no
   depender del envío por socket.
3. **Runtime 3.14.** Es muy reciente. Habrá que verificar que exista imagen base oficial
   `python:3.14-slim`; si no, usar 3.12 (dos funciones ya corren en 3.12) y documentar la
   diferencia.

---

## 9 bis. Caso empresarial y su efecto sobre lo técnico

El enunciado actualizado (§0) fija el caso: **CAJA MUNICIPAL ICA**, entidad de
microfinanzas, y aclara que **QAI es la solución, no la empresa del caso**. Esto no
cambia nada de los hallazgos técnicos anteriores, pero sí determina contenido que de otro
modo habría tenido que inventar:

| Elemento | Valor que impone el caso |
|---|---|
| Áreas / tenants del dataset y de los bots | Créditos, Operaciones, Cumplimiento (PLAFT), Riesgos, Atención al Cliente |
| Naturaleza de los logs sintéticos de Spark | Logs de **auditoría regulatoria** de la caja |
| Documentos de demo del `ingest-job` | Normativa interna ficticia: crédito, SBS, PLAFT, manuales operativos |
| Usuarios de Cognito de demo | Perfiles de la caja, no genéricos |
| Data center del módulo 5 | El que la caja tendría que montar para alojar QAI por su cuenta |

**Carácter académico.** El propio enunciado obliga a dejar constancia de que la
infraestructura actual, las cifras y los documentos son **supuestos elaborados por el
equipo**, no datos reales de la institución, y a no presentarlos como reales. Esa nota irá
visible en `docs/caso-empresarial.md` y se repetirá en la portada de la documentación que
se entregue.

Los tres problemas del AS-IS se corresponden uno a uno con los módulos técnicos, lo que
da una narrativa limpia para la sustentación:

| Problema de la caja (AS-IS) | Módulo que lo resuelve |
|---|---|
| El servidor local no procesa el volumen de logs de auditoría | Módulo 3 — clúster Spark distribuido |
| Punto único de falla (un solo servidor físico) | Módulo 2 — réplicas, HPA, PDB y pruebas de caos |
| Sin observabilidad ni elasticidad | Módulo 4 — Prometheus, Grafana y escalado automático |

---

## 10. Discrepancias entre el enunciado y la realidad

| El enunciado asume | Realidad verificada | Impacto |
|---|---|---|
| Cognito para autenticación | Google OAuth en el BFF + `AWS_IAM` SigV4 | **Alto** — rediseñar §5.1.3 |
| CloudFront | No se encontró ninguna distribución | Bajo — se documenta |
| Base vectorial tipo OpenSearch/pgvector | Bedrock KB sobre **S3 Vectors** | Medio — abarata la opción A de §9.1 |
| Arquitectura "totalmente serverless" | Híbrida: EC2 con Express + 19 Lambdas | Bajo — encaja mejor con "híbrido" |
| Redis en uso | No existe hoy | Bajo — se crearía nuevo en la demo |

Ninguna impide cumplir la rúbrica; todas obligan a decidir antes de escribir código.

---

## 11. Bloqueos que requieren tu decisión

### 11.1 Perfil de AWS (§1.7 del enunciado)

El enunciado dice literalmente: *"No usar el perfil/credenciales AWS de producción. Usa
un perfil dedicado (`AWS_PROFILE=cloud-demo`). Si no existe, **detente y pídelo**."*

En esta máquina **solo existe el perfil `default`**, que es el de producción
(cuenta <ID-DE-CUENTA>, usuario `rodrigo`). Tú indicaste usar tu cuenta de AWS, lo que
corresponde a la **opción B de §9.2**: misma cuenta con aislamiento por etiquetas e IAM.
Necesito que lo confirmes explícitamente, porque contradice una restricción marcada como
no negociable.

### 11.2 Base vectorial de la demo (§9.1)

- **Opción A** — KB propia de demo con S3 Vectors. Aislamiento total. Costo: céntimos al
  mes (S3 Vectors no tiene mínimo). **Recomendada**, y más barata de lo que el enunciado
  suponía.
- **Opción B** — acceso solo lectura a la KB existente mediante un rol nuevo. Sin cambios
  en producción, pero añade consultas sobre el índice real.

### 11.3 Autenticación del adaptador — resuelto por el propio enunciado

Esta ya no es una pregunta abierta. El enunciado decide:

- §4 pide *"Cognito: user pool de demo con 2–3 usuarios de prueba"*, creado por Terraform
  en `infra/cognito.tf`.
- §5.1.3 pide que el adaptador *"valide el JWT contra el user pool de demo"*.

Se creará por tanto un user pool **nuevo y exclusivo de la demo**. No toca producción y no
tiene costo por este volumen.

**Nota de precisión técnica:** el paréntesis de §5.1.3 —*"lo que hoy hace el autorizador de
API Gateway"*— describe mal el sistema actual, porque hoy no hay ningún autorizador de
Cognito: las rutas usan `AWS_IAM` con firma SigV4. La instrucción sigue siendo
implementable; simplemente el adaptador **no replicará** un mecanismo existente, sino que
introducirá uno nuevo propio del entorno de demostración. Conviene decirlo así en la
sustentación para no afirmar algo inexacto sobre la arquitectura real.

### 11.4 Datos de demo (§9.3) y DNS (§9.4)

- Datos: documentos ficticios redactados para **CAJA MUNICIPAL ICA** (**recomendado** por
  el propio enunciado) o copia de los existentes.
- DNS: por defecto **no se toca**; se usará el hostname del ALB.

---

## 12. Advertencia de costo

Es el punto que más conviene mirar antes de aprobar nada. El entorno que describe el
enunciado es **mucho más caro que toda tu cuenta actual**.

| Componente | USD/hora | USD/mes si queda encendido |
|---|---|---|
| Plano de control de EKS | 0,10 | 73 |
| 3 nodos `t3.large` | 0,25 | 182 |
| NAT Gateway | 0,045 | 33 |
| ALB | 0,023 | 16 |
| RDS `db.t4g.micro` | 0,016 | 12 |
| Discos EBS (nodos y PVC) | — | ~10 |
| **Total** | **≈ 0,43** | **≈ 326** |

Para comparar: tu cuenta completa va a facturar **unos 43 USD en diciembre**, y acabamos
de dedicar una sesión entera a bajarla desde 200.

- Una sustentación de 4 horas cuesta **menos de 2 USD**. Perfectamente asumible.
- Olvidarlo encendido **un mes cuesta 326 USD**, ocho veces tu factura actual.

Por eso propongo, antes de tocar AWS:

1. Desarrollar y validar todo en **`kind`** (Kubernetes local, costo cero), como ya
   contempla el enunciado en §10.
2. Añadir el presupuesto de AWS Budgets con alertas a 15 y 30 USD **en el primer
   `apply`**, no al final.
3. Reutilizar el mecanismo de apagado programado que ya existe en la cuenta para que el
   entorno no pueda quedarse encendido por descuido.

---

## 13. Lo que NO se tocó

Confirmación de cumplimiento de §1 y §11.1:

- Ningún archivo existente del repositorio fue modificado.
- Todo lo creado vive bajo `cloud-project/`.
- Rama nueva `feature/servicios-cloud`, separada de `master`.
- Ningún recurso de AWS fue creado, modificado ni eliminado. Todas las llamadas fueron de
  solo lectura (`describe-*`, `get-*`, `list-*`).
- clubgenai.com permanece apagado y sin cambios, igual que antes de este análisis.

---

## 14. Propuesta de siguiente paso

Una vez decidas los cuatro puntos de §11, el orden que propone el enunciado (§12) es
sensato y lo seguiría tal cual:

1. Terraform completo, solo `plan` (sin `apply`).
2. Imagen `rag-api` y prueba local con `docker run`.
3. Manifiestos en `kind`.
4. Spark en `kind`.
5. Monitoreo en `kind`.
6. **Confirmación tuya** → `apply` en AWS.
7. Pruebas de carga y caos.
8. Documentación final.

Los pasos 1 a 5 **no cuestan nada** y cubren buena parte de la rúbrica. El gasto real
empieza en el paso 6.
