import json
import os
import time
import uuid
from decimal import Decimal
import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["KB_FOLDERS_TABLE"])

CORS = {
    "Access-Control-Allow-Origin": os.environ.get("CORS_ORIGIN", "https://clubgenai.com"),
    "Access-Control-Allow-Headers": "Content-Type",
    "Content-Type": "application/json"
}

# ─── Helpers ─────────────────────────────────────────────────────────────────

def _default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError(f"Not serializable: {type(obj)}")

def ok(data, status=200):
    return {"statusCode": status, "headers": CORS, "body": json.dumps(data, default=_default)}

def err(msg, status=400):
    return {"statusCode": status, "headers": CORS, "body": json.dumps({"error": msg})}

def parse_body(event):
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body)
    return body or {}

# ─── Operaciones ─────────────────────────────────────────────────────────────

def create_folder(bot_id, body):
    """
    Crea una carpeta (cliente o proyecto).
    body: { name, parentId?, type }
      type = "client"  → carpeta raíz (Entel, Agrosuper, etc.)
      type = "project" → subcarpeta (Ajuste Cta Cte, etc.)
      parentId requerido cuando type = "project"
    """
    name = str(body.get("name", "")).strip()
    folder_type = body.get("type", "client")  # "client" | "project"
    parent_id = body.get("parentId")

    if not name:
        return err("name es obligatorio")
    if folder_type not in ("client", "project"):
        return err("type debe ser 'client' o 'project'")
    if folder_type == "project" and not parent_id:
        return err("parentId es obligatorio para type=project")

    # Si es proyecto, verificar que el padre exista y sea cliente
    if folder_type == "project":
        resp = table.get_item(Key={"pk": f"BOT#{bot_id}", "sk": f"FOLDER#{parent_id}"})
        if "Item" not in resp:
            return err("parentId no existe")
        parent = resp["Item"]
        path = f"{parent['path']}/{_safe_path(name)}"
        client_name = parent["name"]
        client_id = parent_id
    else:
        path = _safe_path(name)
        client_name = name
        client_id = None

    # Evitar duplicados (mismo nombre en mismo padre)
    existing = _find_by_name(bot_id, name, parent_id)
    if existing:
        return err(f"Ya existe una carpeta llamada '{name}' en ese nivel")

    folder_id = str(uuid.uuid4())
    ts = int(time.time() * 1000)

    item = {
        "pk": f"BOT#{bot_id}",
        "sk": f"FOLDER#{folder_id}",
        "folderId": folder_id,
        "botId": bot_id,
        "name": name,
        "type": folder_type,
        "parentId": parent_id,
        "path": path,
        "clientName": client_name,
        "clientId": client_id,
        "createdAt": ts,
        "updatedAt": ts
    }

    table.put_item(Item=item)

    return ok({
        "folderId": folder_id,
        "name": name,
        "type": folder_type,
        "parentId": parent_id,
        "path": path,
        "clientName": client_name,
        "clientId": client_id,
        "createdAt": ts
    }, 201)


def list_folders(bot_id):
    """
    Devuelve todas las carpetas del bot organizadas en árbol:
    { folders: [ { ...client, children: [ { ...project } ] } ] }
    """
    resp = table.query(
        KeyConditionExpression=Key("pk").eq(f"BOT#{bot_id}") & Key("sk").begins_with("FOLDER#")
    )
    items = resp.get("Items", [])

    clients = {}
    projects = []

    for item in items:
        f = {
            "folderId": item["folderId"],
            "name": item["name"],
            "type": item["type"],
            "parentId": item.get("parentId"),
            "path": item["path"],
            "clientName": item.get("clientName"),
            "clientId": item.get("clientId"),
            "createdAt": item["createdAt"]
        }
        if item["type"] == "client":
            clients[item["folderId"]] = {**f, "children": []}
        else:
            projects.append(f)

    # Anidar proyectos bajo su cliente
    orphans = []
    for p in projects:
        parent = clients.get(p["parentId"])
        if parent:
            parent["children"].append(p)
        else:
            orphans.append(p)

    # Ordenar alfabéticamente
    result = sorted(clients.values(), key=lambda x: x["name"])
    for c in result:
        c["children"] = sorted(c["children"], key=lambda x: x["name"])

    return ok({"folders": result, "orphans": orphans})


