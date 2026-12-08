import json
import os
import time
import boto3

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["BOTS_TABLE"])

def lambda_handler(event, context):
    path = event.get("pathParameters") or {}
    bot_id = path.get("botId")
    if not bot_id:
        return {"statusCode": 400, "body": json.dumps({"error": "botId requerido"})}

    ts = int(time.time() * 1000)
    table.update_item(
        Key={"botId": bot_id},
        UpdateExpression="SET #s = :s, updatedAt = :u",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "published", ":u": ts}
    )

    return {"statusCode": 200, "body": json.dumps({"ok": True, "botId": bot_id, "status": "published"})}
