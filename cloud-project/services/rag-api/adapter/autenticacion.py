"""
Validacion del JWT emitido por el user pool de Cognito de la demostracion.

ACLARACION NECESARIA
--------------------
clubgenai.com no usa Cognito. Su autenticacion real es Google OAuth 2.0 en el
servidor Express, y las Lambdas se protegen con firma SigV4 (AWS_IAM). Lo
comprobo la Fase 0: no hay una sola referencia a `authorizer`, `claims` o
`cognito` en las 19 funciones.

Este modulo NO replica nada existente: introduce un mecanismo propio del
entorno de demostracion, que es lo que pide §5.1.3 del enunciado. El user pool
contra el que valida es nuevo y exclusivo de la demo.

Si no se configura COGNITO_USER_POOL_ID, la validacion queda desactivada y
cualquier peticion pasa. Es lo que permite probar la imagen en local con
`docker run` sin levantar nada en AWS.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient

log = logging.getLogger("adaptador.auth")

REGION = os.environ.get("AWS_REGION", "us-east-1")
USER_POOL_ID = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
CLIENTE_ID = os.environ.get("COGNITO_CLIENT_ID", "").strip()

_cliente_jwks: PyJWKClient | None = None


def validacion_activa() -> bool:
    """
    La validacion solo se activa con un user pool de verdad.

    Se descartan tambien los marcadores de plantilla (REEMPLAZAR_*): si el
    Makefile no llego a sustituirlos, el valor seria una cadena no vacia sin
    sentido y el servicio rechazaria TODAS las peticiones con 401 sin que
    quedara claro por que. Es un fallo que se detecto ejecutando la prueba de
    carga en el entorno local.
    """
    if not USER_POOL_ID:
        return False
    if USER_POOL_ID.startswith("REEMPLAZAR"):
        log.warning(
            "COGNITO_USER_POOL_ID contiene el marcador sin sustituir (%s). "
            "La validacion de token queda DESACTIVADA.",
            USER_POOL_ID,
        )
        return False
    return True


def _emisor() -> str:
    return f"https://cognito-idp.{REGION}.amazonaws.com/{USER_POOL_ID}"


def _obtener_cliente_jwks() -> PyJWKClient:
    """
    PyJWKClient cachea las claves publicas, de modo que no se descargan en cada
    peticion. Se crea una sola vez por proceso.
    """
    global _cliente_jwks

    if _cliente_jwks is None:
        url = f"{_emisor()}/.well-known/jwks.json"
        log.info("Descargando claves publicas desde %s", url)
        _cliente_jwks = PyJWKClient(url, cache_keys=True, lifespan=3600)

    return _cliente_jwks


class ErrorAutenticacion(Exception):
    """El token falta, esta mal formado, caducado o no corresponde al pool."""


def validar(cabecera_authorization: str | None) -> dict[str, Any]:
    """
    Devuelve los claims del token. Lanza ErrorAutenticacion si no es valido.

    Con la validacion desactivada devuelve unos claims de relleno para que el
    resto del flujo sea identico en local y en la nube.
    """
    if not validacion_activa():
        return {"sub": "local", "email": "local@demo", "custom:area": "Creditos"}

    if not cabecera_authorization:
        raise ErrorAutenticacion("Falta la cabecera Authorization")

    partes = cabecera_authorization.split()
    if len(partes) != 2 or partes[0].lower() != "bearer":
        raise ErrorAutenticacion("La cabecera Authorization debe ser 'Bearer <token>'")

    token = partes[1]

    try:
        clave = _obtener_cliente_jwks().get_signing_key_from_jwt(token)

        claims = jwt.decode(
            token,
            clave.key,
            algorithms=["RS256"],
            issuer=_emisor(),
            # Cognito pone el cliente en 'client_id' para los access token y en
            # 'aud' para los id token. Se verifica a mano mas abajo para
            # aceptar ambos.
            options={"verify_aud": False},
        )
    except jwt.ExpiredSignatureError as e:
        raise ErrorAutenticacion("El token ha caducado") from e
    except jwt.InvalidTokenError as e:
        raise ErrorAutenticacion(f"Token invalido: {e}") from e

    if CLIENTE_ID:
        destinatario = claims.get("client_id") or claims.get("aud")
        if destinatario != CLIENTE_ID:
            raise ErrorAutenticacion("El token no fue emitido para este cliente")

    return claims


def obtener_token_de_prueba(usuario: str, contrasena: str) -> str:
    """
    Pide un access token a Cognito con usuario y contrasena.

    Lo usa la prueba de carga con k6 y sirve para probar a mano desde la linea
    de comandos. Requiere que el cliente tenga habilitado ALLOW_USER_PASSWORD_AUTH,
    que es como lo crea Terraform.
    """
    if not (USER_POOL_ID and CLIENTE_ID):
        raise RuntimeError("Faltan COGNITO_USER_POOL_ID o COGNITO_CLIENT_ID")

    respuesta = httpx.post(
        f"https://cognito-idp.{REGION}.amazonaws.com/",
        headers={
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
        },
        json={
            "AuthFlow": "USER_PASSWORD_AUTH",
            "ClientId": CLIENTE_ID,
            "AuthParameters": {"USERNAME": usuario, "PASSWORD": contrasena},
        },
        timeout=20,
    )
    respuesta.raise_for_status()
    return respuesta.json()["AuthenticationResult"]["AccessToken"]
