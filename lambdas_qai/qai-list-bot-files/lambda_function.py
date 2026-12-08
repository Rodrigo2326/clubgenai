import json
import os
import urllib.parse
import boto3
from boto3.dynamodb.conditions import Key

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")

BUCKET = os.environ["DOCS_BUCKET"]
VIEW_URL_TTL = int(os.environ.get("VIEW_URL_TTL", "3600"))

CORS = {"Content-Type": "application/json"}

def _get_folders(bot_id):
    table = dynamodb.Table(os.environ.get("KB_FOLDERS_TABLE", "qai-kb-folders"))
    resp = table.query(
        KeyConditionExpression=Key("pk").eq(f"BOT#{bot_id}") & Key("sk").begins_with("FOLDER#")
    )
    return {item["folderId"]: item for item in resp.get("Items", [])}

def _match_folder(key, bot_id, folders_by_path):
    prefix = f"bots/{bot_id}/docs/"
    relative = key[len(prefix):]
    parts = relative.split("/")
    if len(parts) >= 3:
        path = f"{parts[0]}/{parts[1]}"
    elif len(parts) == 2:
        path = parts[0]
    else:
        return None
    return folders_by_path.get(path)

def _file_name(key):
    base = key.split("/")[-1]
    if "-" in base:
        parts = base.split("-", 1)
        if parts[0].isdigit():
            base = parts[1]
    # El key se genero con urllib.parse.quote en qai-get-upload-url;
    # hay que revertirlo para mostrar acentos en vez de %C3%B3 y similares.
    return urllib.parse.unquote(base)

def _parse_body(event):
    body = event.get("body")
    if isinstance(body, str):
        try:
            return json.loads(body)
        except Exception:
            return {}
    return body or {}

# ── DELETE un archivo individual ─────────────────────────────────────────────

def delete_file(bot_id, key):
    """
    Elimina un archivo de S3 (doc + metadata.json).
    Valida que el key pertenezca al bot para evitar borrados cruzados.
    """
    expected_prefix = f"bots/{bot_id}/docs/"
    if not key or not key.startswith(expected_prefix):
        return {
            "statusCode": 400,
            "headers": CORS,
            "body": json.dumps({"error": "Key inválido o no pertenece a este bot"})
        }

    # Eliminar documento
    s3.delete_object(Bucket=BUCKET, Key=key)

    # Eliminar metadata si existe
    metadata_key = f"{key}.metadata.json"
    try:
        s3.delete_object(Bucket=BUCKET, Key=metadata_key)
    except Exception:
        pass  # No crítico si no existía

    return {
        "statusCode": 200,
        "headers": CORS,
        "body": json.dumps({"deleted": key, "metadataDeleted": metadata_key})
    }

# ── GET árbol de archivos ─────────────────────────────────────────────────────

def list_files(bot_id):
    all_folders = _get_folders(bot_id)
    folders_by_path = {f["path"]: f["folderId"] for f in all_folders.values()}

    prefix = f"bots/{bot_id}/docs/"
    paginator = s3.get_paginator("list_objects_v2")
    pages = paginator.paginate(Bucket=BUCKET, Prefix=prefix)

    files_by_folder = {}
    all_files_flat = []

    for page in pages:
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith(".metadata.json"):
                continue

            view_url = s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": BUCKET, "Key": key},
                ExpiresIn=VIEW_URL_TTL
            )

            file_entry = {
                "key": key,
                "name": _file_name(key),
                "size": obj["Size"],
                "lastModified": obj["LastModified"].isoformat(),
                "viewUrl": view_url
            }

            matched_id = _match_folder(key, bot_id, folders_by_path)
            file_entry["folderId"] = matched_id

            bucket_key = matched_id or "__sin_carpeta__"
            files_by_folder.setdefault(bucket_key, []).append(file_entry)
            all_files_flat.append(file_entry)

    clients = {}
    projects_map = {}

    for fid, folder in all_folders.items():
        if folder["type"] == "client":
            clients[fid] = {
                "folderId": fid,
                "name": folder["name"],
                "type": "client",
                "path": folder["path"],
                "children": [],
                "files": files_by_folder.get(fid, [])
            }
        elif folder["type"] == "project":
            projects_map[fid] = {
                "folderId": fid,
                "name": folder["name"],
                "type": "project",
                "path": folder["path"],
                "parentId": folder.get("parentId"),
                "clientName": folder.get("clientName", ""),
                "files": files_by_folder.get(fid, [])
            }

    for fid, project in projects_map.items():
        parent = clients.get(project["parentId"])
        if parent:
            parent["children"].append(project)

    tree = sorted(clients.values(), key=lambda x: x["name"])
    for client in tree:
        client["children"] = sorted(client["children"], key=lambda x: x["name"])

    unassigned = files_by_folder.get("__sin_carpeta__", [])

    return {
        "statusCode": 200,
        "headers": CORS,
        "body": json.dumps({
            "tree": tree,
            "unassigned": unassigned,
            "total": len(all_files_flat)
        })
    }

# ── Router ────────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    bot_id = (event.get("pathParameters") or {}).get("botId")
    if not bot_id:
        return {"statusCode": 400, "headers": CORS, "body": json.dumps({"error": "botId requerido"})}

    method = (
        event.get("httpMethod")
        or event.get("requestContext", {}).get("http", {}).get("method", "GET")
    ).upper()

    if method == "GET":
        return list_files(bot_id)

    if method == "DELETE":
        body = _parse_body(event)
        key = str(body.get("key", "")).strip()
        if not key:
            return {"statusCode": 400, "headers": CORS, "body": json.dumps({"error": "key requerido"})}
        return delete_file(bot_id, key)

    return {"statusCode": 405, "headers": CORS, "body": json.dumps({"error": "Método no soportado"})}
