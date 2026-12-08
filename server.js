require("dotenv").config();
const express = require("express");
const session = require("express-session");
const pgSession = require("connect-pg-simple")(session);
const passport = require("passport");
const GoogleStrategy = require("passport-google-oauth20").Strategy;
const { Pool } = require("pg");
const { DynamoDBClient } = require("@aws-sdk/client-dynamodb");
const { DynamoDBDocumentClient, ScanCommand, GetCommand, BatchWriteCommand } = require("@aws-sdk/lib-dynamodb");
const aws4 = require("aws4");
const { defaultProvider } = require("@aws-sdk/credential-provider-node");
const { BedrockAgentClient, ListIngestionJobsCommand } = require("@aws-sdk/client-bedrock-agent");

const app = express();
app.use(express.json());

const {
  PORT = 3001,
  GOOGLE_CLIENT_ID,
  GOOGLE_CLIENT_SECRET,
  GOOGLE_CALLBACK_URL,
  SESSION_SECRET,
  DB_HOST,
  DB_PORT = 5432,
  DB_NAME = "postgres",
  DB_USER,
  DB_PASSWORD,
  ADMIN_EMAIL = "admin@ejemplo.com",
  DYNAMO_REGION = "us-east-1",
  DYNAMO_CHATS_TABLE = "qai-chats",
  // Bot que se asigna por defecto a todo usuario que entra sin uno.
  // Hoy: AGENTE COMERCIO INTERNACIONAL.
  DEFAULT_BOT_ID = "a36a9f3b-eba4-4faf-a9ae-14a58cd8aef9"
} = process.env;

const pool = new Pool({
  host: DB_HOST,
  port: Number(DB_PORT),
  database: DB_NAME,
  user: DB_USER,
  password: DB_PASSWORD,
  ssl: { rejectUnauthorized: false }
});

const ddbClient = new DynamoDBClient({ region: DYNAMO_REGION });
const ddb = DynamoDBDocumentClient.from(ddbClient);

app.set("trust proxy", 1);

app.use(
  session({
    store: new pgSession({
      pool,
      tableName: "session",
      createTableIfMissing: true
    }),
    secret: SESSION_SECRET || "change_me",
    resave: false,
    saveUninitialized: false,
    cookie: {
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      maxAge: 1000 * 60 * 60 * 24 * 7
    }
  })
);

app.use(passport.initialize());
app.use(passport.session());

passport.serializeUser((user, done) => done(null, user.id));

passport.deserializeUser(async (id, done) => {
  try {
    const { rows } = await pool.query(
      `SELECT id, google_sub, email, name, role, can_create_bots, primary_bot_id, created_at, updated_at
       FROM users
       WHERE id = $1`,
      [id]
    );
    done(null, rows[0] || null);
  } catch (e) {
    done(e, null);
  }
});

passport.use(
  new GoogleStrategy(
    {
      clientID: GOOGLE_CLIENT_ID,
      clientSecret: GOOGLE_CLIENT_SECRET,
      callbackURL: GOOGLE_CALLBACK_URL
    },
    async (_accessToken, _refreshToken, profile, done) => {
      try {
        const googleSub = profile.id;
        const email = profile.emails?.[0]?.value || null;
        const name = profile.displayName || null;

        if (!email) return done(new Error("Google no devolvio email"));

        const isMainAdmin =
          String(email).toLowerCase() === String(ADMIN_EMAIL).toLowerCase();

        const existing = await pool.query(
          `SELECT id, email, role, can_create_bots, primary_bot_id
           FROM users
           WHERE google_sub = $1 OR email = $2
           LIMIT 1`,
          [googleSub, email]
        );

        if (existing.rows.length) {
          const current = existing.rows[0];
          const nextRole = isMainAdmin ? "admin" : current.role;
          const nextCanCreate = isMainAdmin ? true : current.can_create_bots;
          // Red de seguridad: nadie se queda sin chatbot. Si ya tiene uno
          // asignado se respeta; solo rellenamos cuando esta vacio.
          const nextPrimaryBot = current.primary_bot_id || DEFAULT_BOT_ID || null;

          const updated = await pool.query(
            `UPDATE users
             SET google_sub = $1,
                 email = $2,
                 name = $3,
                 role = $4,
                 can_create_bots = $5,
                 primary_bot_id = $6,
                 updated_at = now()
             WHERE id = $7
             RETURNING id, google_sub, email, name, role, can_create_bots, primary_bot_id, created_at, updated_at`,
            [googleSub, email, name, nextRole, nextCanCreate, nextPrimaryBot, current.id]
          );
          return done(null, updated.rows[0]);
        }

        const role = isMainAdmin ? "admin" : "user";
        const canCreate = isMainAdmin ? true : false;

        const created = await pool.query(
          `INSERT INTO users (google_sub, email, name, role, can_create_bots, primary_bot_id)
           VALUES ($1, $2, $3, $4, $5, $6)
           RETURNING id, google_sub, email, name, role, can_create_bots, primary_bot_id, created_at, updated_at`,
          [googleSub, email, name, role, canCreate, DEFAULT_BOT_ID || null]
        );

        return done(null, created.rows[0]);
      } catch (e) {
        return done(e, null);
      }
    }
  )
);

