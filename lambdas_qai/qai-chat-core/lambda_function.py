# qai-chat-core/lambda_function.py
import json
import os
import time
import uuid
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

REGION = os.environ.get("AWS_REGION", "us-east-1")
# Respaldo para bots que aun no tengan su propia KB. Desde la migracion a
# "una Knowledge Base por bot", el valor real vive en qai-bots.knowledgeBaseId.
KB_ID = os.environ.get("KNOWLEDGE_BASE_ID", "").strip()
BOTS_TABLE = os.environ.get("BOTS_TABLE", "qai-bots").strip()
DOCS_BUCKET = os.environ.get("DOCS_BUCKET", "qai-kb-docs").strip()
INTENT_MODEL_ID = os.environ.get("INTENT_MODEL_ID", "us.amazon.nova-lite-v1:0").strip()
KB_FOLDERS_TABLE = os.environ.get("KB_FOLDERS_TABLE", "qai-kb-folders").strip()

CHATS_TABLE = os.environ.get("CHATS_TABLE", "qai-chats").strip()
CHATS_SESSION_INDEX = os.environ.get("CHATS_SESSION_INDEX", "sessionId-createdAt-index").strip()
CHAT_HISTORY_TURNS = int(os.environ.get("CHAT_HISTORY_TURNS", "6"))

bedrock_runtime = boto3.client("bedrock-runtime", region_name=REGION)
agent_runtime = boto3.client("bedrock-agent-runtime", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)
dynamodb = boto3.resource("dynamodb", region_name=REGION)
chats_table = dynamodb.Table(CHATS_TABLE) if CHATS_TABLE else None


_kb_cache = {}


def resolve_kb_id(bot_id):
    """
    Devuelve la Knowledge Base del bot. Cada bot tiene la suya para que sus
    documentos queden aislados de los demas y las ingestiones no se bloqueen
    entre si. Si el bot no la tiene definida, cae al valor de entorno.
    """
    if not bot_id:
        return KB_ID
    if bot_id in _kb_cache:
        return _kb_cache[bot_id]

    kb = KB_ID
    try:
        item = dynamodb.Table(BOTS_TABLE).get_item(Key={"botId": bot_id}).get("Item") or {}
        kb = str(item.get("knowledgeBaseId", "") or KB_ID).strip()
    except Exception as e:
        print("KB_LOOKUP_ERROR:", str(e))

    _kb_cache[bot_id] = kb
    return kb


def to_decimal(value, default):
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(str(default))


def safe_int(value, default):
    try:
        return int(value)
    except Exception:
        return int(default)


def parse_event(event):
    if not isinstance(event, dict):
        return {}
    body = event.get("body")
    if isinstance(body, str):
        try:
            return json.loads(body)
        except Exception:
            return {}
    if body is None:
        return event if isinstance(event, dict) else {}
    return body if isinstance(body, dict) else {}


def as_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "si")
    if isinstance(v, (int, float)):
        return v == 1
    return False


def resolve_model_id(input_model_id):
    model_raw = str(input_model_id or "").strip()
    mapping_raw = os.environ.get("MODEL_ID_MAP_JSON", "").strip()
    if mapping_raw:
        try:
            mapping = json.loads(mapping_raw)
            mapped = mapping.get(model_raw)
            if mapped and str(mapped).strip():
                return str(mapped).strip()
        except Exception as e:
            print("MODEL_ID_MAP_JSON_ERROR:", str(e))
    return model_raw


def parse_attachment_context(raw):
    text = str(raw or "").strip()
    if not text:
        return ""
    return text[:20000]


def load_recent_history(session_id, max_turns=6):
    if not chats_table or not session_id or max_turns <= 0:
        return []

    try:
        resp = chats_table.query(
            IndexName=CHATS_SESSION_INDEX,
            KeyConditionExpression=Key("sessionId").eq(session_id),
            ScanIndexForward=False,
            Limit=max_turns
        )
        items = resp.get("Items", [])
        items.reverse()

        messages = []
        for it in items:
            user_msg = str(it.get("userMessage", "")).strip()
            assistant_msg = str(it.get("assistantMessage", "")).strip()

            if user_msg:
                messages.append({"role": "user", "content": [{"text": user_msg}]})
            if assistant_msg:
                messages.append({"role": "assistant", "content": [{"text": assistant_msg}]})

        return messages
    except Exception as e:
        print("HISTORY_LOAD_ERROR:", str(e))
        return []


