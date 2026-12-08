# Entorno cloud de demostración — QAI Chatbot Studio

**Caso:** CAJA MUNICIPAL ICA

Entorno Kubernetes que ejecuta el código de QAI Chatbot Studio **sin
modificarlo**, para demostrar los cinco módulos del curso sobre una
implantación realista para una entidad de microfinanzas.

---

## Lo primero: cuánto cuesta

| Situación | Costo |
|---|---|
| **En reposo** (tras `make down`) | ~0,11 USD/mes — solo las imágenes en ECR |
| **Encendido** | **0,167 USD/hora** |
| Sesión de sustentación de 4 horas | **0,79 USD** con IGV |
| Olvidado encendido un mes | ~120 USD |

Tres protecciones contra el olvido:

1. **Presupuesto de AWS** con avisos a 7,5 / 15 / 30 USD y uno por proyección.
2. **Apagado automático diario** a la 01:00 (hora de Perú): lleva el grupo de
   escalado a cero, apaga el servidor y la NAT, y detiene PostgreSQL.
3. **`make down`**, que destruye todo y deja el reposo en céntimos.

> El apagado automático limita el daño, **no sustituye a `make down`**:
> apagado, el almacenamiento sigue facturando.

---

## Puesta en marcha

### Desarrollar en local (coste cero)

```bash
make local        # crea el cluster kind y despliega todo
make grafana      # paneles en localhost:3000 (admin / cmica-demo)
make load-test    # prueba de carga
make chaos-pod    # prueba de caos
make local-down   # destruye el cluster local
```

Requiere Docker, kind, kubectl, helm y k6.

### Desplegar en AWS (genera costo)

```bash
cp infra/ejemplo.tfvars infra/terraform.tfvars   # editar el correo de alertas
make tf-plan      # revisar el plan. No crea nada
make up           # pide confirmacion escribiendo "si"
# ... sustentacion ...
make down         # pide confirmacion
make verificar-limpieza
```

Requiere además Terraform y la CLI de AWS configurada.

---

## Qué hay aquí

```
cloud-project/
├── infra/           Terraform: VPC, k3s, RDS, S3, DynamoDB, Cognito, ECR, presupuesto
├── services/
│   └── rag-api/     Imagen Docker: adaptador HTTP + handler COPIADO sin cambios
├── k8s/
│   ├── base/        Namespaces, cuotas, limites y politicas de red
│   ├── qai/         Deployment, Service, Ingress, HPA, PDB, Redis, Job de ingesta
│   └── spark/       Maestro, 2 workers y los servicios de las UI (8080/4040/8081)
├── spark/           Imagen con hadoop-aws y JDBC, job de analitica y generador de datos
├── monitoring/      kube-prometheus-stack, ServiceMonitor y 3 tableros de Grafana
├── tests/
│   ├── load/        Prueba de carga con k6
│   └── chaos/       Tres pruebas de caos
└── docs/            Seis documentos
```

---

## Cómo se reutiliza el código sin tocarlo

La restricción central del proyecto es no modificar la lógica de negocio. Se
cumple así:

```
   Peticion HTTP
        │
        ▼
   ┌─────────────────────────────────────────┐
   │ ADAPTADOR  (codigo nuevo, services/)    │
   │  1. Valida el JWT de Cognito            │
   │  2. Construye el evento de API Gateway  │
   │  3. Simula el contexto de Lambda        │
   │  4. handler(evento, contexto) ──────────┼──▶ lambda_function.py
   │  5. Traduce la respuesta a HTTP         │◀──  COPIADO SIN TOCAR
   │  6. Publica metricas de Prometheus      │
   └─────────────────────────────────────────┘
```

El Dockerfile trae el código con dos `COPY` literales desde su ruta original:

```dockerfile
COPY lambdas_qai/qai-chat-core/lambda_function.py   /opt/qai/chat/lambda_function.py
COPY lambdas_qai/qai-ingest-docs/lambda_function.py /opt/qai/ingest/lambda_function.py
```

No hay ningún paso de parcheo entre el repositorio y la imagen.

**La prueba de que funciona:** al ejecutarlo sin credenciales de AWS, los logs
muestran los mensajes de error del propio handler (`HISTORY_LOAD_ERROR`,
`INTENT_CLASSIFIER_ERROR`, `KB_LOOKUP_ERROR`) en su orden real, y el traceback
atraviesa su archivo. Es su código ejecutándose.

---

## Dos desviaciones del enunciado

**1. k3s en lugar de EKS.** El plano de control de EKS cuesta 0,10 USD/hora y
no se puede apagar: solo crear o destruir. Con el límite de 1 USD por sesión,
EKS agotaba el presupuesto antes de encender un nodo. k3s es Kubernetes
certificado por la CNCF y todo lo que evalúa la rúbrica funciona igual. Se
pierde el plano de control gestionado e IRSA. Justificación en
`docs/01-arquitectura.md` §7.

**2. Misma cuenta de AWS.** El enunciado pide un perfil separado; el usuario
autorizó usar su cuenta con aislamiento por etiquetas e IAM, que es la opción
B de §9.2.

---

## Aislamiento de producción

| Comprobación | Resultado |
|---|---|
| `terraform plan` | 74 create, **0 change, 0 destroy** |
| Referencias a recursos de producción en el plan | **0** |
| VPC | `10.20.0.0/16`, sin solapamiento |
| Tablas DynamoDB | Nuevas, con el esquema de producción pero sin sus datos |
| Base de conocimiento | Nueva, propia de la demostración |
| Etiquetas | `proyecto=cloud-demo` en todo |

---

## Documentación

| Documento | Contenido |
|---|---|
| [`docs/caso-empresarial.md`](docs/caso-empresarial.md) | AS-IS, los tres problemas, TO-BE y qué módulo resuelve cada uno |
| [`docs/00-descubrimiento.md`](docs/00-descubrimiento.md) | Análisis del código existente |
| [`docs/01-arquitectura.md`](docs/01-arquitectura.md) | Diagramas de red, componentes y despliegue |
| [`docs/02-datacenter.md`](docs/02-datacenter.md) | Dimensionamiento on-premise y comparativa de TCO |
| [`docs/03-bitacora.md`](docs/03-bitacora.md) | Comandos ejecutados, resultados reales y qué capturar |
| [`docs/04-checklist-rubrica.md`](docs/04-checklist-rubrica.md) | Correspondencia punto por punto con la rúbrica |

---

## Aviso

Caso académico. Las cifras de CAJA MUNICIPAL ICA, los documentos de normativa
y los logs de auditoría son **supuestos y datos sintéticos elaborados por el
equipo**, no información de ninguna entidad real.
