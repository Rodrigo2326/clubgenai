#!/usr/bin/env python3
"""
Generador del dataset sintetico de auditoria de CAJA MUNICIPAL ICA.

CONTEXTO DEL CASO
-----------------
El primer problema del AS-IS es que la regulacion obliga a auditar cada
consulta y cada respuesta del asistente, y el servidor on-premise de la caja
no da abasto con ese volumen. Este script fabrica justamente esos logs para
que el job de Spark demuestre que un cluster distribuido si los procesa.

AVISO: los datos son SINTETICOS. No proceden de ninguna entidad real, no
contienen informacion de personas y los identificadores de usuario y pregunta
son valores aleatorios con forma de hash, no hashes de datos reales.

Uso:
    python generar_logs.py --eventos 2000000 --salida ./salida
    python generar_logs.py --eventos 2000000 --bucket qai-demo-datalake-xxxx

El volumen por defecto (2 millones) es el minimo que pide el enunciado y
produce alrededor de 600 MB en JSON Lines comprimido.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

# --- Dominio del caso -------------------------------------------------------
# Las areas son las de una caja municipal, segun fija el enunciado.
AREAS = {
    "Creditos": 0.34,
    "Operaciones": 0.26,
    "Cumplimiento": 0.16,  # PLAFT
    "Riesgos": 0.13,
    "AtencionCliente": 0.11,
}

# Documentos normativos ficticios sobre los que responde el asistente.
DOCUMENTOS = {
    "Creditos": [
        "reglamento-credito-mype-v4.pdf",
        "tarifario-vigente.pdf",
        "manual-evaluacion-crediticia.pdf",
        "politica-garantias.pdf",
    ],
    "Operaciones": [
        "manual-operaciones-ventanilla.pdf",
        "procedimiento-apertura-cuentas.pdf",
        "instructivo-arqueo-caja.pdf",
    ],
    "Cumplimiento": [
        "manual-plaft-2026.pdf",
        "norma-sbs-conocimiento-cliente.pdf",
        "procedimiento-reporte-operaciones-sospechosas.pdf",
    ],
    "Riesgos": [
        "politica-riesgo-credito.pdf",
        "matriz-riesgo-operacional.pdf",
    ],
    "AtencionCliente": [
        "protocolo-atencion-reclamos.pdf",
        "libro-reclamaciones-procedimiento.pdf",
    ],
}

# Preguntas frecuentes por area. El job de Spark detecta las repetidas: son
# las candidatas a servirse desde cache y las que justifican HU-08.
PREGUNTAS_FRECUENTES = {
    "Creditos": [
        "requisitos para un credito MYPE",
        "tasa vigente para credito de consumo",
        "documentos para evaluar garantia hipotecaria",
        "plazo maximo de un credito agricola",
    ],
    "Operaciones": [
        "procedimiento de apertura de cuenta de ahorros",
        "como se realiza el arqueo de caja",
        "limite para operaciones en ventanilla",
    ],
    "Cumplimiento": [
        "cuando se reporta una operacion sospechosa",
        "umbral de registro de operaciones en efectivo",
        "que datos exige el conocimiento del cliente",
    ],
    "Riesgos": [
        "clasificacion del deudor segun SBS",
        "provision para creditos vencidos",
    ],
    "AtencionCliente": [
        "plazo para responder un reclamo",
        "como se registra en el libro de reclamaciones",
    ],
}

MODELOS = ["us.amazon.nova-lite-v1:0", "us.anthropic.claude-haiku-4-5-20251001-v1:0"]


def elegir_ponderado(pesos: dict[str, float], aleatorio: random.Random) -> str:
    return aleatorio.choices(list(pesos.keys()), weights=list(pesos.values()), k=1)[0]


def factor_horario(hora: int) -> float:
    """
    Una caja municipal concentra la actividad en horario de oficina. El job de
    Spark calcula la latencia p95 por hora, y sin este patron todas las horas
    saldrian iguales y el analisis no diria nada.
    """
    if 9 <= hora <= 12:
        return 1.0  # pico de la manana
    if 15 <= hora <= 18:
        return 0.85  # pico de la tarde
    if 8 <= hora <= 19:
        return 0.5
    if 6 <= hora < 8 or 19 < hora <= 21:
        return 0.15
    return 0.03  # madrugada: casi nada


def generar_evento(aleatorio: random.Random, inicio: datetime, dias: int) -> dict:
    # --- Momento, respetando el patron horario -----------------------------
    while True:
        instante = inicio + timedelta(
            days=aleatorio.randrange(dias),
            hours=aleatorio.randrange(24),
            minutes=aleatorio.randrange(60),
            seconds=aleatorio.randrange(60),
        )
        if instante.weekday() >= 5 and aleatorio.random() > 0.2:
            continue  # fin de semana: mucha menos actividad
        if aleatorio.random() <= factor_horario(instante.hour):
            break

    area = elegir_ponderado(AREAS, aleatorio)

    # --- Pregunta: el 55 % son de la lista de frecuentes --------------------
    # Ese sesgo es lo que hace que la cache tenga sentido y que el analisis de
    # "preguntas repetidas" del job encuentre algo.
    if aleatorio.random() < 0.55:
        pregunta = aleatorio.choice(PREGUNTAS_FRECUENTES[area])
        pregunta_hash = f"q{abs(hash(pregunta)) % (10**12):012d}"
        repetida = True
    else:
        pregunta_hash = f"q{aleatorio.randrange(10**12):012d}"
        repetida = False

    # --- Cache: solo pueden acertar las repetidas ---------------------------
    cache_hit = repetida and aleatorio.random() < 0.62

    # --- Latencia -----------------------------------------------------------
    if cache_hit:
        latencia = int(aleatorio.gauss(95, 30))  # servida de memoria
    else:
        base = aleatorio.gauss(1850, 620)
        if 9 <= instante.hour <= 12:
            base *= 1.28  # el servidor on-premise se degrada en el pico
        if aleatorio.random() < 0.025:
            base *= aleatorio.uniform(3, 7)  # cola larga
        latencia = int(base)
    latencia = max(25, latencia)

    # --- Tokens y costo -----------------------------------------------------
    if cache_hit:
        tokens_in = tokens_out = 0
        costo = 0.0
    else:
        tokens_in = max(120, int(aleatorio.gauss(2400, 850)))
        tokens_out = max(40, int(aleatorio.gauss(520, 210)))
        # Tarifa aproximada de Nova Lite, suficiente para comparar areas.
        costo = round(tokens_in / 1000 * 0.00006 + tokens_out / 1000 * 0.00024, 8)

    # --- Guardrail y estado -------------------------------------------------
    # Cumplimiento consulta normativa sensible: se bloquea mas a menudo.
    prob_bloqueo = 0.035 if area == "Cumplimiento" else 0.012
    bloqueado = aleatorio.random() < prob_bloqueo

    if bloqueado:
        estado = "bloqueado"
    elif aleatorio.random() < 0.018:
        estado = "error"
    else:
        estado = "ok"

    # --- Documentos citados -------------------------------------------------
    if estado == "ok" and not cache_hit:
        disponibles = DOCUMENTOS[area]
        # Sesgo hacia los primeros: asi el job encuentra documentos que nunca
        # se citan, que es uno de los analisis pedidos.
        cuantos = aleatorio.choice([1, 1, 1, 2, 2, 3])
        pesos = [1.0 / (i + 1) ** 1.6 for i in range(len(disponibles))]
        citados = list(dict.fromkeys(aleatorio.choices(disponibles, weights=pesos, k=cuantos)))
    else:
        citados = []

    return {
        "timestamp": instante.replace(tzinfo=timezone.utc).isoformat(),
        "tenant": "caja-municipal-ica",
        "area": area,
        "usuario_hash": f"u{aleatorio.randrange(10**10):010d}",
        "pregunta_hash": pregunta_hash,
        "cache_hit": cache_hit,
        "latencia_ms": latencia,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "costo_usd": costo,
        "docs_citados": citados,
        "guardrail_bloqueado": bloqueado,
        "status": estado,
        "modelo": aleatorio.choice(MODELOS) if not cache_hit else "cache",
        "session_id": str(uuid.UUID(int=aleatorio.getrandbits(128))),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--eventos", type=int, default=2_000_000, help="Numero de eventos (minimo 2 millones segun el enunciado)")
    p.add_argument("--dias", type=int, default=90, help="Periodo que abarcan los logs")
    p.add_argument("--particiones", type=int, default=16, help="Archivos de salida; Spark paraleliza por archivo")
    p.add_argument("--salida", default="./salida", help="Carpeta local de destino")
    p.add_argument("--bucket", default=None, help="Si se indica, sube a s3://<bucket>/raw/logs/")
    p.add_argument("--semilla", type=int, default=20261130, help="Semilla, para que el dataset sea reproducible")
    args = p.parse_args()

    aleatorio = random.Random(args.semilla)
    inicio = datetime(2026, 9, 1, tzinfo=timezone.utc)

    os.makedirs(args.salida, exist_ok=True)
    por_particion = args.eventos // args.particiones

    print(f"Generando {args.eventos:,} eventos en {args.particiones} particiones...")
    print("Los datos son sinteticos: no proceden de ninguna entidad real.\n")

    archivos = []
    generados = 0

    for n in range(args.particiones):
        ruta = os.path.join(args.salida, f"auditoria-{n:03d}.jsonl.gz")
        cuantos = por_particion if n < args.particiones - 1 else args.eventos - generados

        with gzip.open(ruta, "wt", encoding="utf-8", compresslevel=6) as f:
            for _ in range(cuantos):
                f.write(json.dumps(generar_evento(aleatorio, inicio, args.dias), ensure_ascii=False) + "\n")

        generados += cuantos
        archivos.append(ruta)
        mb = os.path.getsize(ruta) / 1_048_576
        print(f"  [{n + 1:>2}/{args.particiones}] {os.path.basename(ruta)}  {cuantos:>9,} eventos  {mb:6.1f} MB")

    total_mb = sum(os.path.getsize(a) for a in archivos) / 1_048_576
    print(f"\nTotal: {generados:,} eventos, {total_mb:.1f} MB comprimidos")

    if args.bucket:
        try:
            import boto3
        except ImportError:
            print("\nERROR: falta boto3 para subir a S3 (pip install boto3)", file=sys.stderr)
            return 1

        s3 = boto3.client("s3")
        print(f"\nSubiendo a s3://{args.bucket}/raw/logs/ ...")

        for ruta in archivos:
            clave = f"raw/logs/{os.path.basename(ruta)}"
            s3.upload_file(ruta, args.bucket, clave)
            print(f"  s3://{args.bucket}/{clave}")

        print("\nSubida completa.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
