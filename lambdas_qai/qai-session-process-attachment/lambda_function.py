import io
import json
import os
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List

import boto3

ddb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
textract = boto3.client("textract")
bedrock_runtime = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-east-1"))

TABLE_NAME = os.environ["SESSION_ATTACHMENTS_TABLE"]
MAX_CHARS = int(os.environ.get("EXTRACT_MAX_CHARS", "18000"))
PARSER_MODEL_ID = os.environ.get("PARSER_MODEL_ID", "us.anthropic.claude-haiku-4-5-20251001-v1:0")

# Límites de tamaño para Bedrock Converse API
BEDROCK_DOC_MAX_BYTES = int(4.5 * 1024 * 1024)   # 4.5 MB — PDFs, DOCX, etc.
BEDROCK_IMG_MAX_BYTES = int(3.75 * 1024 * 1024)  # 3.75 MB — imágenes

# Reintentos para Bedrock (throttling / errores transitorios)
BEDROCK_MAX_RETRIES = 3
BEDROCK_RETRY_DELAY = 2  # segundos base (se duplica en cada reintento)

table = ddb.Table(TABLE_NAME)

PROMPT_DOCUMENTO = (
    "Analiza este documento completamente y devuelve el resultado en español. "
    "1) Extrae TODO el texto que encuentres, conservando el orden lógico. "
    "2) Para tablas: transcribe el contenido estructurado fila por fila. "
    "3) Para diagramas, flowcharts y esquemas: describe los pasos, conexiones y relaciones que muestran. "
    "4) Para gráficos e imágenes: describe qué representan y qué información contienen. "
    "Devuelve únicamente el contenido extraído, sin comentarios adicionales."
)

PROMPT_IMAGEN = (
    "Analiza esta imagen completamente y devuelve el resultado en español. "
    "1) Extrae TODO el texto visible en la imagen. "
    "2) Si contiene un diagrama o flowchart: describe cada paso, bloque y conexión. "
    "3) Si contiene una tabla: transcribe el contenido fila por fila. "
    "4) Si contiene un gráfico: describe qué representa y los valores que muestra. "
    "Devuelve únicamente el contenido extraído, sin comentarios adicionales."
)


def now_ms() -> int:
    return int(time.time() * 1000)


def safe_json_loads(s: str) -> Dict[str, Any]:
    try:
        return json.loads(s or "{}")
    except Exception:
        return {}


def normalize_text(t: str) -> str:
    return " ".join((t or "").replace("\r", "\n").split())


