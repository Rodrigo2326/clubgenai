#############################################################################
# Imagen de Apache Spark con acceso a S3 y PostgreSQL
#
# Construir desde la raiz del repositorio:
#   docker build -f cloud-project/spark/Dockerfile -t qai/spark cloud-project/spark
#
# Las versiones de hadoop-aws y aws-java-sdk-bundle DEBEN coincidir con la
# version de Hadoop que trae la imagen base. Si no coinciden, el acceso a S3
# falla en tiempo de ejecucion con NoSuchMethodError, que es un error
# desconcertante de diagnosticar. apache/spark:3.5.4 incluye Hadoop 3.3.4.
#############################################################################
FROM apache/spark:3.5.4-python3

USER root

ARG VERSION_HADOOP=3.3.4
ARG VERSION_SDK_AWS=1.12.767
ARG VERSION_JDBC_PG=42.7.4

# --- Conectores ------------------------------------------------------------
# hadoop-aws        : sistema de archivos s3a://
# aws-java-sdk-bundle: cliente de AWS que usa hadoop-aws
# postgresql        : escritura de resultados por JDBC
RUN set -eux; \
    cd /opt/spark/jars; \
    curl -fsSLO "https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-aws/${VERSION_HADOOP}/hadoop-aws-${VERSION_HADOOP}.jar"; \
    curl -fsSLO "https://repo1.maven.org/maven2/com/amazonaws/aws-java-sdk-bundle/${VERSION_SDK_AWS}/aws-java-sdk-bundle-${VERSION_SDK_AWS}.jar"; \
    curl -fsSL -o postgresql.jar "https://repo1.maven.org/maven2/org/postgresql/postgresql/${VERSION_JDBC_PG}/postgresql-${VERSION_JDBC_PG}.jar"

# --- Job y generador de datos ----------------------------------------------
COPY jobs/   /opt/jobs/
COPY data/   /opt/datos/

RUN chmod -R 0755 /opt/jobs /opt/datos

# boto3 lo necesita generar_logs.py para subir los datos a S3. La imagen
# oficial de Spark no lo trae, y el fallo no se ve: el generador escribe
# los 2 millones de eventos en disco y solo revienta en el ultimo paso.
# Instalarlo en tiempo de ejecucion no sirve: el usuario 185 no puede
# escribir en /home/spark.
RUN pip install --no-cache-dir boto3==1.35.90

# --- Metricas para Prometheus ----------------------------------------------
# La imagen oficial no trae el directorio conf/, hay que crearlo.
RUN mkdir -p /opt/spark/conf && printf '%s\n' \
    '*.sink.prometheusServlet.class=org.apache.spark.metrics.sink.PrometheusServlet' \
    '*.sink.prometheusServlet.path=/metrics/prometheus' \
    'master.sink.prometheusServlet.path=/metrics/master/prometheus' \
    'applications.sink.prometheusServlet.path=/metrics/applications/prometheus' \
    > /opt/spark/conf/metrics.properties

LABEL org.opencontainers.image.title="qai-spark" \
      proyecto="cloud-demo" \
      curso="servicios-cloud" \
      caso="caja-municipal-ica"

# La imagen base define el usuario 185 (spark). Se vuelve a el: ningun
# contenedor de este proyecto corre como root.
USER 185

WORKDIR /opt/spark
