# qai-ws-send-message/lambda_function.py
import json
import os
import time
import uuid
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

lambda_client = boto3.client("lambda")
dynamodb = boto3.resource("dynamodb")

chats_table = dynamodb.Table(os.environ["CHATS_TABLE"])

SESSION_ATTACHMENTS_TABLE = os.environ.get("SESSION_ATTACHMENTS_TABLE", "").strip()
SESSION_ATTACHMENTS_MAX = int(os.environ.get("SESSION_ATTACHMENTS_MAX", "4"))
SESSION_ATTACHMENT_MAX_CHARS = int(os.environ.get("SESSION_ATTACHMENT_MAX_CHARS", "16000"))
attachments_table = dynamodb.Table(SESSION_ATTACHMENTS_TABLE) if SESSION_ATTACHMENTS_TABLE else None


def to_decimal(value, default):
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(str(default))


def parse_lambda_payload(raw_bytes):
    try:
        txt = raw_bytes.decode("utf-8")
        obj = json.loads(txt)
        return obj, txt
    except Exception:
        return {}, raw_bytes.decode("utf-8", errors="ignore")


def parse_event_body(event):
    raw_body = event.get("body")
    if raw_body is None:
        return event if isinstance(event, dict) else {}
    if isinstance(raw_body, str):
        try:
            return json.loads(raw_body)
        except Exception:
            return {}
    if isinstance(raw_body, dict):
        return raw_body
    return {}


def safe_int(value, default):
    try:
        return int(value)
    except Exception:
        return int(default)


def load_session_attachment_context(user_id, session_id):
    if not attachments_table or not user_id or not session_id:
        return ""

    pk = f"USER#{user_id}"
    session_prefix = f"SESSION#{session_id}#FILE#"

    try:
        resp = attachments_table.query(
            KeyConditionExpression=Key("pk").eq(pk) & Key("sk").begins_with(session_prefix),
            ScanIndexForward=False
        )
        items = resp.get("Items", [])
    except Exception as e:
        print("ATTACHMENT_QUERY_ERROR:", str(e))
        return ""

    blocks = []
    total = 0
    used = 0

    for it in items:
        if str(it.get("status", "")).upper() != "READY":
            continue

        text = str(it.get("extracted_text", "")).strip()
        if not text:
            continue

        name = str(it.get("file_name", "adjunto")).strip() or "adjunto"
        block = f"Archivo: {name}\n{text}"
        remaining = SESSION_ATTACHMENT_MAX_CHARS - total
        if remaining <= 0:
            break

        if len(block) > remaining:
            block = block[:remaining]

        blocks.append(block)
        total += len(block)
        used += 1

        if used >= SESSION_ATTACHMENTS_MAX:
            break

    if not blocks:
        return ""

    return "CONTEXTO ADJUNTO SOLO DE ESTA SESION:\n\n" + "\n\n---\n\n".join(blocks)


def lambda_handler(event, context):
    rc = event.get("requestContext", {}) if isinstance(event, dict) else {}
    connection_id = rc.get("connectionId")
    domain = rc.get("domainName")
    stage = rc.get("stage")

    body = parse_event_body(event)

    user_message = str(body.get("message", "")).strip()
    if not user_message:
        return {"statusCode": 400, "body": json.dumps({"error": "message vacio"})}

    bot_id = str(body.get("botId", "")).strip()
    session_id = str(body.get("sessionId") or connection_id or "local-session").strip()

    user_id = str(body.get("userId", "")).strip()
    user_email = str(body.get("userEmail", "")).strip().lower()
    user_name = str(body.get("userName", "")).strip()
    user_session_key = f"{user_email}#{session_id}" if user_email else f"desconocido#{session_id}"

    model_id = str(body.get("modelId", "us.amazon.nova-lite-v1:0")).strip()
    temperature = body.get("temperature", 0.2)
    top_p = body.get("topP", 0.9)
    top_k = body.get("topK", 20)
    max_tokens = safe_int(body.get("maxTokens", 1800), 1800)
    strict_kb = bool(body.get("strictKb", False))

    frontend_attachment_context = str(body.get("attachmentContext", "")).strip()
    backend_attachment_context = load_session_attachment_context(user_id, session_id)
    attachment_context = backend_attachment_context or frontend_attachment_context

    payload = {
        "botId": bot_id,
        "sessionId": session_id,
        "message": user_message,
        "attachmentContext": attachment_context,
        "modelId": model_id,
        "temperature": float(temperature),
        "topP": float(top_p),
        "topK": top_k,
        "maxTokens": max_tokens,
        "systemPrompt": body.get("systemPrompt", "Eres un asistente util."),
        "strictKb": strict_kb,
        "userId": user_id,
        "userEmail": user_email,
        "userName": user_name,
        # Datos WebSocket para que qai-chat-core responda directamente al cliente
        "connectionId": connection_id,
        "domainName": domain,
        "stage": stage,
    }

    # Invocación asíncrona: retorna 200 a API Gateway inmediatamente (evita timeout de 29s)
    # qai-chat-core se encarga de enviar la respuesta WebSocket y guardar en DynamoDB
    lambda_client.invoke(
        FunctionName=os.environ["CHAT_CORE_FUNCTION_NAME"],
        InvocationType="Event",
        Payload=json.dumps(payload).encode("utf-8")
    )

    return {"statusCode": 200, "body": json.dumps({"ok": True})}