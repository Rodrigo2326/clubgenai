import json
import os
import boto3
from botocore.exceptions import ClientError

bedrock_agent = boto3.client("bedrock-agent")
dynamodb = boto3.resource("dynamodb")

# Respaldo para bots sin KB propia. Tras la migracion, cada bot guarda la
# suya en qai-bots (knowledgeBaseId / dataSourceId).
BOTS_TABLE = os.environ.get("BOTS_TABLE", "qai-bots").strip()


def resolve_kb(bot_id):
    kb = os.environ.get("KNOWLEDGE_BASE_ID", "").strip()
    ds = os.environ.get("DATA_SOURCE_ID", "").strip()
    if not bot_id:
        return kb, ds
    try:
        item = dynamodb.Table(BOTS_TABLE).get_item(Key={"botId": bot_id}).get("Item") or {}
        kb = str(item.get("knowledgeBaseId", "") or kb).strip()
        ds = str(item.get("dataSourceId", "") or ds).strip()
    except Exception as e:
        print("KB_LOOKUP_ERROR:", str(e))
    return kb, ds


def lambda_handler(event, context):
    bot_id = (event.get("pathParameters") or {}).get("botId")
    kb_id, ds_id = resolve_kb(bot_id)
    print("INGEST bot=", bot_id, "kb=", kb_id, "ds=", ds_id)

    try:
        resp = bedrock_agent.start_ingestion_job(
            knowledgeBaseId=kb_id,
            dataSourceId=ds_id,
            description="Manual ingestion from admin upload"
        )
        job = resp.get("ingestionJob", {})
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "knowledgeBaseId": kb_id,
                "dataSourceId": ds_id,
                "ingestionJobId": job.get("ingestionJobId"),
                "status": job.get("status")
            })
        }

    except ClientError as e:
        code = e.response["Error"]["Code"]

        # Ya hay un job corriendo — no es un error real, el archivo igual será indexado
        if code == "ConflictException":
            return {
                "statusCode": 200,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({
                    "knowledgeBaseId": kb_id,
                    "dataSourceId": ds_id,
                    "ingestionJobId": None,
                    "status": "ALREADY_RUNNING",
                    "message": "Ya hay un job de ingestion en curso. El archivo sera indexado automaticamente."
                })
            }

        # Cualquier otro error de AWS — devolver detalle sin explotar con 500
        return {
            "statusCode": 502,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "error": code,
                "detail": str(e)
            })
        }