def _leer_stream(resp, canal):
    """Recorre el stream de Bedrock y va soltando los fragmentos al cliente."""
    partes = []
    for evento in resp.get("stream", []):
        delta = evento.get("contentBlockDelta", {}).get("delta", {})
        texto = delta.get("text")
        if texto:
            partes.append(texto)
            if canal:
                canal.fragmento(texto)
    if canal:
        canal.vaciar()
    return "".join(partes)


def run_converse(model_id, system_prompt, messages, temperature, top_p, max_tokens, top_k=None, canal=None):
    model_id_l = str(model_id).lower()

    inf_cfg = {"maxTokens": max_tokens}
    if "claude-sonnet-4-6" in model_id_l:
        inf_cfg["temperature"] = temperature
    else:
        inf_cfg["temperature"] = temperature
        inf_cfg["topP"] = top_p

    base_req = {
        "modelId": model_id,
        "system": [{"text": system_prompt}],
        "messages": messages,
        "inferenceConfig": inf_cfg
    }

    can_try_topk = (
        top_k is not None
        and ("cohere." in model_id_l or "anthropic.claude-3" in model_id_l)
        and ("claude-sonnet-4-6" not in model_id_l)
    )

    req = dict(base_req)
    if can_try_topk:
        req["additionalModelRequestFields"] = {"topK": int(top_k)}

    def invocar(en_streaming):
        """Llama al modelo aplicando los reajustes que exigen ciertos modelos."""
        llamar = bedrock_runtime.converse_stream if en_streaming else bedrock_runtime.converse
        try:
            resp = llamar(**req)
        except Exception as e:
            msg = str(e)
            if "topK" in msg or "Extra inputs are not permitted" in msg:
                resp = llamar(**base_req)
            elif "cannot both be specified" in msg or "`temperature` and `top_p`" in msg:
                reintento = dict(base_req)
                reintento["inferenceConfig"] = {"maxTokens": max_tokens, "temperature": temperature}
                resp = llamar(**reintento)
            else:
                raise
        if en_streaming:
            return _leer_stream(resp, canal)
        content = resp.get("output", {}).get("message", {}).get("content", [])
        return content[0].get("text", "") if content else ""

    # Con canal abierto usamos converse_stream: el texto empieza a llegar al
    # navegador mientras el modelo sigue generando, en vez de esperar al final.
    if canal is not None and canal.activo:
        try:
            texto = invocar(True)
            if texto:
                return texto
        except Exception as e:
            # No todos los modelos admiten streaming. Reintentar sin el es
            # seguro: el navegador sustituye el texto parcial por la respuesta
            # final, no lo concatena.
            print("STREAM_FALLBACK:", str(e))

    return invocar(False) or "No se pudo generar una respuesta en este momento."


def detect_intent_with_model(message, model_id_for_intent=None):
    raw_intent_model = (model_id_for_intent or INTENT_MODEL_ID or "us.amazon.nova-lite-v1:0").strip()
    intent_model = resolve_model_id(raw_intent_model)

    prompt = (
        "Clasifica el mensaje del usuario en UNA sola etiqueta:\n"
        "- SMALLTALK: saludo, cortesia, conversacion social, presentacion del asistente.\n"
        "- KNOWLEDGE_QUERY: pregunta de contenido, datos, instrucciones, procesos, resumen, o informacion de documentos.\n\n"
        "Responde SOLO JSON valido con este formato exacto:\n"
        '{"intent":"SMALLTALK|KNOWLEDGE_QUERY","confidence":0.0}\n\n'
        f"Mensaje del usuario: {message}"
    )

    req = {
        "modelId": intent_model,
        "system": [{"text": "Eres un clasificador de intenciones. Responde solo JSON."}],
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        "inferenceConfig": {"maxTokens": 80, "temperature": 0.0, "topP": 0.1}
    }

    try:
        resp = bedrock_runtime.converse(**req)
        txt = resp["output"]["message"]["content"][0]["text"].strip()
        data = json.loads(txt)

        intent = str(data.get("intent", "")).upper().strip()
        conf = float(data.get("confidence", 0.0))

        if intent not in ("SMALLTALK", "KNOWLEDGE_QUERY"):
            return "KNOWLEDGE_QUERY"
        if conf < 0.60:
            return "KNOWLEDGE_QUERY"
        return intent
    except Exception as e:
        print("INTENT_CLASSIFIER_ERROR:", str(e))
        return "KNOWLEDGE_QUERY"


