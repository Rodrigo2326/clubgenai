import json
import os
import re
import time
import uuid
from typing import Any, Dict

import boto3

s3 = boto3.client("s3")
ddb = boto3.resource("dynamodb")

TABLE_NAME = os.environ["SESSION_ATTACHMENTS_TABLE"]
BUCKET = os.environ["SESSION_UPLOADS_BUCKET"]
TTL_ATTR = os.environ.get("TTL_ATTRIBUTE", "ttl_qai")
TTL_DAYS = int(os.environ.get("TTL_DAYS", "7"))
UPLOAD_URL_EXP_SEC = int(os.environ.get("UPLOAD_URL_EXP_SEC", "900"))

table = ddb.Table(TABLE_NAME)


def now_ms() -> int:
    return int(time.time() * 1000)


def now_s() -> int:
    return int(time.time())


def resp(status: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "https://clubgenai.com",
            "Access-Control-Allow-Credentials": "true"
        },
        "body": json.dumps(body, ensure_ascii=False)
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


def sanitize_filename(name: str) -> str:
    name = (name or "").strip()
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    return name[:180] or "archivo"


def lambda_handler(event, context):
    try:
        body = parse_body(event)

        user_id = str(body.get("userId", "")).strip()
        user_email = str(body.get("userEmail", "")).strip().lower()
        session_id = str(body.get("sessionId", "")).strip()
        file_name_raw = str(body.get("fileName", "")).strip()
        content_type = str(body.get("contentType", "")).strip() or "application/octet-stream"
        size = int(body.get("size", 0) or 0)

        if not user_id or not user_email:
            return resp(400, {"error": "userId/userEmail requeridos"})
        if not session_id:
            return resp(400, {"error": "sessionId requerido"})
        if not file_name_raw:
            return resp(400, {"error": "fileName requerido"})
        if size <= 0:
            return resp(400, {"error": "size inválido"})

        # límite opcional: 20 MB
        if size > 20 * 1024 * 1024:
            return resp(400, {"error": "Archivo demasiado grande (máx 20 MB)"})

        file_id = str(uuid.uuid4())
        safe_name = sanitize_filename(file_name_raw)
        s3_key = f"session-uploads/{user_id}/{session_id}/{file_id}-{safe_name}"

        pk = f"USER#{user_id}"
        sk = f"SESSION#{session_id}#FILE#{file_id}"

        created_ms = now_ms()
        ttl_epoch = now_s() + (TTL_DAYS * 24 * 60 * 60)

        item = {
            "pk": pk,
            "sk": sk,
            "file_id": file_id,
            "session_id": session_id,
            "user_id": user_id,
            "user_email": user_email,
            "file_name": safe_name,
            "content_type": content_type,
            "size": size,
            "s3_bucket": BUCKET,
            "s3_key": s3_key,
            "status": "PENDING",
            "created_at": created_ms,
            "updated_at": created_ms,
            TTL_ATTR: ttl_epoch
        }

        table.put_item(Item=item)

        upload_url = s3.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": BUCKET,
                "Key": s3_key,
                "ContentType": content_type
            },
            ExpiresIn=UPLOAD_URL_EXP_SEC
        )

        return resp(200, {
            "ok": True,
            "fileId": file_id,
            "uploadUrl": upload_url,
            "s3Key": s3_key
        })

    except Exception as e:
        return resp(500, {"error": str(e)})
