import json
import os
import time
import boto3
from boto3.dynamodb.conditions import Attr

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
bedrock_agent = boto3.client("bedrock-agent")
s3vectors = boto3.client("s3vectors")

VECTOR_BUCKET = os.environ.get("VECTOR_BUCKET", "qai-bot-vectors")

BOTS_TABLE = os.environ["BOTS_TABLE"]
CHATS_TABLE = os.environ["CHATS_TABLE"]
DOCS_BUCKET = os.environ["DOCS_BUCKET"]
KNOWLEDGE_BASE_ID = os.environ["KNOWLEDGE_BASE_ID"]
DATA_SOURCE_ID = os.environ["DATA_SOURCE_ID"]

bots_table = dynamodb.Table(BOTS_TABLE)
chats_table = dynamodb.Table(CHATS_TABLE)

def lambda_handler(event, context):
    path = event.get("pathParameters") or {}
    bot_id = path.get("botId")
    if not bot_id:
        return {"statusCode": 400, "body": json.dumps({"error": "botId requerido"})}

    # Leer la KB del bot ANTES de borrarlo: tras la migracion cada bot tiene
    # la suya, y el registro desaparece al final de esta funcion.
    kb_id, ds_id = KNOWLEDGE_BASE_ID, DATA_SOURCE_ID
    index_name = ""
    try:
        item = bots_table.get_item(Key={"botId": bot_id}).get("Item") or {}
        kb_id = str(item.get("knowledgeBaseId", "") or KNOWLEDGE_BASE_ID).strip()
        ds_id = str(item.get("dataSourceId", "") or DATA_SOURCE_ID).strip()
        index_name = str(item.get("vectorIndexName", "")).strip()
    except Exception as e:
        print("KB_LOOKUP_ERROR:", str(e))
    print("DELETE bot=", bot_id, "kb=", kb_id, "ds=", ds_id)

    # 1) Marcar como deleting (si existe)
    bots_table.update_item(
        Key={"botId": bot_id},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "deleting"}
    )

    # 2) Eliminar archivos S3 del bot (docs + metadata)
    prefix = f"bots/{bot_id}/docs/"
    deleted_s3 = 0
    token = None
    while True:
        kwargs = {"Bucket": DOCS_BUCKET, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token

        resp = s3.list_objects_v2(**kwargs)
        objs = [{"Key": o["Key"]} for o in resp.get("Contents", [])]
        if objs:
            s3.delete_objects(Bucket=DOCS_BUCKET, Delete={"Objects": objs})
            deleted_s3 += len(objs)

        if resp.get("IsTruncated"):
            token = resp.get("NextContinuationToken")
        else:
            break

    # 3) Re-sincronizar la KB para purgar los embeddings de esos archivos.
    #    Solo tiene sentido en la KB compartida: si el bot tiene la suya
    #    propia, la destruimos entera mas abajo y este job seria inutil.
    ingestion_job_id = None
    tiene_kb_propia = bool(kb_id) and kb_id != KNOWLEDGE_BASE_ID
    try:
        if tiene_kb_propia:
            print("KB_PROPIA: se omite la re-sincronizacion, la KB se borra completa")
            raise StopIteration
        ing = bedrock_agent.start_ingestion_job(
            knowledgeBaseId=kb_id,
            dataSourceId=ds_id,
            description=f"Delete bot {bot_id} data sync"
        )
        ingestion_job_id = (ing.get("ingestionJob") or {}).get("ingestionJobId")
    except StopIteration:
        pass
    except Exception as e:
        print("INGESTION_START_ERROR:", str(e))

    # 4) Eliminar chats del bot (scan por botId + delete por chatId)
    deleted_chats = 0
    scan_kwargs = {"FilterExpression": Attr("botId").eq(bot_id)}
    last_key = None
    while True:
        if last_key:
            scan_kwargs["ExclusiveStartKey"] = last_key
        page = chats_table.scan(**scan_kwargs)
        items = page.get("Items", [])
        for it in items:
            cid = it.get("chatId")
            if cid:
                chats_table.delete_item(Key={"chatId": cid})
                deleted_chats += 1
        last_key = page.get("LastEvaluatedKey")
        if not last_key:
            break

    # 5) Destruir la KB dedicada del bot, si la tiene. La compartida
    #    (KNOWLEDGE_BASE_ID) nunca se borra: la usan otros bots.
    kb_borrada = None
    if kb_id and kb_id != KNOWLEDGE_BASE_ID:
        try:
            bedrock_agent.delete_knowledge_base(knowledgeBaseId=kb_id)
            print(f"KB_BORRADO_SOLICITADO {kb_id}")

            # El borrado es ASINCRONO y Bedrock necesita el indice vectorial
            # para purgar los embeddings. Si lo borramos antes de tiempo, la KB
            # queda en DELETE_UNSUCCESSFUL para siempre y hay que recrear el
            # indice a mano para poder eliminarla. Por eso esperamos.
            for _ in range(24):
                time.sleep(5)
                try:
                    estado = bedrock_agent.get_knowledge_base(
                        knowledgeBaseId=kb_id
                    )["knowledgeBase"]["status"]
                except bedrock_agent.exceptions.ResourceNotFoundException:
                    kb_borrada = kb_id
                    print(f"KB_BORRADA {kb_id}")
                    break
                if estado == "DELETE_UNSUCCESSFUL":
                    print(f"KB_DELETE_UNSUCCESSFUL {kb_id}: se conserva el indice para poder reintentar")
                    break
            else:
                print(f"KB_DELETE_TIMEOUT {kb_id}: sigue borrandose, se conserva el indice")
        except Exception as e:
            print(f"KB_DELETE_ERROR {kb_id}: {e}")

        # El indice solo se borra si la KB desaparecio de verdad. Si no,
        # dejarlo es lo que permite reintentar el borrado mas tarde.
        if index_name and kb_borrada:
            try:
                s3vectors.delete_index(vectorBucketName=VECTOR_BUCKET, indexName=index_name)
                print(f"INDICE_BORRADO {index_name}")
            except Exception as e:
                print(f"INDEX_DELETE_ERROR {index_name}: {e}")
        elif index_name:
            print(f"INDICE_CONSERVADO {index_name}: la KB no termino de borrarse")

    # 6) Eliminar bot de qai-bots
    bots_table.delete_item(Key={"botId": bot_id})

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "ok": True,
            "botId": bot_id,
            "deletedS3Objects": deleted_s3,
            "deletedChats": deleted_chats,
            "ingestionJobId": ingestion_job_id,
            "deletedKnowledgeBase": kb_borrada
        })
    }
