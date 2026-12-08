# Caso empresarial — CAJA MUNICIPAL ICA

> ### Aviso sobre la naturaleza de este documento
>
> **Este es un caso académico.** CAJA MUNICIPAL ICA se emplea como organización
> de referencia para un trabajo del curso Servicios Cloud. La infraestructura
> descrita, las cifras de colaboradores, consultas, servidores y costos, y los
> documentos de normativa utilizados en la demostración son **supuestos
> elaborados por el equipo**, no datos reales de ninguna institución.
>
> Ninguna cifra de este documento debe interpretarse como información de una
> entidad financiera existente. Los documentos indexados en la base de
> conocimiento de demostración son textos ficticios redactados para el
> ejercicio.

---

## 1. Por qué la empresa del caso no es QAI

QAI Chatbot Studio **es la solución, no el cliente**.

QAI es una startup de software que nace en la nube: su arquitectura ya es
serverless, ya escala sola y ya está instrumentada. Usarla como organización
del caso dejaría sin objeto los cinco módulos del curso, porque no habría nada
que migrar ni ningún problema de infraestructura que resolver.

El curso pide una organización del sector financiero, retail o de servicios
críticos que **opere hoy sobre un data center propio**. Por eso el caso se
plantea al revés: una entidad con infraestructura tradicional que **adopta**
QAI, y el entorno construido en este proyecto representa esa implantación.

| | Papel en el caso |
|---|---|
| **CAJA MUNICIPAL ICA** | Organización cliente. Sector microfinanzas. Opera un data center propio. |
| **QAI Chatbot Studio** | Producto que adopta. Su código se reutiliza sin modificar. |
| **Este proyecto** | La implantación de QAI en la nube para esa entidad. |

---

## 2. La organización

CAJA MUNICIPAL ICA es una entidad de microfinanzas supervisada por la
Superintendencia de Banca, Seguros y AFP. Atiende a microempresarios y
pequeños comerciantes a través de una red de agencias.

Supuestos de dimensionamiento empleados en el ejercicio:

| Parámetro | Valor supuesto |
|---|---|
| Colaboradores con acceso al asistente | 450 |
| Agencias | 28 |
| Consultas al asistente por día hábil | ~1 800 |
| Documentos normativos vigentes | ~340 |
| Retención exigida de logs de auditoría | 5 años |

Las áreas que consultan el asistente, y que estructuran todo el entorno de
demostración —bots, documentos, usuarios de prueba y dataset sintético—, son:

| Área | Qué consulta |
|---|---|
| **Créditos** | Reglamento de crédito MYPE, tarifario, evaluación crediticia, garantías |
| **Operaciones** | Manual de ventanilla, apertura de cuentas, arqueo de caja |
| **Cumplimiento (PLAFT)** | Manual PLAFT, normativa SBS, reporte de operaciones sospechosas |
| **Riesgos** | Política de riesgo de crédito, matriz de riesgo operacional |
| **Atención al Cliente** | Protocolo de reclamos, libro de reclamaciones |

---

## 3. Situación actual (AS-IS)

La caja ya dispone de un asistente de consulta de normativa interna. El
problema no es que no exista: es **dónde y cómo está desplegado**.

Corre sobre un único servidor físico en la sala de cómputo de la sede central,
junto al resto de sistemas de la entidad.

```
                    Sala de computo de la sede central
          ┌──────────────────────────────────────────────┐
          │                                              │
          │   ┌────────────────────────────────────┐     │
  Red     │   │  Servidor unico                    │     │
 interna ─┼──▶│   · Aplicacion del asistente       │     │
 (28      │   │   · Base de datos                  │     │
 agencias)│   │   · Indice documental              │     │
          │   │   · Logs de auditoria              │     │
          │   └────────────────────────────────────┘     │
          │                                              │
          │   Sin replica · Sin metricas · Sin elastici- │
          │   dad: la capacidad se ajusta a mano         │
          └──────────────────────────────────────────────┘
```

### Los tres problemas

**1. Latencia y entrada/salida: los logs de auditoría desbordan al servidor**

La regulación obliga a registrar cada consulta y cada respuesta del asistente,
con su usuario, su momento y la fuente citada. Ese registro crece a razón de
unos 1 800 eventos diarios y debe conservarse cinco años.

El servidor atiende las consultas y procesa esos logs con el mismo hardware.
Cuando Cumplimiento necesita un informe sobre varios meses, la consulta tarda
horas y degrada el servicio para todos los demás. En la práctica, los informes
se producen de madrugada y con datos de la semana anterior.

**2. Punto único de falla**

Aplicación, datos e índice viven en la misma máquina. Una avería de disco, un
corte de energía o una falla de climatización dejan sin asistente a las 28
agencias. No hay réplica ni conmutación: la recuperación depende de restaurar
una copia y del tiempo que tarde el personal de TI en hacerlo.

**3. Sin observabilidad ni elasticidad**

No se mide la latencia, ni la disponibilidad, ni el costo por consulta. Cuando
alguien reporta que "el asistente va lento", no hay forma de saber si es
cierto, desde cuándo, ni en qué área. La capacidad se dimensiona a ojo: el
mismo hardware atiende el pico de las diez de la mañana y la madrugada.

---

## 4. Situación objetivo (TO-BE)

La caja adopta QAI Chatbot Studio desplegado sobre la nube. El entorno que
construye este proyecto es esa implantación.

