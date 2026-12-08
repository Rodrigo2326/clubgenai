"""
qai-provision-kb
================
Crea la infraestructura de Knowledge Base dedicada a un bot recien creado.

Cada bot tiene su propia KB para que:
  - sus documentos queden aislados de los de otros clientes,
  - la ingestion escanee solo su prefijo y no el bucket entero,
  - un bot indexando no bloquee a los demas (AWS solo permite 1 job
    concurrente por data source).

Se invoca de forma ASINCRONA desde qai-create-bot, porque crear una KB
tarda cerca de un minuto y la peticion HTTP no puede esperar tanto.

Evento esperado:
    { "botId": "<uuid>", "name": "<nombre visible del bot>" }

Deja el resultado en qai-bots:
    kbStatus = READY  -> knowledgeBaseId y dataSourceId escritos
    kbStatus = ERROR  -> kbError con el motivo
"""

import os
import re
import time

import boto3

dynamodb = boto3.resource("dynamodb")
bedrock_agent = boto3.client("bedrock-agent")
s3vectors = boto3.client("s3vectors")

BOTS_TABLE = os.environ.get("BOTS_TABLE", "qai-bots")
DOCS_BUCKET = os.environ.get("DOCS_BUCKET", "qai-kb-docs")
VECTOR_BUCKET = os.environ.get("VECTOR_BUCKET", "qai-bot-vectors")
KB_ROLE_ARN = os.environ["KB_ROLE_ARN"]
EMBEDDING_MODEL_ARN = os.environ.get(
    "EMBEDDING_MODEL_ARN",
    "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0",
)
REGION = os.environ.get("AWS_REGION", "us-east-1")
ACCOUNT_ID = os.environ["ACCOUNT_ID"]

# Debe coincidir con el indice original para que los embeddings sean compatibles.
DIMENSION = int(os.environ.get("VECTOR_DIMENSION", "1024"))
DISTANCE_METRIC = os.environ.get("VECTOR_DISTANCE_METRIC", "euclidean")

bots_table = dynamodb.Table(BOTS_TABLE)


def slug(bot_id, name):
    """Identificador corto y legible: kb-<8 del uuid>-<nombre saneado>."""
    corto = re.sub(r"[^a-z0-9]", "", str(bot_id).lower())[:8]
    limpio = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:24].strip("-")
    return f"{corto}-{limpio}" if limpio else corto


def set_status(bot_id, status, extra=None):
    expr = "SET kbStatus = :s, kbUpdatedAt = :u"
    ean, eav = {}, {":s": status, ":u": int(time.time() * 1000)}
    for i, (k, v) in enumerate((extra or {}).items(), start=1):
        expr += f", #k{i} = :v{i}"
        ean[f"#k{i}"] = k
        eav[f":v{i}"] = v
    kwargs = {"Key": {"botId": bot_id}, "UpdateExpression": expr, "ExpressionAttributeValues": eav}
    if ean:
        kwargs["ExpressionAttributeNames"] = ean
    bots_table.update_item(**kwargs)


def esperar_kb_activa(kb_id, intentos=20, espera=5):
    for _ in range(intentos):
        estado = bedrock_agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]["status"]
        if estado == "ACTIVE":
            return True
        if estado == "FAILED":
            raise RuntimeError(f"La Knowledge Base quedo en estado FAILED")
        time.sleep(espera)
    raise TimeoutError(f"La Knowledge Base no llego a ACTIVE (ultimo estado: {estado})")


def lambda_handler(event, context):
    bot_id = str((event or {}).get("botId", "")).strip()
    nombre = str((event or {}).get("name", "")).strip()

    if not bot_id:
        print("SIN_BOT_ID: no hay nada que provisionar")
        return {"ok": False, "error": "botId requerido"}

    sufijo = slug(bot_id, nombre)
    index_name = f"kb-{sufijo}"
    kb_name = f"qai-kb-{sufijo}"
    index_arn = f"arn:aws:s3vectors:{REGION}:{ACCOUNT_ID}:bucket/{VECTOR_BUCKET}/index/{index_name}"
    prefijo = f"bots/{bot_id}/docs/"

    print(f"PROVISION bot={bot_id} index={index_name} kb={kb_name} prefijo={prefijo}")

    try:
        # 1) Indice vectorial. Debe existir antes de crear la KB.
        try:
            s3vectors.create_index(
                vectorBucketName=VECTOR_BUCKET,
                indexName=index_name,
                dataType="float32",
                dimension=DIMENSION,
                distanceMetric=DISTANCE_METRIC,
                metadataConfiguration={
                    "nonFilterableMetadataKeys": ["AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA"]
                },
            )
            print(f"INDICE_CREADO {index_name}")
        except s3vectors.exceptions.ConflictException:
            print(f"INDICE_YA_EXISTIA {index_name}")

        # 2) Knowledge Base. Los permisos IAM tardan en propagarse justo
        #    despues de crear el indice, asi que reintentamos ante 403.
        kb_id = None
        ultimo_error = None
        for intento in range(5):
            try:
                kb_id = bedrock_agent.create_knowledge_base(
                    name=kb_name,
                    description=f"KB dedicada al bot {nombre or bot_id}",
                    roleArn=KB_ROLE_ARN,
                    knowledgeBaseConfiguration={
                        "type": "VECTOR",
                        "vectorKnowledgeBaseConfiguration": {"embeddingModelArn": EMBEDDING_MODEL_ARN},
                    },
                    storageConfiguration={
                        "type": "S3_VECTORS",
                        "s3VectorsConfiguration": {"indexArn": index_arn},
                    },
                )["knowledgeBase"]["knowledgeBaseId"]
                break
            except Exception as e:
                ultimo_error = e
                print(f"CREATE_KB_INTENTO_{intento + 1}: {e}")
                time.sleep(10)
        if not kb_id:
            raise RuntimeError(f"No se pudo crear la KB: {ultimo_error}")

        print(f"KB_CREADA {kb_id}")
        esperar_kb_activa(kb_id)

        # 3) Data source acotado al prefijo del bot: lo que hace que la
        #    ingestion no mire documentos de otros bots.
        ds_id = bedrock_agent.create_data_source(
            knowledgeBaseId=kb_id,
            name=f"docs-{sufijo}",
            dataSourceConfiguration={
                "type": "S3",
                "s3Configuration": {
                    "bucketArn": f"arn:aws:s3:::{DOCS_BUCKET}",
                    "inclusionPrefixes": [prefijo],
                },
            },
            vectorIngestionConfiguration={
                "chunkingConfiguration": {
                    "chunkingStrategy": "FIXED_SIZE",
                    "fixedSizeChunkingConfiguration": {"maxTokens": 1024, "overlapPercentage": 20},
                }
            },
        )["dataSource"]["dataSourceId"]

        print(f"DATASOURCE_CREADO {ds_id}")

        set_status(bot_id, "READY", {
            "knowledgeBaseId": kb_id,
            "dataSourceId": ds_id,
            "vectorIndexName": index_name,
        })
        print(f"PROVISION_OK bot={bot_id} kb={kb_id} ds={ds_id}")
        return {"ok": True, "botId": bot_id, "knowledgeBaseId": kb_id, "dataSourceId": ds_id}

    except Exception as e:
        motivo = str(e)[:900]
        print(f"PROVISION_ERROR bot={bot_id}: {motivo}")
        try:
            set_status(bot_id, "ERROR", {"kbError": motivo})
        except Exception as e2:
            print(f"NO_SE_PUDO_MARCAR_ERROR: {e2}")
        return {"ok": False, "botId": bot_id, "error": motivo}