def get_folder(bot_id, folder_id):
    resp = table.get_item(Key={"pk": f"BOT#{bot_id}", "sk": f"FOLDER#{folder_id}"}
    )
    if "Item" not in resp:
        return err("Carpeta no encontrada", 404)
    item = resp["Item"]
    return ok({
        "folderId": item["folderId"],
        "name": item["name"],
        "type": item["type"],
        "parentId": item.get("parentId"),
        "path": item["path"],
        "clientName": item.get("clientName"),
        "clientId": item.get("clientId"),
        "createdAt": item["createdAt"]
    })


def delete_folder(bot_id, folder_id):
    """
    Elimina carpeta. Si es cliente, también elimina sus proyectos hijos.
    No elimina archivos S3 (eso se hace al eliminar el bot o manualmente).
    """
    resp = table.get_item(Key={"pk": f"BOT#{bot_id}", "sk": f"FOLDER#{folder_id}"})
    if "Item" not in resp:
        return err("Carpeta no encontrada", 404)

    folder = resp["Item"]
    deleted = [folder_id]

    # Si es cliente, borrar hijos
    if folder["type"] == "client":
        children = _get_children(bot_id, folder_id)
        for child in children:
            table.delete_item(Key={"pk": f"BOT#{bot_id}", "sk": f"FOLDER#{child['folderId']}"})
            deleted.append(child["folderId"])

    table.delete_item(Key={"pk": f"BOT#{bot_id}", "sk": f"FOLDER#{folder_id}"})

    return ok({"deleted": deleted, "count": len(deleted)})


# ─── Utilidades internas ──────────────────────────────────────────────────────

def _safe_path(name):
    """Convierte nombre a path seguro para S3."""
    safe = name.strip().replace(" ", "_").replace("/", "-").replace("&", "and")
    return safe


def _find_by_name(bot_id, name, parent_id):
    """Busca si ya existe una carpeta con ese nombre en el mismo nivel."""
    resp = table.query(
        KeyConditionExpression=Key("pk").eq(f"BOT#{bot_id}") & Key("sk").begins_with("FOLDER#")
    )
    for item in resp.get("Items", []):
        if item["name"].lower() == name.lower() and item.get("parentId") == parent_id:
            return item
    return None


def _get_children(bot_id, parent_id):
    """Devuelve carpetas hijo de un cliente."""
    resp = table.query(
        KeyConditionExpression=Key("pk").eq(f"BOT#{bot_id}") & Key("sk").begins_with("FOLDER#")
    )
    return [i for i in resp.get("Items", []) if i.get("parentId") == parent_id]


# ─── Router ───────────────────────────────────────────────────────────────────

def lambda_handler(event, context):
    try:
        # HTTP API v2 usa requestContext.http.method; REST API usa httpMethod
        method = (
            event.get("httpMethod")
            or event.get("requestContext", {}).get("http", {}).get("method", "GET")
        ).upper()
        path_params = event.get("pathParameters") or {}
        bot_id = path_params.get("botId")
        folder_id = path_params.get("folderId")

        print(f"KB_FOLDERS method={method} botId={bot_id} folderId={folder_id}")

        if not bot_id:
            return err("botId requerido")

        # OPTIONS (CORS preflight)
        if method == "OPTIONS":
            return {"statusCode": 200, "headers": CORS, "body": ""}

        # GET /bots/{botId}/kb-folders
        if method == "GET" and not folder_id:
            return list_folders(bot_id)

        # GET /bots/{botId}/kb-folders/{folderId}
        if method == "GET" and folder_id:
            return get_folder(bot_id, folder_id)

        # POST /bots/{botId}/kb-folders
        if method == "POST":
            return create_folder(bot_id, parse_body(event))

        # DELETE /bots/{botId}/kb-folders/{folderId}
        if method == "DELETE" and folder_id:
            return delete_folder(bot_id, folder_id)

        return err("Método no soportado", 405)

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print(f"UNHANDLED_ERROR: {tb}")
        return {
            "statusCode": 500,
            "headers": CORS,
            "body": json.dumps({"error": str(e), "detail": tb[-500:]})
        }