```
   Internet ──▶ Balanceador ──▶ ┌─ Nodo 1 ─┐
                  (publico)     ├─ Nodo 2 ─┤  Cluster Kubernetes
                                └─ Nodo 3 ─┘  (subredes privadas)
                                     │
            ┌────────────────────────┼────────────────────────┐
            │                        │                        │
     rag-api x3                  Spark                  Monitoreo
     (replicas con HPA)      (1 maestro + 2 workers)  (Prometheus+Grafana)
            │                        │                        │
            ▼                        ▼                        ▼
      Bedrock + base          S3 (data lake)            Series temporales
      de conocimiento         PostgreSQL                 y paneles
```

---

## 5. Correspondencia entre problemas y módulos

Cada problema del AS-IS se resuelve con un módulo concreto. Esta tabla es el
hilo argumental de la sustentación.

### Problema 1 → Módulo 3: procesamiento distribuido

| | |
|---|---|
| **Problema** | El servidor único no procesa el volumen de logs de auditoría. |
| **Solución** | Clúster Apache Spark con un maestro y dos workers. |
| **Evidencia** | El job `analitica_logs.py` procesa los logs repartiendo el trabajo entre ambos workers, con el DataFrame base cacheado en memoria. |
| **Resultado medible** | Siete analíticas regulatorias —latencia p95 por área y hora, tasa de caché, costo por área, preguntas repetidas, normativa nunca citada, bloqueos del guardrail y errores por hora— calculadas en una sola pasada. |

El análisis de **normativa nunca citada** merece mención aparte: en la
ejecución de prueba detectó 3 de 17 documentos que nadie consulta nunca. Para
la caja eso es información accionable: o la normativa está obsoleta, o el
personal no sabe que puede preguntarla.

### Problema 2 → Módulo 2: contenedores y orquestación

| | |
|---|---|
| **Problema** | Un solo servidor físico; si cae, no hay servicio. |
| **Solución** | Tres réplicas repartidas entre zonas de disponibilidad, con PodDisruptionBudget y reprogramación automática. |
| **Evidencia** | Las tres pruebas de caos: eliminar un pod, eliminar un worker de Spark y terminar una instancia EC2 completa. |
| **Resultado medible** | En la prueba ejecutada, la eliminación de un pod se recuperó **en 14 segundos sin intervención**, manteniendo el servicio disponible durante todo el proceso. |

### Problema 3 → Módulo 4: monitoreo y elasticidad

| | |
|---|---|
| **Problema** | No se mide nada y la capacidad se ajusta a mano. |
| **Solución** | Prometheus como base de series temporales, paneles en Grafana y escalado automático por HPA. |
| **Evidencia** | Prometheus raspando las métricas propias de la aplicación; el HPA escalando de 3 réplicas hacia arriba durante la prueba de carga. |
| **Resultado medible** | Latencia p50/p95/p99, disponibilidad, tasa de error y réplicas activas, visibles en tiempo real. |

### Y además

| Módulo | Qué aporta al caso |
|---|---|
| **Módulo 1** — red y almacenamiento | Segmentación en subredes públicas y privadas, equivalente a la separación de zonas de un data center bien diseñado. Los cuatro tipos de almacenamiento que la caja necesita: objetos, bloques, SQL y NoSQL. |
| **Módulo 5** — data center | El ejercicio inverso: cuánto costaría a la caja montar esta misma capacidad en su propia sala de cómputo, incluyendo servidores con GPU para inferencia propia. Es la justificación económica de la decisión. |

---

## 6. Qué cambia para la caja

| Aspecto | Antes (AS-IS) | Después (TO-BE) |
|---|---|---|
| Disponibilidad | Un servidor; una avería corta el servicio | 3 réplicas en 2 zonas; se recupera sola |
| Informes de auditoría | Horas, de madrugada, datos de la semana pasada | Minutos, procesamiento distribuido |
| Visibilidad | Ninguna | Latencia, disponibilidad y costo por área, en vivo |
| Capacidad | Fija, dimensionada a ojo | Entre 3 y 10 réplicas según demanda |
| Aprovisionar capacidad | Comprar e instalar hardware: semanas | Cambiar un número: minutos |
| Costo | Fijo, se pague o no se use | Variable según consumo |
| Control del gasto | Sin medición | Presupuesto con alertas y apagado programado |

---

## 7. Lo que este entorno NO pretende ser

Por honestidad con lo que se sustenta:

- **No es un entorno de producción.** Tiene un solo NAT, una sola zona para la
  base de datos y un maestro de Kubernetes sin réplica. Está dimensionado para
  demostrar los conceptos con un costo inferior a 1 USD por sesión, no para
  soportar carga real.
- **No contiene datos reales.** Los documentos y los logs son sintéticos.
- **No reemplaza al sistema actual de clubgenai.com.** Es un entorno nuevo y
  aislado: no comparte recursos, red ni datos con la plataforma en producción.
- **Las cifras de la caja son supuestos.** Se emplean para dimensionar el
  ejercicio, no como descripción de una entidad real.

---

## 8. Documentos relacionados

| Documento | Contenido |
|---|---|
| `00-descubrimiento.md` | Análisis del código existente que se reutiliza |
| `01-arquitectura.md` | Diagramas de red, componentes y despliegue |
| `02-datacenter.md` | Cuánto costaría montarlo on-premise, y comparativa |
| `03-bitacora.md` | Comandos ejecutados y evidencias capturadas |
| `04-checklist-rubrica.md` | Correspondencia punto por punto con la rúbrica |
