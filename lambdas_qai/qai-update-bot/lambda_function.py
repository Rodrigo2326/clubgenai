import json
import os
import time
from decimal import Decimal
import boto3

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["BOTS_TABLE"])

def d(v, default):
    try:
        return Decimal(str(v))
    except Exception:
        return Decimal(str(default))

def parse(event):
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body)
    return body or {}

def lambda_handler(event, context):
    bot_id = (event.get("pathParameters") or {}).get("botId")
    if not bot_id:
        return {"statusCode": 400, "body": json.dumps({"error": "botId requerido"})}

    b = parse(event)
    now = int(time.time() * 1000)

    table.update_item(
        Key={"botId": bot_id},
        UpdateExpression=(
            "SET #n=:n, modelId=:m, temperature=:t, topP=:p, topK=:k, "
            "systemPrompt=:s, updatedAt=:u"
        ),
        ExpressionAttributeNames={"#n": "name"},
        ExpressionAttributeValues={
            ":n": b.get("name", ""),
            ":m": b.get("modelId", "us.amazon.nova-lite-v1:0"),
            ":t": d(b.get("temperature", 0.2), 0.2),
            ":p": d(b.get("topP", 0.9), 0.9),
            ":k": int(b.get("topK", 20)),
            ":s": b.get("systemPrompt", ""),
            ":u": now
        }
    )

    return {"statusCode": 200, "body": json.dumps({"ok": True, "botId": bot_id})}