def load_folder_names(bot_id):
    """
    Carga clientes y proyectos registrados en qai-kb-folders para este bot.
    Devuelve { "clients": ["Entel", "Agrosuper", ...], "projects": ["Ajuste Cta Cte", ...] }
    """
    if not KB_FOLDERS_TABLE or not bot_id:
        return {"clients": [], "projects": []}
    try:
        table = dynamodb.Table(KB_FOLDERS_TABLE)
        resp = table.query(
            KeyConditionExpression=Key("pk").eq(f"BOT#{bot_id}") & Key("sk").begins_with("FOLDER#")
        )
        clients, projects = [], []
        for item in resp.get("Items", []):
            if item.get("type") == "client":
                clients.append(item["name"])
            elif item.get("type") == "project":
                projects.append(item["name"])
        return {"clients": clients, "projects": projects}
    except Exception as e:
        print("LOAD_FOLDERS_ERROR:", str(e))
        return {"clients": [], "projects": []}


def extract_kb_entities(message, folder_names, model_id_for_intent=None):
    """
    Dado el mensaje del usuario y la lista de clientes/proyectos conocidos,
    devuelve qué clientes y proyectos se mencionan explícitamente.
    Devuelve { "clients": [...], "projects": [...] }
    Si no detecta ninguno, devuelve listas vacías → búsqueda sin filtro de entidad.
    """
    clients = folder_names.get("clients", [])
    projects = folder_names.get("projects", [])

    if not clients and not projects:
        return {"clients": [], "projects": []}

    intent_model = resolve_model_id(
        model_id_for_intent or INTENT_MODEL_ID or "us.amazon.nova-lite-v1:0"
    )

    clients_str = ", ".join(f'"{c}"' for c in clients) if clients else "ninguno"
    projects_str = ", ".join(f'"{p}"' for p in projects) if projects else "ninguno"

    prompt = (
        "Tienes una base de conocimiento con documentos organizados por clientes y proyectos.\n\n"
        f"Clientes disponibles: [{clients_str}]\n"
        f"Proyectos disponibles: [{projects_str}]\n\n"
        "Analiza el mensaje del usuario e identifica cuáles clientes y/o proyectos se mencionan "
        "EXPLÍCITAMENTE o de forma CLARA (por nombre, abreviatura obvia o referencia directa).\n"
        "Si el usuario pregunta algo genérico sin mencionar un cliente/proyecto específico, devuelve listas vacías.\n\n"
        "Responde SOLO JSON válido con este formato exacto:\n"
        '{"clients":[],"projects":[]}\n\n'
        f"Mensaje del usuario: {message}"
    )

    req = {
        "modelId": intent_model,
        "system": [{"text": "Eres un extractor de entidades. Responde solo JSON válido."}],
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        "inferenceConfig": {"maxTokens": 150, "temperature": 0.0, "topP": 0.1}
    }

    try:
        resp = bedrock_runtime.converse(**req)
        txt = resp["output"]["message"]["content"][0]["text"].strip()
        # Limpiar si viene envuelto en ```json ... ```
        if txt.startswith("```"):
            txt = txt.split("```")[1]
            if txt.startswith("json"):
                txt = txt[4:]
        data = json.loads(txt.strip())

        detected_clients = [c for c in data.get("clients", []) if c in clients]
        detected_projects = [p for p in data.get("projects", []) if p in projects]

        print("ENTITIES_DETECTED:", {"clients": detected_clients, "projects": detected_projects})
        return {"clients": detected_clients, "projects": detected_projects}
    except Exception as e:
        print("ENTITY_EXTRACTOR_ERROR:", str(e))
        return {"clients": [], "projects": []}


