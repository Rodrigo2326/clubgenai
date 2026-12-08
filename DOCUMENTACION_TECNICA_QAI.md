# Documentación Técnica — ClubGenAI / QAI Chatbot Studio

**Proyecto:** ClubGenAI (QAI)
**Plataforma:** AWS (Lambda, API Gateway, DynamoDB, S3, Bedrock, SQS, Textract) + EC2
**Fecha de revisión:** 2026-05-03
**Región principal:** us-east-1

---

## Tabla de Contenidos

1. [Visión General](#1-visión-general)
2. [Arquitectura del Sistema](#2-arquitectura-del-sistema)
3. [Servidor EC2 — server.js](#3-servidor-ec2--serverjs)
4. [Lambdas — Detalle por función](#4-lambdas--detalle-por-función)
5. [Frontend — Páginas HTML](#5-frontend--páginas-html)
6. [Modelos de Datos (DynamoDB)](#6-modelos-de-datos-dynamodb)
7. [Flujo de Chat WebSocket](#7-flujo-de-chat-websocket)
8. [Flujo de Adjuntos de Sesión](#8-flujo-de-adjuntos-de-sesión)
9. [Flujo de Carga de Documentos a Knowledge Base](#9-flujo-de-carga-de-documentos-a-knowledge-base)
10. [Seguridad y Control de Acceso](#10-seguridad-y-control-de-acceso)
11. [Variables de Entorno](#11-variables-de-entorno)
12. [Proceso de Deployment](#12-proceso-de-deployment)
13. [Correcciones de Bugs — 2026-04-19](#13-correcciones-de-bugs--2026-04-19-sesión-de-revisión)
14. [Sesión de revisión — 2026-04-30](#14-sesión-de-revisión--2026-04-30)
15. [Sesión de desarrollo — 2026-05-03: KB Folder Management](#15-sesión-de-desarrollo--2026-05-03-kb-folder-management)
16. [Sesión de seguridad y correcciones — 2026-09-21](#16-sesión-de-seguridad-y-correcciones--2026-09-21)
17. [Migración a Knowledge Base por bot — 2026-09-21](#17-migración-a-knowledge-base-por-bot--2026-09-21)

---

## 1. Visión General

ClubGenAI es una plataforma empresarial de chatbots con Inteligencia Artificial desplegada en AWS. Permite a organizaciones crear, configurar y publicar chatbots con las siguientes capacidades:

- **RAG (Retrieval-Augmented Generation):** Recuperación de información desde documentos cargados por administradores mediante Amazon Bedrock Knowledge Bases.
- **Gestión de bots:** CRUD completo de chatbots con parámetros de modelo configurables.
- **Sesiones persistentes:** Historial de conversaciones multi-dispositivo almacenado en DynamoDB.
- **Adjuntos por sesión:** Usuarios pueden subir archivos temporales que el sistema procesa para incluir su contenido como contexto en la conversación.
- **Panel de administración:** Dashboard para gestión de bots, usuarios, permisos y supervisión de sesiones.
- **Autenticación:** Google OAuth 2.0 con roles diferenciados (admin / user).

---

## 2. Arquitectura del Sistema

```
┌─────────────────────────────────────────────────────────────────────┐
│                         Cliente (Browser)                           │
│          login.html · py.html · sesionUsuarios.html                 │
└───────────┬─────────────────────────────────┬───────────────────────┘
            │ HTTPS / WebSocket               │ REST /api/*
            ▼                                 ▼
┌───────────────────────┐        ┌────────────────────────────────────┐
│  API Gateway WebSocket│        │  EC2 + Node.js (server.js) + PM2   │
│  (wss://...)          │        │  Puerto 3001 · Sirve archivos HTML  │
│  $connect             │        │  Google OAuth · PostgreSQL sessions │
│  $disconnect          │        │  Proxy hacia DynamoDB qai-chats     │
│  sendMessage          │        └────────────────────────────────────┘
└───────────┬───────────┘
            │ Lambda invoke
            ▼
┌───────────────────────────────────────────────────────────────────┐
│                     AWS Lambda (Python)                           │
│                                                                   │
│  qai-ws-send-message  →  qai-chat-core  (async invoke)           │
│  qai-create-bot / qai-update-bot / qai-delete-bot                │
│  qai-publish-bot / qai-list-bots / qai-list-bot-files            │
│  qai-get-upload-url / qai-ingest-docs                            │
│  qai-session-get-upload-url / qai-session-upload-complete        │
│  qai-session-process-attachment / qai-session-attachments-status │
└───────────┬──────────────────────┬────────────────────────────────┘
            │                      │
     ┌──────▼──────┐    ┌──────────▼──────────────────┐
     │  DynamoDB   │    │          S3                  │
     │ qai-bots    │    │  qai-kb-docs (KB docs)       │
     │ qai-chats   │    │  session-uploads (adjuntos)  │
     │ SESSION_    │    └──────────────────────────────┘
     │ ATTACHMENTS │              │
     └─────────────┘    ┌─────────▼──────────────────────┐
                        │ Amazon Bedrock                  │
                        │  Knowledge Base (RAG)           │
                        │  Converse API (chat)            │
                        │  Modelos: Nova Lite, Claude 4.6 │
                        └────────────────────────────────┘
                                   │
                        ┌──────────▼──────────┐
                        │ Amazon SQS + Textract│
                        │ (proceso adjuntos)  │
                        └─────────────────────┘
```

### Stack Tecnológico

| Capa | Tecnología |
|------|-----------|
| Frontend | HTML5 + CSS3 + Vanilla JS |
| Librerías JS | marked.js, DOMPurify, KaTeX |
| Fuente tipográfica | Google Fonts (Manrope) |
| Servidor web | Node.js 18+ con Express |
| Autenticación | Passport.js + Google OAuth 2.0 |
| Sesiones web | connect-pg-simple (PostgreSQL) |
| Backend serverless | Python 3.x + boto3 |
| Base de datos NoSQL | Amazon DynamoDB |
| Base de datos relacional | PostgreSQL (sesiones y usuarios en EC2) |
| Almacenamiento de archivos | Amazon S3 |
| IA / LLM | Amazon Bedrock (Converse API + Knowledge Bases) |
| Cola de mensajes | Amazon SQS |
| OCR / extracción de texto | Amazon Textract |
| Infraestructura | EC2 (Ubuntu) gestionado con PM2 |

---

## 3. Servidor EC2 — server.js

**Archivo:** `CODIGO SERVER.JS EC2.txt`
**Runtime:** Node.js + Express
**Puerto:** 3001 (configurable via `PORT`)
**Proceso manager:** PM2

### Descripción

El servidor EC2 actúa como **BFF (Backend for Frontend)**: gestiona la autenticación OAuth, las sesiones de usuario, los permisos administrativos y sirve los archivos HTML estáticos. También actúa como proxy hacia DynamoDB para las consultas de sesiones de chat.

### Dependencias principales

| Paquete | Uso |
|---------|-----|
| `express` | Framework HTTP |
| `passport` + `passport-google-oauth20` | Autenticación Google OAuth 2.0 |
| `express-session` + `connect-pg-simple` | Sesiones persistentes en PostgreSQL |
| `pg` | Cliente PostgreSQL |
| `@aws-sdk/client-dynamodb` + `@aws-sdk/lib-dynamodb` | Lectura de historial de chats |

### Variables de Entorno requeridas

| Variable | Descripción |
|----------|------------|
| `PORT` | Puerto del servidor (default: 3001) |
| `GOOGLE_CLIENT_ID` | ID de aplicación OAuth de Google |
| `GOOGLE_CLIENT_SECRET` | Secreto OAuth de Google |
| `GOOGLE_CALLBACK_URL` | URL de callback después del login |
| `SESSION_SECRET` | Secreto para firmar cookies de sesión |
| `DB_HOST` | Host de PostgreSQL |
| `DB_PORT` | Puerto PostgreSQL (default: 5432) |
| `DB_NAME` | Nombre de la base de datos (default: postgres) |
| `DB_USER` | Usuario PostgreSQL |
| `DB_PASSWORD` | Contraseña PostgreSQL |
| `ADMIN_EMAIL` | Email del administrador principal (admin@ejemplo.com) |
| `DYNAMO_REGION` | Región de AWS para DynamoDB (default: us-east-1) |
| `DYNAMO_CHATS_TABLE` | Nombre de la tabla de chats (default: qai-chats) |

### Tabla PostgreSQL: `users`

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `id` | UUID / serial | Clave primaria |
| `google_sub` | text | ID único de Google |
| `email` | text | Email del usuario |
| `name` | text | Nombre del usuario |
| `role` | text | `admin` o `user` |
| `can_create_bots` | boolean | Permiso para crear bots |
| `primary_bot_id` | text | Bot asignado al usuario |
| `created_at` | timestamp | Fecha de registro |
| `updated_at` | timestamp | Última actualización |

### Tabla PostgreSQL: `permission_audit`

Registra cada cambio de permisos de usuario para auditoría: `target_user_id`, `changed_by_user_id`, `old_role`, `new_role`, `old_can_create_bots`, `new_can_create_bots`.

### Endpoints REST del servidor

#### Autenticación

| Método | Ruta | Descripción |
|--------|------|-------------|
| `GET` | `/auth/google` | Redirige al flujo OAuth de Google |
| `GET` | `/auth/google/callback` | Callback OAuth; en éxito redirige a `/py.html` |
| `POST` | `/auth/logout` | Cierra sesión y destruye cookie |
| `GET` | `/health` | Health check del servicio |

#### Usuario autenticado

| Método | Ruta | Auth | Descripción |
|--------|------|------|-------------|
| `GET` | `/api/me` | user | Datos del usuario actual |
| `GET` | `/api/me/chat-config` | user | Configuración de chat (user + primary_bot_id) |
| `GET` | `/api/me/chat-sessions` | user | Lista sesiones propias (agrupadas por sessionId) |
| `GET` | `/api/me/chat-sessions/:sessionId/messages` | user | Mensajes de una sesión propia |

#### Administración

| Método | Ruta | Auth | Descripción |
|--------|------|------|-------------|
| `GET` | `/api/admin/users` | admin | Lista todos los usuarios |
| `PATCH` | `/api/admin/users/:id/permissions` | admin | Cambia rol y permiso `can_create_bots` |
| `PATCH` | `/api/admin/users/:id/primary-bot` | admin | Asigna bot principal a un usuario |
| `GET` | `/api/admin/chat-sessions` | admin | Lista todas las sesiones (agrupadas) |
| `GET` | `/api/admin/chat-sessions/:sessionId/messages` | admin | Mensajes de cualquier sesión |

#### Archivos estáticos

| Ruta | Archivo servido |
|------|----------------|
| `/` | `login.html` |
| `/py.html` o `/app/chat` | `py.html` |
| `/app/chat/:sessionId` | `py.html` |
| `/sesionUsuarios` | `sesionUsuarios.html` |

### Lógica de autenticación Google OAuth

1. El usuario hace click en "Continuar con Google".
2. Se redirige a Google con scopes `profile` y `email`.
3. En el callback, Passport recibe el perfil de Google.
4. Se busca el usuario en PostgreSQL por `google_sub` o `email`.
   - **Si existe:** se actualiza `google_sub`, `email`, `name`. Si es el admin principal, se fuerza `role = admin` y `can_create_bots = true`.
   - **Si no existe:** se crea con `role = user` (o `admin` si es el email principal).
5. La sesión queda almacenada en PostgreSQL con TTL de 7 días.

### Protección de rutas

- `requireAuth`: verifica `req.isAuthenticated()`. Retorna 401 si no está autenticado.
- `requireAdmin`: verifica `req.user.role === "admin"`. Retorna 403 si no es admin.
- El admin principal (`ADMIN_EMAIL`) no puede ser degradado de rol ni perder el permiso de crear bots.

---

## 4. Lambdas — Detalle por Función

### 4.1 `qai-ws-connect`

**Trigger:** API Gateway WebSocket (`$connect`)
**Descripción:** Maneja la conexión inicial WebSocket. Recibe el `connectionId` del request context y retorna 200. (Punto de extensión para guardar conexiones activas en DynamoDB.)

---

### 4.2 `qai-ws-disconnect`

**Trigger:** API Gateway WebSocket (`$disconnect`)
**Descripción:** Maneja la desconexión WebSocket. Retorna 200. (Punto de extensión para limpiar registros de conexión en DynamoDB.)

---

### 4.3 `qai-ws-send-message`

**Trigger:** API Gateway WebSocket (`sendMessage` route)
**Descripción:** Orquestador principal del flujo de chat. Recibe el mensaje del usuario, carga el contexto de adjuntos de sesión desde DynamoDB, y delega la ejecución a `qai-chat-core` de forma **asíncrona** (InvocationType `Event`) para evitar el timeout de 29 s de API Gateway WebSocket.

**Variables de entorno:**

| Variable | Descripción |
|----------|------------|
| `CHATS_TABLE` | Tabla DynamoDB de chats |
| `SESSION_ATTACHMENTS_TABLE` | Tabla de adjuntos de sesión |
| `SESSION_ATTACHMENTS_MAX` | Máximo de adjuntos incluidos (default: 4) |
| `SESSION_ATTACHMENT_MAX_CHARS` | Máximo de caracteres de adjuntos (default: 16000) |
| `CHAT_CORE_FUNCTION_NAME` | Nombre de la Lambda qai-chat-core |

**Payload enviado a qai-chat-core:**

```json
{
  "botId": "...",
  "sessionId": "...",
  "message": "...",
  "attachmentContext": "...",
  "modelId": "us.amazon.nova-lite-v1:0",
  "temperature": 0.2,
  "topP": 0.9,
  "topK": 20,
  "maxTokens": 1800,
  "systemPrompt": "...",
  "strictKb": false,
  "userId": "...",
  "userEmail": "...",
  "userName": "...",
  "connectionId": "...",
  "domainName": "...",
  "stage": "..."
}
```

**Lógica de contexto de adjuntos:**
- Consulta `SESSION_ATTACHMENTS_TABLE` con `pk = USER#{userId}` y `sk begins_with SESSION#{sessionId}#FILE#`.
- Solo incluye archivos en estado `READY`.
- Trunca al máximo de caracteres configurado.
- Prioriza adjuntos del backend sobre los del frontend.

---

### 4.4 `qai-chat-core`

**Trigger:** Invocación directa desde `qai-ws-send-message` (asíncrona)
**Descripción:** Motor principal de conversación con IA. Implementa clasificación de intención, recuperación RAG y generación de respuesta con Bedrock Converse API. También envía la respuesta directamente al cliente vía API Gateway Management API.

**Variables de entorno:**

| Variable | Descripción |
|----------|------------|
| `KNOWLEDGE_BASE_ID` | ID de la Knowledge Base en Bedrock |
| `DOCS_BUCKET` | Bucket S3 con documentos del KB |
| `INTENT_MODEL_ID` | Modelo para clasificar intención (default: Nova Lite) |
| `CHATS_TABLE` | Tabla de historial de chats |
| `CHATS_SESSION_INDEX` | Índice GSI por sessionId (default: sessionId-createdAt-index) |
| `CHAT_HISTORY_TURNS` | Turnos de historial incluidos (default: 6) |
| `MODEL_ID_MAP_JSON` | JSON de mapeo dinámico de modelos |

**Flujo interno:**

```
1. Parsear evento → extraer parámetros
2. Resolver modelId (mediante MODEL_ID_MAP_JSON si aplica)
3. Cargar historial reciente de DynamoDB (últimos N turnos por sessionId)
4. Clasificar intención del mensaje:
   - Si hay adjunto → forzar KNOWLEDGE_QUERY
   - Si no → llamar a Bedrock con modelo clasificador
5. Según intención y configuración:
   a. SMALLTALK        → Converse directo → guardar → enviar WS
   b. No strictKb      → Converse directo con adjunto si hay → guardar → enviar WS
   c. strictKb + KB    → retrieve KB con filtro botId → Converse con contexto → guardar → enviar WS
6. Casos borde:
   - KB sin resultados + adjunto → responder solo con adjunto
   - KB sin resultados + docs existentes → "Eso no está en su base de conocimiento"
   - KB sin resultados + sin docs → Converse directo
```

**Clasificación de intención:**
- Modelo: `us.amazon.nova-lite-v1:0` (configurable)
- Prompt: clasifica en `SMALLTALK` o `KNOWLEDGE_QUERY`
- Umbral de confianza mínima: 0.60 (por debajo → KNOWLEDGE_QUERY)
- Respuesta esperada: `{"intent":"KNOWLEDGE_QUERY","confidence":0.95}`

**Recuperación RAG:**
- Bedrock `agent_runtime.retrieve()`
- `numberOfResults`: 5
- Filtro por `botId` en metadata de vectores → evita cross-bot leakage

**Fuentes de respuesta (`source`):**

| Valor | Significado |
|-------|------------|
| `smalltalk` | Respuesta de conversación social sin KB |
| `model` | Respuesta directa del modelo sin KB |
| `model_with_attachment` | Respuesta del modelo con contexto de adjunto |
| `kb` | Respuesta con chunks de Knowledge Base |
| `kb_with_attachment` | KB + adjunto de sesión |
| `session_attachment` | Solo adjunto, sin KB |
| `kb_no_match` | KB sin resultados pero hay docs registrados |
| `model_no_docs` | Modelo directo porque no hay docs en el bot |

**Parámetros de modelo soportados:**
- `temperature` (default: 0.2)
- `topP` (default: 0.9)
- `topK` (solo para Cohere y Anthropic Claude 3, no Claude Sonnet 4.6)
- `maxTokens` (rango: 200–8000, default: 3500)

**Modelos soportados:**
- `us.amazon.nova-lite-v1:0` (default)
- `claude-sonnet-4-6` (sin topK, sin topP simultáneo con temperature)
- Cohere (con topK)
- Otros modelos Amazon Nova

---

### 4.5 `qai-create-bot`

**Trigger:** API Gateway REST (POST)
**Descripción:** Crea un nuevo bot en DynamoDB con UUID generado.

**Request body:**
```json
{
  "name": "Mi Bot",
  "modelId": "us.amazon.nova-lite-v1:0",
  "temperature": 0.4,
  "topP": 0.9,
  "topK": 20,
  "systemPrompt": "Eres un asistente util.",
  "status": "draft"
}
```

**Respuesta:** El ítem completo con `botId` generado y timestamps.

**Validación:** `name` es obligatorio.

---

### 4.6 `qai-update-bot`

**Trigger:** API Gateway REST (PATCH/PUT `/{botId}`)
**Descripción:** Actualiza los campos de un bot existente: `name`, `modelId`, `temperature`, `topP`, `topK`, `systemPrompt`.

**Path parameter:** `botId`

---

### 4.7 `qai-delete-bot`

**Trigger:** API Gateway REST (DELETE `/{botId}`)
**Descripción:** Elimina un bot de forma completa y ordenada. Realiza 5 pasos en secuencia:

1. Marca el bot como `deleting` en DynamoDB.
2. Elimina todos los objetos S3 bajo el prefijo `bots/{botId}/docs/` (paginado).
3. Inicia un `start_ingestion_job` en Bedrock para re-sincronizar la Knowledge Base y eliminar embeddings.
4. Elimina todos los chats asociados al bot (scan + delete por `chatId`).
5. Elimina el ítem del bot en `qai-bots`.

**Respuesta:**
```json
{
  "ok": true,
  "botId": "...",
  "deletedS3Objects": 5,
  "deletedChats": 42,
  "ingestionJobId": "..."
}
```

---

### 4.8 `qai-publish-bot`

**Trigger:** API Gateway REST (POST `/{botId}/publish`)
**Descripción:** Cambia el campo `status` del bot a `"published"` en DynamoDB.

---

### 4.9 `qai-list-bots`

**Trigger:** API Gateway REST (GET)
**Descripción:** Retorna todos los bots mediante un `scan` completo de la tabla `BOTS_TABLE`. Convierte tipos `Decimal` de DynamoDB a `float`/`int` nativos de JSON.

**Respuesta:** `{"items": [...]}`

---

### 4.10 `qai-get-upload-url`

**Trigger:** API Gateway REST (POST `/{botId}/upload-url`)
**Descripción:** Genera URLs pre-firmadas de S3 para subir un documento a la Knowledge Base del bot.

**Request body:**
```json
{
  "fileName": "documento.pdf",
  "contentType": "application/pdf"
}
```

**Lógica de keys S3:**
- Documento: `bots/{botId}/docs/{timestamp}-{fileName}`
- Metadata: `bots/{botId}/docs/{timestamp}-{fileName}.metadata.json`

El archivo de metadata contiene `{"botId": "..."}` y permite filtrar en RAG por bot.

**Respuesta:**
```json
{
  "bucket": "qai-kb-docs",
  "key": "bots/.../docs/...",
  "uploadUrl": "https://...",
  "metadataKey": "bots/.../docs/....metadata.json",
  "metadataUploadUrl": "https://..."
}
```

**TTL de URL:** 900 segundos (configurable via `UPLOAD_URL_TTL`).

---

### 4.11 `qai-ingest-docs`

**Trigger:** API Gateway REST (POST)
**Descripción:** Lanza manualmente un job de ingestión en Bedrock para sincronizar la Knowledge Base con los documentos en S3.

**Respuesta:**
```json
{
  "knowledgeBaseId": "...",
  "dataSourceId": "...",
  "ingestionJobId": "...",
  "status": "STARTING"
}
```

---

### 4.12 `qai-list-bot-files`

**Trigger:** API Gateway REST (GET `/{botId}/files`)
**Descripción:** Lista los archivos cargados en S3 para un bot específico, excluyendo los archivos `.metadata.json`.

**Respuesta:**
```json
{
  "items": [
    {"key": "bots/.../docs/...", "size": 12345, "lastModified": "2026-04-10T..."}
  ],
  "count": 1
}
```

---

### 4.13 `qai-session-get-upload-url`

**Trigger:** API Gateway REST (POST)
**Descripción:** Inicia el proceso de subida de un adjunto de sesión. Crea el ítem en DynamoDB con estado `PENDING` y retorna una URL pre-firmada de S3.

**Request body:**
```json
{
  "userId": "...",
  "userEmail": "usuario@example.com",
  "sessionId": "...",
  "fileName": "archivo.pdf",
  "contentType": "application/pdf",
  "size": 204800
}
```

**Límite de tamaño:** 20 MB.
**TTL del ítem DynamoDB:** 7 días (configurable via `TTL_DAYS`).
**Key S3:** `session-uploads/{userId}/{sessionId}/{fileId}-{fileName}`
**Key DynamoDB:** `pk = USER#{userId}`, `sk = SESSION#{sessionId}#FILE#{fileId}`

**Estados del adjunto:** `PENDING` → `UPLOADED` → `PROCESSING` → `READY` / `ERROR`

---

### 4.14 `qai-session-upload-complete`

**Trigger:** API Gateway REST (POST)
**Descripción:** El cliente llama a este endpoint después de subir el archivo a S3. Actualiza el estado en DynamoDB a `UPLOADED` y encola un mensaje en SQS para procesamiento asíncrono.

**Request body:**
```json
{
  "userId": "...",
  "sessionId": "...",
  "fileId": "..."
}
```

**Mensaje SQS enviado:**
```json
{
  "pk": "USER#...",
  "sk": "SESSION#...#FILE#...",
  "userId": "...",
  "sessionId": "...",
  "fileId": "...",
  "s3Bucket": "...",
  "s3Key": "...",
  "contentType": "application/pdf"
}
```

---

### 4.15 `qai-session-process-attachment`

**Trigger:** SQS (queue `SESSION_ATTACHMENTS_QUEUE_URL`)
**Descripción:** Procesa cada archivo subido por un usuario. Extrae el texto según el tipo de archivo y lo guarda en DynamoDB para que esté disponible como contexto en el chat.

**Tipos de archivo soportados (versión actual — 2026-04-30):**

| Tipo | Extensiones | Método |
|------|------------|--------|
| Texto plano | `.txt` `.md` `.csv` `.json` `.log` `.xml` `.yml` `.yaml` | Lectura directa S3 |
| Código fuente | `.gs` `.js` `.ts` `.py` `.java` `.sql` `.sh` `.bat` y más | Lectura directa S3 |
| Word | `.docx` `.doc` | Bedrock Claude (document block) + fallback Python puro |
| Excel | `.xlsx` `.xls` | Bedrock Claude + fallback Python puro (`zipfile` + XML) |
| PDF | `.pdf` | Bedrock Claude (document block) + fallback Textract |
| PowerPoint | `.pptx` `.ppt` | Python puro (texto por diapositiva) + Bedrock visión (imágenes, máx 8) |
| Imágenes | `.jpg` `.png` `.gif` `.webp` | Bedrock Claude visión |
| Formato desconocido | cualquier otro | Intento de lectura como texto plano |

**Límite de texto extraído:** 18000 caracteres (configurable via `EXTRACT_MAX_CHARS`).
**Normalización:** elimina BOM, retornos de carro y colapsa espacios múltiples.
**En caso de error:** marca el estado como `ERROR` con `error_message` descriptivo.
**Retry Bedrock:** hasta 3 reintentos con backoff exponencial ante `ThrottlingException`.
**Logging CloudWatch:** `print()` en cada paso del procesamiento para diagnóstico.

---

### 4.16 `qai-session-attachments-status`

**Trigger:** API Gateway REST (GET/POST)
**Descripción:** Consulta el estado de todos los adjuntos de una sesión de usuario. Retorna contadores por cada estado.

**Request:**
```json
{
  "userId": "...",
  "sessionId": "..."
}
```

**Respuesta:**
```json
{
  "ok": true,
  "userId": "...",
  "sessionId": "...",
  "total": 3,
  "pending": 0,
  "uploaded": 0,
  "processing": 1,
  "ready": 2,
  "error": 0
}
```

---

### 4.17 `qai-lambdadummy`

**Descripción:** Lambda de prueba/placeholder. No tiene lógica funcional.

---

## 5. Frontend — Páginas HTML

### 5.1 `login.html`

**Ruta:** `/` (raíz del servidor)
**Acceso:** Público

**Función:** Página de autenticación de la plataforma. Muestra la identidad de marca "SCL Consultores" con un diseño glassmorphic oscuro y el botón "Continuar con Google" que inicia el flujo OAuth.

**Características visuales:**
- Fondo gradiente azul oscuro con efecto de malla punteada
- Tarjeta central con backdrop-filter (blur)
- 3 tarjetas de features: Bots empresariales (RAG + Bedrock), Control de acceso, Escalable en AWS
- Botón Google OAuth con ícono SVG multicolor
- Manejo de errores: si la URL tiene `?error=google_auth`, muestra un banner de error

**Colores principales:** `#07112a` (fondo), `#4f6dff` (brand), `#7f67ff` (brand-2)
**Fuente:** Manrope (Google Fonts)

---

### 5.2 `py.html`

**Ruta:** `/py.html`, `/app/chat`, `/app/chat/:sessionId`
**Acceso:** Requiere autenticación

**Función:** Aplicación principal. Muestra diferente UI según el rol del usuario:
- **Admin:** Dashboard completo con gestión de bots, carga de documentos, gestión de usuarios y configuración avanzada.
- **User:** Interfaz de chat con el bot asignado como `primary_bot_id`.

**Características:**
- Tema claro/oscuro con `data-theme="dark"` en el body
- Sidebar admin con navegación por secciones (bots, usuarios, sesiones, etc.)
- Panel de chat WebSocket en tiempo real
- Soporte de adjuntos de sesión (arrastrar y soltar, selección de archivo)
- Renderizado de Markdown con marked.js + sanitización con DOMPurify
- Fórmulas matemáticas con KaTeX
- Historial de sesiones persistente con navegación
- Indicador de estado online/offline de conexión WebSocket

**Librerías externas:**
- marked.js (Markdown)
- DOMPurify 3.1.6 (sanitización HTML)
- KaTeX 0.16.11 (LaTeX / fórmulas)
- Google Fonts (Manrope 400/600/700/800)

**Layout Admin:**
- Grid `230px sidebar + 1fr main`
- Topbar con búsqueda y acciones
- Secciones: lista de bots, formulario de creación/edición, archivos cargados, gestión de usuarios

**Layout User (chat lock):**
- `body.user-chat-lock` con `overflow: hidden`
- Pantalla completa de chat sin acceso al dashboard

---

### 5.3 `sesionUsuarios.html`

**Ruta:** `/sesionUsuarios`
**Acceso:** Solo admin (verificado en JS: redirige a `/py.html` si no es admin)

**Función:** Panel de supervisión de sesiones de usuarios. Permite a administradores visualizar todas las conversaciones, filtrar por usuario o bot, y revisar el historial de mensajes.

**Funcionalidades:**
- Carga perfil de usuario via `/api/me` (redirige si no es admin)
- Lista de sesiones via `/api/admin/chat-sessions` agrupadas por usuario y sessionId
- Filtros: por nombre/email de usuario, por nombre/ID de bot, opción de ocultar "desconocido"
- Vista de detalle: mensajes de la sesión seleccionada con user message y assistant message
- Muestra fuentes de respuesta (`assistantSources`)
- Botón de recarga manual

**APIs consumidas:**
- `GET /api/me` — verificación de rol
- `GET /api/admin/chat-sessions` — lista de sesiones
- `GET /api/admin/chat-sessions/:sessionId/messages?userEmail=...` — detalle de sesión
- `GET https://[api-gw-id].execute-api.us-east-1.amazonaws.com/dev/bots` — nombres de bots

**Seguridad:** `escapeHtml()` en todos los valores renderizados al DOM.

---

## 6. Modelos de Datos (DynamoDB)

### Tabla `qai-bots`

| Atributo | Tipo | Descripción |
|----------|------|-------------|
| `botId` | String (PK) | UUID del bot |
| `name` | String | Nombre del bot |
| `modelId` | String | ID del modelo Bedrock |
| `temperature` | Decimal | Temperatura de generación |
| `topP` | Decimal | Top-P sampling |
| `topK` | Number | Top-K sampling |
| `systemPrompt` | String | Prompt del sistema |
| `status` | String | `draft`, `published`, `deleting` |
| `createdAt` | Number | Timestamp ms |
| `updatedAt` | Number | Timestamp ms |

---

### Tabla `qai-chats`

| Atributo | Tipo | Descripción |
|----------|------|-------------|
| `chatId` | String (PK) | UUID del mensaje |
| `sessionId` | String (GSI PK) | ID de sesión de conversación |
| `createdAt` | Number (GSI SK) | Timestamp ms |
| `botId` | String | Bot que respondió |
| `userMessage` | String | Mensaje del usuario |
| `assistantMessage` | String | Respuesta del asistente |
| `assistantSources` | List | Documentos fuente del KB |
| `source` | String | Origen de la respuesta (kb, smalltalk, etc.) |
| `modelId` | String | Modelo usado |
| `temperature` | Decimal | Temperatura usada |
| `topP` | Decimal | TopP usado |
| `topK` | Number | TopK usado |
| `maxTokens` | Number | Max tokens usados |
| `strictKb` | Boolean | Si se forzó uso de KB |
| `userId` | String | ID del usuario |
| `userEmail` | String | Email del usuario |
| `userName` | String | Nombre del usuario |
| `userSessionKey` | String | `{email}#{sessionId}` |

**Índice GSI:** `sessionId-createdAt-index` — permite cargar el historial de una sesión ordenado cronológicamente.

---

### Tabla `SESSION_ATTACHMENTS_TABLE`

| Atributo | Tipo | Descripción |
|----------|------|-------------|
| `pk` | String (PK) | `USER#{userId}` |
| `sk` | String (SK) | `SESSION#{sessionId}#FILE#{fileId}` |
| `file_id` | String | UUID del archivo |
| `session_id` | String | ID de la sesión |
| `user_id` | String | ID del usuario |
| `user_email` | String | Email del usuario |
| `file_name` | String | Nombre sanitizado del archivo |
| `content_type` | String | MIME type |
| `size` | Number | Tamaño en bytes |
| `s3_bucket` | String | Bucket S3 donde está el archivo |
| `s3_key` | String | Key del objeto en S3 |
| `status` | String | `PENDING` / `UPLOADED` / `PROCESSING` / `READY` / `ERROR` |
| `extracted_text` | String | Texto extraído del archivo (solo si READY) |
| `chars` | Number | Cantidad de caracteres extraídos |
| `error_message` | String | Mensaje de error (solo si ERROR) |
| `created_at` | Number | Timestamp ms |
| `updated_at` | Number | Timestamp ms |
| `ttl_qai` | Number | Epoch Unix para TTL automático de DynamoDB |

---

## 7. Flujo de Chat WebSocket

```
Cliente                       API Gateway WS         Lambda                     Bedrock / DynamoDB
  │                               │                     │                              │
  ├──── wss:// CONNECT ──────────►│                     │                              │
  │◄─── 200 OK ───────────────────┤ qai-ws-connect      │                              │
  │                               │                     │                              │
  ├──── sendMessage ─────────────►│                     │                              │
  │  {botId, sessionId,           │────── invoke ──────►│ qai-ws-send-message          │
  │   message, userId, ...}       │                     │  1. Carga adjuntos de sesión │
  │◄─── 200 OK (inmediato) ───────┤                     │  2. Arma payload completo    │
  │                               │                     │  3. Invoca chat-core (Event) │
  │                               │                     │◄─────────────────────────────│
  │                               │                     │ qai-chat-core                │
  │                               │                     │  1. Carga historial DynamoDB │
  │                               │                     │  2. Clasifica intención      │
  │                               │                     │  3. Retrieve KB (si aplica)  │
  │                               │                     │  4. Converse API Bedrock     │
  │                               │                     │  5. Guarda chat en DynamoDB  │
  │                               │                     │  6. PostToConnection WS ─────┤
  │◄─── {type:"assistant",        │◄────────────────────┤                              │
  │      answer, source, sources} │ API GW Management   │                              │
```

---

## 8. Flujo de Adjuntos de Sesión

```
Cliente                     Lambda                    S3              SQS           DynamoDB
  │                            │                       │               │                │
  ├── POST session-upload-url ─►│ qai-session-          │               │                │
  │   {userId, sessionId,      │ get-upload-url        │               │                │
  │    fileName, size}         │  → crea item PENDING ──────────────────────────────────►│
  │◄── {uploadUrl, fileId} ────┤  → genera presigned URL►              │                │
  │                            │                       │               │                │
  ├── PUT {archivo} ──────────────────────────────────►│               │                │
  │◄── 200 OK (S3) ───────────────────────────────────┤               │                │
  │                            │                       │               │                │
  ├── POST upload-complete ────►│ qai-session-          │               │                │
  │   {userId, sessionId,      │ upload-complete        │               │                │
  │    fileId}                 │  → update UPLOADED ────────────────────────────────────►│
  │◄── {ok, status:"UPLOADED"} │  → send SQS ──────────────────────────►│               │
  │                            │                       │               │                │
  │ (polling attachments-status)│                      │               │                │
  │                            │                      │     SQS trigger│                │
  │                            │◄────────────────────────────────────────               │
  │                            │ qai-session-process-attachment        │                │
  │                            │  → get_object S3 ────►│               │                │
  │                            │  → Textract/directo   │               │                │
  │                            │  → update READY ────────────────────────────────────►│
  │                            │                       │               │                │
  ├── POST attachments-status ─►│ qai-session-attachments-status        │                │
  │◄── {ready:1, total:1, ...} │  → query DynamoDB ──────────────────────────────────►│
```

---

## 9. Flujo de Carga de Documentos a Knowledge Base

```
Admin (py.html)               API Gateway REST        Lambda                  S3 / Bedrock
  │                               │                      │                        │
  ├── POST /bots/{id}/upload-url ─►│                      │                        │
  │   {fileName, contentType}     │──────────────────────►│ qai-get-upload-url     │
  │◄── {uploadUrl, metadataUploadUrl}──────────────────────┤  → presigned URLs ────►│
  │                               │                      │                        │
  ├── PUT documento ────────────────────────────────────────────────────────────►│
  ├── PUT metadata.json ──────────────────────────────────────────────────────►│
  │   {"botId": "..."}            │                      │                        │
  │                               │                      │                        │
  ├── POST /bots/ingest ──────────►│                      │                        │
  │                               │──────────────────────►│ qai-ingest-docs        │
  │◄── {ingestionJobId, status}───┤                      │  → start_ingestion_job─►│
  │                               │                      │    (Bedrock vectoriza   │
  │                               │                      │     el documento con    │
  │                               │                      │     metadata botId)     │
```

---

## 10. Seguridad y Control de Acceso

### Autenticación
- **Google OAuth 2.0** como único método de autenticación.
- Sesiones firmadas con `SESSION_SECRET` y almacenadas en PostgreSQL.
- Cookie: `httpOnly: true`, `secure: true`, `sameSite: lax`, TTL 7 días.

### Roles

| Rol | Capacidades |
|-----|-------------|
| `admin` | Dashboard completo, gestión de bots, gestión de usuarios, supervisión de sesiones |
| `user` | Solo acceso a chat con el bot asignado (`primary_bot_id`) |

### Protección del Admin Principal
- El email definido en `ADMIN_EMAIL` nunca puede ser degradado a `user`.
- No puede perder el permiso `can_create_bots`.
- Esta protección se aplica en el endpoint `/api/admin/users/:id/permissions`.

### CORS
- Origen permitido en lambdas de adjuntos: `https://clubgenai.com` (fijo).
- Las lambdas de bots/chat no requieren CORS porque son llamadas desde el servidor EC2 o via WebSocket.

### Aislamiento de Knowledge Base
- Cada documento cargado incluye un archivo `.metadata.json` con `{"botId": "..."}`.
- Las consultas de recuperación RAG aplican un filtro `equals: {key: "botId", value: botId}`.
- Esto garantiza que usuarios de un bot no accedan al conocimiento de otro bot.

### Auditoría
- Tabla `permission_audit` en PostgreSQL registra cada cambio de permisos con el usuario responsable.

### Sanitización de inputs
- `sesionUsuarios.html` usa `escapeHtml()` en todos los valores del DOM para prevenir XSS.
- `qai-session-get-upload-url` sanitiza el nombre de archivo con regex `[^A-Za-z0-9._-]+` → `_`.

---

## 11. Variables de Entorno

### Server.js (EC2)

| Variable | Requerida | Default | Descripción |
|----------|-----------|---------|-------------|
| `PORT` | No | 3001 | Puerto del servidor |
| `GOOGLE_CLIENT_ID` | Sí | — | OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | Sí | — | OAuth client secret |
| `GOOGLE_CALLBACK_URL` | Sí | — | URL de callback OAuth |
| `SESSION_SECRET` | Sí | `change_me` | Secreto de sesión |
| `DB_HOST` | Sí | — | Host PostgreSQL |
| `DB_PORT` | No | 5432 | Puerto PostgreSQL |
| `DB_NAME` | No | postgres | Base de datos |
| `DB_USER` | Sí | — | Usuario PostgreSQL |
| `DB_PASSWORD` | Sí | — | Contraseña PostgreSQL |
| `ADMIN_EMAIL` | No | admin@ejemplo.com | Email del admin principal |
| `DYNAMO_REGION` | No | us-east-1 | Región AWS |
| `DYNAMO_CHATS_TABLE` | No | qai-chats | Tabla de chats |

### Lambdas (resumen consolidado)

| Variable | Lambdas que la usan | Descripción |
|----------|-------------------|-------------|
| `BOTS_TABLE` | create, update, delete, publish, list | Tabla de bots |
| `CHATS_TABLE` | ws-send-message, chat-core, delete-bot | Tabla de chats |
| `KNOWLEDGE_BASE_ID` | chat-core, ingest-docs, delete-bot | ID Knowledge Base Bedrock |
| `DATA_SOURCE_ID` | ingest-docs, delete-bot | ID Data Source Bedrock |
| `DOCS_BUCKET` | get-upload-url, list-bot-files, chat-core, delete-bot | Bucket S3 documentos KB |
| `SESSION_ATTACHMENTS_TABLE` | ws-send-message, session-* | Tabla de adjuntos |
| `SESSION_UPLOADS_BUCKET` | session-get-upload-url, session-process | Bucket S3 adjuntos |
| `SESSION_ATTACHMENTS_QUEUE_URL` | session-upload-complete | URL de cola SQS |
| `CHAT_CORE_FUNCTION_NAME` | ws-send-message | Nombre de Lambda chat-core |
| `INTENT_MODEL_ID` | chat-core | Modelo clasificador de intención |
| `MODEL_ID_MAP_JSON` | chat-core | Mapeo dinámico de IDs de modelo |
| `CHAT_HISTORY_TURNS` | chat-core | Turnos de historial (default: 6) |
| `CHATS_SESSION_INDEX` | chat-core | GSI de chats por sesión |
| `UPLOAD_URL_TTL` | get-upload-url | TTL URL pre-firmada docs (default: 900s) |
| `UPLOAD_URL_EXP_SEC` | session-get-upload-url | TTL URL pre-firmada adjuntos (default: 900s) |
| `TTL_DAYS` | session-get-upload-url | Días antes de expirar adjunto en DynamoDB (default: 7) |
| `EXTRACT_MAX_CHARS` | session-process-attachment | Máx caracteres de texto extraído (default: 18000) |
| `SESSION_ATTACHMENTS_MAX` | ws-send-message | Máx adjuntos por contexto (default: 4) |
| `SESSION_ATTACHMENT_MAX_CHARS` | ws-send-message | Máx chars en contexto adjunto (default: 16000) |
| `ALLOWED_ORIGIN` | session-upload-complete, attachments-status | CORS origin |

---

## 12. Proceso de Deployment

### Frontend (archivos HTML al EC2)

```bash
# 1. Subir archivo al EC2
scp -i clubgenai-key.pem py.html ubuntu@<IP_PUBLICA_EC2>:/tmp/

# 2. Mover al directorio de la aplicación
ssh -i clubgenai-key.pem ubuntu@<IP_PUBLICA_EC2>
sudo mv /tmp/py.html /var/www/clubgenai/public/

# 3. Reiniciar el proceso PM2
pm2 restart clubgenai --update-env && pm2 save
```

### Backend (Lambdas Python)

Las funciones Lambda se actualizan directamente en AWS Console o via CLI:
```bash
# Via AWS CLI (ejemplo)
cd lambdas_qai/qai-chat-core
zip -r function.zip lambda_function.py
aws lambda update-function-code \
  --function-name qai-chat-core \
  --zip-file fileb://function.zip
```

### Servidor Node.js (server.js)

```bash
# Subir el archivo
scp -i clubgenai-key.pem server.js ubuntu@<IP_PUBLICA_EC2>:/tmp/
ssh -i clubgenai-key.pem ubuntu@<IP_PUBLICA_EC2>
sudo mv /tmp/server.js /var/www/clubgenai/server.js
pm2 restart clubgenai --update-env && pm2 save
```

---

*Documentación generada el 2026-04-16 a partir del análisis del código fuente del proyecto ClubGenAI / QAI.*

---

## 13. Historial de Cambios

### 2026-04-18 — Mejora de parsing de documentos en Knowledge Base

#### Problema detectado

El Data Source original de la Knowledge Base usaba el **parser por defecto de Bedrock**, que solo extrae texto plano e **ignora completamente el contenido visual** (imágenes, diagramas de flujo, organigramas, tablas formateadas como imagen) embebido en los archivos PDF y Word. Esto causaba que el bot no respondiera correctamente preguntas sobre información contenida en elementos visuales de los documentos.

#### Solución aplicada

Se eliminó el Data Source original y se creó uno nuevo con **Foundation Model as a parser**, configurado con **Claude Sonnet 4.5 (US Cross-region)** como modelo de parsing.

**Configuración del nuevo Data Source:**

| Parámetro | Valor |
|-----------|-------|
| Data Source ID | `ZE5NGSHOWQ` |
| Nombre | `knowledge-base-quick-start-qai-kb-docs` |
| Tipo | Amazon S3 |
| S3 URI | `s3://qai-kb-docs` |
| Parsing strategy | Foundation Model — `US Anthropic Claude Sonnet 4.5 v1` |
| Chunking strategy | Fixed-size |
| Max tokens por chunk | 1024 |
| Overlap entre chunks | 20% |
| Embedding model | Amazon Titan Text Embeddings v2 (1024 dimensiones) |

**Capacidades del nuevo parser:**

- Extrae texto de PDFs e imágenes
- Genera descripciones de imágenes, diagramas, flowcharts y gráficos embebidos en documentos
- Procesa documentos visualmente ricos (PDFs con layouts complejos, Word con imágenes)
- Output: texto extraído + descripción de cada elemento visual

#### Por qué Fixed-size 1024 tokens con 20% overlap

- El modelo de embeddings (Titan Text v2) soporta hasta 8192 tokens → sin truncamiento
- Chunks de 1024 tokens capturan suficiente contexto para documentos técnicos
- 20% de overlap (~200 tokens) evita perder contexto entre chunks adyacentes
- Chunks de 300 tokens (Default) eran demasiado pequeños para documentos con diagramas explicados en párrafos largos

#### Modelos descartados durante la configuración

| Modelo | Razón de descarte |
|--------|------------------|
| Claude Sonnet 4.6 | No soportado como parser de KB en AWS |
| Claude 3.7 Sonnet | Marcado como Legacy — sin uso activo en la cuenta |
| Claude 3.5 Sonnet v2 | No disponible en el selector de la cuenta |

#### Variables de entorno actualizadas

Las siguientes Lambdas tuvieron su variable `DATA_SOURCE_ID` actualizada al nuevo Data Source:

- `qai-ingest-docs`
- `qai-delete-bot`

#### Resultado

Tras re-sincronizar (Sync) el Data Source con los 30+ archivos existentes, el bot comenzó a responder correctamente preguntas sobre contenido visual (imágenes, diagramas, flowcharts) que antes ignoraba.

---

### 2026-04-19 — Mejora de procesamiento de adjuntos de sesión (`qai-session-process-attachment`)

#### Problema detectado

La Lambda usaba `textract.detect_document_text` (modo básico de OCR) para todos los archivos, lo que causaba:
- Imágenes con diagramas, flowcharts y tablas visuales no eran descritas correctamente
- Archivos `.docx` no eran procesados en absoluto (devolvían texto vacío)
- Tablas y layouts complejos en PDFs se perdían

#### Solución aplicada

Se reemplazó Textract como método principal por **Bedrock Claude con visión** (Converse API), usando el modelo configurado en la variable `PARSER_MODEL_ID`.

**Lógica de extracción por tipo de archivo:**

| Tipo | Método | Límite |
|------|--------|--------|
| `.txt`, `.csv`, `.json`, `.md`, etc. | Lectura directa S3 (sin cambio) | — |
| Imágenes (`.jpg`, `.png`, `.gif`, `.webp`) ≤ 3.75 MB | **Bedrock Claude** — image block | Extrae texto + describe diagramas/flowcharts |
| Imágenes > 3.75 MB | Textract fallback | Solo texto OCR |
| `.pdf`, `.docx`, `.doc`, `.xlsx`, `.xls` ≤ 4.5 MB | **Bedrock Claude** — document block | Extrae texto + tablas + describe imágenes internas |
| `.pdf` > 4.5 MB | Textract fallback | Solo texto OCR |
| `.docx/.xlsx` > 4.5 MB | Mensaje informativo | No procesa |

**Prompt usado para Claude:**
- Documentos: extrae todo el texto, transcribe tablas fila por fila, describe diagramas y flowcharts con sus conexiones y relaciones
- Imágenes: extrae texto visible, describe diagramas/tablas/gráficos en detalle

**Sanitización de nombre de archivo para Bedrock:**
- Bedrock rechaza nombres con guiones bajos `_` y otros caracteres especiales
- Se agregó función `sanitize_bedrock_name()` que reemplaza `_` por `-` y elimina caracteres no permitidos antes de enviar a la API

**Nueva variable de entorno requerida:**

| Variable | Valor recomendado | Descripción |
|----------|------------------|-------------|
| `PARSER_MODEL_ID` | `us.anthropic.claude-haiku-4-5-20251001-v1:0` | Modelo Claude para parsing de adjuntos |

**Configuración de Lambda actualizada:**
- Timeout: 2 minutos (era 3–30 segundos)
- Memory: 256 MB

---

### 2026-04-19 — Corrección de bloqueo UI en adjuntos de sesión (`py.html`)

#### Problema detectado

La función `waitSessionAttachmentsReady` en el frontend tenía dos bugs críticos:

1. **Timeout muy corto (30 s):** Claude tarda 20–60 s en procesar un DOCX o imagen. El timeout se alcanzaba antes de que el archivo estuviera READY, lanzando un error y bloqueando la UI.
2. **Bloqueo por errores históricos:** Si una sesión tenía ítems en estado ERROR de uploads previos, el check `if (error > 0) throw` lanzaba un error inmediatamente, impidiendo cualquier upload nuevo en esa sesión para siempre.

#### Solución aplicada

- Timeout ampliado de **30 s a 90 s**
- Eliminado el `throw` inmediato por `error > 0` — los errores históricos ya no bloquean uploads nuevos
- Si no hay nada en progreso (processing=0, pending=0, uploaded=0), sale inmediatamente con los archivos READY disponibles
- Si se alcanza el timeout, continúa enviando el mensaje con los archivos que sí quedaron listos (en lugar de bloquear al usuario)

---

### 2026-04-19 — Mejoras en `qai-chat-core`: prioridad de adjuntos y contexto corto

#### Problema 1: Bot mezclaba KB con adjunto al preguntar sobre imagen/archivo

Cuando el usuario subía una imagen o archivo y preguntaba sobre él, el bot respondía mezclando el contenido del KB (documentos de la base de conocimiento) con el adjunto porque ambos se incluían en el contexto con igual prioridad.

**Solución:** El adjunto de sesión se coloca **primero** en el contexto con etiqueta `[ADJUNTO DE SESION - PRIORIDAD ALTA]`, y el prompt instruye explícitamente al modelo a responder exclusivamente con el adjunto si la pregunta se refiere a él.

#### Problema 2: Respuestas sin contexto ante mensajes cortos ("sí", "ok", "¿y?")

El KB retrieval usaba el mensaje literal como query. Mensajes de menos de 20 caracteres devolvían chunks irrelevantes del KB, haciendo que el bot perdiera el hilo de la conversación.

**Solución:** Si el mensaje tiene menos de 20 caracteres, la query de retrieval se enriquece con el último mensaje largo del historial de la sesión (últimos 4 turnos), manteniendo el contexto conversacional.

---

### 2026-04-19 — Sistema de referencias numeradas con links a documentos originales

#### Descripción

Se implementó un sistema completo de citas bibliográficas en las respuestas del bot, similar al estilo de plataformas académicas.

#### Cambios en `qai-chat-core`

- Las fuentes del KB se numeran `[1]`, `[2]`, `[3]` en el orden en que aparecen en los resultados de retrieval
- Cada chunk de contexto se etiqueta con su número de fuente correspondiente
- El prompt instruye al modelo a citar las fuentes con `[1]`, `[2]`, etc. directamente en el texto donde usa esa información
- El array `sources` en la respuesta mantiene el orden numérico de las fuentes

#### Cambios en `qai-list-bot-files`

- Cada archivo en la respuesta ahora incluye `viewUrl`: una URL pre-firmada GET de S3 válida por 1 hora
- Permite al frontend generar links directos para ver y descargar documentos originales
- Nueva variable de entorno opcional: `VIEW_URL_TTL` (default: 3600 segundos)

#### Cambios en `py.html` — Frontend

**CSS agregado:**
- `sup.citation` — badge azul circular clickable para las citas inline `[1]` `[2]`
- `.references-panel` — panel de referencias debajo de cada respuesta del bot
- `.ref-row` — fila de referencia con hover y highlight animado
- `.ref-num-badge` — badge numerado azul
- `.ref-name` — nombre del documento con link clickable
- `.ref-dl` — botón de descarga con ícono SVG

**Funciones JS agregadas:**
- `_injectCitations(container, msgId, numSources)` — recorre el DOM post-render e inyecta `<sup class="citation">` en los `[1]`, `[2]` del texto
- `_buildReferencesPanel(msgId, sources)` — construye el panel de referencias con nombres de documentos
- `_updateRefPanelUrls(panel, urlMap)` — actualiza los links del panel con URLs pre-firmadas (async)
- `_fetchBotFileUrls(botId)` — obtiene y cachea las URLs pre-firmadas por botId
- Event delegation en `chatBox` para clicks en citas → scroll suave + highlight de 2 s en la fila correspondiente

**Comportamiento resultante:**
- Las citas `[1]` `[2]` aparecen como badges azules clickables en el texto de respuesta
- Click en badge → scroll automático a la referencia + resaltado temporal
- Panel Referencias muestra nombre limpio del archivo (sin prefijo timestamp)
- Click en nombre → abre documento original en nueva pestaña (URL pre-firmada S3)
- Botón ⬇ → ver/descargar el documento

---

### 2026-04-19 — Bloqueo de envío múltiple mientras el bot responde (`py.html`)

#### Problema detectado

El usuario podía presionar Enviar o Enter múltiples veces mientras el bot procesaba una respuesta, causando que se enviaran 2–3 mensajes idénticos y se recibieran múltiples respuestas simultáneas.

#### Solución aplicada

Se agregó el flag `_waitingForBot` que:
- Se activa (`true`) inmediatamente al hacer `ws.send()`
- Deshabilita el botón Enviar y bloquea el evento Enter del teclado
- Se desactiva (`false`) al recibir respuesta del bot via `ws.onmessage`
- También se desactiva en `ws.onerror` y `ws.onclose` para evitar bloqueos permanentes si el WebSocket falla

---

### 2026-04-19 — Corrección crítica: adjunto de sesión nunca llegaba al chat core

#### Problema detectado

Al subir un archivo (PDF, imagen, Word, etc.) y enviar un mensaje en la **misma sesión**, el bot respondía indicando que no había recibido ningún adjunto, incluso cuando el archivo ya estaba `READY` en DynamoDB. Solo funcionaba si el usuario re-subía el archivo en un segundo intento.

**Causa raíz:** En `sendMessage()` (frontend `py.html`), la variable `attachmentContext` se inicializaba como `""` y nunca se poblaba. El frontend:
- ✅ Subía el archivo a S3
- ✅ Esperaba (polling) que el Lambda `qai-session-process-attachment` pusiera el status en `READY`
- ❌ **Nunca leía el campo `extracted_text`** del registro DynamoDB
- ❌ Enviaba `attachmentContext: ""` al WebSocket → `qai-chat-core` nunca veía el archivo

#### Archivos modificados

**`lambdas_qai/qai-session-attachments-status/lambda_function.py`**

Se agregó lógica para recopilar el texto extraído de todos los items con status `READY` y retornarlo como `attachmentContext` en el response:

```python
MAX_ATTACHMENT_CONTEXT_CHARS = 18000
extracted_parts = []
total_chars = 0

for it in items:
    if str(it.get("status", "")).upper() == "READY":
        text = str(it.get("extracted_text", "")).strip()
        if text and total_chars < MAX_ATTACHMENT_CONTEXT_CHARS:
            remaining = MAX_ATTACHMENT_CONTEXT_CHARS - total_chars
            part = text[:remaining]
            file_name = str(it.get("file_name", "archivo")).strip()
            extracted_parts.append(f"[Archivo: {file_name}]\n{part}")
            total_chars += len(part)

attachment_context = "\n\n---\n\n".join(extracted_parts) if extracted_parts else ""
```

El response ahora incluye el campo `attachmentContext` con el texto concatenado de todos los archivos READY de la sesión, limitado a 18,000 caracteres totales.

**`py.html` — función `sendMessage()`**

Se agregó un bloque que siempre llama a `getSessionAttachmentsStatus()` después del proceso de subida (o directamente si no hay archivos nuevos) y pobla `attachmentContext` con el valor retornado por el Lambda:

```javascript
// Siempre obtener el contexto de adjuntos READY de la sesion (incluye mensajes anteriores)
try {
  const sessionStatus = await getSessionAttachmentsStatus(sessionId, userId);
  attachmentContext = sessionStatus?.attachmentContext || "";
} catch (e) {
  log("Error obteniendo contexto de adjuntos: " + e);
}
```

Adicionalmente se corrigió el timeout de `waitSessionAttachmentsReady` que estaba hardcodeado en 30,000 ms dentro de `sendMessage` — se cambió a 90,000 ms para consistencia con el valor correcto ya establecido en la función.

#### Comportamiento después del fix

- **Primer mensaje con archivo:** El bot recibe el texto extraído del archivo y responde en base a él desde el primer intento.
- **Mensajes siguientes en la misma sesión (sin re-subir):** El frontend llama a `/session/attachments-status` en cada mensaje y sigue incluyendo el contexto de todos los archivos READY de la sesión. El usuario no necesita re-subir el archivo en cada pregunta.
- **Sesiones sin adjuntos:** `attachmentContext` queda `""` como antes, sin impacto en el flujo normal.

---

## 13. Correcciones de Bugs — 2026-04-19 (sesión de revisión)

### 13.1 Envío múltiple de mensajes mientras el bot responde

**Archivo:** `py.html`

**Síntoma:** El usuario podía hacer click en "Enviar" varias veces mientras el bot mostraba el indicador de escritura (`...`). Cada click generaba un mensaje adicional y el bot respondía N veces.

**Causa raíz (en dos capas):**

1. El listener del botón `sendMsgBtn` no verificaba `_waitingForBot` antes de invocar `sendMessage()`:
   ```javascript
   // Incorrecto — sin guard
   $("sendMsgBtn").addEventListener("click", async () => { await sendMessage(); });
   ```

2. La función `sendMessage()` es `async` y contiene varios `await` **antes** de asignar `_waitingForBot = true`. Entre cada `await` el browser vuelve al event loop y acepta nuevos clicks. El guard `if (_waitingForBot) return` al inicio de la función pasaba porque la variable seguía siendo `false`:
   ```javascript
   async function sendMessage() {
     if (_waitingForBot) return;    // pasa — todavía false
     // ...
     const strictKb = await ensureBotStrictKb(botId);   // YIELD al event loop
     await getSessionAttachmentsStatus(...)              // YIELD al event loop
     // ...
     ws.send(payload);
     _waitingForBot = true;   // demasiado tarde
   ```

**Fix aplicado:** Mover el bloqueo de `_waitingForBot` y `sendMsgBtn.disabled` al inicio de `sendMessage()`, inmediatamente después de las validaciones síncronas y **antes del primer `await`**:

```javascript
async function sendMessage() {
  if (_waitingForBot) return;
  if (!ws || ws.readyState !== WebSocket.OPEN) { ... return; }

  const msg = $("userMessage").value.trim();
  if (!selectedBotId) return;
  if (!msg) return;

  // Bloquear ANTES de cualquier await
  _waitingForBot = true;
  $("sendMsgBtn").disabled = true;

  // A partir de aquí: awaits seguros
  const strictKb = await ensureBotStrictKb(botId);
  // ...
}
```

Se eliminó el bloqueo duplicado que existía después de `ws.send()`.

---

### 13.2 Respuesta del bot aparece en la sesión incorrecta al cambiar de sesión

**Archivo:** `py.html`

**Síntoma:** Si el usuario enviaba un mensaje en la sesión A y antes de recibir respuesta cambiaba a la sesión B, la respuesta del bot aparecía en la sesión B en lugar de la sesión A.

**Causa raíz:** El handler `ws.onmessage` llamaba a `addChatBubble()` que usa `activeSessionId` para persistir el mensaje. Al cambiar de sesión, `activeSessionId` ya apuntaba a la sesión B.

**Fix aplicado:** Se agregó la variable `_pendingSessionId` que captura el `sessionId` de la sesión que originó el mensaje, **antes de cualquier `await`** en `sendMessage()`. En `ws.onmessage` se compara `_pendingSessionId` con `activeSessionId`:

- Si **coinciden** (usuario no cambió de sesión): comportamiento normal con `addChatBubble()`.
- Si **difieren** (usuario cambió): se guarda silenciosamente en la sesión original con `addSessionMessage()` sin renderizar en el DOM actual.

```javascript
// En sendMessage() — antes de los awaits
_pendingSessionId = sessionId;

// En ws.onmessage
const originSession = _pendingSessionId;
_pendingSessionId = null;

if (originSession && originSession !== activeSessionId) {
  // Guardar en la sesión original sin modificar el DOM actual
  const botId = getSessions().find((s) => s.id === originSession)?.botId || "";
  addSessionMessage(originSession, botId, "bot", answer, data);
  renderSessions();
} else {
  addChatBubble(answer, "bot", true, data);
}
```

Al volver a la sesión A, el mensaje aparece correctamente en el historial.

---

### 13.3 Referencias de Knowledge Base se pierden al recargar o cambiar de dispositivo

**Archivos:** `py.html`

**Síntoma:** Las citas numeradas `[1]`, `[2]`, `[3]` y el panel de referencias con links a documentos aparecían correctamente en la respuesta inmediata del bot. Sin embargo, al hacer logout/login, recargar la página o acceder desde otro dispositivo (ej. celular con la misma cuenta), las referencias desaparecían y los números quedaban como texto plano.

**Causa raíz (en tres capas):**

1. **`addChatBubble()`** no pasaba `meta` a `addSessionMessage()` al persistir el mensaje:
   ```javascript
   // Incorrecto
   addSessionMessage(activeSessionId, botId, role, text);  // meta perdido
   ```

2. **`addSessionMessage()`** solo guardaba `{ role, text, ts }` en localStorage, sin `sources`.

3. **`renderActiveSession()`** cargaba los mensajes del localStorage sin pasar `meta` a `addChatBubble()`:
   ```javascript
   // Incorrecto
   current.messages.forEach((m) => addChatBubble(m.text, m.role, false));
   ```

4. **`syncSessionsFromServer()`** cargaba el historial desde DynamoDB vía `/api/me/chat-sessions/:id/messages` pero ignoraba el campo `assistantSources` que el servidor sí retornaba.

**Fix aplicado:**

```javascript
// 1. addChatBubble — pasar meta al persistir
addSessionMessage(activeSessionId, botId, role, text, meta);

// 2. addSessionMessage — guardar sources
function addSessionMessage(sessionId, botId, role, text, meta = null) {
  const entry = { role, text, ts: now };
  if (meta && Array.isArray(meta.sources) && meta.sources.length) {
    entry.sources = meta.sources;
  }
  s.messages.push(entry);
}

// 3. renderActiveSession — restaurar meta al renderizar
current.messages.forEach((m) => {
  const meta = m.sources ? { sources: m.sources } : null;
  addChatBubble(m.text, m.role, false, meta);
});

// 4. syncSessionsFromServer — leer assistantSources de la API
if (assistantMessage) {
  const entry = { role: "bot", text: assistantMessage, ts };
  if (Array.isArray(m.assistantSources) && m.assistantSources.length) {
    entry.sources = m.assistantSources;
  }
  messages.push(entry);
}
```

**Resultado:** Las referencias persisten en cualquier escenario:
- Mismo dispositivo tras logout/login ✓
- Otro dispositivo con la misma cuenta ✓ (los `assistantSources` vienen de DynamoDB vía la API del servidor EC2)
- Recarga de página ✓ (los `sources` se leen del localStorage)

---

## 14. Sesión de revisión — 2026-04-30

### 14.1 Rediseño visual completo de las 3 páginas HTML

#### Objetivo

Elevar la calidad visual de la plataforma a estándar enterprise / SaaS moderno, manteniendo funcionalidad intacta.

#### `login.html` — reescritura completa

| Elemento | Antes | Después |
|----------|-------|---------|
| Fondo | Sólido oscuro básico | Gradiente azul profundo + 3 orbs animados (indigo, violet, teal) con blur 110px + malla punteada |
| Tarjeta | Estilo básico | Glassmorphism: `backdrop-filter blur(28px) saturate(160%)`, borde sutil, sombra multi-capa |
| Logo | Texto plano | Badge `QAI` con gradiente indigo→violet + glow, nombre y subtítulo |
| Features | — | 3 pills animados: RAG + Bedrock, Control de acceso, Escalable en AWS |
| Botón Google | Básico | Fondo blanco `rgba(255,255,255,0.97)`, ícono SVG Google, hover con `translateY(-2px)` + sombra profunda |
| Tipografía | Sistema | Manrope 400/500/600/700/800 (Google Fonts) |
| Animación entrada | Sin animación | `cardIn`: `translateY(28px) scale(0.97)` → normal en 0.7s con easing `cubic-bezier(0.16,1,0.3,1)` |

#### `sesionUsuarios.html` — reescritura completa

- Topbar sticky con brand QAI, nombre de usuario y botón logout
- Panel de filtros: búsqueda por usuario/email y por bot, toggle "ocultar desconocidos"
- Tarjetas de sesión con avatar circular generado por iniciales + color determinístico por hash del email
- Chat bubbles diferenciados: usuario = gradiente indigo, bot = tarjeta blanca con sombra
- Tags de fuentes de respuesta con colores por tipo (`kb`, `model`, `smalltalk`, etc.)
- Empty states con iconografía inline
- Fuente Manrope en toda la página

#### `py.html` — actualización de estilos

| Elemento | Cambio |
|----------|--------|
| Color brand | `#3f8cff` → `#6366f1` (indigo Tailwind) |
| Nav admin | Hover con fondo indigo translúcido, estado activo con borde izquierdo indigo 3px |
| Stat cards | Borde superior de color único por card, hover con `translateY(-2px)` |
| Chat bubbles usuario | Gradiente indigo diagonal + esquinas asimétricas |
| Chat bubbles bot | Tarjeta blanca con borde sutil y sombra |
| Botones primarios | Gradiente indigo→violet + sombra glow, hover `translateY(-2px)` |
| Pill reconectando | Color amber + animación `wsPulse` de opacidad |

---

### 14.2 WebSocket auto-reconexión con backoff exponencial

#### Problema

La conexión WebSocket se desconectaba tras ~10 minutos de inactividad (timeout de API Gateway). El usuario tenía que recargar la página para volver a chatear.

#### Solución implementada en `py.html`

**Variables agregadas:**
```javascript
let _wsReconnectTimer = null;
let _wsReconnectDelay = 1000;  // ms, se duplica en cada intento
let _wsManualDisconnect = false;
```

**`connectWs()`:** Guarda contra estado `CONNECTING`. Al cerrar, llama a `scheduleWsReconnect()` si no fue desconexión manual.

**`scheduleWsReconnect()`:** Backoff exponencial 1s → 2s → 4s → ... → 30s máximo.

**`disconnectWs()`:** Activa `_wsManualDisconnect = true` para evitar reconexión automática.

**`sendMessage()`:** Si el WS no está abierto, reconecta automáticamente y espera hasta 6 segundos antes de enviar.

**`visibilitychange`:** Al volver a la pestaña desde otra, fuerza reconexión inmediata si el WS estaba cerrado.

**Pill de estado:** `"reconnecting"` → color amber + animación `wsPulse`.

---

### 14.3 Diagnóstico y corrección de errores en adjuntos de sesión

#### Metodología de diagnóstico

Se investigó el problema reportado (archivos adjuntos sin contexto en el bot) en dos pasos:

1. **CloudWatch Logs** de `qai-session-process-attachment`: Se observaron dos invocaciones de ~29 segundos que completaron sin error de timeout (Lambda configurada a 2 min), seguidas de invocaciones rápidas de 40–150 ms.

2. **DynamoDB** — tabla `qai-session-attachments`: Se inspeccionaron los ítems con `status = "ERROR"` y se leyó el campo `error_message`.

#### Causa raíz encontrada

El campo `error_message` de todos los ítems ERROR decía: **`"No se pudo extraer contenido del archivo"`**.

Este mensaje se produce cuando `extracted = ""` al final del procesamiento, lo que significa que el código **no lanzó excepción** — simplemente no supo cómo procesar el archivo.

Analizando los archivos con error:

| Archivo | content_type | Causa del error |
|---------|-------------|-----------------|
| `AcuarioNatacion_Presentacion.pptx` | `application/vnd.openxmlformats-officedocument.presentationml.presentation` | `.pptx` no estaba en `get_document_format()` → `doc_format = None` → `extracted = ""` |
| `Sustentaci_nAvanceProy1_MASTERS.pptx` | ídem | Igual |
| `MacroGPS_COMPLETA_3_.gs` | `application/octet-stream` | `.gs` no estaba en la lista de extensiones de texto plano → `extracted = ""` |
| `MacroGPS_COMPLETA_5_.gs` | ídem | Igual |

Los archivos DOCX (`.docx`) funcionaban correctamente — los ~29 s en CloudWatch eran Bedrock procesando con éxito documentos Word complejos.

#### Correcciones aplicadas — `qai-session-process-attachment`

**Fix 1 — Soporte PPTX/PPT completo (texto + imágenes):**

Se agregó `"pptx"` y `"ppt"` a `get_document_format()`. Dado que Bedrock Converse API **no acepta `.pptx` como formato de documento**, se implementó extracción en dos capas:

- **Texto:** `extract_pptx_full()` — descomprime el ZIP del PPTX, parsea `ppt/slides/slide*.xml` con `xml.etree.ElementTree`, extrae todos los nodos `<a:t>` por diapositiva.
- **Imágenes:** Para cada diapositiva, lee `ppt/slides/_rels/slide*.xml.rels` para encontrar imágenes vinculadas, extrae los bytes de `ppt/media/`, y llama a **Bedrock visión** (`extract_with_bedrock_image`) para obtener descripción completa (texto, diagramas, flowcharts, gráficos).

Límites aplicados:
- Máximo **8 imágenes** por PPTX (para no exceder el timeout de 2 min de Lambda)
- Mínimo **2000 bytes** por imagen (se ignoran íconos decorativos)
- Formatos soportados: `jpg`, `jpeg`, `png`, `gif`, `webp` (se omiten `wmf`, `emf`, `svg` que Bedrock no acepta)

Fallback: si `extract_pptx_full()` falla, se llama a `_extract_pptx_text_only()` que solo extrae texto sin imágenes.

**Salida por diapositiva:**
```
[Diapositiva 1]
Texto: Título de la presentación Subtítulo del autor

[Diapositiva 2]
Texto: Objetivos del proyecto Punto 1 Punto 2
Imagen/Diagrama: La imagen muestra un diagrama de flujo con 4 etapas: Recepción → Evaluación → Entrenamiento → Competencia. Las flechas indican el proceso secuencial entre cada bloque.
```

**Fix 2 — Soporte de archivos de código como texto plano:**

Se expandió `PLAIN_TEXT_EXTENSIONS` con extensiones de código fuente y configuración:

```python
PLAIN_TEXT_EXTENSIONS = (
    ".txt", ".md", ".csv", ".json", ".log", ".xml", ".yml", ".yaml",
    # código fuente
    ".gs", ".js", ".ts", ".py", ".java", ".c", ".cpp", ".cs", ".go",
    ".rb", ".php", ".swift", ".kt", ".sql", ".sh", ".bat", ".r", ".m",
    ".html", ".css", ".scss", ".less", ".ini", ".cfg", ".toml", ".env",
)
```

Esto resuelve el error con archivos `.gs` (Google Apps Script) y otros archivos de código que se deben leer como texto plano.

**Fix 3 — Fallback Python puro para DOCX y XLSX:**

Si Bedrock falla al procesar un DOCX o XLSX (por throttling, timeout de servicio u otro error), se aplica extracción local sin dependencias externas:

- `extract_docx_text_python()`: abre el ZIP del DOCX, parsea `word/document.xml`, extrae párrafos `<w:p>` con sus nodos `<w:t>`.
- `extract_xlsx_text_python()`: abre el ZIP del XLSX, lee `xl/sharedStrings.xml` y hasta 5 hojas (`xl/worksheets/sheet*.xml`), extrae valores de celdas.

**Fix 4 — Retry de Bedrock ante throttling:**

Se agregó `_bedrock_converse()` con reintentos exponenciales:
```python
BEDROCK_MAX_RETRIES = 3
BEDROCK_RETRY_DELAY = 2  # segundos, se duplica en cada reintento

# Solo reintenta en ThrottlingException
# Los errores no recuperables (ValidationException, etc.) se propagan inmediatamente
```

**Fix 5 — Strip de BOM en archivos .txt:**

Se elimina el Byte Order Mark (`\xef\xbb\xbf`) al inicio del archivo antes de decodificar, evitando que archivos TXT creados en Windows con BOM devuelvan contenido vacío o con caracteres basura.

**Fix 6 — Formato no reconocido como fallback:**

Cuando ninguna categoría aplica (imagen, documento, texto plano), el código ahora intenta leer el archivo como texto plano en lugar de dejarlo con `extracted = ""`.

**Fix 7 — Logging completo en CloudWatch:**

Se agregaron `print()` en cada paso del procesamiento:
```
PROCESSING file_name=... content_type=... bucket=... key=...
PATH: pptx/docx/plain_text/image/unknown_format
PPTX_FULL_OK slides=N images_processed=M
BEDROCK_DOC_OK chars=N
BEDROCK_DOC_FAIL: <error> — intentando fallback
MARKED_READY chars=N
PROCESS_ERROR: <error>
```

#### Correcciones aplicadas — `qai-session-attachments-status`

Se agregó el campo `errorDetails` al response:

```json
{
  "errorDetails": [
    {"fileName": "AcuarioNatacion_Presentacion.pptx", "error": "No se pudo extraer contenido..."},
    {"fileName": "MacroGPS_COMPLETA_3_.gs", "error": "No se pudo extraer contenido..."}
  ]
}
```

Permite al frontend mostrar exactamente qué archivos fallaron y por qué.

#### Correcciones aplicadas — `py.html` (frontend)

**Manejo de error en subida:**

Si `uploadUserPendingFilesToSession()` lanza una excepción (ej. S3 PUT 403, red caída), el bloque anterior no liberaba `_waitingForBot` ni `sendMsgBtn.disabled`, bloqueando la UI permanentemente.

Fix: se agregó `catch` explícito que libera el bloqueo y muestra mensaje al usuario:
```javascript
} catch (uploadErr) {
  log(`Error subiendo adjuntos: ${uploadErr?.message}`);
  setUserFileInfo(`Error al subir adjunto: ${uploadErr?.message || "intenta nuevamente"}`);
  _waitingForBot = false;
  $("sendMsgBtn").disabled = false;
  return;
}
```

**Mensaje de estado más claro:**

El mensaje de progreso cambió de:
```
Procesando adjuntos... READY 0/1 (pending:0, uploaded:0, processing:1, error:2)
```
a:
```
Procesando adjuntos... 0/1 listos (procesando:1, errores:2)
```

Y al finalizar con errores, muestra los nombres de archivo afectados:
```
1 archivo(s) listos. 2 archivo(s) no se pudieron procesar: AcuarioNatacion_Presentacion.pptx, MacroGPS.gs. Intenta con un PDF o convierte el archivo.
```

#### Tabla de formatos soportados — estado actual

| Formato | Extensiones | Método | Imágenes internas |
|---------|------------|--------|-------------------|
| Texto plano | `.txt` `.md` `.csv` `.json` `.log` `.xml` `.yml` `.yaml` | Lectura directa S3 | N/A |
| Código fuente | `.gs` `.js` `.ts` `.py` `.java` `.sql` `.sh` y más | Lectura directa S3 | N/A |
| Word | `.docx` `.doc` | Bedrock Claude (document block) + fallback Python puro | Incluidas vía Bedrock |
| Excel | `.xlsx` `.xls` | Bedrock Claude + fallback Python puro | No |
| PDF | `.pdf` | Bedrock Claude + fallback Textract | Incluidas vía Bedrock |
| PowerPoint | `.pptx` `.ppt` | Python puro (texto) + Bedrock visión (imágenes, máx 8) | ✅ Sí |
| Imágenes | `.jpg` `.png` `.gif` `.webp` | Bedrock Claude visión | ✅ N/A |
| Archivos grandes (> 4.5 MB) | DOCX/XLSX | Python puro (sin Bedrock) | No |
| Archivos grandes (> 4.5 MB) | PDF | Textract | No |

---

### 14.4 Lambda desplegada

Solo requirió deploy de un Lambda:

| Lambda | Acción |
|--------|--------|
| `qai-session-process-attachment` | **Deploy** — contiene todos los fixes de formato |
| `qai-session-attachments-status` | Deploy opcional — agrega `errorDetails` al response |
| `py.html` | Deploy opcional — mejora mensajes de error en UI |

---

## 15. Sesión de desarrollo — 2026-05-03: KB Folder Management

**Objetivo:** Implementar una estructura jerárquica de carpetas (Cliente → Proyecto → Documentos) en la base de conocimiento de cada bot, con filtrado inteligente en las respuestas del chatbot según las entidades mencionadas en la consulta.

---

### 15.1 Motivación

Anteriormente todos los documentos de la KB de un bot se almacenaban en una ruta S3 plana:
```
bots/{botId}/docs/{timestamp}-{archivo}.docx
```

El metadata solo contenía `{ botId }`, lo que impedía filtrar por cliente o proyecto. El chatbot respondía mezclando información de todos los clientes sin distinción.

**Estructura objetivo:**
```
Gestión Area RPA/
└── Proyectos/
    ├── Agrosuper/
    │   ├── Ajuste Cta Cte/
    │   │   └── SDD_Ajuste_Cta_Corriente.docx
    │   └── RPA Finanzas/
    │       └── SDD_RPA_Finanzas.docx
    ├── Entel/
    │   └── Proyecto_X/
    │       └── SDD_Proyecto_X.docx
    └── Camanchaca/
        └── ...
```

**Comportamiento esperado del chatbot:**
- "¿Qué hace el proceso de Entel?" → filtra KB por `client = "Entel"` únicamente
- "Compara Entel con Camanchaca" → filtra KB por `client IN ["Entel", "Camanchaca"]`
- "¿Qué es Ajuste Cta Cte de Agrosuper?" → filtra por `client = "Agrosuper" AND project = "Ajuste Cta Cte"`
- Pregunta genérica → busca en todos los documentos del bot

---

### 15.2 Componentes nuevos y modificados

#### 15.2.1 Nueva tabla DynamoDB — `qai-kb-folders`

| Atributo | Tipo | Descripción |
|----------|------|-------------|
| `pk` | String (PK) | `BOT#{botId}` |
| `sk` | String (SK) | `FOLDER#{folderId}` |
| `folderId` | String | UUID de la carpeta |
| `botId` | String | Bot al que pertenece |
| `name` | String | Nombre legible (ej: "Entel", "RPA Finanzas") |
| `type` | String | `"client"` o `"project"` |
| `parentId` | String | `folderId` del cliente padre (solo para proyectos) |
| `path` | String | Path S3 seguro (ej: `Entel/RPA_Finanzas`) |
| `clientName` | String | Nombre del cliente raíz (copiado en proyectos) |
| `clientId` | String | `folderId` del cliente raíz (copiado en proyectos) |
| `createdAt` | Number | Timestamp Unix en ms |
| `updatedAt` | Number | Timestamp Unix en ms |

**Configuración de la tabla:**
- Billing: On-Demand (Pay per request)
- Sin índices secundarios (se usa `begins_with` sobre SK)

---

#### 15.2.2 Nueva Lambda — `qai-kb-folders`

**Archivo:** `lambdas_qai/qai-kb-folders/lambda_function.py`
**Runtime:** Python 3.12 | **Timeout:** 15s | **Memory:** 128 MB

**Responsabilidad:** CRUD de carpetas jerárquicas por bot.

**Endpoints (HTTP API v2 — `qai-http-api`):**

| Método | Ruta | Acción |
|--------|------|--------|
| `GET` | `/bots/{botId}/kb-folders` | Listar árbol de carpetas del bot |
| `POST` | `/bots/{botId}/kb-folders` | Crear carpeta (cliente o proyecto) |
| `DELETE` | `/bots/{botId}/kb-folders/{folderId}` | Eliminar carpeta (y proyectos hijos si es cliente) |

**Request POST — crear carpeta cliente:**
```json
{ "name": "Entel", "type": "client" }
```

**Request POST — crear carpeta proyecto:**
```json
{ "name": "RPA Finanzas", "type": "project", "parentId": "uuid-del-cliente" }
```

**Response GET — árbol:**
```json
{
  "folders": [
    {
      "folderId": "uuid",
      "name": "Agrosuper",
      "type": "client",
      "path": "Agrosuper",
      "children": [
        {
          "folderId": "uuid2",
          "name": "RPA Finanzas",
          "type": "project",
          "path": "Agrosuper/RPA_Finanzas",
          "clientName": "Agrosuper"
        }
      ]
    }
  ],
  "orphans": []
}
```

**Variables de entorno:**

| Variable | Valor |
|----------|-------|
| `KB_FOLDERS_TABLE` | `qai-kb-folders` |
| `CORS_ORIGIN` | `https://clubgenai.com` |

**Permisos IAM requeridos:**
- `dynamodb:Query` en `qai-kb-folders`
- `dynamodb:PutItem` en `qai-kb-folders`
- `dynamodb:GetItem` en `qai-kb-folders`
- `dynamodb:DeleteItem` en `qai-kb-folders`

**Bug conocido y fix aplicado:**

La API Gateway del proyecto es HTTP API v2. En este formato, el método HTTP llega en `event["requestContext"]["http"]["method"]`, NO en `event["httpMethod"]` (que es el formato REST API v1). La lambda usa detección dual:

```python
method = (
    event.get("httpMethod")
    or event.get("requestContext", {}).get("http", {}).get("method", "GET")
).upper()
```

**Nota sobre serialización:** DynamoDB devuelve números como tipo `Decimal`. Se agregó un encoder personalizado en `json.dumps`:
```python
def _default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError(...)
```

---

#### 15.2.3 Lambda modificada — `qai-get-upload-url`

**Cambio:** Acepta `folderId` opcional en el body. Si se proporciona, consulta `qai-kb-folders` para obtener el path real de la carpeta y genera el S3 key con estructura jerárquica. Además enriquece el `.metadata.json` con campos `client` y `project` para el filtrado RAG de Bedrock.

**S3 key sin carpeta (comportamiento anterior — compatible):**
```
bots/{botId}/docs/{timestamp}-{archivo}.docx
```

**S3 key con carpeta (nuevo):**
```
bots/{botId}/docs/Entel/RPA_Finanzas/{timestamp}-{archivo}.docx
```

**Metadata sin carpeta (anterior):**
```json
{ "metadataAttributes": { "botId": "abc-123" } }
```

**Metadata con carpeta (nuevo):**
```json
{
  "metadataAttributes": {
    "botId": "abc-123",
    "client": "Entel",
    "project": "RPA Finanzas",
    "folderId": "uuid"
  }
}
```

El campo `metadataContent` se devuelve en la respuesta para que el frontend lo use directamente al hacer el PUT del metadata a S3.

**Variables de entorno añadidas:**

| Variable | Valor |
|----------|-------|
| `KB_FOLDERS_TABLE` | `qai-kb-folders` |

**Permisos IAM añadidos:** `dynamodb:GetItem` en `qai-kb-folders`.

---

#### 15.2.4 Lambda modificada — `qai-list-bot-files`

**Cambio:** En vez de devolver una lista plana `{ items, count }`, ahora devuelve un árbol con archivos organizados por carpeta:

**Response anterior:**
```json
{ "items": [...], "count": 5 }
```

**Response nuevo:**
```json
{
  "tree": [
    {
      "folderId": "uuid",
      "name": "Agrosuper",
      "type": "client",
      "path": "Agrosuper",
      "files": [],
      "children": [
        {
          "folderId": "uuid2",
          "name": "RPA Finanzas",
          "type": "project",
          "files": [
            {
              "key": "bots/.../Agrosuper/RPA_Finanzas/123-doc.docx",
              "name": "doc.docx",
              "size": 45123,
              "lastModified": "2026-05-03T02:39:00",
              "viewUrl": "https://s3.presigned..."
            }
          ]
        }
      ]
    }
  ],
  "unassigned": [...],
  "total": 5
}
```

El campo `unassigned` contiene archivos subidos antes del sistema de carpetas (sin path estructurado), manteniendo compatibilidad hacia atrás.

**Variables de entorno añadidas:**

| Variable | Valor |
|----------|-------|
| `KB_FOLDERS_TABLE` | `qai-kb-folders` |

---

#### 15.2.5 Lambda modificada — `qai-chat-core`

**Cambio:** Antes de consultar Bedrock KB, detecta qué clientes y/o proyectos se mencionan en el mensaje del usuario y construye un filtro de metadata dinámico.

**Flujo nuevo:**

```
1. load_folder_names(botId)
   → consulta qai-kb-folders
   → devuelve { "clients": ["Entel", "Agrosuper", ...], "projects": [...] }

2. extract_kb_entities(message, folder_names)
   → llama a Nova Lite con lista de clientes/proyectos conocidos
   → detecta cuáles se mencionan en el mensaje
   → devuelve { "clients": ["Entel"], "projects": [] }

3. build_kb_filter(botId, entities)
   → construye filtro para Bedrock retrieve()

4. retrieve(KB, filter=...)
   → solo chunks de los clientes/proyectos detectados
```

**Filtros generados según el mensaje:**

| Mensaje | Filtro Bedrock |
|---------|---------------|
| "¿Qué hace Entel?" | `botId AND client = "Entel"` |
| "Compara Entel con Camanchaca" | `botId AND client IN ["Entel", "Camanchaca"]` |
| "Ajuste Cta Cte de Agrosuper" | `botId AND client = "Agrosuper" AND project = "Ajuste Cta Cte"` |
| Pregunta genérica | Solo `botId` (busca en todos) |

**Compatibilidad:** Si el bot no tiene carpetas registradas en `qai-kb-folders`, el filtro es solo `botId` — idéntico al comportamiento anterior.

**Variables de entorno añadidas:**

| Variable | Valor |
|----------|-------|
| `KB_FOLDERS_TABLE` | `qai-kb-folders` |

**Permisos IAM añadidos:** `dynamodb:Query` en `qai-kb-folders`.

---

#### 15.2.6 Lambda modificada — `qai-ingest-docs`

**Cambio:** Se agregó manejo de errores con `botocore.exceptions.ClientError` para los casos frecuentes:

| Código de error | Causa | Respuesta |
|----------------|-------|-----------|
| `ConflictException` | Ya hay un job de ingestion corriendo | `200 OK` con `status: "ALREADY_RUNNING"` |
| `ResourceNotFoundException` | KNOWLEDGE_BASE_ID o DATA_SOURCE_ID incorrecto | `200 OK` con `status: "CONFIG_ERROR"` y mensaje descriptivo |
| Otros | Errores AWS genéricos | `200 OK` con `status: "ERROR"` y detalle |

Antes devolvía un 500 no manejado en todos estos casos.

---

### 15.3 Panel Admin — Árbol de KB (py.html)

Se reemplazó la sección "Archivos y operaciones" por un panel completo de gestión de la base de conocimiento.

#### Componentes UI añadidos

```
┌──────────────────────────────────────────────────────────┐
│ BASE DE CONOCIMIENTO                                     │
│                                                          │
│ [+ Cliente] [+ Proyecto]  ·····  [📁 Archivos] [Subir e ingerir] [↺] │
│                                                          │
│  Subiendo a: Entel / RPA Finanzas            [✕]        │  ← barra contextual
│                                                          │
│  ✓ Listo. Ingestion iniciada. Disponible en ~1 min.     │  ← status KB
│                                                          │
│  ▼ 🏢 Agrosuper                        3 arch.  [✕]    │
│      📁 Ajuste Cta Cte        1 arch.  [✕]              │
│          📄 SDD_Ajuste.docx   45 KB                     │
│      📁 RPA Finanzas          2 arch.  [✕]              │
│  ▶ 🏢 Entel                            0 arch.  [✕]    │
│ ──────────────────────────────────────────────           │
│  Sin carpeta (1)                                         │  ← archivos previos
└──────────────────────────────────────────────────────────┘
```

#### Flujo de uso

1. **Seleccionar bot** → árbol carga automáticamente (GET `/kb-folders` + GET `/files` en paralelo)
2. **+ Cliente** → prompt con nombre → POST `/kb-folders` → recarga árbol
3. **Clic en cliente** → se selecciona, se expande, habilita botón "+ Proyecto"
4. **+ Proyecto** → prompt con nombre → POST `/kb-folders` con parentId → recarga árbol
5. **Clic en proyecto** → barra "Subiendo a: X / Y" aparece
6. **📁 Archivos** → abre file picker (input oculto)
7. **Subir e ingerir** → sube archivos con metadata enriquecida → inicia ingestion Bedrock → recarga árbol
8. **✕ en carpeta** → confirm → DELETE `/kb-folders/{folderId}` → recarga árbol

#### Estado visual del status

| Estado | Color | Ejemplo |
|--------|-------|---------|
| Info (en progreso) | Azul | "Subiendo: archivo.docx..." |
| OK (éxito) | Verde (auto-oculta en 4s) | "✓ Listo. Ingestion iniciada." |
| Error | Rojo (permanece) | "✗ Error: Selecciona una carpeta antes de subir" |

#### Funciones JS nuevas principales

| Función | Descripción |
|---------|-------------|
| `kbLog(msg, type)` | Muestra feedback en el panel admin (visible en modo admin, no oculto en logs) |
| `loadKbFolders(botId)` | Carga carpetas + archivos en paralelo, construye índice, renderiza árbol |
| `renderKbFolderTree(tree, unassigned, total)` | Genera HTML del árbol con eventos delegados |
| `setSelectedKbFolder(folderId, label)` | Actualiza selección activa, barra contextual y botón + Proyecto |
| `createKbFolder(botId, name, type, parentId)` | POST a `/kb-folders` |
| `deleteKbFolder(botId, folderId)` | DELETE a `/kb-folders/{folderId}` |
| `uploadSingleFile(botId, file, folderId)` | Upload con folderId → usa `metadataContent` de la respuesta |
| `uploadAndIngestFiles()` | Orquesta upload + ingestion con feedback visual en panel |

---

### 15.4 Bugs encontrados y corregidos durante el desarrollo

| # | Bug | Causa raíz | Fix |
|---|-----|-----------|-----|
| 1 | Lambda `qai-kb-folders` siempre ejecutaba GET sin importar el método | HTTP API v2 no tiene `httpMethod` en el top level del evento | Detectar método desde `requestContext.http.method` |
| 2 | Error `Decimal is not JSON serializable` al listar carpetas | DynamoDB devuelve números como tipo `Decimal` de Python | Encoder personalizado `_default()` en `json.dumps` |
| 3 | El árbol mostraba 0 archivos aunque existían en S3 | `loadKbFolders` solo llamaba a `/kb-folders` (carpetas DynamoDB) sin llamar a `/files` (archivos S3) | Llamar ambos endpoints en paralelo con `Promise.all` |
| 4 | Mensajes de error invisibles para el admin al subir archivos | El `log()` del sistema escribe en el `div#logs` de la sección usuario, invisible en modo admin | Nueva función `kbLog()` que escribe en `div#kbStatus` dentro del panel admin |
| 5 | Botones del toolbar ocupaban ancho completo | Regla global `button { width: 100% }` sobreescribía el flex del toolbar | `.kb-toolbar button { width: auto !important }` |
| 6 | Ingestion fallaba con 500 por `ConflictException` | Bedrock no permite dos jobs simultáneos — el anterior aún estaba corriendo | Capturar el error y devolver `200` con `status: "ALREADY_RUNNING"` |
| 7 | Ingestion fallaba con `ResourceNotFoundException` | `KNOWLEDGE_BASE_ID` / `DATA_SOURCE_ID` no estaban configurados en `qai-ingest-docs` | Verificar y actualizar env vars; capturar el error con mensaje descriptivo |
| 8 | Metadata subida a S3 sin wrapper `metadataAttributes` | Lambda devolvía `{ botId, client, project }` pero Bedrock requiere `{ metadataAttributes: {...} }` | Envolver siempre los atributos en `metadataAttributes` |
| 9 | Nombres de archivo invisibles en el árbol | El botón ✕ (`.kb-del-btn`) heredaba `button { width: 100% }` y aplastaba el `<a>` del nombre a 0px ancho, aunque el botón era invisible (`opacity: 0`) | Agregar `width: auto !important; flex-shrink: 0` al `.kb-del-btn` |

---

### 15.4.1 Eliminación de archivos individuales (añadido post-sesión)

Se agregó la capacidad de eliminar un archivo específico dentro de una carpeta sin tener que borrar toda la carpeta.

#### Lambda modificada — `qai-list-bot-files`

Se agregó soporte para el método `DELETE` en el mismo lambda (reutilizando la integración existente). El router detecta el método HTTP con el mismo patrón dual (HTTP API v2 / REST API v1).

**Endpoint nuevo:**

| Método | Ruta | Acción |
|--------|------|--------|
| `DELETE` | `/bots/{botId}/files` | Elimina un archivo S3 y su `.metadata.json` |

**Request body:**
```json
{ "key": "bots/{botId}/docs/Entel/RPA_Finanzas/1234567890-SDD.docx" }
```

**Response:**
```json
{
  "deleted": "bots/{botId}/docs/Entel/RPA_Finanzas/1234567890-SDD.docx",
  "metadataDeleted": "bots/{botId}/docs/Entel/RPA_Finanzas/1234567890-SDD.docx.metadata.json"
}
```

**Validación de seguridad:** El key debe comenzar con `bots/{botId}/docs/` para evitar eliminaciones cruzadas entre bots.

**Ruta API Gateway añadida:**
```
DELETE  /bots/{botId}/files  →  qai-list-bot-files
```

#### Frontend — py.html

- Se agregó botón **✕** en cada fila de archivo del árbol (visible al hacer hover)
- Nueva función JS `deleteKbFile(botId, key)` — llama DELETE a `/bots/{botId}/files`
- El handler de eliminación está en la delegación de eventos del árbol (`kbFolderTree` click)
- Después de eliminar recarga el árbol automáticamente
- Muestra confirmación antes de eliminar y feedback en `kbStatus`

**Flujo completo:**
```
Usuario hover sobre archivo → aparece ✕
Usuario clic ✕ → confirm("¿Eliminar archivo X?")
→ deleteKbFile(botId, key)
→ DELETE /bots/{botId}/files { key }
→ qai-list-bot-files elimina S3 object + .metadata.json
→ kbLog("✓ Archivo eliminado. Re-ingesta recomendada.")
→ loadSelectedBotFiles() recarga árbol
```

**Nota:** Tras eliminar un archivo se recomienda iniciar una re-ingestion desde la UI o desde Bedrock Console para que el KB refleje el cambio.

#### Bug corregido — nombres de archivo invisibles en el árbol

**Síntoma:** Los archivos del árbol mostraban solo el ícono y el tamaño, sin nombre visible.

**Causa:** La regla CSS global `button { width: 100%; }` aplicaba a todos los botones, incluyendo el nuevo ✕ de `.kb-del-btn`. Aunque el botón tenía `opacity: 0`, seguía ocupando el 100% del ancho en el flex container, aplastando el `<a>` del nombre de archivo a 0px.

**Fix:**
```css
.kb-del-btn {
  width: auto !important;
  flex-shrink: 0;
  /* resto de propiedades... */
}
```

### 15.5 Lambdas desplegadas en esta sesión

| Lambda | Tipo de cambio |
|--------|---------------|
| `qai-kb-folders` | **Nueva** — CRUD de carpetas jerárquicas |
| `qai-get-upload-url` | **Modificada** — soporte de `folderId`, S3 path jerárquico, metadata enriquecida |
| `qai-list-bot-files` | **Modificada** — árbol con archivos + nuevo endpoint DELETE archivo individual |
| `qai-chat-core` | **Modificada** — extracción de entidades + filtro dinámico de Bedrock KB |
| `qai-ingest-docs` | **Modificada** — manejo de `ConflictException` y `ResourceNotFoundException` |
| `py.html` | **Modificado** — panel KB completo con árbol, toolbar, status visual, eliminar archivo |

---

### 15.6 Recursos AWS creados en esta sesión

| Recurso | Tipo | Nombre / ID |
|---------|------|-------------|
| Tabla DynamoDB | Nueva | `qai-kb-folders` |
| Rutas API Gateway | Nuevas (4) | `GET /bots/{botId}/kb-folders`, `POST /bots/{botId}/kb-folders`, `DELETE /bots/{botId}/kb-folders/{folderId}`, `DELETE /bots/{botId}/files` |
| Integration API GW | Nueva | `qai-kb-folders` lambda |

---

### 15.7 Variables de entorno añadidas en esta sesión

| Lambda | Variable | Valor |
|--------|----------|-------|
| `qai-kb-folders` | `KB_FOLDERS_TABLE` | `qai-kb-folders` |
| `qai-kb-folders` | `CORS_ORIGIN` | `https://clubgenai.com` |
| `qai-get-upload-url` | `KB_FOLDERS_TABLE` | `qai-kb-folders` |
| `qai-list-bot-files` | `KB_FOLDERS_TABLE` | `qai-kb-folders` |
| `qai-chat-core` | `KB_FOLDERS_TABLE` | `qai-kb-folders` |
| `qai-ingest-docs` | `KNOWLEDGE_BASE_ID` | `<KNOWLEDGE_BASE_ID>` |
| `qai-ingest-docs` | `DATA_SOURCE_ID` | `ZE5NGSHOWQ` |

---

## 16. Sesión de seguridad y correcciones — 2026-09-21

**Objetivo:** Auditoría completa del proyecto, cierre de la exposición pública de la API HTTP, y corrección de los bugs detectados.

---

### 16.1 Resumen de la sesión

Se revisaron los 31 archivos del proyecto (18 lambdas, 3 HTML, `server.js`, documentación y manuales). Se encontraron 4 hallazgos críticos de seguridad, 5 bugs funcionales y varios problemas de calidad.

El cambio de mayor impacto fue **cerrar la API HTTP de API Gateway**, que estaba accesible desde internet sin ninguna autenticación.

| Estado | Hallazgos |
|--------|-----------|
| Cerrados en esta sesión | API pública, mojibake, `%C3%B3` en nombres, error falso al ingerir, referencias no clicables, RAG apagado en primer mensaje, botón Enviar bloqueado, XSS almacenado, botones de carpeta |
| Pendientes | Rotar access key, `can_create_bots`, estáticos sin `requireAuth`, timeouts de lambda |

---

### 16.2 Hallazgo crítico — API HTTP pública

#### Diagnóstico

Las 16 rutas de la API `<API_GATEWAY_ID>` tenían `AuthorizationType: NONE`. Ninguna lambda verifica identidad. El frontend las llamaba directamente desde el navegador, sin cabecera de autorización.

Comprobado en la práctica: un `GET` anónimo a `/dev/bots` devolvía **200** con los 9 bots y sus `systemPrompt` completos.

Con solo conocer la URL, cualquiera podía:

| Acción | Ruta |
|--------|------|
| Borrar cualquier bot, sus archivos S3 y su historial | `DELETE /bots/{botId}` |
| Descargar todos los documentos (URLs S3 firmadas) | `GET /bots/{botId}/files` |
| Escribir archivos en el bucket de la KB | `POST /bots/{botId}/upload-url` |
| Leer los adjuntos de otros usuarios | `POST /session/attachments-status` |
| Borrar archivos y carpetas | `DELETE /bots/{botId}/files` |

**Nota importante:** la configuración CORS de la API (`AllowOrigins: [clubgenai.com, ...]`) no protegía nada. CORS es una restricción que aplica el navegador; `curl` y cualquier cliente no-navegador la ignoran por completo.

#### Solución — arquitectura

```
Navegador --cookie de sesion--> EC2 /api/gw/* --SigV4 (ROLE-EC2-QAI)--> API Gateway
                                requireAuth                              AWS_IAM

Internet  ------------------------------------------------------------>  403
```

El navegador ya no habla con `execute-api`. Pide a `/api/gw/...` en el mismo origen, con su cookie de sesión. Express valida la sesión y reenvía la petición firmada con SigV4 usando el rol de la instancia.

No hay secretos compartidos que gestionar ni rotar: la instancia firma con su propia identidad IAM.

#### Fase 1 — proxy autenticado en `server.js`

Se añadió, justo antes de `app.use(express.static(...))`:

```js
const GW_HOST = String(process.env.GW_HOST || "<API_GATEWAY_ID>.execute-api.us-east-1.amazonaws.com").trim();
const GW_STAGE = String(process.env.GW_STAGE || "dev").trim().replace(/^\/+|\/+$/g, "");
const GW_REGION = String(process.env.GW_REGION || DYNAMO_REGION || "us-east-1").trim();

const gwCredentials = defaultProvider();

app.use("/api/gw", requireAuth, async (req, res) => { /* firma SigV4 y reenvia */ });
```

Requires nuevos en la cabecera del archivo:

```js
const aws4 = require("aws4");
const { defaultProvider } = require("@aws-sdk/credential-provider-node");
```

Dependencias instaladas en el EC2:

```bash
cd /var/www/clubgenai && npm i aws4 @aws-sdk/credential-provider-node
```

**Decisión de diseño:** el proxy firma **siempre**, incluso mientras las rutas seguían en `NONE`. Con `NONE` la firma se ignora; al pasar a `AWS_IAM` empieza a validarse. Esto permitió hacer la fase 2 sin redesplegar `server.js`.

Cambios en el frontend para usar el proxy:

| Archivo | Antes | Ahora |
|---------|-------|-------|
| `py.html` | `httpApiBase` = `https://<API_GATEWAY_ID>.execute-api.../dev` | `httpApiBase` = `/api/gw` |
| `sesionUsuarios.html` | `fetchJson("https://<API_GATEWAY_ID>.execute-api.../dev/bots")` | `fetchJson("/api/gw/bots")` |

Un solo cambio bastó en `py.html` porque sus 15 puntos de llamada pasan todos por `getHttpBase()`.

#### Fase 2 — cierre de la API

Política inline añadida al rol `ROLE-EC2-QAI` (documento en `infra/iam-ec2-invoke-api.json`):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "InvocarApiHttpQai",
    "Effect": "Allow",
    "Action": "execute-api:Invoke",
    "Resource": "arn:aws:execute-api:us-east-1:<AWS_ACCOUNT_ID>:<API_GATEWAY_ID>/*"
  }]
}
```

```powershell
aws iam put-role-policy --role-name ROLE-EC2-QAI --policy-name InvokeQaiHttpApi --policy-document file://infra/iam-ec2-invoke-api.json

$ids = (aws apigatewayv2 get-routes --api-id <API_GATEWAY_ID> --query "Items[].RouteId" --output text).Split()
foreach ($id in $ids) { aws apigatewayv2 update-route --api-id <API_GATEWAY_ID> --route-id $id --authorization-type AWS_IAM }
```

**Orden obligatorio:** primero el permiso IAM, después las rutas. Al revés, el proxy queda sin acceso unos segundos.

El stage `dev` tiene `AutoDeploy: true`, así que los cambios de ruta surten efecto al instante.

#### Verificación

| Prueba | Resultado |
|--------|-----------|
| `GET /dev/bots` anónimo | 403 |
| `GET /dev/bots/{id}/files` anónimo | 403 |
| `POST /dev/bots/{id}/upload-url` anónimo | 403 |
| `POST /dev/session/attachments-status` anónimo | 403 |
| `GET /dev/bots/{id}/kb-folders` anónimo | 403 |
| `/api/gw/bots` con sesión, desde el navegador | 200 con el JSON |
| `/api/gw/bots` sin sesión | 401 `{"error":"No autenticado"}` |

#### Rollback

```powershell
foreach ($id in $ids) { aws apigatewayv2 update-route --api-id <API_GATEWAY_ID> --route-id $id --authorization-type NONE }
```

---

### 16.3 Cambios en `py.html`

#### 16.3.1 Eliminación de la gestión de carpetas KB

A petición del usuario, se retiró la creación de carpetas Cliente/Proyecto del panel de base de conocimiento, dejando solo la subida de archivos.

Eliminados: botones `+ Cliente` y `+ Proyecto`, barra "Subiendo a: …", función `setSelectedKbFolder()`, variables `selectedKbFolderId` / `selectedKbFolderLabel`, función `createKbFolder()` y los tres listeners asociados.

**Punto crítico:** `uploadAndIngestFiles()` exigía una carpeta seleccionada antes de subir:

```js
if (!selectedKbFolderId) {
  kbLog("Selecciona una carpeta del arbol antes de subir.", "err");
  return;
}
```

Sin los botones de creación nunca se habría podido seleccionar una, dejando la subida inservible. Se eliminó esa comprobación y ahora se llama `uploadSingleFile(botId, file, null)`. La lambda `qai-get-upload-url` ya soportaba el caso sin carpeta y usa su ruta por defecto: `bots/{botId}/docs/{ts}-{archivo}`.

El árbol se mantiene como **lista de archivos**: muestra los documentos existentes (incluidos los de carpetas creadas anteriormente), permite abrirlos y borrarlos, y permite borrar carpetas heredadas.

#### 16.3.2 Corrección de mojibake

Siete textos de la interfaz estaban doble-codificados y se mostraban rotos: `GestiÃ³n de bots`, `estÃ¡ listo`, `SesiÃ³n:` (×5).

Además, la función `fixMojibake()` estaba **rota de la misma forma**: sus propias literales se habían doble-codificado, de modo que convertía `ÃƒÂ¡` en `Ã¡` en lugar de en `á`. No arreglaba nada.

Se sustituyó por un mapa generado programáticamente (19 pares) más una expresión regular:

```js
const MOJIBAKE_MAP = { "Ã¡": "á", "Ã©": "é", "Ã³": "ó", /* ... 19 pares ... */ };
const MOJIBAKE_RE = new RegExp("...", "g");

function fixMojibake(input) {
  return String(input || "").replace(MOJIBAKE_RE, (m) => MOJIBAKE_MAP[m] || m);
}
```

Se omitieron tres caracteres (`Á`, `Í`, `”`) porque su segundo byte UTF-8 no existe en cp1252 y no tienen representación mojibake estable.

Verificado con 7 casos, todos correctos: `Â¿QuÃ© tal?` → `¿Qué tal?`, `AcciÃ³n, EspaÃ±a, ÃšLTIMO` → `Acción, España, ÚLTIMO`.

#### 16.3.3 Subida de archivos: el fallo de ingestión ya no oculta el archivo

`uploadAndIngestFiles()` se reestructuró en tres fases:

1. **Subida a S3** — si falla, es fatal y se reporta como tal.
2. **Ingestión** — si falla, mensaje honesto: *"Archivo subido. No se pudo confirmar el estado de la ingestión, pero suele indexarse igual en ~1 min"*.
3. **Refresco de la lista** — se ejecuta **siempre**, pase lo que pase en la fase 2.

Antes, un fallo en la ingestión lanzaba una excepción que abortaba la función antes de refrescar, produciendo el doble síntoma de error rojo + lista vacía, pese a que el archivo sí estaba subido.

#### 16.3.4 Referencias del chat: enlaces al documento original

`_fetchBotFileUrls()` recorría `data.items`, propiedad que **dejó de existir** cuando `/files` pasó a devolver `{ tree, unassigned, total }` en la sesión del 2026-05-03. El mapa nombre→URL salía siempre vacío y las referencias nunca se convertían en enlaces.

Ahora recorre la estructura real:

```js
addFiles(data.unassigned);
for (const client of (data.tree || [])) {
  addFiles(client.files);
  for (const proj of (client.children || [])) addFiles(proj.files);
}
```

Añadidos también:

- `_prettyFileName()`: quita el prefijo de timestamp y decodifica el `%XX`. La clave de emparejamiento sigue siendo el nombre crudo (`dataset.filename`), así que decodificar solo lo visible no rompe la búsqueda de URL.
- Caducidad de caché (`FILE_URL_CACHE_MS = 45 min`). Las URLs firmadas duran 1 h (`VIEW_URL_TTL`) pero se cacheaban indefinidamente, entregando enlaces muertos en pestañas abiertas mucho rato.

#### 16.3.5 RAG apagado en el primer mensaje

```js
// Antes
const { count } = await getBotFiles(botId);
return count > 0;                              // count === undefined -> false
```

`/files` nunca devolvió `count`. El resultado era `strictKb = false`, y `qai-chat-core` se saltaba el `retrieve()` por completo (línea 487), respondiendo solo con el modelo. Afectaba a la **primera** pregunta de cada carga de página; a partir de la segunda, `botFilesCountCache` ya estaba poblado y funcionaba.

```js
// Ahora
const { total } = await getBotFiles(botId);
return Number(total) > 0;
```

#### 16.3.6 Botón Enviar bloqueado permanentemente

`sendMessage()` activa `_waitingForBot = true` y deshabilita el botón, pero había salidas que no liberaban el bloqueo, obligando a recargar la página.

Se extrajo un helper único:

```js
function unlockSend() {
  _waitingForBot = false;
  const btn = $("sendMsgBtn");
  if (btn) btn.disabled = false;
}
```

Aplicado en 7 puntos. Se corrigieron dos agujeros:

- `if (!botId) return log("No se pudo resolver el bot de la sesion activa")` — salida temprana sin liberar.
- `ws.send()` sin protección: puede lanzar si el socket se cierra entre la comprobación de estado y el envío.

Auditadas todas las salidas posteriores al bloqueo: las tres liberan, y la ruta de éxito termina en `ws.send`, donde el desbloqueo corresponde a la respuesta del bot o al cierre del socket.

#### 16.3.7 XSS almacenado en el panel de administración

`renderAdminBots()` interpolaba sin escapar:

```js
<strong>${bot.name}</strong>
<div class="hint">${bot.botId}</div>
```

Cualquier usuario con `can_create_bots` podía inyectar HTML que se ejecutaba en la sesión de un administrador. Los tres campos pasan ahora por `escapeHtml()`.

---

### 16.4 Cambios en lambdas

#### `qai-list-bot-files` — nombres de archivo con `%XX`

`qai-get-upload-url` construye el S3 key con `urllib.parse.quote()`, lo que codifica los acentos. `_file_name()` devolvía el nombre crudo, mostrando `Contabilizaci%C3%B3n` en la interfaz.

```python
import urllib.parse

def _file_name(key):
    base = key.split("/")[-1]
    if "-" in base:
        parts = base.split("-", 1)
        if parts[0].isdigit():
            base = parts[1]
    # El key se genero con urllib.parse.quote en qai-get-upload-url;
    # hay que revertirlo para mostrar acentos en vez de %C3%B3 y similares.
    return urllib.parse.unquote(base)
```

Desplegada y verificada: el código en AWS coincide byte a byte con el local.

**Pendiente relacionado:** `get_source_name_from_item()` en `qai-chat-core` tiene el mismo problema para los nombres del panel de Referencias. No se tocó porque esos nombres se usan además como clave de emparejamiento con las URLs de descarga; decodificar en un solo lado rompería la correspondencia.

---

### 16.5 Sincronización de lambdas con AWS

Se descargaron las 18 funciones desplegadas y se compararon con la carpeta local. Resultado: 16 idénticas (4 de ellas diferían solo en finales de línea CRLF vs LF) y 2 en las que **la copia local iba por delante** de producción:

| Lambda | Diferencia |
|--------|-----------|
| `qai-ingest-docs` | Local tenía manejo de `ResourceNotFoundException` → `status: "CONFIG_ERROR"`, y devolvía 200 en vez de 502 en errores genéricos |
| `qai-session-attachments-status` | Local tenía el array `errorDetails` con el detalle por archivo fallido |

A petición del usuario se sobrescribió la carpeta local con las versiones de AWS. Respaldo de las versiones locales descartadas en el scratchpad de la sesión.

**Consecuencia pendiente:** `py.html` sigue esperando `CONFIG_ERROR` y `errorDetails`, que ahora no existen en ninguno de los dos lados. Los síntomas son menores (mensaje de error genérico en vez de diagnóstico, y adjuntos fallidos sin nombre de archivo).

**Aviso sobre `MANUAL PARA OBTENER LOS LAMBDA ACTUALES.txt`:** el script hace `unzip` directamente sobre `lambdas_qai` y sobrescribe sin avisar. Descargar siempre primero a una carpeta temporal y comparar con `diff`.

---

### 16.6 Cambios de infraestructura

#### IP del EC2

La instancia `clubgenai-app` (`i-0668084abcdedb36d`) **no tiene IP elástica**, por lo que cambia de IP pública cada vez que se detiene y arranca.

| | Valor |
|---|---|
| IP anterior | `<IP_PUBLICA_EC2>` |
| IP actual | `<IP_PUBLICA_EC2>` |
| IP privada (estable) | `172.31.29.179` |

No se pudo asignar una Elastic IP: las 3 direcciones de la cuenta están en uso por interfaces de RDS de otros proyectos (`devflow-db`, `polleria-db`, `scl-cms-db`), y pertenecen al servicio RDS. Haría falta asignar una nueva.

#### Security group — acceso SSH

`sg-075c6b10c84be187a` permite SSH desde una sola IP. El ISP del usuario rotó la suya, bloqueando el acceso.

| Acción | CIDR |
|--------|------|
| Revocada | `38.250.154.87/32` |
| Autorizada | `38.250.154.72/32` |

Para diagnosticar este caso en el futuro, comparar la salida de `curl https://checkip.amazonaws.com` con las reglas del puerto 22 del security group.

#### `.gitignore`

Ampliado para cubrir `Access key.txt` (que contenía una access key de AWS en texto plano y **no** estaba ignorada), además de patrones genéricos para credenciales y respaldos. Se verificó que nada sensible llegó a estar rastreado en git en ningún momento del historial.

---

### 16.7 Diagnósticos — problemas que resultaron no ser bugs

#### "Internal Server Error" al subir archivos a la KB

**No era un fallo de subida.** `qai-ingest-docs` tiene el timeout por defecto de **3 segundos**. Alcanza a enviar la orden a Bedrock —los jobs arrancan y completan— pero muere antes de poder responder. API Gateway devuelve 500 y el frontend lo presentaba como si el archivo se hubiera perdido.

Evidencia en CloudWatch: `Duration: 3000.00 ms  Status: timeout`, y en Bedrock el job correspondiente en `COMPLETE` con `numberOfNewDocumentsIndexed: 1`.

Mitigado en el frontend (16.3.3). **La causa raíz sigue pendiente**: subir el timeout de la lambda.

#### "Eso no está en su base de conocimiento" en un bot recién creado

**No era un fallo del bot.** El PDF de 3.3 MB tardó ~9 minutos en indexarse:

| Hora | Evento |
|------|--------|
| 20:54:31 | PDF subido a S3 |
| 20:54:46 | Job de ingestión arranca |
| 21:01:11–21:01:33 | Preguntas del usuario — índice aún vacío |
| 21:03:54 | Job completa, `numberOfNewDocumentsIndexed: 1` |

Comprobado tras completar: la misma consulta con el mismo filtro devuelve 3 fragmentos con scores 0.59–0.61.

El mensaje de la interfaz promete "~1 min", lo que induce a error con archivos grandes.

#### El filtro "no responde temas ajenos" no existe como mecanismo

Comprobación: con la consulta `"quien es bill gates"` y el filtro `botId` del asistente de derecho penal, Bedrock devuelve **3 chunks igual**. La búsqueda vectorial entrega siempre los vecinos más cercanos; no tiene noción de relevancia absoluta.

Lo único que evita que el bot responda fuera de tema es la instrucción en `qai-chat-core` (línea 660):

> *"Si la respuesta no aparece en el contexto, responde EXACTAMENTE: Eso no esta en su base de conocimiento."*

Depende por completo de que el modelo obedezca. **Recomendación:** descartar en `qai-chat-core` los chunks por debajo de un umbral de score (~0.45–0.50) antes de construir el contexto. Es determinista, a diferencia de reforzar el prompt.

---

### 16.8 Archivos modificados

| Archivo | Cambio |
|---------|--------|
| `server.js` | **Modificado** — proxy `/api/gw/*` con `requireAuth` + SigV4 (523 → 586 líneas) |
| `py.html` | **Modificado** — 7 correcciones (ver 16.3) |
| `sesionUsuarios.html` | **Modificado** — apunta al proxy |
| `lambdas_qai/qai-list-bot-files/lambda_function.py` | **Modificado y desplegado** — `unquote` en nombres |
| `infra/iam-ec2-invoke-api.json` | **Nuevo** — política IAM del proxy |
| `.gitignore` | **Modificado** — cubre credenciales |
| `manual para subir cambios.txt` | **Reescrito** — IP nueva, rutas por tipo de archivo, problemas frecuentes |
| `lambdas_qai/*` (18) | **Sincronizados** con AWS |

Respaldos creados: `server.js.orig`, `py.html.bak` (en el EC2), `manual para subir cambios.txt.bak`, `DOCUMENTACION_TECNICA_QAI.md.bak`.

---

### 16.9 Pendientes

#### Seguridad

| # | Pendiente | Nota |
|---|-----------|------|
| 1 | **Rotar la access key de AWS** | `Access key.txt` sigue en texto plano en una carpeta sincronizada a OneDrive. El `.gitignore` evita subirla a git, pero no deshace la exposición. IAM → Users → `rodrigo` → Security credentials |
| 2 | **`can_create_bots` = control total** | `renderAdminBots()` lista todos los bots sin filtrar y las lambdas no validan propiedad. Ahora es barato de arreglar: la comprobación va en el proxy de Express, en un solo punto |
| 3 | **Estáticos sin `requireAuth`** | `express.static` y las rutas `/py.html`, `/app/chat`, `/sesionUsuarios` sirven el HTML del panel a cualquiera |

#### Operación

> **Resuelto el mismo día.** Los tres timeouts se aplicaron durante la migración (ver 17.9). Se mantiene el detalle original por contexto.

Timeouts de lambda, todos en el valor por defecto de 3 s:

```powershell
aws lambda update-function-configuration --function-name qai-ingest-docs --timeout 30
aws lambda update-function-configuration --function-name qai-delete-bot --timeout 120
aws lambda update-function-configuration --function-name qai-list-bot-files --timeout 15
```

- `qai-ingest-docs`: elimina de raíz el error falso al ingerir.
- `qai-delete-bot`: **el más urgente**. En 3 s debe borrar los archivos S3 del bot, escanear la tabla de chats completa borrando uno por uno, y arrancar una re-sincronización de la KB. Con ~95 documentos se corta a la mitad, dejando el bot borrado pero los archivos vivos en S3 y en el índice, o al revés.
- `qai-list-bot-files`: ya alcanza 1637 ms de 3000 y crece con cada archivo.

#### Calidad

| Tema | Detalle |
|------|---------|
| Umbral de score en KB | Ver 16.7 |
| Carpetas huérfanas | `qai-delete-bot` no borra las entradas de `qai-kb-folders` del bot |
| Código muerto | `buildSessionAttachmentContext()` y toda su cadena de extracción no se llaman desde ningún sitio, pero `py.html` sigue cargando pdf.js, mammoth y tesseract.js en cada visita |
| Escaneos completos de DynamoDB | `/api/admin/chat-sessions` y `/api/me/chat-sessions` escanean `qai-chats` entera. Necesitan un GSI por `userEmail` |
| N+1 | `syncSessionsFromServer()` hace una petición por sesión, en serie |
| `qai-list-bots` | `table.scan()` sin paginación, se corta al 1 MB |
| `SESSION_SECRET` | Cae a `"change_me"` si falta la variable; debería fallar al arrancar |
| RDS | `ssl: { rejectUnauthorized: false }` en el pool de PostgreSQL |

---

## 17. Migración a Knowledge Base por bot — 2026-09-21

**Objetivo:** Sustituir la Knowledge Base única compartida por los 9 bots por una KB dedicada a cada bot, para lograr aislamiento real entre clientes, eliminar el bloqueo cruzado en las ingestiones y evitar que el tiempo de indexación crezca con el corpus total.

---

### 17.1 El problema

Existía **una sola Knowledge Base** (`<KNOWLEDGE_BASE_ID>`) con **un solo data source** (`ZE5NGSHOWQ`) apuntando a la raíz del bucket `qai-kb-docs`, sin `inclusionPrefixes`. Todos los bots compartían índice vectorial y solo los separaba un filtro de metadata `botId` en cada consulta.

Tres consecuencias medidas:

| Síntoma | Evidencia |
|---------|-----------|
| Indexación lentísima | Subir 7 PDFs (14 MB) tardó **41 minutos**: el job escaneaba los 102 documentos de todos los bots para indexar 7 |
| Bloqueo cruzado | Cuota AWS de **1 job de ingestión concurrente por data source**: subir a un bot impedía subir a cualquier otro |
| Sin aislamiento | Los documentos de Entel, Agrosuper y Camanchaca compartían índice vectorial; un fallo en el filtro de metadata los mezcla |

### 17.2 Las cuotas que decidieron la arquitectura

Verificadas con `service-quotas` contra la cuenta <AWS_ACCOUNT_ID>:

| Cuota | Valor | ¿Ajustable? | Implicación |
|-------|-------|-------------|-------------|
| Data sources por Knowledge Base | **5** | No | Descarta "un data source por bot": con 9 bots es inviable |
| Knowledge bases por cuenta | **100** | No | "Una KB por bot" escala hasta ~98 bots |
| Jobs de ingestión concurrentes por data source | **1** | No | Causa raíz del bloqueo cruzado |

**Coste:** S3 Vectors tiene 9 dimensiones de precio (`Vectors-TimedStorage-ByteHrs`, `Vectors-Put-Bytes`, `Vectors-Query-ProcessedBytes-Tier1/2/3`, `Vectors-Query-Returned-Bytes`, `Vectors-Request-Tier1/2/3`) y **todas se cobran por bytes o por petición: ninguna por índice ni por bucket**. Pasar de 1 a 9 índices no añade coste recurrente. El gasto real en S3 Vectors era de ~$0.002/mes.

El único coste de la migración fue recalcular los embeddings, estimado en **~$0.12** a partir del consumo real de Titan Embed v2.

---

### 17.3 Reducción previa a 3 bots

Antes de migrar se eliminaron 6 de los 9 bots por decisión de negocio, conservando los que tienen datos o uso reales.

**Conservados:**

| Bot | botId | Docs | Chats |
|-----|-------|------|-------|
| Bot comercial SCL Consultores RPA | `f2879d20-5962-4c80-af5a-19a8ffe957df` | 86 | 260 |
| AGENTE COMERCIO INTERNACIONAL | `a36a9f3b-eba4-4faf-a9ae-14a58cd8aef9` | 7 | 26 |
| AGENTE ACADÉMICO | `2029192b-8b52-45b1-8f35-cdc27c60ca17` | 0 | 131 |

**Eliminados:** ASISTENTE DE DERECHO PENAL (`ab516d9d`), Bot PRUEBA SCL Consultores RPA (`499abf29`), TestBot (`f925428b`), BOT MATEMATICA (`9e1cdb3f`) y dos `Agente Prueba` en borrador (`279e29d7`, `8884bf7b`).

Total retirado: **18 objetos de S3 y 40 conversaciones**. El bucket pasó de 204 a 186 objetos (93 documentos).

**Dato relevante:** borrar esos 6 bots NO aceleró la indexación de forma apreciable, porque el bot conservado concentra 86 de los 93 documentos. Lo que sí resolvió el problema fue la migración.

### 17.4 Bug encontrado: la re-sincronización al borrar nunca funcionó

Los 6 borrados devolvieron `ingestionJobId: null`. En CloudWatch:

```
INGESTION_START_ERROR: ResourceNotFoundException ...
DataSource with id <KNOWLEDGE_BASE_ID> is not found
```

`<KNOWLEDGE_BASE_ID>` es el ID de la **Knowledge Base**, no del data source. `qai-delete-bot` tenía:

```
KNOWLEDGE_BASE_ID = <KNOWLEDGE_BASE_ID>
DATA_SOURCE_ID    = <KNOWLEDGE_BASE_ID>   <-- incorrecto, debía ser ZE5NGSHOWQ
```

**Consecuencia histórica:** la re-sincronización de la KB al borrar un bot **nunca funcionó**. Todos los bots borrados en el pasado dejaron sus embeddings vivos en el índice, y la KB devolvía fragmentos de documentos inexistentes en S3. Como la lambda captura la excepción y solo la imprime, el borrado siempre reportaba éxito.

Corregido. Se lanzó una purga manual (job `Z3S8LA4PNL`) que eliminó **9 documentos del índice en 2.5 minutos** y dejó el índice consistente con S3.

---

### 17.5 Arquitectura resultante

```
qai-kb-docs (S3)                      qai-bot-vectors (S3 Vectors)
  bots/{botA}/docs/  ──► data source ──► index kb-{botA} ──► KB propia de A
  bots/{botB}/docs/  ──► data source ──► index kb-{botB} ──► KB propia de B
  bots/{botC}/docs/  ──► data source ──► index kb-{botC} ──► KB propia de C
```

Cada bot guarda su `knowledgeBaseId` y `dataSourceId` en `qai-bots`, y las lambdas los resuelven desde ahí.

| Bot | Knowledge Base | Data source | Índice vectorial |
|-----|----------------|-------------|------------------|
| AGENTE COMERCIO INTERNACIONAL | `CF06GNWD5M` | `OHEWUXATFE` | `kb-a36a9f3b-comercio` |
| Bot comercial SCL | `LSMRL2EZAF` | `CQS1CAA5XD` | `kb-comercial-scl` |
| AGENTE ACADÉMICO | `4FBQQZPYBV` | `GIZXY2GNJJ` | `kb-academico` |

Todos los índices: 1024 dimensiones, `float32`, distancia `euclidean`, cifrado AES256, con `AMAZON_BEDROCK_TEXT` y `AMAZON_BEDROCK_METADATA` como claves no filtrables. Chunking `FIXED_SIZE` de 1024 tokens con 20% de solape, igual que la KB original.

**Punto clave:** la estructura de S3 ya estaba particionada por bot (`bots/{botId}/docs/`), así que **no hubo que mover ni un archivo**. Cada data source nuevo apunta al prefijo que ya existía.

### 17.6 Obstáculo IAM resuelto

La política del rol `rol_base_de_conocimiento_raam` estaba atada al **ARN exacto** del índice antiguo:

```
Resource: arn:aws:s3vectors:...:bucket/bedrock-knowledge-base-2t482x/index/bedrock-knowledge-base-default-index
```

Cualquier índice nuevo daba `403 AccessDenied` al crear la KB. Se añadió la política inline **`QaiBotVectorIndexes`**, que cubre todos los índices del bucket dedicado:

```json
{
  "Sid": "IndicesPorBot",
  "Effect": "Allow",
  "Action": ["s3vectors:GetIndex", "s3vectors:QueryVectors", "s3vectors:PutVectors",
             "s3vectors:GetVectors", "s3vectors:DeleteVectors", "s3vectors:ListVectors"],
  "Resource": "arn:aws:s3vectors:us-east-1:<AWS_ACCOUNT_ID>:bucket/qai-bot-vectors/index/*",
  "Condition": { "StringEquals": { "aws:ResourceAccount": "<AWS_ACCOUNT_ID>" } }
}
```

El resto del rol ya servía: el trust policy acepta `knowledge-base/*` (cualquier KB nueva) y el acceso de lectura a `qai-kb-docs` estaba concedido.

Tras aplicar la política hay que contar con la **propagación de IAM**: el primer intento de crear la KB puede fallar con 403 aunque el permiso ya esté puesto.

---

### 17.7 Resultados medidos

| Operación | Antes (KB compartida) | Después (KB por bot) |
|-----------|----------------------|----------------------|
| Indexar 7 PDFs nuevos | **41 min** | **55 s** |
| Indexar 85 documentos | no medido | **54 s** |
| Re-escanear sin cambios | ~40 min | **4 s** |
| Ingestiones simultáneas | imposible (cuota de 1 por data source) | sí, una por bot |

La mejora es de **~45×** en el caso medido con los mismos archivos.

**Causa raíz aclarada:** Bedrock no hace una comprobación barata de metadatos al escanear un data source, sino que **relee cada documento en cada job**. Escanear los 95 documentos ajenos costaba esos ~40 minutos. Esto también explica por qué la purga (que solo borra vectores, sin calcular embeddings) tardó 2.5 minutos para 93 documentos.

**Verificación funcional**, invocando `qai-chat-core` directamente:

```
AGENTE COMERCIO INTERNACIONAL  source=kb  chunks=5
  "El valor FOB para envíos courier según la Guía Básica Aduanera 2022..."
Bot comercial SCL              source=kb  chunks=5
  "Se le realizó a Agrosuper la propuesta RPA Postventa DDA..."
```

### 17.8 Cambios en el código

**`qai-chat-core`** — nueva función `resolve_kb_id(bot_id)` que lee `knowledgeBaseId` de `qai-bots`, con caché a nivel de módulo y respaldo en la variable de entorno:

```python
def resolve_kb_id(bot_id):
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
```

**`qai-ingest-docs`** — lee `botId` de `pathParameters` y resuelve KB y data source desde el registro del bot.

**`qai-delete-bot`** — lee la KB del bot **antes** de borrar el registro, ya que desaparece al final de la función.

**`server.js`** — el endpoint `/api/kb/ingestion-status` acepta `?botId=` y resuelve la KB con `kbIdsForBot()`. Sin `botId` devuelve "sin job" en vez de consultar una KB ajena.

**`py.html`** — `fetchIngestionStatus()` envía el `botId` del bot seleccionado.

**Nota importante sobre el filtro:** el filtro de metadata `botId` en el `retrieve` **sigue funcionando** porque los `.metadata.json` conservan el atributo. Se mantiene por ahora, aunque ya es redundante: cada KB contiene solo documentos de su bot. Retirarlo queda pendiente.

### 17.9 Timeouts de lambda corregidos

Los tres estaban en el valor por defecto de 3 s:

| Lambda | Antes | Ahora | Motivo |
|--------|-------|-------|--------|
| `qai-delete-bot` | 3 s | **120 s** | Borra S3, escanea la tabla de chats y lanza re-sincronización. Sin esto, el borrado de 6 bots se habría cortado a mitad |
| `qai-ingest-docs` | 3 s | **30 s** | Agotaba el timeout y devolvía 500 aunque el job arrancaba bien en Bedrock |
| `qai-list-bot-files` | 3 s | **15 s** | Ya alcanzaba 1637 ms y crece con cada archivo |

### 17.10 Chatbot por defecto para todos los usuarios

Se estableció **AGENTE COMERCIO INTERNACIONAL** como bot por defecto de la plataforma.

**`server.js`:**
- Nueva variable `DEFAULT_BOT_ID` (por defecto `a36a9f3b-eba4-4faf-a9ae-14a58cd8aef9`), configurable por `.env`.
- El `INSERT` de usuario nuevo incluye `primary_bot_id`.
- Al entrar un usuario existente **sin** bot asignado, se le rellena automáticamente. Respeta a quien ya tenga uno.

**`scripts/asignar-bot-por-defecto.js`** — script de un solo uso para los usuarios ya registrados. Debe ejecutarse **desde el EC2**, porque la RDS `clubgenai-db` no es accesible desde fuera. Arranca en modo simulacro y solo escribe con `--aplicar`; con `--todos` reasigna también a quienes ya tienen otro bot.

---

### 17.11 Backup previo

Antes de cualquier borrado se tomó un respaldo completo en `_backup_2026-09-21/` (179 MB, excluido de git), verificado byte a byte:

| Contenido | Verificación |
|-----------|--------------|
| `dynamodb/` | 9 bots, 458 chats, 10 carpetas — sin paginación pendiente |
| `s3/` | **204/204 archivos, 184.583.238 bytes exactos** |
| `config/` | KB, data source, rutas y integraciones de API Gateway, política IAM, configuración de las 18 lambdas |
| `RESTAURAR.md` | Procedimiento de restauración |

### 17.12 Trampas operativas descubiertas

Documentadas porque volverán a aparecer:

**El AWS CLI trunca los JSON en silencio.** Los system prompts contienen emoji (🎯, 🤖) y el CLI v2 en Windows no puede escribirlos en la codificación de consola: aborta a mitad del volcado **devolviendo código de éxito**. El primer backup de `qai-chats` pesaba 1.735 bytes en vez de 1,1 MB. Antes de cualquier volcado:

```powershell
$env:AWS_PAGER = ""
$env:PYTHONUTF8 = "1"
chcp 65001
```

**`aws s3 sync` falla con acentos en nombres de carpeta.** Un archivo bajo `Contabilización_Factura_Aportes/` falló al descargarse; hubo que recuperarlo con `get-object` creando el directorio a mano.

**Git Bash reescribe rutas tipo Unix.** Los log groups (`/aws/lambda/...`) se convierten en rutas de Windows y el comando falla con `InvalidParameterException`. Solución: `export MSYS_NO_PATHCONV=1`.

**La IP pública del EC2 y la del cliente cambian.** La instancia no tiene Elastic IP y el security group solo autoriza una IP para SSH. Ambas cambiaron durante la sesión. Para desbloquearlo:

```powershell
$IP = (Invoke-RestMethod https://checkip.amazonaws.com).Trim()
aws ec2 authorize-security-group-ingress --group-id sg-075c6b10c84be187a --protocol tcp --port 22 --cidr "$IP/32"
```

---

### 17.13 Pendiente

| # | Tema | Detalle |
|---|------|---------|
| 1 | **Provisión automática de KB** | `qai-create-bot` **no** escribe `knowledgeBaseId`. Un bot nuevo cae al respaldo por variable de entorno, que apunta a la KB compartida antigua: sin aislamiento y de vuelta a los 40 minutos. Hace falta una lambda `qai-provision-kb` invocada de forma asíncrona, con `kbStatus: CREATING/READY`, bloqueo de subida hasta que esté lista, y permisos `s3vectors` para el rol de las lambdas (hoy solo tiene `AmazonBedrockFullAccess`). Mientras tanto, cada bot nuevo necesita provisión manual |
| 2 | **Borrar la KB compartida `<KNOWLEDGE_BASE_ID>`** | Se conservó como red de seguridad. Borrar tras verificar los 3 bots en uso real, junto con su data source y su índice vectorial |
| 3 | **`qai-delete-bot` debe destruir la KB del bot** | Si no, cada bot borrado dejará una KB y un índice huérfanos |
| 4 | **Retirar el filtro `botId`** de `qai-chat-core` | Ya es redundante con KBs separadas |
| 5 | **Archivo que supera el límite** | `BASE INSTALADA FINAL MARZO 1.ppsx` (60.1 MB) excede el máximo de 50 MB de Bedrock y nunca se ha indexado, ni antes ni después de la migración. Hay que partirlo si su contenido importa |
| 6 | **Umbral de score en la recuperación** | Sigue pendiente de la auditoría (ver 16.7) |
