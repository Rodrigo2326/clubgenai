#############################################################################
# Imagen rag-api
#
# Ejecuta el handler de qai-chat-core fuera de Lambda SIN MODIFICARLO.
#
# El contexto de construccion es la RAIZ DEL REPOSITORIO, no esta carpeta,
# porque hay que copiar lambdas_qai/ desde su ubicacion original:
#
#   docker build -f cloud-project/services/rag-api/Dockerfile -t qai/rag-api .
#
# Asi queda demostrable que el codigo se COPIA tal cual: no hay ningun paso de
# parcheo, sustitucion ni reescritura entre el repositorio y la imagen.
#############################################################################

# --- Etapa 1: dependencias -------------------------------------------------
# Se instalan en una etapa aparte para que la imagen final no arrastre el
# compilador ni la cache de pip.
FROM python:3.12-slim AS dependencias

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /instalacion

COPY cloud-project/services/rag-api/requirements.txt .

RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt


# --- Etapa 2: imagen final -------------------------------------------------
FROM python:3.12-slim AS final

LABEL org.opencontainers.image.title="qai-rag-api" \
      org.opencontainers.image.description="Handler de qai-chat-core sobre HTTP, sin cambios en su logica" \
      proyecto="cloud-demo" \
      curso="servicios-cloud" \
      caso="caja-municipal-ica"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    RUTA_HANDLER=/opt/qai/chat \
    NOMBRE_FUNCION=qai-chat-core

COPY --from=dependencias /opt/venv /opt/venv

# --- Codigo de las Lambdas, copiado sin tocar ------------------------------
# Las unicas lineas que traen codigo de produccion a la imagen: dos COPY
# literales desde su ruta original en el repositorio. No hay ningun paso de
# parcheo ni reescritura.
#
# Cada handler va a su propio directorio porque ambos se llaman
# lambda_function.py y compartirian nombre de modulo. La variable
# RUTA_HANDLER decide cual se importa: el chat en el Deployment, la ingesta
# en el Job.
COPY lambdas_qai/qai-chat-core/lambda_function.py   /opt/qai/chat/lambda_function.py
COPY lambdas_qai/qai-ingest-docs/lambda_function.py /opt/qai/ingest/lambda_function.py

# --- Adaptador (codigo nuevo) ----------------------------------------------
COPY cloud-project/services/rag-api/adapter/ /opt/adaptador/

# --- Usuario sin privilegios ------------------------------------------------
# El sistema de archivos se monta de solo lectura en Kubernetes; /tmp llega
# como emptyDir. El proceso no escribe en ningun otro sitio.
RUN useradd --system --uid 10001 --create-home --home-dir /home/qai qai \
    && chown -R qai:qai /opt/qai /opt/adaptador

USER 10001

WORKDIR /opt/adaptador

EXPOSE 8080

# Sin reload ni workers multiples: en Kubernetes el paralelismo lo da el
# numero de replicas, y un solo proceso por pod hace que las metricas de
# Prometheus sean coherentes.
CMD ["uvicorn", "main:app", \
     "--host", "0.0.0.0", \
     "--port", "8080", \
     "--no-server-header", \
     "--timeout-keep-alive", "75"]