def build_kb_filter(bot_id, entities):
    """
    Construye el filtro de metadata para el retrieve de Bedrock KB.

    Casos:
      - Sin entidades       → solo botId
      - 1 cliente           → botId AND client = X
      - N clientes          → botId AND client IN [X, Y]
      - 1 cliente + proyecto → botId AND client = X AND project = Y
      - Solo proyecto       → botId AND project = X
    """
    clients = entities.get("clients", [])
    projects = entities.get("projects", [])

    conditions = [{"equals": {"key": "botId", "value": bot_id}}]

    if len(clients) == 1:
        conditions.append({"equals": {"key": "client", "value": clients[0]}})
    elif len(clients) > 1:
        conditions.append({"in": {"key": "client", "values": clients}})

    if len(projects) == 1 and len(clients) <= 1:
        # Solo agrega filtro de proyecto si también hay un cliente (evitar falsos positivos)
        conditions.append({"equals": {"key": "project", "value": projects[0]}})

    if len(conditions) == 1:
        return conditions[0]  # Solo botId

    return {"andAll": conditions}


def list_bot_docs(bot_id, max_items=8):
    if not DOCS_BUCKET or not bot_id:
        return []
    prefix = f"bots/{bot_id}/docs/"
    out = s3.list_objects_v2(Bucket=DOCS_BUCKET, Prefix=prefix, MaxKeys=500)

    names = []
    for obj in out.get("Contents", []):
        key = obj.get("Key", "")
        if not key or key.endswith(".metadata.json"):
            continue
        names.append(key.split("/")[-1])

    return names[:max_items]


def get_source_name_from_item(item):
    try:
        loc = item.get("location", {}) or {}

        s3_uri = (
            ((loc.get("s3Location") or {}).get("uri"))
            or ((loc.get("S3") or {}).get("uri"))
            or item.get("uri")
            or ""
        )
        if s3_uri.startswith("s3://"):
            return s3_uri.split("/")[-1]
    except Exception:
        pass
    return None


def unique_keep_order(values):
    out = []
    seen = set()
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def save_chat_record(session_id, bot_id, user_message, answer, sources, source,
                     model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                     user_id, user_email, user_name):
    if not chats_table:
        return

    user_session_key = f"{user_email}#{session_id}" if user_email else f"desconocido#{session_id}"

    item = {
        "chatId": str(uuid.uuid4()),
        "sessionId": session_id,
        "botId": bot_id or "no-bot",
        "userMessage": user_message,
        "assistantMessage": answer,
        "assistantSources": sources,
        "source": source,
        "modelId": model_id,
        "temperature": to_decimal(temperature, 0.2),
        "topP": to_decimal(top_p, 0.9),
        "topK": safe_int(top_k, 20),
        "maxTokens": max_tokens,
        "strictKb": strict_kb,
        "createdAt": int(time.time() * 1000),
        "userSessionKey": user_session_key
    }

    if user_id:
        item["userId"] = user_id
    if user_email:
        item["userEmail"] = user_email
        item["userSessionKey"] = f"{user_email}#{session_id}"
    if user_name:
        item["userName"] = user_name

    try:
        chats_table.put_item(Item=item)
    except Exception as e:
        print("SAVE_CHAT_ERROR:", str(e))


class CanalWS:
    """
    Envia fragmentos de la respuesta segun se generan.

    El cliente de API Gateway se crea una sola vez y se reutiliza: abrirlo por
    cada fragmento costaria mas que el propio envio.

    Los fragmentos se acumulan y se sueltan por lotes. Mandar uno por token
    seria peor que no transmitir: cada post_to_connection es una llamada de
    red, y serian cientos por respuesta.
    """

    MIN_CARACTERES = 90      # tamano minimo de lote
    MAX_ESPERA = 0.45        # segundos: asegura fluidez si el modelo va lento

    def __init__(self, connection_id, domain, stage):
        self.activo = bool(connection_id and domain and stage)
        self.connection_id = connection_id
        self.buffer = []
        self.pendientes = 0
        self.ultimo_envio = time.time()
        self.cliente = None
        if self.activo:
            try:
                self.cliente = boto3.client(
                    "apigatewaymanagementapi",
                    endpoint_url=f"https://{domain}/{stage}"
                )
            except Exception as e:
                print("WS_CLIENTE_ERROR:", str(e))
                self.activo = False

    def _post(self, payload):
        if not self.activo:
            return
        try:
            self.cliente.post_to_connection(
                ConnectionId=self.connection_id,
                Data=json.dumps(payload, ensure_ascii=False).encode("utf-8")
            )
        except Exception as e:
            # Si el cliente cerro la pestana dejamos de transmitir, pero la
            # respuesta se sigue generando y guardando en el historial.
            print("WS_SEND_ERROR:", str(e))
            self.activo = False

    def fragmento(self, texto):
        if not self.activo or not texto:
            return
        self.buffer.append(texto)
        self.pendientes += len(texto)
        ahora = time.time()
        if self.pendientes >= self.MIN_CARACTERES or (ahora - self.ultimo_envio) >= self.MAX_ESPERA:
            self.vaciar()

    def vaciar(self):
        if not self.buffer:
            return
        self._post({"type": "delta", "text": "".join(self.buffer)})
        self.buffer = []
        self.pendientes = 0
        self.ultimo_envio = time.time()


