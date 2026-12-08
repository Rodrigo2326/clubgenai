/**
 * Asigna un chatbot principal a los usuarios existentes.
 *
 * Uso, DESDE EL EC2 (la RDS no es accesible desde fuera):
 *
 *   cd /var/www/clubgenai
 *   node asignar-bot-por-defecto.js            # simulacro, no escribe nada
 *   node asignar-bot-por-defecto.js --aplicar  # ejecuta el UPDATE
 *
 * Por defecto solo rellena a quien NO tiene bot. Para reasignar a TODOS,
 * incluidos los que ya tienen otro bot, añade --todos.
 */

require("dotenv").config();
const { Pool } = require("pg");

const BOT_ID = process.env.DEFAULT_BOT_ID || "a36a9f3b-eba4-4faf-a9ae-14a58cd8aef9";
const APLICAR = process.argv.includes("--aplicar");
const TODOS = process.argv.includes("--todos");

const pool = new Pool({
  host: process.env.DB_HOST,
  port: Number(process.env.DB_PORT || 5432),
  database: process.env.DB_NAME || "postgres",
  user: process.env.DB_USER,
  password: process.env.DB_PASSWORD,
  ssl: { rejectUnauthorized: false }
});

(async () => {
  try {
    const { rows: antes } = await pool.query(
      `SELECT id, email, role, primary_bot_id FROM users ORDER BY email`
    );

    console.log(`\nUsuarios en la base: ${antes.length}`);
    console.log(`Bot a asignar      : ${BOT_ID}`);
    console.log(`Alcance            : ${TODOS ? "TODOS los usuarios" : "solo los que no tienen bot"}`);
    console.log(`Modo               : ${APLICAR ? "APLICAR" : "simulacro (sin escribir)"}\n`);

    const afectados = antes.filter((u) =>
      TODOS ? u.primary_bot_id !== BOT_ID : !u.primary_bot_id
    );

    console.log("Estado actual:");
    for (const u of antes) {
      const marca = afectados.some((a) => a.id === u.id) ? " <- cambia" : "";
      console.log(`  ${(u.email || "").padEnd(38)} ${(u.role || "").padEnd(6)} ${u.primary_bot_id || "(sin bot)"}${marca}`);
    }

    if (!afectados.length) {
      console.log("\nNada que cambiar.");
      return;
    }

    if (!APLICAR) {
      console.log(`\n${afectados.length} usuario(s) cambiarian. Vuelve a ejecutar con --aplicar.`);
      return;
    }

    const ids = afectados.map((u) => u.id);
    const { rows: despues } = await pool.query(
      `UPDATE users
       SET primary_bot_id = $1, updated_at = now()
       WHERE id = ANY($2::uuid[])
       RETURNING email, primary_bot_id`,
      [BOT_ID, ids]
    );

    console.log(`\n${despues.length} usuario(s) actualizados:`);
    for (const u of despues) console.log(`  ${u.email} -> ${u.primary_bot_id}`);
  } catch (e) {
    console.error("\nERROR:", e.message);
    if (/invalid input syntax for type uuid/.test(e.message)) {
      console.error("La columna id no es uuid. Cambia '$2::uuid[]' por '$2::int[]' o '$2::text[]' segun corresponda.");
    }
    process.exitCode = 1;
  } finally {
    await pool.end();
  }
})();