function requireAuth(req, res, next) {
  if (req.isAuthenticated && req.isAuthenticated()) return next();
  return res.status(401).json({ error: "No autenticado" });
}

function requireAdmin(req, res, next) {
  if (req.user?.role === "admin") return next();
  return res.status(403).json({ error: "Solo admin" });
}

async function scanAll(params) {
  let items = [];
  let ExclusiveStartKey = undefined;
  do {
    const out = await ddb.send(
      new ScanCommand({
        ...params,
        ExclusiveStartKey
      })
    );
    items = items.concat(out.Items || []);
    ExclusiveStartKey = out.LastEvaluatedKey;
  } while (ExclusiveStartKey);
  return items;
}

app.get("/health", (_req, res) => {
  res.json({ ok: true, service: "clubgenai-auth-api" });
});

app.get("/auth/google", passport.authenticate("google", { scope: ["profile", "email"] }));

app.get(
  "/auth/google/callback",
  // Al fallar vuelve a la pantalla de acceso, que pinta el aviso segun ?error.
  passport.authenticate("google", { failureRedirect: "/entrar?error=google_auth" }),
  (_req, res) => {
    res.redirect("/py.html");
  }
);

app.post("/auth/logout", (req, res) => {
  req.logout(() => {
    req.session.destroy(() => {
      res.clearCookie("connect.sid");
      res.json({ ok: true });
    });
  });
});

app.get("/api/me", requireAuth, (req, res) => {
  res.json({
    id: req.user.id,
    email: req.user.email,
    name: req.user.name,
    role: req.user.role,
    can_create_bots: req.user.can_create_bots,
    primary_bot_id: req.user.primary_bot_id || null
  });
});

app.get("/api/me/chat-config", requireAuth, (req, res) => {
  res.json({
    user: {
      id: req.user.id,
      email: req.user.email,
      name: req.user.name,
      role: req.user.role
    },
    primary_bot_id: req.user.primary_bot_id || null
  });
});