def send_ws_response(connection_id, domain, stage, answer, source, sources):
    if not connection_id or not domain or not stage:
        return
    try:
        mgmt = boto3.client(
            "apigatewaymanagementapi",
            endpoint_url=f"https://{domain}/{stage}"
        )
        mgmt.post_to_connection(
            ConnectionId=connection_id,
            Data=json.dumps(
                {
                    "type": "assistant",
                    "answer": answer,
                    "source": source,
                    "sources": sources
                },
                ensure_ascii=False
            ).encode("utf-8")
        )
    except Exception as e:
        print("WS_SEND_ERROR:", str(e))


def mensaje_de_error(detalle):
    """Traduce el fallo tecnico a algo que el usuario pueda accionar."""
    d = str(detalle)
    if "Legacy" in d or "not been actively using" in d:
        return ("El modelo configurado para este chatbot ya no esta disponible en Bedrock "
                "(marcado como obsoleto). Edita el bot y elige un modelo mas reciente.")
    if "AccessDeniedException" in d or "don't have access" in d or "not authorized" in d:
        return ("No hay acceso al modelo configurado para este chatbot. "
                "Revisa el acceso a modelos en la consola de Bedrock o elige otro modelo.")
    if "ThrottlingException" in d or "Too many requests" in d:
        return "El servicio esta saturado en este momento. Reintenta en unos segundos."
    if "ValidationException" in d:
        return f"La configuracion del chatbot no es valida para este modelo: {d[:200]}"
    return f"No se pudo generar la respuesta. Detalle tecnico: {d[:250]}"


def lambda_handler(event, context):
    """
    Envoltorio que garantiza que el usuario SIEMPRE reciba una respuesta.
    Sin esto, cualquier excepcion deja el chat colgado sin mensaje: la
    excepcion sale de la lambda y el WebSocket nunca recibe nada.
    """
    body = parse_event(event)
    connection_id = body.get("connectionId")
    domain = body.get("domainName")
    stage = body.get("stage")
    try:
        return procesar_mensaje(event, context)
    except Exception as e:
        import traceback
        print("CHAT_CORE_ERROR:", traceback.format_exc())
        aviso = mensaje_de_error(e)
        send_ws_response(connection_id, domain, stage, aviso, "error", [])
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"answer": aviso, "source": "error", "sources": []})
        }


