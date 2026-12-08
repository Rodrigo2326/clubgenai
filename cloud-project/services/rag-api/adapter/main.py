"""
Servidor HTTP que ejecuta los handlers de Lambda sin modificarlos.

El handler se importa tal cual desde /opt/qai, donde el Dockerfile lo copia
desde lambdas_qai/<funcion>/lambda_function.py. Este proceso no edita, parchea
ni envuelve su logica: construye el evento, invoca lambda_handler(event,
context) y traduce la respuesta.

Expone ademas los tres endpoints que necesita Kubernetes:
    /healthz  liveness
    /readyz   readiness
    /metrics  Prometheus
"""
from __future__ import annotations

import asyncio
import importlib
import logging
import os
import sys
import time

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from autenticacion import ErrorAutenticacion, validacion_activa, validar
from evento import ContextoLambda, construir_evento, traducir_respuesta

logging.basicConfig(
    level=os.environ.get("NIVEL_LOG", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("adaptador")

# El codigo de la Lambda vive aqui dentro de la imagen.
RUTA_HANDLER = os.environ.get("RUTA_HANDLER", "/opt/qai/chat")
NOMBRE_FUNCION = os.environ.get("NOMBRE_FUNCION", "qai-chat-core")
TIMEOUT_MS = int(os.environ.get("TIMEOUT_HANDLER_MS", "120000"))

if RUTA_HANDLER not in sys.path:
    sys.path.insert(0, RUTA_HANDLER)

#############################################################################
# Metricas
#############################################################################

PETICIONES = Counter(
    "ragapi_peticiones_total",
    "Peticiones atendidas por el adaptador",
    ["metodo", "ruta", "codigo"],
)
LATENCIA = Histogram(
    "ragapi_latencia_segundos",
    "Tiempo de respuesta extremo a extremo",
    ["ruta"],
    # Cubre desde una respuesta de cache hasta una generacion completa del
    # modelo, que es el rango real de este servicio.
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 13, 21, 34, 60),
)
EN_CURSO = Gauge("ragapi_peticiones_en_curso", "Peticiones siendo atendidas ahora mismo")
ERRORES_HANDLER = Counter("ragapi_errores_handler_total", "Excepciones no controladas del handler")
HANDLER_LISTO = Gauge("ragapi_handler_cargado", "1 si el handler se importo correctamente")

#############################################################################
# Carga del handler
#############################################################################

_handler = None
_error_carga: str | None = None


def cargar_handler():
    """
    Importa lambda_function y devuelve su lambda_handler.

    Se hace al arrancar y no en cada peticion: importar el modulo crea los
    clientes de boto3, que conviene reutilizar entre invocaciones igual que
    hace Lambda entre ejecuciones en caliente.
    """
    global _handler, _error_carga

    try:
        modulo = importlib.import_module("lambda_function")
        _handler = modulo.lambda_handler
        _error_carga = None
        HANDLER_LISTO.set(1)
        log.info("Handler %s cargado desde %s", NOMBRE_FUNCION, RUTA_HANDLER)
    except Exception as e:  # noqa: BLE001 - se quiere capturar cualquier fallo de import
        _handler = None
        _error_carga = f"{type(e).__name__}: {e}"
        HANDLER_LISTO.set(0)
        log.error("No se pudo cargar el handler: %s", _error_carga)

    return _handler


app = FastAPI(
    title="QAI rag-api (entorno de demostracion)",
    description=(
        "Ejecuta el handler de Lambda sin modificarlo. "
        "Caso: CAJA MUNICIPAL ICA."
    ),
    version="1.0.0",
)


@app.on_event("startup")
async def al_arrancar() -> None:
    cargar_handler()


#############################################################################
# Sondas y metricas
#############################################################################


@app.get("/healthz", include_in_schema=False)
async def healthz() -> PlainTextResponse:
    """Liveness: el proceso esta vivo. No comprueba dependencias a proposito:
    si fallara DynamoDB no tiene sentido que Kubernetes reinicie el pod."""
    return PlainTextResponse("ok")


@app.get("/readyz", include_in_schema=False)
async def readyz() -> Response:
    """Readiness: ademas, el handler se importo. Si no, el pod no recibe trafico."""
    if _handler is None:
        return JSONResponse(
            {"listo": False, "motivo": _error_carga or "handler no cargado"},
            status_code=503,
        )
    return JSONResponse({"listo": True, "funcion": NOMBRE_FUNCION})


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


#############################################################################
# Invocacion del handler
#############################################################################


async def _ejecutar(evento: dict):
    """
    El handler es sincrono y puede tardar decenas de segundos esperando al
    modelo. Se lanza en un hilo aparte para no bloquear el bucle de eventos, o
    las sondas de Kubernetes empezarian a fallar bajo carga.
    """
    contexto = ContextoLambda(NOMBRE_FUNCION, TIMEOUT_MS)
    return await asyncio.to_thread(_handler, evento, contexto)


@app.post("/chat")
@app.post("/bots/{bot_id}/chat")
async def chat(request: Request, bot_id: str | None = None) -> Response:
    """
    Punto de entrada del chat RAG. El cuerpo se pasa intacto al handler, que lo
    interpreta con su propia funcion parse_event.
    """
    ruta = request.url.path
    inicio = time.perf_counter()
    EN_CURSO.inc()

    try:
        if _handler is None:
            PETICIONES.labels("POST", ruta, "503").inc()
            return JSONResponse(
                {"error": "El servicio aun no esta listo", "detalle": _error_carga},
                status_code=503,
            )

        try:
            claims = validar(request.headers.get("authorization"))
        except ErrorAutenticacion as e:
            PETICIONES.labels("POST", ruta, "401").inc()
            return JSONResponse({"error": str(e)}, status_code=401)

        cuerpo = await request.body()

        evento = construir_evento(
            metodo="POST",
            ruta=ruta,
            cuerpo=cuerpo,
            cabeceras=dict(request.headers),
            parametros_ruta={"botId": bot_id} if bot_id else None,
            parametros_consulta=dict(request.query_params) or None,
            claims=claims,
        )

        try:
            resultado = await _ejecutar(evento)
        except Exception as e:  # noqa: BLE001
            ERRORES_HANDLER.inc()
            log.exception("El handler lanzo una excepcion")
            PETICIONES.labels("POST", ruta, "500").inc()
            return JSONResponse(
                {"error": "Error interno al procesar la consulta", "tipo": type(e).__name__},
                status_code=500,
            )

        codigo, cabeceras, datos = traducir_respuesta(resultado)
        PETICIONES.labels("POST", ruta, str(codigo)).inc()
        return Response(content=datos, status_code=codigo, headers=cabeceras)

    finally:
        EN_CURSO.dec()
        LATENCIA.labels(ruta).observe(time.perf_counter() - inicio)


@app.get("/", include_in_schema=False)
async def raiz() -> JSONResponse:
    return JSONResponse(
        {
            "servicio": "qai-rag-api",
            "entorno": "demostracion",
            "caso": "CAJA MUNICIPAL ICA",
            "funcion": NOMBRE_FUNCION,
            "handler_cargado": _handler is not None,
            "autenticacion": "cognito" if validacion_activa() else "desactivada (modo local)",
        }
    )
