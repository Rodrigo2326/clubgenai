import json
import os
import time
import uuid
from decimal import Decimal
import boto3

dynamodb = boto3.resource("dynamodb")
lambda_client = boto3.client("lambda")
bots_table = dynamodb.Table(os.environ["BOTS_TABLE"])

# Lambda que crea la Knowledge Base dedicada del bot. Se invoca de forma
# asincrona porque tarda cerca de un minuto y la peticion HTTP no puede esperar.
PROVISION_FUNCTION = os.environ.get("PROVISION_KB_FUNCTION", "qai-provision-kb").strip()

def to_decimal(value, default):
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(str(default))

def lambda_handler(event, context):
    body = event.get("body")
    if isinstance(body, str):
        body = json.loads(body)
    elif body is None:
        body = event if isinstance(event, dict) else {}

    name = str(body.get("name", "")).strip()
    if not name:
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "name es obligatorio"})
        }

    bot_id = str(uuid.uuid4())
    ts = int(time.time() * 1000)

    item = {
        "botId": bot_id,
        "name": name,
        "modelId": body.get("modelId", "us.amazon.nova-lite-v1:0"),
        "temperature": to_decimal(body.get("temperature", 0.4), 0.4),
        "topP": to_decimal(body.get("topP", 0.9), 0.9),
        "topK": int(body.get("topK", 20)),
        "systemPrompt": body.get("systemPrompt", "Eres un asistente util."),
        "status": body.get("status", "draft"),
        # CREATING hasta que qai-provision-kb termine. El panel usa este campo
        # para no dejar subir documentos a un bot que aun no tiene KB.
        "kbStatus": "CREATING",
        "createdAt": ts,
        "updatedAt": ts
    }

    bots_table.put_item(Item=item)

    # Provisionar la KB en segundo plano. Si falla el disparo, el bot queda
    # creado con kbStatus=ERROR en vez de romper la creacion entera.
    if PROVISION_FUNCTION:
        try:
            lambda_client.invoke(
                FunctionName=PROVISION_FUNCTION,
                InvocationType="Event",
                Payload=json.dumps({"botId": bot_id, "name": name}).encode("utf-8")
            )
            print(f"PROVISION_LANZADA bot={bot_id}")
        except Exception as e:
            print(f"PROVISION_NO_LANZADA bot={bot_id}: {e}")
            try:
                bots_table.update_item(
                    Key={"botId": bot_id},
                    UpdateExpression="SET kbStatus = :s, kbError = :e",
                    ExpressionAttributeValues={":s": "ERROR", ":e": str(e)[:900]}
                )
            except Exception:
                pass

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "botId": bot_id,
            "name": item["name"],
            "modelId": item["modelId"],
            "temperature": float(item["temperature"]),
            "topP": float(item["topP"]),
            "topK": item["topK"],
            "systemPrompt": item["systemPrompt"],
            "status": item["status"],
            "kbStatus": item["kbStatus"],
            "createdAt": item["createdAt"],
            "updatedAt": item["updatedAt"]
        })
    }
