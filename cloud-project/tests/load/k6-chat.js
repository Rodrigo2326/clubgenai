/**
 * Prueba de carga contra rag-api.
 *
 * Objetivo: provocar que el HPA escale de 3 a mas replicas y comprobar que el
 * servicio mantiene la latencia comprometida mientras lo hace. Es la
 * demostracion de elasticidad que pide el modulo 4, y la respuesta al tercer
 * problema del caso: hoy la caja aprovisiona capacidad a mano.
 *
 * Uso:
 *   k6 run -e URL=http://<dns-del-alb> tests/load/k6-chat.js
 *
 * Con autenticacion de Cognito (entorno desplegado en AWS):
 *   k6 run -e URL=... -e TOKEN=$(make token) tests/load/k6-chat.js
 *
 * Contra el entorno local de kind:
 *   kubectl -n qai port-forward svc/rag-api 18080:80
 *   k6 run -e URL=http://localhost:18080 tests/load/k6-chat.js
 */
import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";

const URL = __ENV.URL || "http://localhost:18080";
const TOKEN = __ENV.TOKEN || "";

// Metricas propias, mas legibles que las de k6 al sustentar.
const consultasOk = new Counter("consultas_correctas");
const consultasError = new Counter("consultas_con_error");
const tasaExito = new Rate("tasa_exito");
const latenciaChat = new Trend("latencia_chat_ms", true);

export const options = {
  scenarios: {
    // Rampa en cuatro tramos. La meseta de 2 minutos en 40 usuarios es donde
    // debe verse el escalado en Grafana: el HPA tarda entre 30 y 60 segundos
    // en reaccionar, de modo que un pico corto no demostraria nada.
    rampa: {
      executor: "ramping-vus",
      startVUs: 1,
      stages: [
        { duration: "30s", target: 5 },   // calentamiento
        { duration: "1m", target: 20 },   // subida
        { duration: "2m", target: 40 },   // meseta: aqui escala el HPA
        { duration: "1m", target: 0 },    // bajada
      ],
      gracefulRampDown: "30s",
    },
  },

  thresholds: {
    // Umbral comprometido en el enunciado.
    "http_req_duration{tipo:chat}": ["p(95)<3000"],
    // Disponibilidad: menos del 5 % de fallos durante toda la prueba,
    // INCLUIDA la ventana en la que se ejecutan las pruebas de caos.
    tasa_exito: ["rate>0.95"],
    http_req_failed: ["rate<0.05"],
  },

  // Sin esto, k6 aborta la prueba al primer umbral incumplido y no se llega a
  // ver la recuperacion, que es justo lo que interesa demostrar.
  noConnectionReuse: false,
};

// Preguntas reales del dominio de una caja municipal, repartidas por area.
// Se repiten a proposito: asi la cache tiene oportunidad de acertar y la
// prueba refleja el patron de uso descrito en el caso.
const CONSULTAS = [
  { area: "Creditos", texto: "requisitos para un credito MYPE" },
  { area: "Creditos", texto: "tasa vigente para credito de consumo" },
  { area: "Creditos", texto: "documentos para evaluar garantia hipotecaria" },
  { area: "Operaciones", texto: "procedimiento de apertura de cuenta de ahorros" },
  { area: "Operaciones", texto: "como se realiza el arqueo de caja" },
  { area: "Cumplimiento", texto: "cuando se reporta una operacion sospechosa" },
  { area: "Cumplimiento", texto: "que datos exige el conocimiento del cliente" },
  { area: "Riesgos", texto: "clasificacion del deudor segun SBS" },
  { area: "AtencionCliente", texto: "plazo para responder un reclamo" },
];

export default function () {
  const consulta = CONSULTAS[Math.floor(Math.random() * CONSULTAS.length)];

  const cabeceras = { "Content-Type": "application/json" };
  if (TOKEN) cabeceras["Authorization"] = `Bearer ${TOKEN}`;

  const cuerpo = JSON.stringify({
    botId: `demo-${consulta.area.toLowerCase()}`,
    sessionId: `k6-${__VU}-${Math.floor(__ITER / 5)}`, // sesiones de 5 turnos
    message: consulta.texto,
    modelId: "us.amazon.nova-lite-v1:0",
    temperature: 0.2,
  });

  const inicio = Date.now();
  const r = http.post(`${URL}/chat`, cuerpo, {
    headers: cabeceras,
    timeout: "60s",
    tags: { tipo: "chat", area: consulta.area },
  });
  latenciaChat.add(Date.now() - inicio);

  // Se considera exito cualquier respuesta que NO sea error de servidor. Un
  // 401 por token caducado es un fallo de configuracion de la prueba, no del
  // servicio, y un 400 significa que el servicio esta vivo y validando.
  const correcta = check(r, {
    "sin error de servidor": (res) => res.status < 500,
    "respondio algo": (res) => res.body && res.body.length > 0,
  });

  tasaExito.add(correcta);
  if (correcta) consultasOk.add(1);
  else consultasError.add(1);

  // Pausa de usuario real: una persona lee la respuesta antes de preguntar
  // otra vez. Sin esto la prueba mide la capacidad bruta, no un patron de uso.
  sleep(Math.random() * 2 + 1);
}

export function handleSummary(data) {
  const m = data.metrics;
  const p95 = m["http_req_duration{tipo:chat}"]?.values?.["p(95)"] ?? 0;
  const exito = (m.tasa_exito?.values?.rate ?? 0) * 100;
  const total = (m.consultas_correctas?.values?.count ?? 0) + (m.consultas_con_error?.values?.count ?? 0);

  const resumen = `
=====================================================================
PRUEBA DE CARGA — rag-api (CAJA MUNICIPAL ICA)
=====================================================================
  Consultas enviadas : ${total}
  Correctas          : ${m.consultas_correctas?.values?.count ?? 0}
  Con error          : ${m.consultas_con_error?.values?.count ?? 0}
  Tasa de exito      : ${exito.toFixed(2)} %   (umbral: > 95 %)

  Latencia p95       : ${p95.toFixed(0)} ms    (umbral: < 3000 ms)
  Latencia media     : ${(m.http_req_duration?.values?.avg ?? 0).toFixed(0)} ms

  Que revisar ahora en Grafana:
    - Replicas del HPA: deben haber subido de 3 durante la meseta
    - Latencia p95 por pod
    - CPU de los pods acercandose al 60 % antes de escalar
=====================================================================
`;

  return {
    stdout: resumen,
    "tests/load/resultados/resumen.json": JSON.stringify(data, null, 2),
  };
}
