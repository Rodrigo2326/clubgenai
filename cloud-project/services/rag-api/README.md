# rag-api — el handler de Lambda sobre HTTP

Esta imagen ejecuta el código de las funciones Lambda de QAI **sin modificar
ni una línea**.

---

## Qué es código nuevo y qué es código copiado

| Archivo | Origen |
|---|---|
| `adapter/main.py` | **Nuevo.** Servidor HTTP, sondas y métricas |
| `adapter/evento.py` | **Nuevo.** Traducción HTTP ↔ evento de Lambda |
| `adapter/autenticacion.py` | **Nuevo.** Validación del JWT de Cognito |
| `requirements.txt` | **Nuevo.** Dependencias del adaptador |
| `/opt/qai/chat/lambda_function.py` | **Copiado** de `lambdas_qai/qai-chat-core/` |
| `/opt/qai/ingest/lambda_function.py` | **Copiado** de `lambdas_qai/qai-ingest-docs/` |

Los dos últimos llegan a la imagen con sendos `COPY` literales. No hay ningún
paso intermedio que los transforme:

```dockerfile
COPY lambdas_qai/qai-chat-core/lambda_function.py   /opt/qai/chat/lambda_function.py
COPY lambdas_qai/qai-ingest-docs/lambda_function.py /opt/qai/ingest/lambda_function.py
```

Por eso el contexto de construcción es la **raíz del repositorio**:

```bash
docker build -f cloud-project/services/rag-api/Dockerfile -t qai/rag-api:dev .
```

Cada handler va a su propio directorio porque ambos archivos se llaman
`lambda_function.py` y compartirían nombre de módulo. `RUTA_HANDLER` decide
cuál se importa: el chat en el Deployment, la ingesta en el Job.

---

## El contrato del evento

No se supuso: se determinó inspeccionando la API real en la Fase 0 (ver
`docs/00-descubrimiento.md` §4). Es una **HTTP API de API Gateway con
PayloadFormatVersion 2.0**, y los campos que el código lee de verdad son tres:

```json
{
  "body": "<cuerpo HTTP como cadena JSON>",
  "pathParameters": { "botId": "..." },
  "requestContext": { "http": { "method": "POST" } }
}
```

El adaptador construye además los campos de payload 1.0 (`httpMethod`,
`path`), porque dos handlers los leen con respaldo y así no se depende de ese
respaldo.

`qai-chat-core` normaliza la entrada con su propia función, lo que simplifica
mucho el adaptador:

```python
def parse_event(event):
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body)
    if body is None:
        return event
    return body
```

---

## El contexto simulado

`ContextoLambda` reproduce el objeto que AWS inyecta: `aws_request_id`,
`function_name`, `memory_limit_in_mb`, `get_remaining_time_in_millis()`…

La Fase 0 confirmó que **ninguna** de las 19 funciones consulta el tiempo
restante, pero se implementa igualmente: si alguna lo hiciera en el futuro,
encontraría un valor coherente en lugar de un error.

---

## Autenticación

**clubgenai.com no usa Cognito.** Su autenticación real es Google OAuth 2.0 en
el servidor Express, y las Lambdas se protegen con firma SigV4 (`AWS_IAM`).

El módulo `autenticacion.py` no replica nada existente: introduce un mecanismo
propio del entorno de demostración, que es lo que pide §5.1.3 del enunciado.
El user pool contra el que valida es nuevo y exclusivo de la demo.

Con `COGNITO_USER_POOL_ID` vacío la validación queda desactivada, lo que
permite probar la imagen en local sin levantar nada en AWS.

> **Detalle aprendido ejecutándolo:** si la variable contiene un marcador sin
> sustituir (`REEMPLAZAR_USER_POOL`), el valor no está vacío y el adaptador
> creería tener autenticación configurada, rechazando **todas** las peticiones
> con 401. La función `validacion_activa()` descarta explícitamente esos
> marcadores.

---

## Endpoints

| Ruta | Para qué |
|---|---|
| `POST /chat` | Consulta al asistente |
| `POST /bots/{bot_id}/chat` | Igual, con el bot en la ruta |
| `GET /healthz` | Liveness. Solo comprueba que el proceso vive |
| `GET /readyz` | Readiness. Además, que el handler se importó |
| `GET /metrics` | Métricas de Prometheus |
| `GET /` | Información del servicio |

`/healthz` no comprueba dependencias a propósito: si fallara DynamoDB, no
tendría sentido que Kubernetes reiniciara el pod.

---

## Métricas

| Métrica | Tipo | Qué mide |
|---|---|---|
| `ragapi_peticiones_total` | Counter | Peticiones por método, ruta y código |
| `ragapi_latencia_segundos` | Histogram | Latencia, 13 buckets de 50 ms a 60 s |
| `ragapi_peticiones_en_curso` | Gauge | Concurrencia actual |
| `ragapi_errores_handler_total` | Counter | Excepciones no controladas |
| `ragapi_handler_cargado` | Gauge | 1 si el handler se importó |

Los buckets cubren desde una respuesta de caché (~50 ms) hasta una generación
completa del modelo (hasta 60 s), que es el rango real de este servicio.

---

## Probar en local

```bash
docker build -f cloud-project/services/rag-api/Dockerfile -t qai/rag-api:dev .
docker run -d --name qai-prueba -p 8080:8080 -e AWS_REGION=us-east-1 qai/rag-api:dev

curl localhost:8080/readyz
# {"listo":true,"funcion":"qai-chat-core"}

curl -X POST localhost:8080/chat -H "Content-Type: application/json" \
  -d '{"botId":"demo","sessionId":"s1","message":"requisitos credito MYPE"}'
```

Sin credenciales de AWS la respuesta será un error del propio handler. **Eso
es lo esperado y es la evidencia de que funciona**: los logs muestran sus
mensajes de error en su orden real y el traceback atraviesa su archivo.

```bash
docker logs qai-prueba
# HISTORY_LOAD_ERROR: Unable to locate credentials
# INTENT_CLASSIFIER_ERROR: Unable to locate credentials
# CHAT_CORE_ERROR: Traceback ... File "/opt/qai/chat/lambda_function.py", line 573
```

> No se le dan credenciales a propósito: `qai-chat-core` escribe cada turno en
> la tabla `qai-chats`, y hacerlo sin la configuración de demo escribiría en
> la tabla de producción.

---

## Seguridad de la imagen

- Construcción multi-etapa: la imagen final no lleva compilador ni caché de pip
- Usuario sin privilegios (uid 10001)
- Sistema de archivos de solo lectura, salvo `/tmp` montado como `emptyDir`
- Todas las capacidades de Linux retiradas
- Sin `curl` ni herramientas de red innecesarias