def sanitize_bedrock_name(name: str) -> str:
    """Bedrock solo permite: alfanuméricos, espacios, guiones, paréntesis y corchetes."""
    name = name.replace("_", "-")
    name = re.sub(r"[^a-zA-Z0-9\s\-\(\)\[\]]", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name[:100] or "document"


def get_image_format(file_name: str, content_type: str) -> str | None:
    """Retorna el formato de imagen para Bedrock, o None si no es imagen soportada."""
    fn = file_name.lower()
    ct = content_type.lower()
    if "jpeg" in ct or fn.endswith((".jpg", ".jpeg")):
        return "jpeg"
    if "png" in ct or fn.endswith(".png"):
        return "png"
    if "gif" in ct or fn.endswith(".gif"):
        return "gif"
    if "webp" in ct or fn.endswith(".webp"):
        return "webp"
    return None


def get_document_format(file_name: str, content_type: str) -> str | None:
    """Retorna el formato de documento para Bedrock, o None si no aplica."""
    fn = file_name.lower()
    ct = content_type.lower()
    if "pdf" in ct or fn.endswith(".pdf"):
        return "pdf"
    if fn.endswith(".docx") or "wordprocessingml" in ct:
        return "docx"
    if fn.endswith(".doc"):
        return "doc"
    if fn.endswith(".xlsx") or "spreadsheetml" in ct:
        return "xlsx"
    if fn.endswith(".xls") or "ms-excel" in ct:
        return "xls"
    # PPTX/PPT: Bedrock no los soporta como documento, se extrae con Python puro
    # Retornamos "pptx"/"ppt" solo para identificarlos — el procesamiento es local
    if fn.endswith(".pptx") or "presentationml" in ct:
        return "pptx"
    if fn.endswith(".ppt"):
        return "ppt"
    return None


# ──────────────────────────────────────────────
# Extracción pura Python (sin dependencias extra)
# ──────────────────────────────────────────────

def extract_docx_text_python(file_bytes: bytes) -> str:
    """Extrae texto de un DOCX usando zipfile + ElementTree (sin librerías externas)."""
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            if "word/document.xml" not in z.namelist():
                return ""
            with z.open("word/document.xml") as f:
                root = ET.parse(f).getroot()
            ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            parts: List[str] = []
            for para in root.iter(f"{{{ns}}}p"):
                texts = [t.text for t in para.iter(f"{{{ns}}}t") if t.text]
                if texts:
                    parts.append("".join(texts))
            return "\n".join(parts)
    except Exception as e:
        print(f"DOCX_PYTHON_EXTRACT_ERROR: {e}")
        return ""


def extract_pptx_full(file_bytes: bytes) -> str:
    """
    Extrae texto E imágenes de un PPTX.
    - Texto: zipfile + ElementTree (sin dependencias)
    - Imágenes: Bedrock visión por cada imagen soportada (jpg/png/gif/webp)
    - Máximo MAX_PPTX_IMAGES imágenes para no superar el timeout de Lambda
    """
    MAX_PPTX_IMAGES = 8
    MIN_IMG_BYTES = 2000  # ignorar imágenes decorativas muy pequeñas

    NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
    IMG_FORMAT_MAP = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "gif": "gif", "webp": "webp"}

    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            namelist = set(z.namelist())
            slide_files = sorted(
                [n for n in namelist if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                key=lambda x: int(re.search(r"\d+", x).group())
            )

            slides_content: List[str] = []
            total_images = 0

            for i, slide_path in enumerate(slide_files, start=1):
                slide_parts: List[str] = []

                # ── 1. Texto de la diapositiva ──────────────────────────────
                with z.open(slide_path) as f:
                    slide_root = ET.parse(f).getroot()
                texts = [
                    t.text for t in slide_root.iter(f"{{{NS_A}}}t")
                    if t.text and t.text.strip()
                ]
                if texts:
                    slide_parts.append("Texto: " + " ".join(texts))

                # ── 2. Imágenes de la diapositiva ───────────────────────────
                if total_images < MAX_PPTX_IMAGES:
                    rels_path = re.sub(
                        r"ppt/slides/(slide\d+\.xml)$",
                        r"ppt/slides/_rels/\1.rels",
                        slide_path
                    )
                    if rels_path in namelist:
                        with z.open(rels_path) as f:
                            rels_root = ET.parse(f).getroot()

                        for rel in rels_root:
                            if total_images >= MAX_PPTX_IMAGES:
                                break
                            rel_type = rel.get("Type", "")
                            if "image" not in rel_type:
                                continue

                            target = rel.get("Target", "")
                            # Resolver ruta relativa desde ppt/slides/
                            if target.startswith("../"):
                                media_path = "ppt/" + target[3:]
                            else:
                                media_path = f"ppt/slides/{target}"

                            if media_path not in namelist:
                                continue

                            ext = media_path.rsplit(".", 1)[-1].lower()
                            img_format = IMG_FORMAT_MAP.get(ext)
                            if not img_format:
                                # wmf, emf, svg, etc. — Bedrock no los soporta
                                continue

                            img_bytes = z.read(media_path)
                            if len(img_bytes) < MIN_IMG_BYTES:
                                continue  # icono decorativo, saltar
                            if len(img_bytes) > BEDROCK_IMG_MAX_BYTES:
                                slide_parts.append("[Imagen omitida: supera el límite de tamaño]")
                                continue

                            print(f"PPTX_IMG slide={i} format={img_format} size={len(img_bytes)}")
                            try:
                                description = extract_with_bedrock_image(img_bytes, img_format)
                                if description.strip():
                                    slide_parts.append(f"Imagen/Diagrama: {description.strip()}")
                                    total_images += 1
                            except Exception as img_err:
                                print(f"PPTX_IMG_BEDROCK_FAIL slide={i}: {img_err}")

                if slide_parts:
                    slides_content.append(f"[Diapositiva {i}]\n" + "\n".join(slide_parts))

            result = "\n\n".join(slides_content)
            print(f"PPTX_FULL_OK slides={len(slides_content)} images_processed={total_images}")
            return result

    except Exception as e:
        print(f"PPTX_FULL_ERROR: {e} — cayendo a extracción solo texto")
        # Fallback: solo texto, sin imágenes
        return _extract_pptx_text_only(file_bytes)


def _extract_pptx_text_only(file_bytes: bytes) -> str:
    """Fallback: solo texto del PPTX sin imágenes."""
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            slide_files = sorted(
                [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                key=lambda x: int(re.search(r"\d+", x).group())
            )
            ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
            slides: List[str] = []
            for i, slide_path in enumerate(slide_files, start=1):
                with z.open(slide_path) as f:
                    root = ET.parse(f).getroot()
                texts = [t.text for t in root.iter(f"{{{ns}}}t") if t.text and t.text.strip()]
                if texts:
                    slides.append(f"[Diapositiva {i}]\n" + " ".join(texts))
            return "\n\n".join(slides)
    except Exception as e:
        print(f"PPTX_TEXT_ONLY_ERROR: {e}")
        return ""


def extract_xlsx_text_python(file_bytes: bytes) -> str:
    """Extrae texto de un XLSX usando zipfile + ElementTree (sin librerías externas)."""
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
            # Strings compartidas
            shared: List[str] = []
            if "xl/sharedStrings.xml" in z.namelist():
                with z.open("xl/sharedStrings.xml") as f:
                    root = ET.parse(f).getroot()
                for si in root.iter(f"{{{ns}}}si"):
                    texts = [t.text for t in si.iter(f"{{{ns}}}t") if t.text]
                    shared.append("".join(texts))

            # Leer celdas de todas las hojas
            sheet_names = [n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml", n)]
            cell_values: List[str] = []
            for sheet_path in sheet_names[:5]:  # máx 5 hojas
                with z.open(sheet_path) as f:
                    root = ET.parse(f).getroot()
                for cell in root.iter(f"{{{ns}}}c"):
                    t_attr = cell.get("t", "")
                    v_el = cell.find(f"{{{ns}}}v")
                    if v_el is None or not v_el.text:
                        continue
                    if t_attr == "s":
                        idx = int(v_el.text)
                        if idx < len(shared):
                            cell_values.append(shared[idx])
                    else:
                        cell_values.append(v_el.text)
            return "\n".join(cell_values)
    except Exception as e:
        print(f"XLSX_PYTHON_EXTRACT_ERROR: {e}")
        return ""


# ──────────────────────────────────────────────
# Llamadas a Bedrock con reintentos
# ──────────────────────────────────────────────

def _bedrock_converse(messages: list, max_retries: int = BEDROCK_MAX_RETRIES) -> dict:
    """Llama a bedrock_runtime.converse con reintentos en throttling / errores transitorios."""
    delay = BEDROCK_RETRY_DELAY
    last_exc = None
    for attempt in range(max_retries):
        try:
            return bedrock_runtime.converse(
                modelId=PARSER_MODEL_ID,
                messages=messages,
                inferenceConfig={"maxTokens": 4096, "temperature": 0.1}
            )
        except bedrock_runtime.exceptions.ThrottlingException as e:
            print(f"BEDROCK_THROTTLE attempt={attempt + 1}: {e}")
            last_exc = e
            if attempt < max_retries - 1:
                time.sleep(delay)
                delay *= 2
        except Exception as e:
            # Errores no recuperables (validación, modelo no disponible, etc.)
            raise e
    raise last_exc


def extract_with_bedrock_document(file_bytes: bytes, doc_format: str, file_name: str) -> str:
    """Usa Bedrock Claude para extraer texto y describir contenido visual de un documento."""
    response = _bedrock_converse([
        {
            "role": "user",
            "content": [
                {
                    "document": {
                        "format": doc_format,
                        "name": sanitize_bedrock_name(file_name),
                        "source": {"bytes": file_bytes}
                    }
                },
                {"text": PROMPT_DOCUMENTO}
            ]
        }
    ])
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    return "\n".join(b.get("text", "") for b in blocks if "text" in b)


def extract_with_bedrock_image(file_bytes: bytes, img_format: str) -> str:
    """Usa Bedrock Claude para extraer texto y describir el contenido visual de una imagen."""
    response = _bedrock_converse([
        {
            "role": "user",
            "content": [
                {
                    "image": {
                        "format": img_format,
                        "source": {"bytes": file_bytes}
                    }
                },
                {"text": PROMPT_IMAGEN}
            ]
        }
    ])
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    return "\n".join(b.get("text", "") for b in blocks if "text" in b)


def extract_with_textract_fallback(bucket: str, key: str) -> str:
    """Fallback: Textract básico para archivos que exceden el límite de Bedrock."""
    resp = textract.detect_document_text(
        Document={"S3Object": {"Bucket": bucket, "Name": key}}
    )
    lines: List[str] = []
    for b in resp.get("Blocks", []):
        if b.get("BlockType") == "LINE" and b.get("Text"):
            lines.append(str(b["Text"]))
    return "\n".join(lines)


def extract_plain_text(bucket: str, key: str) -> str:
    """Lectura directa de S3 para archivos de texto plano."""
    obj = s3.get_object(Bucket=bucket, Key=key)
    raw = obj["Body"].read()
    # Quitar BOM si está presente
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")[:MAX_CHARS]
    except Exception:
        return raw.decode("latin-1", errors="ignore")[:MAX_CHARS]


def mark_status(pk: str, sk: str, status: str, extra: Dict[str, Any] | None = None):
    extra = extra or {}
    expr = "SET #st = :st, updated_at = :u"
    ean = {"#st": "status"}
    eav = {":st": status, ":u": now_ms()}
    for i, (k, v) in enumerate(extra.items(), start=1):
        nk, nv = f"#k{i}", f":v{i}"
        expr += f", {nk} = {nv}"
        ean[nk] = k
        eav[nv] = v
    table.update_item(
        Key={"pk": pk, "sk": sk},
        UpdateExpression=expr,
        ExpressionAttributeNames=ean,
        ExpressionAttributeValues=eav
    )


def process_one(pk: str, sk: str):
    got = table.get_item(Key={"pk": pk, "sk": sk})
    item = got.get("Item")
    if not item:
        print(f"ITEM_NOT_FOUND pk={pk} sk={sk}")
        return

    if str(item.get("status", "")).upper() == "READY":
        print(f"ALREADY_READY pk={pk} sk={sk}")
        return

    mark_status(pk, sk, "PROCESSING")

    bucket = item["s3_bucket"]
    key = item["s3_key"]
    content_type = str(item.get("content_type", "")).lower()
    file_name = str(item.get("file_name", "")).lower()

    print(f"PROCESSING file_name={file_name} content_type={content_type} bucket={bucket} key={key}")

    try:
        img_format = get_image_format(file_name, content_type)
        doc_format = get_document_format(file_name, content_type)

        PLAIN_TEXT_EXTENSIONS = (
            ".txt", ".md", ".csv", ".json", ".log", ".xml", ".yml", ".yaml",
            # código fuente — tratar como texto plano
            ".gs", ".js", ".ts", ".py", ".java", ".c", ".cpp", ".cs", ".go",
            ".rb", ".php", ".swift", ".kt", ".sql", ".sh", ".bat", ".r", ".m",
            ".html", ".css", ".scss", ".less", ".ini", ".cfg", ".toml", ".env",
        )
        is_plain_text = (
            not img_format and not doc_format
            and (
                content_type.startswith("text/")
                or file_name.endswith(PLAIN_TEXT_EXTENSIONS)
            )
        )

        extracted = ""

        if is_plain_text:
            # Texto plano: lectura directa, rápida y sin costo de modelo
            print("PATH: plain_text")
            extracted = extract_plain_text(bucket, key)

        elif img_format:
            # Imagen: Bedrock Claude con visión
            print(f"PATH: image format={img_format}")
            file_bytes = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
            if len(file_bytes) <= BEDROCK_IMG_MAX_BYTES:
                try:
                    extracted = extract_with_bedrock_image(file_bytes, img_format)
                except Exception as be:
                    print(f"BEDROCK_IMAGE_FAIL: {be} — usando Textract como fallback")
                    extracted = extract_with_textract_fallback(bucket, key)
            else:
                extracted = extract_with_textract_fallback(bucket, key)

        elif doc_format:
            print(f"PATH: document format={doc_format}")
            file_bytes = s3.get_object(Bucket=bucket, Key=key)["Body"].read()

            # PPTX/PPT — texto + imágenes vía Bedrock visión
            if doc_format in ("pptx", "ppt"):
                extracted = extract_pptx_full(file_bytes)
                print(f"PPTX_FULL chars={len(extracted)}")

            elif len(file_bytes) <= BEDROCK_DOC_MAX_BYTES:
                # Documento (PDF, DOCX, DOC, XLSX, XLS): intentar Bedrock primero
                try:
                    extracted = extract_with_bedrock_document(file_bytes, doc_format, file_name)
                    print(f"BEDROCK_DOC_OK chars={len(extracted)}")
                except Exception as be:
                    print(f"BEDROCK_DOC_FAIL: {be} — intentando fallback")
                    if doc_format == "docx":
                        extracted = extract_docx_text_python(file_bytes)
                        print(f"DOCX_PYTHON_FALLBACK chars={len(extracted)}")
                    elif doc_format in ("xlsx", "xls"):
                        extracted = extract_xlsx_text_python(file_bytes)
                        print(f"XLSX_PYTHON_FALLBACK chars={len(extracted)}")
                    elif doc_format == "pdf":
                        extracted = extract_with_textract_fallback(bucket, key)
                        print(f"PDF_TEXTRACT_FALLBACK chars={len(extracted)}")
                    else:
                        extracted = ""
            else:
                # Archivo demasiado grande para Bedrock
                if doc_format == "docx":
                    extracted = extract_docx_text_python(file_bytes)
                elif doc_format in ("xlsx", "xls"):
                    extracted = extract_xlsx_text_python(file_bytes)
                elif doc_format == "pdf":
                    extracted = extract_with_textract_fallback(bucket, key)
                else:
                    extracted = (
                        f"[Archivo {doc_format.upper()} demasiado grande para procesar "
                        f"({len(file_bytes) // 1024 // 1024} MB). "
                        "Sube un archivo de menor tamaño para usarlo como contexto.]"
                    )

        else:
            # Formato no reconocido: intentar leer como texto plano
            print("PATH: unknown_format — intentando como texto plano")
            try:
                extracted = extract_plain_text(bucket, key)
            except Exception:
                extracted = ""

        extracted = normalize_text(extracted)[:MAX_CHARS]
        print(f"FINAL_EXTRACTED chars={len(extracted)}")

        if not extracted:
            mark_status(pk, sk, "ERROR", {
                "error_message": "No se pudo extraer contenido del archivo. Verifica que el archivo no esté vacío o protegido.",
                "chars": 0
            })
            return

        mark_status(pk, sk, "READY", {
            "extracted_text": extracted,
            "chars": len(extracted)
        })
        print(f"MARKED_READY chars={len(extracted)}")

    except Exception as e:
        err_msg = str(e)[:1000]
        print(f"PROCESS_ERROR: {err_msg}")
        mark_status(pk, sk, "ERROR", {
            "error_message": err_msg,
            "chars": 0
        })


def lambda_handler(event, context):
    records = event.get("Records", []) if isinstance(event, dict) else []
    print(f"HANDLER records={len(records)}")
    for r in records:
        body = safe_json_loads(r.get("body", "{}"))
        pk = str(body.get("pk", "")).strip()
        sk = str(body.get("sk", "")).strip()
        if not pk or not sk:
            print(f"SKIP: pk={pk!r} sk={sk!r}")
            continue
        process_one(pk, sk)

    return {"ok": True, "processed": len(records)}
