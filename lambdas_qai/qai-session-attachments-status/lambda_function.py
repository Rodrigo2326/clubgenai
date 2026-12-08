import json
import os
from typing import Any, Dict

import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb")

TABLE_NAME = os.environ["SESSION_ATTACHMENTS_TABLE"]
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "https://clubgenai.com")

table = dynamodb.Table(TABLE_NAME)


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

        user_id = str(body.get("userId", "")).strip()
        session_id = str(body.get("sessionId", "")).strip()

        if not user_id or not session_id:
            return resp(400, {"error": "userId y sessionId son requeridos"})

        pk = f"USER#{user_id}"
        sk_prefix = f"SESSION#{session_id}#FILE#"

        items = []
        last_key = None
        while True:
            q = {
                "KeyConditionExpression": Key("pk").eq(pk) & Key("sk").begins_with(sk_prefix),
                "ScanIndexForward": False,
            }
            if last_key:
                q["ExclusiveStartKey"] = last_key

            out = table.query(**q)
            items.extend(out.get("Items", []))
            last_key = out.get("LastEvaluatedKey")
            if not last_key:
                break

        total = len(items)
        pending = 0
        uploaded = 0
        processing = 0
        ready = 0
        error = 0

        MAX_ATTACHMENT_CONTEXT_CHARS = 18000
        extracted_parts = []
        total_chars = 0

        for it in items:
            st = str(it.get("status", "")).upper()
            if st == "PENDING":
                pending += 1
            elif st == "UPLOADED":
                uploaded += 1
            elif st == "PROCESSING":
                processing += 1
            elif st == "READY":
                ready += 1
                # Recopilar texto extraído para el contexto del adjunto
                text = str(it.get("extracted_text", "")).strip()
                if text and total_chars < MAX_ATTACHMENT_CONTEXT_CHARS:
                    remaining = MAX_ATTACHMENT_CONTEXT_CHARS - total_chars
                    part = text[:remaining]
                    file_name = str(it.get("file_name", "archivo")).strip()
                    extracted_parts.append(f"[Archivo: {file_name}]\n{part}")
                    total_chars += len(part)
            elif st == "ERROR":
                error += 1

        attachment_context = "\n\n---\n\n".join(extracted_parts) if extracted_parts else ""

        return resp(
            200,
            {
                "ok": True,
                "userId": user_id,
                "sessionId": session_id,
                "total": total,
                "pending": pending,
                "uploaded": uploaded,
                "processing": processing,
                "ready": ready,
                "error": error,
                "attachmentContext": attachment_context,
            },
        )

    except Exception as e:
        return resp(500, {"error": str(e)})
