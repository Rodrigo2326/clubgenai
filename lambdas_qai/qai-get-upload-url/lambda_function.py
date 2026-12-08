import json
import os
import time
import urllib.parse
import boto3
from boto3.dynamodb.conditions import Key

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")

def _parse_body(event):
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body)
    return body or {}

def _get_folder_info(bot_id, folder_id):
    """
    Consulta qai-kb-folders y devuelve { clientName, projectName, path }.
    Si no existe el folderId, retorna None.
    """
    folders_table_name = os.environ.get("KB_FOLDERS_TABLE", "qai-kb-folders")
    table = dynamodb.Table(folders_table_name)

    resp = table.get_item(Key={"pk": f"BOT#{bot_id}", "sk": f"FOLDER#{folder_id}"})
    if "Item" not in resp:
        return None

    item = resp["Item"]
    folder_type = item.get("type")

    if folder_type == "project":
        return {
            "clientName": item.get("clientName", ""),
            "projectName": item.get("name", ""),
            "path": item.get("path", ""),
            "folderId": folder_id,
            "clientId": item.get("clientId", "")
        }
    elif folder_type == "client":
        return {
            "clientName": item.get("name", ""),
            "projectName": "",
            "path": item.get("path", ""),
            "folderId": folder_id,
            "clientId": folder_id
        }
    return None

def lambda_handler(event, context):
    path = event.get("pathParameters") or {}
    bot_id = path.get("botId")
    if not bot_id:
        return {"statusCode": 400, "body": json.dumps({"error": "botId requerido"})}

    body = _parse_body(event)
    file_name = body.get("fileName")
    content_type = body.get("contentType", "application/octet-stream")
    folder_id = body.get("folderId")  # ← NUEVO: opcional

    if not file_name:
        return {"statusCode": 400, "body": json.dumps({"error": "fileName requerido"})}

    bucket = os.environ["DOCS_BUCKET"]
    ttl = int(os.environ.get("UPLOAD_URL_TTL", "900"))

    safe_name = urllib.parse.quote(file_name, safe="._-() ")
    ts = int(time.time())

    # ── Construir S3 key y metadata según si hay folderId ──────────────────
    folder_info = None
    if folder_id:
        folder_info = _get_folder_info(bot_id, folder_id)

    if folder_info and folder_info["path"]:
        # Con carpeta: bots/{botId}/docs/{client}/{project}/{ts}-{file}
        key = f"bots/{bot_id}/docs/{folder_info['path']}/{ts}-{safe_name}"
    else:
        # Sin carpeta (comportamiento original): bots/{botId}/docs/{ts}-{file}
        key = f"bots/{bot_id}/docs/{ts}-{safe_name}"

    metadata_key = f"{key}.metadata.json"

    # ── Construir metadata enriquecida (formato Bedrock: metadataAttributes) ─
    attributes = {"botId": bot_id}
    if folder_info:
        if folder_info.get("clientName"):
            attributes["client"] = folder_info["clientName"]
        if folder_info.get("projectName"):
            attributes["project"] = folder_info["projectName"]
        if folder_info.get("folderId"):
            attributes["folderId"] = folder_info["folderId"]

    metadata_content = {"metadataAttributes": attributes}

    # ── Generar URLs firmadas ───────────────────────────────────────────────
    upload_url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": bucket,
            "Key": key,
            "ContentType": content_type
        },
        ExpiresIn=ttl
    )

    metadata_upload_url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": bucket,
            "Key": metadata_key,
            "ContentType": "application/json"
        },
        ExpiresIn=ttl
    )

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "bucket": bucket,
            "key": key,
            "uploadUrl": upload_url,
            "metadataKey": metadata_key,
            "metadataUploadUrl": metadata_upload_url,
            "metadataContent": metadata_content  # ← el frontend debe subir esto al metadataUploadUrl
        })
    }
