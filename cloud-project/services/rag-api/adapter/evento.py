"""
Traduccion entre HTTP y el contrato de AWS Lambda.

Todo lo que hay aqui es codigo NUEVO. El handler de qai-chat-core se copia tal
cual al construir la imagen y no se modifica ni una linea: este modulo se
limita a construir el evento que hoy le entrega API Gateway y a traducir de
vuelta su respuesta.

El formato lo determino la Fase 0 inspeccionando la API real (ver
docs/00-descubrimiento.md §4): HTTP API de API Gateway con PayloadFormatVersion
2.0. Los campos que el codigo lee de verdad son tres:

    event["body"]                           -> cadena JSON
    event["pathParameters"]                 -> parametros de ruta
    event["requestContext"]["http"]["method"] -> metodo HTTP

Dos funciones (qai-kb-folders y qai-list-bot-files) leen ademas
event["httpMethod"], con respaldo al anterior. Se incluyen los dos para que
cualquier handler funcione sin cambios.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Mapping


class ContextoLambda:
    """
    Sustituto del objeto `context` que AWS inyecta en cada invocacion.

    La Fase 0 confirmo que ninguna de las 19 funciones llama a
    `get_remaining_time_in_millis()`, pero se implementa igualmente: si manana
    alguna lo usara, encontraria un valor coherente en lugar de un error.
    """

    def __init__(self, nombre_funcion: str, timeout_ms: int = 120_000) -> None:
        self.function_name = nombre_funcion
        self.function_version = "$LATEST"
        self.memory_limit_in_mb = 1024
        self.aws_request_id = str(uuid.uuid4())
        self.log_group_name = f"/aws/lambda/{nombre_funcion}"
        self.log_stream_name = time.strftime("%Y/%m/%d/[$LATEST]") + uuid.uuid4().hex
        self.invoked_function_arn = (
            f"arn:aws:lambda:local:000000000000:function:{nombre_funcion}"
        )
        self._vence_en = time.monotonic() + (timeout_ms / 1000.0)

    def get_remaining_time_in_millis(self) -> int:
        restante = (self._vence_en - time.monotonic()) * 1000.0
        return max(0, int(restante))


def construir_evento(
    *,
    metodo: str,
    ruta: str,
    cuerpo: bytes | None,
    cabeceras: Mapping[str, str],
    parametros_ruta: Mapping[str, str] | None = None,
    parametros_consulta: Mapping[str, str] | None = None,
    claims: Mapping[str, Any] | None = None,
) -> dict:
    """
    Arma un evento con la forma exacta que hoy entrega API Gateway (payload 2.0).

    `claims` son los datos del usuario autenticado. En produccion las Lambdas no
    los leen —la identidad la resuelve el servidor Express antes de firmar la
    peticion—, pero se incluyen en `requestContext.authorizer` porque es donde
    los buscaria un handler que quisiera usarlos, y porque el enunciado pide que
    el adaptador los propague.
    """
    texto_cuerpo = cuerpo.decode("utf-8") if cuerpo else None

    contexto_peticion: dict[str, Any] = {
        "accountId": "000000000000",
        "apiId": "local",
        "domainName": "local",
        "stage": "$default",
        "requestId": str(uuid.uuid4()),
        "timeEpoch": int(time.time() * 1000),
        "http": {
            "method": metodo,
            "path": ruta,
            "protocol": "HTTP/1.1",
            "sourceIp": cabeceras.get("x-forwarded-for", "127.0.0.1").split(",")[0].strip(),
            "userAgent": cabeceras.get("user-agent", ""),
        },
    }

    if claims:
        contexto_peticion["authorizer"] = {"jwt": {"claims": dict(claims)}}

    return {
        "version": "2.0",
        "routeKey": f"{metodo} {ruta}",
        "rawPath": ruta,
        "rawQueryString": "&".join(f"{k}={v}" for k, v in (parametros_consulta or {}).items()),
        "headers": {k.lower(): v for k, v in cabeceras.items()},
        "queryStringParameters": dict(parametros_consulta) if parametros_consulta else None,
        "pathParameters": dict(parametros_ruta) if parametros_ruta else None,
        "body": texto_cuerpo,
        "isBase64Encoded": False,
        "requestContext": contexto_peticion,
        # Presente solo en payload 1.0. Se incluye porque dos handlers lo leen
        # con respaldo, y tenerlo evita depender de ese respaldo.
        "httpMethod": metodo,
        "path": ruta,
    }


def traducir_respuesta(resultado: Any) -> tuple[int, dict[str, str], bytes]:
    """
    Convierte lo que devuelve el handler en una respuesta HTTP.

    Los handlers devuelven el diccionario habitual de Lambda
    ({"statusCode", "headers", "body"}), pero se contempla que alguno retorne
    un objeto suelto: en ese caso se serializa como JSON con codigo 200, que es
    lo que hace API Gateway.
    """
    if not isinstance(resultado, Mapping) or "statusCode" not in resultado:
        return 200, {"content-type": "application/json"}, json.dumps(resultado).encode("utf-8")

    codigo = int(resultado.get("statusCode", 200))
    cabeceras = {str(k).lower(): str(v) for k, v in (resultado.get("headers") or {}).items()}
    cuerpo = resultado.get("body", "")

    if resultado.get("isBase64Encoded"):
        import base64

        datos = base64.b64decode(cuerpo)
    elif isinstance(cuerpo, (dict, list)):
        # Algunos handlers devuelven el cuerpo ya deserializado.
        datos = json.dumps(cuerpo).encode("utf-8")
        cabeceras.setdefault("content-type", "application/json")
    else:
        datos = str(cuerpo).encode("utf-8")

    cabeceras.setdefault("content-type", "application/json")
    return codigo, cabeceras, datos
