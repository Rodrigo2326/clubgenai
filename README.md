# QAI Chatbot Studio

**Plataforma SaaS que permite a cada área de una organización crear su propio asistente de IA sobre su documentación — y que responde citando las fuentes de las que extrajo cada afirmación.**

**Desplegado y operativo sobre AWS.** El entorno se enciende bajo demanda y se apaga el resto del tiempo: es la misma disciplina de costos que explica el resto de las decisiones de este repositorio, así que el dominio público no está disponible de forma permanente.

![Arquitectura](docs/img/arquitectura.png)

---

## En resumen

| | |
|---|---|
| **Qué es** | Plataforma multi-tenant de asistentes conversacionales con RAG sobre documentación propia |
| **Estado** | Desplegado en AWS, con 12 funcionalidades operativas |
| **Arquitectura** | Serverless en AWS: 18 funciones Lambda, Bedrock, DynamoDB, PostgreSQL, S3, SQS, API Gateway |
| **Costo de operación** | ~29 USD/mes, con caché que evita el 34 % de las llamadas al modelo |
| **Extra** | Un segundo despliegue del mismo código sobre Kubernetes, con Terraform, Spark y pruebas de caos |

---

## El problema que resuelve

El conocimiento operativo de una organización rara vez está donde se necesita. Vive repartido entre archivos PDF, hilos de correo, carpetas compartidas y, sobre todo, en la cabeza de quienes llevan más tiempo. Mientras esas personas están disponibles el problema no se nota; cuando se ausentan, cambian de puesto o renuncian, la organización descubre que buena parte de lo que sabe no está escrito en ningún sitio consultable.

La idea es sencilla de enunciar y difícil de ejecutar bien: **que cada área cree su asistente a partir de su propia documentación**, y que ese asistente cite de dónde sacó cada cosa.

Esa última parte marca la diferencia. Un asistente genérico puede sonar convincente y estar equivocado. Aquí cada respuesta llega con los documentos y las páginas en que se apoya, de modo que quien la lee puede comprobarla. En un entorno regulado —donde una respuesta errónea sobre un procedimiento tiene consecuencias— la verificabilidad no es un adorno: es el requisito.

---

## El producto

### Conversación con recuperación aumentada

![Chat](docs/img/captura-chat.jpg)

### Cada respuesta termina citando sus fuentes

![Fuentes](docs/img/captura-fuentes.png)

### Panel de administración: bots, modelo y parámetros por área

![Panel](docs/img/captura-panel.jpg)

---

## Decisiones de ingeniería

Lo que sigue es el tipo de criterio que no se ve en una captura de pantalla.

### Dos motores de base de datos, a propósito

No es una inconsistencia: cada uno resuelve un problema distinto.

| Entidad | Motor | Por qué |
|---|---|---|
| Usuarios, roles, auditoría | PostgreSQL | Integridad referencial y consultas que cruzan tablas |
| Chats, mensajes, fuentes | DynamoDB | Volumen alto de escritura, lectura siempre por `sessionId` |
| Bots y configuración | DynamoDB | Acceso por clave, estructura que varía entre bots |
| Métricas agregadas | PostgreSQL | El panel agrega por área y período: trabajo relacional |

### La indexación es asíncrona porque no cabía en una Lambda

El primer diseño indexaba documentos dentro de la función de carga. Superaba el tiempo máximo de ejecución con archivos grandes. La solución fue partir el flujo: una fase síncrona que valida y almacena, y otra asíncrona por cola que extrae texto con OCR, fragmenta e indexa. El estado del documento vive en **un solo sitio** — mantenerlo a la vez en la cola y en la base de datos causó inconsistencias que costó localizar.

### El control de costos es una decisión de arquitectura

Cada consulta al modelo cuesta dinero y muchas se repiten. Dos mecanismos lo contienen:

- **Clasificador de intención por reglas.** Un saludo no necesita consultar la base vectorial ni invocar al modelo.
- **Caché de respuestas.** El 34 % de las consultas se sirven sin inferencia. Eso es margen bruto, no un detalle técnico.

### Patrones de diseño donde aportan

Un *Lambda Layer* compartido concentra lo que varía: una `FabricaModelo` (**Factory**) aísla las diferencias de parámetros entre modelos, de modo que añadir uno nuevo no obliga a tocar el código que lo invoca; un `RepositorioChat` (**Repository**) aísla la persistencia, y el resto del sistema no sabe si el historial vive en una tabla relacional o no.

![Diagrama de clases](docs/img/diagrama-clases.png)

---

## El mismo código, sobre Kubernetes

El directorio [`cloud-project/`](cloud-project/) contiene un segundo despliegue que ejecuta **la misma lógica de negocio, sin modificar una línea**, dentro de contenedores. Un adaptador HTTP traduce la petición al contrato de evento que las funciones Lambda ya esperaban:

