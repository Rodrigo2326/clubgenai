#!/usr/bin/env python3
"""
Analitica de los logs de auditoria de CAJA MUNICIPAL ICA.

Este job es la respuesta al primer problema del caso: la caja esta obligada a
auditar cada consulta al asistente, y su servidor on-premise no procesa ese
volumen. Aqui el mismo trabajo se reparte entre dos workers.

Calcula lo que pide §6 del enunciado:
  1. Latencia p95 por area y hora
  2. Tasa de acierto de cache
  3. Costo por pregunta y por area
  4. Preguntas mas repetidas (candidatas a cache)
  5. Documentos que nunca se citan (normativa muerta)
  6. Tasa de bloqueos del guardrail
  7. Errores por hora

Escribe en Parquet sobre S3 y en tablas de PostgreSQL por JDBC.

Ejecucion:
    spark-submit --master spark://spark-master:7077 \
        --jars /opt/spark/jars/postgresql.jar \
        /opt/jobs/analitica_logs.py \
        --entrada s3a://qai-demo-datalake-xxx/raw/logs/ \
        --salida  s3a://qai-demo-datalake-xxx/curated/
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    ArrayType,
    BooleanType,
    DoubleType,
    LongType,
    StringType,
    StructField,
    StructType,
)

# Declarar el esquema evita que Spark lea los datos dos veces: una para
# inferirlo y otra para procesarlos. Sobre millones de registros, la
# diferencia es notable.
ESQUEMA = StructType([
    StructField("timestamp", StringType(), True),
    StructField("tenant", StringType(), True),
    StructField("area", StringType(), True),
    StructField("usuario_hash", StringType(), True),
    StructField("pregunta_hash", StringType(), True),
    StructField("cache_hit", BooleanType(), True),
    StructField("latencia_ms", LongType(), True),
    StructField("tokens_in", LongType(), True),
    StructField("tokens_out", LongType(), True),
    StructField("costo_usd", DoubleType(), True),
    StructField("docs_citados", ArrayType(StringType()), True),
    StructField("guardrail_bloqueado", BooleanType(), True),
    StructField("status", StringType(), True),
    StructField("modelo", StringType(), True),
    StructField("session_id", StringType(), True),
])

# Catalogo completo de normativa. Hace falta para detectar los documentos que
# NUNCA se citan: sin el, solo se verian los que si aparecen en los logs.
CATALOGO_DOCUMENTOS = [
    ("Creditos", "reglamento-credito-mype-v4.pdf"),
    ("Creditos", "tarifario-vigente.pdf"),
    ("Creditos", "manual-evaluacion-crediticia.pdf"),
    ("Creditos", "politica-garantias.pdf"),
    ("Operaciones", "manual-operaciones-ventanilla.pdf"),
    ("Operaciones", "procedimiento-apertura-cuentas.pdf"),
    ("Operaciones", "instructivo-arqueo-caja.pdf"),
    ("Cumplimiento", "manual-plaft-2026.pdf"),
    ("Cumplimiento", "norma-sbs-conocimiento-cliente.pdf"),
    ("Cumplimiento", "procedimiento-reporte-operaciones-sospechosas.pdf"),
    ("Riesgos", "politica-riesgo-credito.pdf"),
    ("Riesgos", "matriz-riesgo-operacional.pdf"),
    ("AtencionCliente", "protocolo-atencion-reclamos.pdf"),
    ("AtencionCliente", "libro-reclamaciones-procedimiento.pdf"),
    # --- Normativa indexada que nadie consulta -----------------------------
    # Estos documentos existen en la base de conocimiento pero no aparecen en
    # ninguna respuesta. Es un hallazgo con valor para la caja: o la normativa
    # esta obsoleta, o el personal no sabe que puede preguntarla, o el
    # buscador no la recupera. El analisis de documentos nunca citados existe
    # precisamente para sacarlos a la luz.
    ("Creditos", "circular-tasas-derogada-2024.pdf"),
    ("Operaciones", "manual-cajero-automatico-v1.pdf"),
    ("Riesgos", "informe-estres-2023.pdf"),
]


def crear_sesion(nombre: str) -> SparkSession:
    constructor = (
        SparkSession.builder.appName(nombre)
        # Lectura desde S3 con credenciales del rol de instancia del nodo.
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
        .config(
            "spark.hadoop.fs.s3a.aws.credentials.provider",
            "com.amazonaws.auth.DefaultAWSCredentialsProviderChain",
        )
        .config("spark.hadoop.fs.s3a.connection.maximum", "64")
        .config("spark.sql.parquet.compression.codec", "snappy")
        # Con dos workers, 200 particiones por mezcla son demasiadas: generan
        # miles de tareas minusculas. Se ajusta al tamano real del cluster.
        .config("spark.sql.shuffle.partitions", "16")
        .config("spark.sql.adaptive.enabled", "true")
        # Expone metricas para Prometheus (modulo 4 del enunciado).
        .config("spark.ui.prometheus.enabled", "true")
        .config("spark.metrics.conf.*.sink.prometheusServlet.class",
                "org.apache.spark.metrics.sink.PrometheusServlet")
        .config("spark.metrics.conf.*.sink.prometheusServlet.path", "/metrics/prometheus")
    )
    return constructor.getOrCreate()


def escribir(df: DataFrame, nombre: str, salida: str, jdbc: dict | None) -> int:
    """Escribe el mismo resultado en Parquet sobre S3 y en PostgreSQL."""
    filas = df.count()

    df.coalesce(1).write.mode("overwrite").parquet(f"{salida.rstrip('/')}/{nombre}")

    if jdbc:
        (
            df.write.format("jdbc")
            .option("url", jdbc["url"])
            .option("dbtable", nombre)
            .option("user", jdbc["usuario"])
            .option("password", jdbc["contrasena"])
            .option("driver", "org.postgresql.Driver")
            .mode("overwrite")
            .save()
        )

    print(f"  [{nombre}] {filas:,} filas")
    return filas


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--entrada", required=True, help="Ruta de los logs crudos (s3a:// o local)")
    p.add_argument("--salida", required=True, help="Ruta de los resultados (s3a:// o local)")
    p.add_argument("--jdbc-url", default=os.environ.get("JDBC_URL"))
    p.add_argument("--jdbc-usuario", default=os.environ.get("JDBC_USUARIO"))
    p.add_argument("--jdbc-contrasena", default=os.environ.get("JDBC_CONTRASENA"))
    args = p.parse_args()

    jdbc = None
    if args.jdbc_url and args.jdbc_usuario:
        jdbc = {
            "url": args.jdbc_url,
            "usuario": args.jdbc_usuario,
            "contrasena": args.jdbc_contrasena or "",
        }

    spark = crear_sesion("analitica-auditoria-cmica")
    spark.sparkContext.setLogLevel("WARN")
    inicio = time.time()

    print(f"\nLeyendo logs de auditoria desde {args.entrada}")

    crudo = spark.read.schema(ESQUEMA).json(args.entrada)

    # --- DataFrame base -----------------------------------------------------
    base = (
        crudo.withColumn("momento", F.to_timestamp("timestamp"))
        .withColumn("fecha", F.to_date("momento"))
        .withColumn("hora", F.hour("momento"))
        .withColumn("dia_semana", F.dayofweek("momento"))
        .filter(F.col("area").isNotNull())
    )

    # CACHE EN MEMORIA: es la evidencia de computo in-memory que pide el
    # enunciado. Los siete analisis siguientes recorren este mismo DataFrame;
    # sin cache, Spark releeria y reprocesaria los ficheros de S3 siete veces.
    # Se vera en la pestana Storage de la Spark UI.
    base.cache()

    total = base.count()  # materializa la cache
    print(f"Eventos cargados y cacheados en memoria: {total:,}\n")
    print("Calculando analisis...")

    # --- 1. Latencia p95 por area y hora -----------------------------------
    latencia = (
        base.groupBy("area", "hora")
        .agg(
            F.count("*").alias("consultas"),
            F.expr("percentile_approx(latencia_ms, 0.50)").alias("p50_ms"),
            F.expr("percentile_approx(latencia_ms, 0.95)").alias("p95_ms"),
            F.expr("percentile_approx(latencia_ms, 0.99)").alias("p99_ms"),
            F.round(F.avg("latencia_ms"), 1).alias("media_ms"),
            F.max("latencia_ms").alias("maxima_ms"),
        )
        .orderBy("area", "hora")
    )

    # --- 2. Tasa de acierto de cache ---------------------------------------
    cache = (
        base.groupBy("area")
        .agg(
            F.count("*").alias("consultas"),
            F.sum(F.col("cache_hit").cast("int")).alias("aciertos"),
            F.round(F.avg(F.col("cache_hit").cast("int")) * 100, 2).alias("tasa_acierto_pct"),
            F.round(
                F.avg(F.when(F.col("cache_hit"), F.col("latencia_ms"))), 1
            ).alias("latencia_media_cache_ms"),
            F.round(
                F.avg(F.when(~F.col("cache_hit"), F.col("latencia_ms"))), 1
            ).alias("latencia_media_modelo_ms"),
        )
        .orderBy(F.desc("consultas"))
    )

    # --- 3. Costo por area --------------------------------------------------
    costo = (
        base.groupBy("area")
        .agg(
            F.count("*").alias("consultas"),
            F.round(F.sum("costo_usd"), 4).alias("costo_total_usd"),
            F.round(F.avg("costo_usd"), 8).alias("costo_medio_consulta_usd"),
            F.sum("tokens_in").alias("tokens_entrada"),
            F.sum("tokens_out").alias("tokens_salida"),
            # Cuanto se ahorro gracias a la cache: las consultas servidas de
            # memoria habrian costado el promedio de las que si invocan modelo.
            F.round(
                F.sum(F.col("cache_hit").cast("int"))
                * F.avg(F.when(~F.col("cache_hit"), F.col("costo_usd"))),
                4,
            ).alias("ahorro_estimado_cache_usd"),
        )
        .orderBy(F.desc("costo_total_usd"))
    )

    # --- 4. Preguntas mas repetidas ----------------------------------------
    repetidas = (
        base.groupBy("area", "pregunta_hash")
        .agg(
            F.count("*").alias("veces"),
            F.countDistinct("usuario_hash").alias("usuarios_distintos"),
            F.round(F.avg("latencia_ms"), 1).alias("latencia_media_ms"),
            F.round(F.sum("costo_usd"), 6).alias("costo_acumulado_usd"),
        )
        .filter(F.col("veces") >= 50)
        .orderBy(F.desc("veces"))
        .limit(100)
    )

    # --- 5. Documentos nunca citados ---------------------------------------
    citados = (
        base.filter(F.size("docs_citados") > 0)
        .select(F.explode("docs_citados").alias("documento"))
        .groupBy("documento")
        .agg(F.count("*").alias("citas"))
    )

    catalogo = spark.createDataFrame(CATALOGO_DOCUMENTOS, ["area", "documento"])

    uso_documentos = (
        catalogo.join(citados, on="documento", how="left")
        .withColumn("citas", F.coalesce(F.col("citas"), F.lit(0)))
        .withColumn("nunca_citado", F.col("citas") == 0)
        .orderBy("citas")
    )

    # --- 6. Bloqueos del guardrail -----------------------------------------
    guardrail = (
        base.groupBy("area")
        .agg(
            F.count("*").alias("consultas"),
            F.sum(F.col("guardrail_bloqueado").cast("int")).alias("bloqueadas"),
            F.round(F.avg(F.col("guardrail_bloqueado").cast("int")) * 100, 3).alias("tasa_bloqueo_pct"),
        )
        .orderBy(F.desc("tasa_bloqueo_pct"))
    )

    # --- 7. Errores por hora ------------------------------------------------
    errores = (
        base.groupBy("fecha", "hora")
        .agg(
            F.count("*").alias("consultas"),
            F.sum(F.when(F.col("status") == "error", 1).otherwise(0)).alias("errores"),
            F.round(
                F.avg(F.when(F.col("status") == "error", 1).otherwise(0)) * 100, 3
            ).alias("tasa_error_pct"),
        )
        .filter(F.col("errores") > 0)
        .orderBy(F.desc("tasa_error_pct"))
        .limit(500)
    )

    # --- Escritura ----------------------------------------------------------
    print(f"\nEscribiendo resultados en {args.salida}" + (" y en PostgreSQL" if jdbc else ""))

    resultados = {
        "latencia_por_area_hora": latencia,
        "cache_por_area": cache,
        "costo_por_area": costo,
        "preguntas_repetidas": repetidas,
        "uso_documentos": uso_documentos,
        "guardrail_por_area": guardrail,
        "errores_por_hora": errores,
    }

    for nombre, df in resultados.items():
        escribir(df, nombre, args.salida, jdbc)

    # --- Resumen por pantalla ----------------------------------------------
    print("\n" + "=" * 68)
    print("RESUMEN — CAJA MUNICIPAL ICA")
    print("=" * 68)
    print(f"Eventos procesados : {total:,}")

    aciertos = base.filter(F.col("cache_hit")).count()
    print(f"Servidos de cache  : {aciertos:,} ({aciertos / total * 100:.1f} %)")

    costo_total = base.agg(F.sum("costo_usd")).collect()[0][0] or 0
    print(f"Costo de inferencia: {costo_total:.2f} USD en el periodo")

    muertos = uso_documentos.filter(F.col("nunca_citado")).count()
    print(f"Normativa sin uso  : {muertos} de {len(CATALOGO_DOCUMENTOS)} documentos nunca citados")

    print(f"\nTiempo total del job: {time.time() - inicio:.1f} s")
    print("Revisar la Spark UI: pestana Storage (DataFrame cacheado) y DAG de cada stage.")

    base.unpersist()
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
