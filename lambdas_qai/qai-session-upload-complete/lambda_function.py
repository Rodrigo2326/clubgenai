import json
import os
import time
from typing import Any, Dict

import boto3

ddb = boto3.resource("dynamodb")
sqs = boto3.client("sqs")

TABLE_NAME = os.environ["SESSION_ATTACHMENTS_TABLE"]
QUEUE_URL = os.environ["SESSION_ATTACHMENTS_QUEUE_URL"]
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "https://clubgenai.com")

table = ddb.Table(TABLE_NAME)


def now_ms() -> int:
    return int(time.time() * 1000)


def resp(status: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
            "Access-Control-Allow-Credentials": "true",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }


def parse_body(event: Dict[str, Any]) -> Dict[str, Any]:
    body = event.get("body")
    if body is None:
        return event if isinstance(event, dict) else {}
    if isinstance(body, str):
        try:
            return json.loads(body)
        except Exception:
            return {}
    if isinstance(body, dict):
        return body
    return {}


def lambda_handler(event, context):
    try:
        body = parse_body(event)
        print("UPLOAD_COMPLETE_BODY:", json.dumps(body, ensure_ascii=False))

        user_id = str(body.get("userId", "")).strip()
        session_id = str(body.get("sessionId", "")).strip()
        file_id = str(body.get("fileId", "")).strip()

        if not user_id or not session_id or not file_id:
            return resp(400, {"error": "userId, sessionId y fileId son requeridos"})

        pk = f"USER#{user_id}"
        sk = f"SESSION#{session_id}#FILE#{file_id}"
        print("LOOKUP_KEYS:", pk, sk)

        get_out = table.get_item(Key={"pk": pk, "sk": sk})
        item = get_out.get("Item")
        if not item:
            print("ITEM_NOT_FOUND")
            return resp(404, {"error": "Adjunto no encontrado", "pk": pk, "sk": sk})

        table.update_item(
            Key={"pk": pk, "sk": sk},
            UpdateExpression="SET #st=:s, updated_at=:u",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":s": "UPLOADED", ":u": now_ms()},
        )
        print("UPDATED_TO_UPLOADED")

        sqs.send_message(
            QueueUrl=QUEUE_URL,
            MessageBody=json.dumps(
                {
                    "pk": pk,
                    "sk": sk,
                    "userId": user_id,
                    "sessionId": session_id,
                    "fileId": file_id,
                    "s3Bucket": item.get("s3_bucket"),
                    "s3Key": item.get("s3_key"),
                    "contentType": item.get("content_type", ""),
                }
            ),
        )
        print("SQS_ENQUEUED")

        return resp(200, {"ok": True, "status": "UPLOADED"})
    except Exception as e:
        print("UPLOAD_COMPLETE_ERROR:", str(e))
        return resp(500, {"error": str(e)})