```dockerfile
COPY lambdas_qai/qai-chat-core/lambda_function.py   /opt/qai/chat/lambda_function.py
COPY lambdas_qai/qai-ingest-docs/lambda_function.py /opt/qai/ingest/lambda_function.py
```

No hay ningún paso de parcheo entre el repositorio y la imagen. Incluye:

- **Infraestructura como código** con Terraform: 80 recursos reproducibles, con presupuesto y apagado automático
- **Procesamiento distribuido** con Spark: 2 000 000 de eventos de auditoría en 215 s, con cómputo en memoria
- **Observabilidad** con Prometheus y Grafana: 37 paneles y 4 reglas de alerta
- **Pruebas de caos**: eliminar un pod, un worker de Spark y terminar una instancia EC2 completa

### El hallazgo más útil del proyecto

La prueba de carga mostró que **el escalado automático no movía una sola réplica** pese a que la latencia se degradaba. La CPU se quedaba en el 4 %.

No era un umbral mal puesto: era el **indicador equivocado**. El servicio pasa casi toda la petición *esperando* la respuesta del modelo, no calculando. Puede estar saturado con el procesador en reposo. La corrección fue cambiar la señal, no el umbral: con `prometheus-adapter` el escalador pasó a decidir por peticiones en vuelo por pod.

```
SuccessfulRescale  New size: 6;  reason: pods metric peticiones_en_curso above target
SuccessfulRescale  New size: 10; reason: pods metric peticiones_en_curso above target
```

De 3 a 10 réplicas en 30 segundos, **con la CPU al 0 %**. Esa cifra es la demostración: con el umbral de CPU al 60 %, ese mismo tráfico no habría escalado nada.

### Resiliencia, medida

| Fallo provocado | Recuperación | Quién lo resuelve |
|---|---|---|
| Se elimina un pod del servicio | 9 s | El Deployment; el PDB mantuvo 2 réplicas |
| Se elimina un worker de Spark | 33 s | El Deployment, y Spark reintenta las tareas |
| Se termina una instancia EC2 | 36 s | El grupo de escalado; el nodo nuevo se unió solo |

---

## Estructura del repositorio

```
lambdas_qai/      18 funciones Lambda: chat, ingesta, administración y métricas
server.js         Servidor BFF en Node.js con Express y Google OAuth
infra/            Políticas IAM de mínimo privilegio, acotadas por ARN
cloud-project/    Despliegue sobre Kubernetes: Terraform, Spark, monitoreo y caos
landing-comercio/ Sitio público del producto
scripts/          Utilidades de operación
docs/img/         Diagramas y capturas
DOCUMENTACION_TECNICA_QAI.md    Documentación técnica detallada
```

---

## Puesta en marcha

No hay ninguna credencial en el código. Todas se leen de variables de entorno:

```bash
PORT=3001
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
GOOGLE_CALLBACK_URL=...
SESSION_SECRET=...
DB_HOST=...
DB_USER=...
DB_PASSWORD=...
ADMIN_EMAIL=...
DYNAMO_REGION=us-east-1
DYNAMO_CHATS_TABLE=qai-chats
```

```bash
npm install
node server.js
```

El entorno de Kubernetes se levanta y se destruye con `make up` y `make down` desde `cloud-project/`. Hay un objetivo `make local` que lo despliega entero en `kind`, sin costo.

---

## Limitaciones conocidas

Prefiero decirlo yo a que lo descubra quien lea el código:

- **La latencia percibida es mejorable.** Una consulta tarda entre 2 y 4 s, dominada por la generación del modelo. Responder en *streaming* no reduciría el total pero cambiaría la experiencia por completo. No está implementado.
- **La caché opera por sesión.** Buena parte de las repeticiones ocurren entre usuarios distintos y hoy no se aprovechan.
- **Las pruebas de regresión se ejecutan a mano.** Es la única actividad que no escala con el producto.
- **La base relacional no tiene conmutación automática ante fallo.**
- **El plano de control de Kubernetes no es redundante** en el despliegue alternativo: hay un único servidor. En producción iría el servicio gestionado.

---

## Sobre los datos de este repositorio

Los identificadores de cuenta de AWS, de API Gateway y de la base de conocimiento, así como las direcciones IP y los correos personales, se sustituyeron por marcadores del tipo `<AWS_ACCOUNT_ID>`. No hay credenciales ni en el código ni en el historial.

---

## Autor

**Rodrigo Aparcana** — diseño de la arquitectura, funciones Lambda, integración con Bedrock, infraestructura como código y despliegue.

Licencia [MIT](LICENSE).