def procesar_mensaje(event, context):
    body = parse_event(event)

    bot_id = str(body.get("botId", "")).strip()
    session_id = str(body.get("sessionId", "")).strip()
    message = str(body.get("message", "")).strip()
    attachment_context = parse_attachment_context(body.get("attachmentContext", ""))
    system_prompt = str(body.get("systemPrompt", "Eres un asistente util.")).strip()

    model_id_input = str(body.get("modelId", "us.amazon.nova-lite-v1:0")).strip()
    model_id = resolve_model_id(model_id_input)

    temperature = float(body.get("temperature", 0.2))
    top_p = float(body.get("topP", 0.9))
    top_k = body.get("topK", None)
    max_tokens = int(body.get("maxTokens", 3500))
    if max_tokens < 200:
        max_tokens = 200
    if max_tokens > 8000:
        max_tokens = 8000
    strict_kb = as_bool(body.get("strictKb", False))

    user_id = str(body.get("userId", "")).strip()
    user_email = str(body.get("userEmail", "")).strip().lower()
    user_name = str(body.get("userName", "")).strip()

    # Datos WebSocket para responder directamente al cliente
    connection_id = body.get("connectionId")
    domain = body.get("domainName")
    stage = body.get("stage")
    canal = CanalWS(connection_id, domain, stage)

    if not message:
        send_ws_response(connection_id, domain, stage,
                         "El mensaje esta vacio.", "error", [])
        return {"statusCode": 400, "body": json.dumps({"answer": "El mensaje esta vacio.", "source": "none"})}

    history_msgs = load_recent_history(session_id, CHAT_HISTORY_TURNS)
    user_message_for_model = message
    if attachment_context:
        user_message_for_model = (
            f"{message}\n\n"
            "CONTEXTO ADJUNTO SOLO DE ESTA SESION:\n"
            f"{attachment_context}\n\n"
            "Usa ese contexto adjunto para responder esta consulta."
        )
    current_user_msg = {"role": "user", "content": [{"text": user_message_for_model}]}
    base_messages = history_msgs + [current_user_msg]

    if attachment_context:
        intent = "KNOWLEDGE_QUERY"
    else:
        intent = detect_intent_with_model(message, model_id_for_intent=INTENT_MODEL_ID)

    if intent == "SMALLTALK":
        answer = run_converse(model_id, system_prompt, base_messages, temperature, top_p, max_tokens, top_k, canal=canal)
        save_chat_record(session_id, bot_id, message, answer, [], "smalltalk",
                         model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                         user_id, user_email, user_name)
        send_ws_response(connection_id, domain, stage, answer, "smalltalk", [])
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"answer": answer, "source": "smalltalk", "sources": []})
        }

    kb_id = resolve_kb_id(bot_id)
    print("KB_RESUELTA:", kb_id, "para bot", bot_id)

    if (not strict_kb) or (not bot_id) or (not kb_id):
        answer = run_converse(model_id, system_prompt, base_messages, temperature, top_p, max_tokens, top_k, canal=canal)
        source = "model_with_attachment" if attachment_context else "model"
        sources = ["adjunto_sesion"] if attachment_context else []
        save_chat_record(session_id, bot_id, message, answer, sources, source,
                         model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                         user_id, user_email, user_name)
        send_ws_response(connection_id, domain, stage, answer, source, sources)
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"answer": answer, "source": source, "sources": sources})
        }

    chunks = []
    sources = []
    chunk_source_nums = []  # número de fuente para cada chunk (para citas [1], [2]...)
    detected_entities = {"clients": [], "projects": []}
    try:
        # Si el mensaje es muy corto (ej: "si", "ok", "¿y?"), enriquecer la query
        # con el contexto del historial para obtener chunks relevantes del KB
        retrieval_query = message
        if len(message.strip()) < 20 and history_msgs:
            recent_user_texts = [
                m["content"][0]["text"]
                for m in history_msgs[-4:]
                if m.get("role") == "user"
            ]
            if recent_user_texts:
                retrieval_query = recent_user_texts[-1] + " " + message

        # ── Extracción de entidades (clientes/proyectos mencionados) ───────
        folder_names = load_folder_names(bot_id)
        if folder_names["clients"] or folder_names["projects"]:
            detected_entities = extract_kb_entities(message, folder_names, INTENT_MODEL_ID)

        kb_filter = build_kb_filter(bot_id, detected_entities)
        print("KB_FILTER:", json.dumps(kb_filter))

        r = agent_runtime.retrieve(
            knowledgeBaseId=kb_id,
            retrievalQuery={"text": retrieval_query[:500]},
            retrievalConfiguration={
                "vectorSearchConfiguration": {
                    "numberOfResults": 5,
                    "filter": kb_filter
                }
            }
        )

        source_to_num = {}
        numbered_sources = []

        for item in r.get("retrievalResults", []):
            txt = item.get("content", {}).get("text", "")
            src_name = get_source_name_from_item(item)

            if src_name and src_name not in source_to_num:
                source_to_num[src_name] = len(numbered_sources) + 1
                numbered_sources.append(src_name)

            if txt:
                chunks.append(txt.strip())
                chunk_source_nums.append(source_to_num.get(src_name) if src_name else None)

        sources = numbered_sources
        print("RESULTS_WITH_FILTER:", len(chunks), "SOURCES:", sources, "ENTITIES:", detected_entities)
    except Exception as e:
        print("RETRIEVE_ERROR:", str(e))

    if not chunks and attachment_context:
        attachment_only_messages = history_msgs + [{
            "role": "user",
            "content": [{
                "text": (
                    "Responde usando SOLO el contenido adjunto de esta sesion.\n\n"
                    f"Adjunto de sesion:\n{attachment_context}\n\n"
                    f"Pregunta actual:\n{message}"
                )
            }]
        }]
        answer = run_converse(
            model_id,
            system_prompt,
            attachment_only_messages,
            temperature,
            top_p,
            max_tokens,
            top_k,
            canal=canal
        )
        save_chat_record(session_id, bot_id, message, answer, ["adjunto_sesion"], "session_attachment",
                         model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                         user_id, user_email, user_name)
        send_ws_response(connection_id, domain, stage, answer, "session_attachment", ["adjunto_sesion"])
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "answer": answer,
                "source": "session_attachment",
                "retrievedChunks": 0,
                "sources": ["adjunto_sesion"]
            })
        }

    if not chunks:
        docs = []
        try:
            docs = list_bot_docs(bot_id)
        except Exception as e:
            print("LIST_DOCS_ERROR:", str(e))

        if docs:
            answer = "Eso no esta en su base de conocimiento."
            save_chat_record(session_id, bot_id, message, answer, docs, "kb_no_match",
                             model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                             user_id, user_email, user_name)
            send_ws_response(connection_id, domain, stage, answer, "kb_no_match", docs)
            return {
                "statusCode": 200,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({
                    "answer": answer,
                    "source": "kb_no_match",
                    "retrievedChunks": 0,
                    "docsCount": len(docs),
                    "sources": docs
                })
            }

        answer = run_converse(model_id, system_prompt, base_messages, temperature, top_p, max_tokens, top_k, canal=canal)
        save_chat_record(session_id, bot_id, message, answer, [], "model_no_docs",
                         model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                         user_id, user_email, user_name)
        send_ws_response(connection_id, domain, stage, answer, "model_no_docs", [])
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "answer": answer,
                "source": "model_no_docs",
                "retrievedChunks": 0,
                "sources": []
            })
        }

    source_index = "\n".join([f"[{i+1}] {s}" for i, s in enumerate(sources)])

    # Construir contexto con etiqueta de número de fuente en cada chunk
    context_labeled = []
    for chunk, snum in zip(chunks[:5], chunk_source_nums[:5]):
        prefix = f"[{snum}] " if snum else ""
        context_labeled.append(f"{prefix}{chunk}")

    if attachment_context:
        # El adjunto va primero: es la fuente más directamente relevante
        context_parts = [f"[ADJUNTO DE SESION - PRIORIDAD ALTA]\n{attachment_context}"] + context_labeled
        context_text = "\n\n---\n\n".join(context_parts)
        kb_user_text = (
            "El usuario ha adjuntado un archivo en esta sesion.\n"
            "Si la pregunta se refiere al archivo adjunto, responde EXCLUSIVAMENTE con el contenido del ADJUNTO DE SESION.\n"
            "Solo usa la base de conocimiento si la pregunta claramente no puede responderse con el adjunto.\n"
            + (f"Fuentes del conocimiento disponibles:\n{source_index}\n" if source_index else "")
            + "Instruccion: Cita las fuentes del conocimiento con [1], [2], etc. en el texto donde uses esa informacion.\n\n"
            f"Contexto:\n{context_text}\n\n"
            f"Pregunta actual:\n{message}"
        )
    else:
        context_text = "\n\n---\n\n".join(context_labeled)
        kb_user_text = (
            f"Fuentes de informacion disponibles:\n{source_index}\n\n"
            "Instruccion IMPORTANTE: Cita las fuentes usando su numero entre corchetes [1], [2], etc. "
            "directamente en el texto donde uses esa informacion.\n"
            "Si la respuesta no aparece en el contexto, responde EXACTAMENTE: Eso no esta en su base de conocimiento.\n\n"
            f"Contexto recuperado:\n{context_text}\n\n"
            f"Pregunta actual:\n{message}"
        )

    kb_messages = history_msgs + [{"role": "user", "content": [{"text": kb_user_text}]}]
    answer = run_converse(model_id, system_prompt, kb_messages, temperature, top_p, max_tokens, top_k, canal=canal)

    final_source = "kb_with_attachment" if attachment_context else "kb"
    final_sources = unique_keep_order(sources + (["adjunto_sesion"] if attachment_context else []))

    save_chat_record(session_id, bot_id, message, answer, final_sources, final_source,
                     model_id, temperature, top_p, top_k, max_tokens, strict_kb,
                     user_id, user_email, user_name)
    send_ws_response(connection_id, domain, stage, answer, final_source, final_sources)

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "answer": answer,
            "source": final_source,
            "retrievedChunks": len(chunks),
            "sources": final_sources
        })
    }