app.get("/api/admin/users", requireAuth, requireAdmin, async (_req, res) => {
  try {
    const { rows } = await pool.query(
      `SELECT id, email, name, role, can_create_bots, primary_bot_id, created_at, updated_at
       FROM users
       ORDER BY created_at DESC`
    );
    res.json({ items: rows });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

app.patch("/api/admin/users/:id/permissions", requireAuth, requireAdmin, async (req, res) => {
  try {
    const targetId = req.params.id;
    const { role, can_create_bots } = req.body || {};

    const beforeRes = await pool.query(
      `SELECT id, email, role, can_create_bots
       FROM users
       WHERE id = $1`,
      [targetId]
    );

    if (!beforeRes.rows.length) {
      return res.status(404).json({ error: "Usuario no encontrado" });
    }

    const before = beforeRes.rows[0];
    const targetEmail = String(before.email || "").toLowerCase();
    const mainAdminEmail = String(ADMIN_EMAIL).toLowerCase();

    const nextRole = role ?? before.role;
    const nextCanCreate =
      typeof can_create_bots === "boolean" ? can_create_bots : before.can_create_bots;

    if (!["admin", "user"].includes(nextRole)) {
      return res.status(400).json({ error: "role invalido" });
    }

    if (targetEmail === mainAdminEmail) {
      if (nextRole !== "admin") {
        return res.status(400).json({ error: "No se puede bajar rol al admin principal" });
      }
      if (nextCanCreate !== true) {
        return res
          .status(400)
          .json({ error: "No se puede quitar permiso de crear bots al admin principal" });
      }
    }

    const upd = await pool.query(
      `UPDATE users
       SET role = $1, can_create_bots = $2, updated_at = now()
       WHERE id = $3
       RETURNING id, email, name, role, can_create_bots, primary_bot_id, created_at, updated_at`,
      [nextRole, nextCanCreate, targetId]
    );

    await pool.query(
      `INSERT INTO permission_audit
        (target_user_id, changed_by_user_id, old_role, new_role, old_can_create_bots, new_can_create_bots)
       VALUES ($1, $2, $3, $4, $5, $6)`,
      [targetId, req.user.id, before.role, nextRole, before.can_create_bots, nextCanCreate]
    );

    res.json(upd.rows[0]);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

app.patch("/api/admin/users/:id/primary-bot", requireAuth, requireAdmin, async (req, res) => {
  try {
    const targetId = String(req.params.id || "").trim();
    const botIdRaw = req.body?.primary_bot_id;
    const primaryBotId = botIdRaw ? String(botIdRaw).trim() : null;

    const before = await pool.query(
      `SELECT id, email, primary_bot_id
       FROM users
       WHERE id = $1`,
      [targetId]
    );
    if (!before.rows.length) {
      return res.status(404).json({ error: "Usuario no encontrado" });
    }

    const upd = await pool.query(
      `UPDATE users
       SET primary_bot_id = $1, updated_at = now()
       WHERE id = $2
       RETURNING id, email, name, role, can_create_bots, primary_bot_id, created_at, updated_at`,
      [primaryBotId, targetId]
    );

    res.json(upd.rows[0]);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/**
 * Admin: sesiones agrupadas por usuario + sessionId
 */
app.get("/api/admin/chat-sessions", requireAuth, requireAdmin, async (_req, res) => {
  try {
    const rows = await scanAll({
      TableName: DYNAMO_CHATS_TABLE,
      ProjectionExpression: "sessionId, userEmail, userName, createdAt, botId"
    });

    const map = new Map();

    for (const r of rows) {
      if (!r.sessionId) continue;
      const email = String(r.userEmail || "desconocido").toLowerCase();
      const key = `${email}#${r.sessionId}`;
      const created = Number(r.createdAt || 0);

      if (!map.has(key)) {
        map.set(key, {
          userEmail: email,
          userName: r.userName || "",
          sessionId: r.sessionId,
          botId: r.botId || "",
          lastAt: created,
          messages: 1
        });
      } else {
        const prev = map.get(key);
        prev.messages += 1;
        if (created > prev.lastAt) prev.lastAt = created;
      }
    }

    const items = Array.from(map.values()).sort((a, b) => b.lastAt - a.lastAt);
    res.json({ items });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/**
 * Admin: mensajes de una sesión (opcional filtro por userEmail)
 */
app.get("/api/admin/chat-sessions/:sessionId/messages", requireAuth, requireAdmin, async (req, res) => {
  try {
    const sessionId = String(req.params.sessionId || "").trim();
    const userEmail = String(req.query.userEmail || "").trim().toLowerCase();

    if (!sessionId) {
      return res.status(400).json({ error: "sessionId requerido" });
    }

    const items = await scanAll({
      TableName: DYNAMO_CHATS_TABLE,
      FilterExpression: userEmail
        ? "sessionId = :sid AND userEmail = :u"
        : "sessionId = :sid",
      ExpressionAttributeValues: userEmail
        ? { ":sid": sessionId, ":u": userEmail }
        : { ":sid": sessionId }
    });

    items.sort((a, b) => Number(a.createdAt || 0) - Number(b.createdAt || 0));

    const messages = items.map((it) => ({
      chatId: it.chatId,
      createdAt: it.createdAt,
      userEmail: it.userEmail || "desconocido",
      userName: it.userName || "",
      botId: it.botId || "",
      userMessage: it.userMessage || "",
      assistantMessage: it.assistantMessage || "",
      assistantSources: it.assistantSources || [],
      source: it.source || ""
    }));

    res.json({
      sessionId,
      userEmail: userEmail || null,
      count: messages.length,
      messages
    });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/**
 * User: sesiones propias (multidispositivo)
 */
app.get("/api/me/chat-sessions", requireAuth, async (req, res) => {
  try {
    const userEmail = String(req.user?.email || "").trim().toLowerCase();
    if (!userEmail) return res.json({ items: [] });

    const rows = await scanAll({
      TableName: DYNAMO_CHATS_TABLE,
      FilterExpression: "userEmail = :u",
      ExpressionAttributeValues: { ":u": userEmail },
      ProjectionExpression: "sessionId, userEmail, userName, createdAt, botId, userMessage"
    });

    const map = new Map();

    for (const r of rows) {
      const sid = String(r.sessionId || "").trim();
      if (!sid) continue;

      const created = Number(r.createdAt || 0);
      const titleCandidate = String(r.userMessage || "").trim().replace(/\s+/g, " ");
      const title = titleCandidate ? titleCandidate.slice(0, 34) : "Conversacion";

      if (!map.has(sid)) {
        map.set(sid, {
          sessionId: sid,
          botId: r.botId || "",
          userEmail,
          userName: r.userName || "",
          lastAt: created,
          messages: 1,
          title
        });
      } else {
        const prev = map.get(sid);
        prev.messages += 1;
        if (created > prev.lastAt) prev.lastAt = created;
      }
    }

    const items = Array.from(map.values()).sort((a, b) => b.lastAt - a.lastAt);
    res.json({ items });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/**
 * User: borrar una de sus propias conversaciones
 *
 * Sin esto, borrar en el navegador no sirve de nada: syncSessionsFromServer()
 * la vuelve a traer de DynamoDB en la siguiente carga.
 *
 * El filtro por userEmail es la barrera de seguridad: un usuario solo puede
 * borrar mensajes suyos, aunque adivine el sessionId de otro.
 */
app.delete("/api/me/chat-sessions/:sessionId", requireAuth, async (req, res) => {
  try {
    const sessionId = String(req.params.sessionId || "").trim();
    const userEmail = String(req.user?.email || "").trim().toLowerCase();
    if (!sessionId || !userEmail) {
      return res.status(400).json({ error: "Datos invalidos" });
    }

    const items = await scanAll({
      TableName: DYNAMO_CHATS_TABLE,
      FilterExpression: "sessionId = :sid AND userEmail = :u",
      ExpressionAttributeValues: { ":sid": sessionId, ":u": userEmail },
      ProjectionExpression: "chatId"
    });

    const ids = items.map((i) => i.chatId).filter(Boolean);

    // BatchWrite admite 25 por peticion.
    for (let i = 0; i < ids.length; i += 25) {
      await ddb.send(new BatchWriteCommand({
        RequestItems: {
          [DYNAMO_CHATS_TABLE]: ids.slice(i, i + 25).map((chatId) => ({
            DeleteRequest: { Key: { chatId } }
          }))
        }
      }));
    }

    res.json({ ok: true, sessionId, deleted: ids.length });
  } catch (e) {
    console.error("DELETE_SESSION_ERROR", e && e.message);
    res.status(500).json({ error: e.message });
  }
});

/**
 * User: mensajes de su propia sesión
 */
app.get("/api/me/chat-sessions/:sessionId/messages", requireAuth, async (req, res) => {
  try {
    const sessionId = String(req.params.sessionId || "").trim();
    const userEmail = String(req.user?.email || "").trim().toLowerCase();

    if (!sessionId || !userEmail) {
      return res.status(400).json({ error: "Datos invalidos" });
    }

    const items = await scanAll({
      TableName: DYNAMO_CHATS_TABLE,
      FilterExpression: "sessionId = :sid AND userEmail = :u",
      ExpressionAttributeValues: { ":sid": sessionId, ":u": userEmail }
    });

    items.sort((a, b) => Number(a.createdAt || 0) - Number(b.createdAt || 0));

    const messages = items.map((it) => ({
      chatId: it.chatId,
      createdAt: it.createdAt,
      botId: it.botId || "",
      userMessage: it.userMessage || "",
      assistantMessage: it.assistantMessage || "",
      assistantSources: it.assistantSources || [],
      source: it.source || ""
    }));

    res.json({
      sessionId,
      userEmail,
      count: messages.length,
      messages
    });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/* ---------------------------------------------------------------------------
 * Proxy autenticado hacia la API HTTP de API Gateway.
 *
 * El navegador ya NO habla directo con execute-api. Pide a /api/gw/... en este
 * mismo origen, con su cookie de sesion, y Express reenvia la peticion firmada
 * con el rol IAM de la instancia (ROLE-EC2-QAI).
 *
 * Firmamos siempre. Mientras las rutas de la API sigan en AuthorizationType
 * NONE la firma se ignora; en cuanto pasen a AWS_IAM empieza a validarse y la
 * API deja de ser invocable por nadie mas. Asi no hace falta redesplegar.
 * ------------------------------------------------------------------------- */

const GW_HOST = String(process.env.GW_HOST || "<API_GATEWAY_ID>.execute-api.us-east-1.amazonaws.com").trim();
const GW_STAGE = String(process.env.GW_STAGE || "dev").trim().replace(/^\/+|\/+$/g, "");
const GW_REGION = String(process.env.GW_REGION || DYNAMO_REGION || "us-east-1").trim();

const gwCredentials = defaultProvider();

app.use("/api/gw", requireAuth, async (req, res) => {
  try {
    // Dentro de app.use, req.url ya viene sin el prefijo /api/gw (incluye query).
    const suffix = req.url.startsWith("/") ? req.url : "/" + req.url;
    const gwPath = "/" + GW_STAGE + suffix;

    const sendsBody = req.method !== "GET" && req.method !== "HEAD";
    const body = sendsBody ? JSON.stringify(req.body || {}) : undefined;

    const signed = aws4.sign(
      {
        host: GW_HOST,
        method: req.method,
        path: gwPath,
        service: "execute-api",
        region: GW_REGION,
        headers: sendsBody ? { "content-type": "application/json" } : {},
        body
      },
      await gwCredentials()
    );

    // Pasamos solo las cabeceras de firma. Host y Content-Length las gestiona fetch.
    const headers = {};
    for (const k of ["authorization", "x-amz-date", "x-amz-security-token", "x-amz-content-sha256", "content-type"]) {
      const v = signed.headers[k] || signed.headers[k.replace(/(^|-)([a-z])/g, (m) => m.toUpperCase())];
      if (v) headers[k] = v;
    }

    const upstream = await fetch("https://" + GW_HOST + gwPath, { method: req.method, headers, body });
    const text = await upstream.text();

    res
      .status(upstream.status)
      .type(upstream.headers.get("content-type") || "application/json")
      .send(text);
  } catch (e) {
    console.error("GW_PROXY_ERROR", req.method, req.url, e && e.message);
    res.status(502).json({ error: "Error hablando con la API interna", detail: String(e && e.message) });
  }
});

/* ---------------------------------------------------------------------------
 * Estado de indexacion de la Knowledge Base.
 *
 * Bedrock tarda entre minutos y decenas de minutos en indexar documentos
 * recien subidos. Sin este endpoint el usuario no tiene forma de saber si el
 * bot ya puede responder sobre ellos, y concluye que esta roto.
 *
 * OJO: hay UNA sola Knowledge Base y UN solo data source para todos los bots,
 * asi que un job cubre el bucket entero. "running" es global, no por bot.
 * ------------------------------------------------------------------------- */

const KB_ID = String(process.env.KNOWLEDGE_BASE_ID || "").trim();
const KB_DATA_SOURCE_ID = String(process.env.KB_DATA_SOURCE_ID || "").trim();
const DYNAMO_BOTS_TABLE = String(process.env.DYNAMO_BOTS_TABLE || "qai-bots").trim();
const bedrockAgent = new BedrockAgentClient({ region: GW_REGION });

// Cada bot tiene su propia Knowledge Base, guardada en qai-bots. Sin botId no
// hay nada que consultar: devolvemos "sin job" en vez de mirar una KB ajena.
async function kbIdsForBot(botId) {
  if (!botId) return { kb: KB_ID, ds: KB_DATA_SOURCE_ID };
  try {
    const out = await ddb.send(new GetCommand({ TableName: DYNAMO_BOTS_TABLE, Key: { botId } }));
    const it = out.Item || {};
    return {
      kb: String(it.knowledgeBaseId || KB_ID).trim(),
      ds: String(it.dataSourceId || KB_DATA_SOURCE_ID).trim()
    };
  } catch (e) {
    console.error("KB_LOOKUP_ERROR", e && e.message);
    return { kb: KB_ID, ds: KB_DATA_SOURCE_ID };
  }
}

app.get("/api/kb/ingestion-status", requireAuth, async (req, res) => {
  try {
    const { kb, ds } = await kbIdsForBot(String(req.query.botId || "").trim());
    if (!kb || !ds) {
      return res.json({ running: false, status: "NONE", scanned: 0, indexed: 0, failed: 0 });
    }

    const out = await bedrockAgent.send(new ListIngestionJobsCommand({
      knowledgeBaseId: kb,
      dataSourceId: ds,
      maxResults: 5,
      sortBy: { attribute: "STARTED_AT", order: "DESCENDING" }
    }));

    const jobs = out.ingestionJobSummaries || [];
    const latest = jobs[0] || null;
    const running = jobs.some((j) => j.status === "IN_PROGRESS" || j.status === "STARTING");
    const st = (latest && latest.statistics) || {};

    res.json({
      running,
      knowledgeBaseId: kb,
      status: latest ? latest.status : "NONE",
      jobId: latest ? latest.ingestionJobId : null,
      startedAt: latest ? latest.startedAt : null,
      updatedAt: latest ? latest.updatedAt : null,
      scanned: st.numberOfDocumentsScanned || 0,
      indexed: st.numberOfNewDocumentsIndexed || 0,
      failed: st.numberOfDocumentsFailed || 0
    });
  } catch (e) {
    console.error("KB_STATUS_ERROR", e && e.message);
    res.status(502).json({ error: "No se pudo consultar el estado de indexacion", detail: String(e && e.message) });
  }
});

/* ---------------------------------------------------------------------------
 * Pagina principal publica (landing de Comercio Exterior)
 *
 * clubgenai.com sirve ahora la landing en vez de saltar directo al login.
 * Es una SPA compilada (React) que vive aparte de public/ para que sus
 * assets en /static no se mezclen con las paginas de la aplicacion.
 *
 * Sus botones -Consultar al agente, Probar el agente- apuntan a /entrar.
 * ------------------------------------------------------------------------- */

const LANDING_DIR = process.env.LANDING_DIR || "/var/www/clubgenai/landing";

// index:false para que no capture "/" antes de tiempo: lo servimos abajo
// explicitamente y asi el orden de rutas queda a la vista.
app.use(express.static(LANDING_DIR, { index: false }));
app.use(express.static("/var/www/clubgenai/public"));

// Punto de entrada unico desde la landing. Si ya hay sesion entra directo al
// chat; si no, muestra la pantalla de acceso.
//
// Antes saltaba directo a /auth/google. El formulario de Google, sin contexto
// previo, se lee como "entra con tu cuenta" y no deja ver que quien llega por
// primera vez tambien puede pasar: la cuenta se crea sola en la estrategia de
// Passport. La pantalla intermedia existe para decir eso en voz alta.
app.get("/entrar", (req, res) => {
  if (req.isAuthenticated && req.isAuthenticated()) {
    return res.redirect("/app/chat");
  }
  return res.sendFile("/var/www/clubgenai/public/acceder.html");
});

// La SPA tenia una ruta /agent de marcador de posicion; la mandamos al flujo real.
app.get("/agent", (_req, res) => res.redirect("/entrar"));

app.get("/", (_req, res) => {
  res.sendFile(LANDING_DIR + "/index.html");
});

app.get("/py.html", (_req, res) => {
  res.sendFile("/var/www/clubgenai/public/py.html");
});

app.get("/app/chat", (_req, res) => {
  res.sendFile("/var/www/clubgenai/public/py.html");
});

app.get("/app/chat/:sessionId", (_req, res) => {
  res.sendFile("/var/www/clubgenai/public/py.html");
});

app.get("/sesionUsuarios", (_req, res) => {
  res.sendFile("/var/www/clubgenai/public/sesionUsuarios.html");
});

app.listen(Number(PORT), () => {
  console.log("Server running on port " + PORT);
});
