#############################################################################
# QAI Chatbot Studio — entorno cloud de demostracion
# Caso: CAJA MUNICIPAL ICA
#
# Dos modos de trabajo:
#
#   LOCAL (kind)  coste 0. Para desarrollar y validar.   -> make local
#   AWS           ~0,15 USD/hora. Solo para sustentar.   -> make up
#
# Ningun objetivo que genere costo se ejecuta sin confirmacion explicita.
#############################################################################

SHELL := /bin/bash
.DEFAULT_GOAL := ayuda

RAIZ_REPO   := ..
REGION      ?= us-east-1
CLUSTER_KIND := qai-demo
TF          := terraform -chdir=infra
VERSION_PROM := 66.3.1
VERSION_ADAPTADOR ?= 4.11.0

# Etiqueta de imagen: por defecto 'dev' en local, el hash corto de git en AWS.
TAG ?= dev

AZUL  := \033[1;34m
VERDE := \033[1;32m
ROJO  := \033[1;31m
GRIS  := \033[0;90m
FIN   := \033[0m

define confirmar
	@echo -e "$(ROJO)$(1)$(FIN)"; \
	read -r -p "Escribe 'si' para continuar: " ok; \
	[ "$$ok" = "si" ] || { echo "Cancelado."; exit 1; }
endef

#############################################################################
# Ayuda
#############################################################################

.PHONY: ayuda
ayuda:
	@echo ""
	@echo -e "$(AZUL)QAI — entorno cloud de demostracion$(FIN)"
	@echo ""
	@echo -e "$(VERDE)Local (sin costo)$(FIN)"
	@echo "  make local          Crea el cluster kind y despliega todo"
	@echo "  make local-down     Destruye el cluster local"
	@echo ""
	@echo -e "$(VERDE)Imagenes$(FIN)"
	@echo "  make build          Construye rag-api y spark"
	@echo "  make push           Sube las imagenes a ECR (requiere make tf-apply)"
	@echo ""
	@echo -e "$(VERDE)AWS (genera costo)$(FIN)"
	@echo "  make tf-plan        Muestra el plan. No crea nada."
	@echo "  make costo          Costo estimado del entorno"
	@echo "  make up             Crea la infraestructura y despliega (pide confirmacion)"
	@echo "  make down           DESTRUYE todo (pide confirmacion)"
	@echo ""
	@echo -e "$(VERDE)Operacion$(FIN)"
	@echo "  make kubeconfig     Descarga el acceso al cluster de AWS"
	@echo "  make deploy         Aplica los manifiestos"
	@echo "  make ingest         Lanza la ingesta de la normativa de demo"
	@echo "  make monitoring     Instala Prometheus y Grafana"
	@echo "  make grafana        Abre Grafana en localhost:3000"
	@echo ""
	@echo -e "$(VERDE)Spark$(FIN)"
	@echo "  make spark-datos    Genera y sube los logs de auditoria sinteticos"
	@echo "  make spark-run      Ejecuta el job de analitica"
	@echo "  make spark-ui       Abre la Spark UI en localhost:8080"
	@echo ""
	@echo -e "$(VERDE)Pruebas$(FIN)"
	@echo "  make load-test      Prueba de carga con k6"
	@echo "  make chaos-pod      Caos 1: elimina un pod de rag-api"
	@echo "  make chaos-spark    Caos 2: elimina un worker de Spark"
	@echo "  make chaos-node     Caos 3: termina una instancia EC2 (solo AWS)"
	@echo ""
	@echo -e "$(GRIS)Estado actual: contexto de kubectl = $$(kubectl config current-context 2>/dev/null || echo 'ninguno')$(FIN)"
	@echo ""

#############################################################################
# Imagenes
#############################################################################

.PHONY: build build-rag build-spark
build: build-rag build-spark

build-rag:
	@echo -e "$(AZUL)Construyendo rag-api...$(FIN)"
	@echo -e "$(GRIS)El contexto es la raiz del repositorio: el Dockerfile copia$(FIN)"
	@echo -e "$(GRIS)los handlers desde lambdas_qai/ sin modificarlos.$(FIN)"
	docker build -f services/rag-api/Dockerfile -t qai/rag-api:$(TAG) $(RAIZ_REPO)

build-spark:
	@echo -e "$(AZUL)Construyendo spark...$(FIN)"
	docker build -f spark/Dockerfile -t qai/spark:$(TAG) spark

#############################################################################
# Entorno local con kind
#############################################################################

.PHONY: local local-cluster local-carga local-down
local: local-cluster build local-carga deploy-base deploy-qai monitoring
	@echo ""
	@echo -e "$(VERDE)Entorno local listo.$(FIN)"
	@echo "  Probar:   kubectl -n qai port-forward svc/rag-api 18080:80"
	@echo "            curl localhost:18080/readyz"
	@echo "  Grafana:  make grafana"

local-cluster:
	@kind get clusters 2>/dev/null | grep -qx "$(CLUSTER_KIND)" \
		|| kind create cluster --config k8s/kind-cluster.yaml --wait 240s
	@echo -e "$(AZUL)Instalando metrics-server (lo necesita el HPA)...$(FIN)"
	@kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
	@# En kind los certificados del kubelet son autofirmados; sin este parche
	@# metrics-server no arranca y el HPA se queda en <unknown>.
	@kubectl -n kube-system patch deployment metrics-server --type=json \
		-p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]' \
		2>/dev/null || true
	@kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s

local-carga:
	@echo -e "$(AZUL)Cargando imagenes en el cluster local...$(FIN)"
	kind load docker-image qai/rag-api:$(TAG) --name $(CLUSTER_KIND)
	kind load docker-image qai/spark:$(TAG)   --name $(CLUSTER_KIND)

local-down:
	kind delete cluster --name $(CLUSTER_KIND)

#############################################################################
# Terraform
#############################################################################

.PHONY: tf-init tf-plan tf-apply costo
tf-init:
	$(TF) init -input=false

tf-plan: tf-init
	@test -f infra/terraform.tfvars || { \
		echo -e "$(ROJO)Falta infra/terraform.tfvars$(FIN)"; \
		echo "Crealo a partir de infra/ejemplo.tfvars"; exit 1; }
	$(TF) plan -input=false -out=plan.tfplan
	@echo ""
	@echo -e "$(GRIS)El plan no crea nada. Para aplicarlo: make up$(FIN)"

tf-apply:
	$(call confirmar,ATENCION: se va a crear infraestructura real en AWS. Costo aproximado 0,15 USD/hora.)
	$(TF) apply -input=false plan.tfplan
	@rm -f infra/plan.tfplan infra/plan.json

costo:
	@$(TF) output -json costo_estimado 2>/dev/null | python -m json.tool \
		|| echo "Ejecuta 'make tf-apply' primero."

#############################################################################
# Despliegue en AWS
#############################################################################

.PHONY: up kubeconfig deploy deploy-base deploy-qai deploy-spark push k8s-config
# k8s-config va DESPUES de deploy a proposito: deploy-qai aplica
# rag-api-service.yaml, que trae el ConfigMap con los valores vacios
# (en kind no hay salidas de Terraform que inyectar). Si k8s-config
# corriera antes, ese apply lo sobrescribiria y rag-api arrancaria sin
# bucket ni user pool. El reinicio posterior es necesario porque un
# ConfigMap consumido con envFrom no se recarga en caliente.
up: tf-plan tf-apply push kubeconfig deploy k8s-config reiniciar-qai monitoring
	@echo ""
	@echo -e "$(VERDE)Entorno desplegado.$(FIN)"
	@$(TF) output url_aplicacion
	@echo ""
	@echo -e "$(ROJO)RECUERDA: ejecuta 'make down' al terminar.$(FIN)"
	@echo -e "$(GRIS)Hay un apagado automatico a la 01:00 (Peru), pero solo apaga;$(FIN)"
	@echo -e "$(GRIS)no destruye, y el almacenamiento sigue facturando.$(FIN)"

kubeconfig:
	@echo -e "$(AZUL)Descargando el acceso al cluster...$(FIN)"
	@aws ssm get-parameter \
		--name "/qai-demo/k3s/kubeconfig" --with-decryption --region $(REGION) \
		--query Parameter.Value --output text | base64 -d > kubeconfig-demo.yaml
	@echo "Guardado en kubeconfig-demo.yaml"
	@echo ""
	@echo "Los nodos estan en subredes privadas. Abre el tunel en otra terminal:"
	@$(TF) output -raw comando_tunel; echo
	@echo ""
	@echo "Y luego:  export KUBECONFIG=\$$PWD/kubeconfig-demo.yaml"

push: build
	$(eval CUENTA := $(shell aws sts get-caller-identity --query Account --output text))
	$(eval REGISTRO := $(CUENTA).dkr.ecr.$(REGION).amazonaws.com)
	@aws ecr get-login-password --region $(REGION) | docker login --username AWS --password-stdin $(REGISTRO)
	docker tag qai/rag-api:$(TAG) $(REGISTRO)/qai/rag-api:$(TAG)
	docker tag qai/spark:$(TAG)   $(REGISTRO)/qai/spark:$(TAG)
	docker push $(REGISTRO)/qai/rag-api:$(TAG)
	docker push $(REGISTRO)/qai/spark:$(TAG)

# Sustituye los marcadores de los manifiestos por las salidas reales de
# Terraform. Sin esto, rag-api apuntaria a buckets inexistentes.
k8s-config:
	@echo -e "$(AZUL)Inyectando la configuracion de Terraform...$(FIN)"
	@kubectl -n qai create configmap rag-api-config \
		--from-literal=BOTS_TABLE=$$($(TF) output -json tablas_dynamodb | python -c "import sys,json;print(json.load(sys.stdin)['bots'])") \
		--from-literal=CHATS_TABLE=$$($(TF) output -json tablas_dynamodb | python -c "import sys,json;print(json.load(sys.stdin)['chats'])") \
		--from-literal=CHATS_SESSION_INDEX=sessionId-createdAt-index \
		--from-literal=KB_FOLDERS_TABLE=$$($(TF) output -json tablas_dynamodb | python -c "import sys,json;print(json.load(sys.stdin)['kb_folders'])") \
		--from-literal=DOCS_BUCKET=$$($(TF) output -raw bucket_documentos) \
		--from-literal=KNOWLEDGE_BASE_ID=$$($(TF) output -json base_conocimiento | python -c "import sys,json;print(json.load(sys.stdin)['id'])") \
		--from-literal=INTENT_MODEL_ID=us.amazon.nova-lite-v1:0 \
		--from-literal=CHAT_HISTORY_TURNS=6 \
		--from-literal=COGNITO_USER_POOL_ID=$$($(TF) output -json cognito | python -c "import sys,json;print(json.load(sys.stdin)['user_pool_id'])") \
		--from-literal=COGNITO_CLIENT_ID=$$($(TF) output -json cognito | python -c "import sys,json;print(json.load(sys.stdin)['cliente_id'])") \
		--dry-run=client -o yaml | kubectl apply -f -

deploy: deploy-base deploy-qai deploy-spark

reiniciar-qai:
	kubectl -n qai rollout restart deployment/rag-api
	kubectl -n qai rollout status deployment/rag-api --timeout=300s

# El orden importa: kubectl aplica los ficheros de un directorio por orden
# alfabetico, y limitrange.yaml va antes que namespaces.yaml. Sin aplicar
# primero los namespaces, el resto falla con "namespace not found".
deploy-base:
	kubectl apply -f k8s/base/namespaces.yaml
	kubectl apply -f k8s/base/resourcequota.yaml
	kubectl apply -f k8s/base/limitrange.yaml
	kubectl apply -f k8s/base/networkpolicies.yaml

deploy-qai:
	kubectl apply -f k8s/qai/rag-api-service.yaml
	kubectl apply -f k8s/qai/rag-api-ingress.yaml
	kubectl apply -f k8s/qai/rag-api-deployment.yaml
	kubectl apply -f k8s/qai/rag-api-pdb.yaml
	kubectl apply -f k8s/qai/rag-api-hpa.yaml
	kubectl apply -f k8s/qai/redis.yaml
	kubectl -n qai rollout status deployment/rag-api --timeout=240s

deploy-spark:
	kubectl apply -f k8s/spark/
	kubectl -n spark rollout status deployment/spark-master --timeout=240s
	kubectl -n spark rollout status deployment/spark-worker --timeout=240s

ingest: subir-normativa
	kubectl delete job ingest-docs -n qai --ignore-not-found
	kubectl apply -f k8s/qai/ingest-job.yaml
	kubectl -n qai wait --for=condition=complete job/ingest-docs --timeout=600s || true
	kubectl -n qai logs job/ingest-docs

# La base de conocimiento indexa lo que cuelgue de normativa/ en el bucket
# de demo. Son documentos ficticios escritos para el caso; no sale ni una
# linea de produccion.
subir-normativa:
	$(eval BUCKET := $(shell $(TF) output -raw bucket_documentos 2>/dev/null))
	@test -n "$(BUCKET)" || { echo "No hay bucket. Ejecuta make tf-apply."; exit 1; }
	aws s3 sync docs/normativa/ s3://$(BUCKET)/normativa/ --delete --only-show-errors
	@echo "  documentos en s3://$(BUCKET)/normativa/"

#############################################################################
# Monitoreo
#############################################################################

.PHONY: monitoring grafana prometheus
monitoring:
	@helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
	@helm repo update >/dev/null
	helm upgrade --install monitoreo prometheus-community/kube-prometheus-stack \
		--version $(VERSION_PROM) -n monitoring --create-namespace \
		-f monitoring/kube-prometheus-values.yaml --timeout 15m
	kubectl apply -f monitoring/servicemonitors.yaml
	@# Los tableros se publican como ConfigMap; el sidecar de Grafana los
	@# recoge por la etiqueta grafana_dashboard y no hay que importarlos a mano.
	kubectl -n monitoring create configmap paneles-qai \
		--from-file=monitoring/dashboards/ \
		--dry-run=client -o yaml | kubectl apply -f -
	kubectl -n monitoring label configmap paneles-qai grafana_dashboard=1 --overwrite
	@# El adaptador publica custom.metrics.k8s.io a partir de Prometheus. Sin
	@# el, el HPA no puede leer peticiones_en_curso y se queda solo con CPU,
	@# que en este servicio no refleja la saturacion.
	helm upgrade --install adaptador prometheus-community/prometheus-adapter \
		--version $(VERSION_ADAPTADOR) -n monitoring \
		-f monitoring/prometheus-adapter-values.yaml --timeout 6m

grafana:
	@echo "Usuario: admin   Contrasena: cmica-demo"
	@echo "Abre http://localhost:3000"
	kubectl -n monitoring port-forward svc/monitoreo-grafana 3000:80

prometheus:
	@echo "Abre http://localhost:9090"
	kubectl -n monitoring port-forward svc/monitoreo-prometheus 9090:9090

#############################################################################
# Spark
#############################################################################

.PHONY: spark-datos spark-run spark-ui
spark-datos:
	$(eval BUCKET := $(shell $(TF) output -raw bucket_datalake 2>/dev/null))
	@test -n "$(BUCKET)" || { echo -e "$(ROJO)No hay bucket. Ejecuta make tf-apply.$(FIN)"; exit 1; }
	@echo -e "$(AZUL)Generando 2 millones de eventos de auditoria...$(FIN)"
	kubectl -n spark exec deploy/spark-master -- \
		python3 /opt/datos/generar_logs.py --eventos 2000000 --particiones 16 \
		--salida /tmp/logs --bucket $(BUCKET)

# spark.driver.host es IMPRESCINDIBLE. Sin fijarlo, el driver se anuncia con
# el nombre del pod, que los executors de otros pods no pueden resolver: el
# job se queda colgado sin ningun mensaje de error.
spark-run:
	$(eval BUCKET := $(shell $(TF) output -raw bucket_datalake 2>/dev/null))
	$(eval PG := $(shell $(TF) output -raw endpoint_postgres 2>/dev/null))
	$(eval IP := $(shell kubectl -n spark get pod -l componente=master -o jsonpath='{.items[0].status.podIP}'))
	kubectl -n spark exec deploy/spark-master -- /opt/spark/bin/spark-submit \
		--master spark://spark-master:7077 \
		--conf spark.driver.host=$(IP) \
		--conf spark.cores.max=2 \
		--conf spark.executor.memory=1200m \
		--jars /opt/spark/jars/postgresql.jar \
		/opt/jobs/analitica_logs.py \
		--entrada s3a://$(BUCKET)/raw/logs/ \
		--salida  s3a://$(BUCKET)/curated/ \
		--jdbc-url "jdbc:postgresql://$(PG):5432/analitica"

spark-ui:
	@echo "Spark UI del maestro: http://localhost:8080"
	kubectl -n spark port-forward svc/spark-master 8080:8080

#############################################################################
# Pruebas
#############################################################################

.PHONY: load-test chaos-pod chaos-spark chaos-node token
token:
	@python -c "import sys; sys.path.insert(0,'services/rag-api/adapter'); \
		from autenticacion import obtener_token_de_prueba; \
		print(obtener_token_de_prueba('creditos@cmica-demo.pe', input('Contrasena: ')))"

load-test:
	@mkdir -p tests/load/resultados
	k6 run -e URL=$${URL:-http://localhost:18080} -e TOKEN=$${TOKEN:-} tests/load/k6-chat.js

chaos-pod:
	bash tests/chaos/01-kill-rag-pod.sh

chaos-spark:
	bash tests/chaos/02-kill-spark-worker.sh

chaos-node:
	GRUPO_ESCALADO=$$($(TF) output -raw grupo_escalado) bash tests/chaos/03-terminate-node.sh

#############################################################################
# Destruccion
#############################################################################

.PHONY: down
down:
	$(call confirmar,ATENCION: se va a DESTRUIR todo el entorno de demostracion en AWS.)
	@echo -e "$(AZUL)1/3 Eliminando objetos de Kubernetes que crean recursos en AWS...$(FIN)"
	@# El orden importa: los PVC crean volumenes EBS y los Service de tipo
	@# LoadBalancer crean balanceadores. Si no se borran antes, Terraform no
	@# puede destruir la VPC y quedan recursos huerfanos facturando.
	-kubectl delete -f k8s/qai/ --ignore-not-found --timeout=120s
	-kubectl delete -f k8s/spark/ --ignore-not-found --timeout=120s
	-helm uninstall monitoreo -n monitoring --timeout 5m
	-kubectl delete pvc --all -n qai --timeout=120s
	-kubectl delete pvc --all -n monitoring --timeout=120s
	@echo -e "$(AZUL)2/3 Vaciando los buckets y destruyendo la infraestructura...$(FIN)"
	@# force_destroy se encarga de los objetos versionados, pero vaciar
	@# antes hace el destroy mas rapido y evita que un fallo a mitad deje
	@# los buckets llenos y el destroy siguiente bloqueado.
	-@for B in $$($(TF) output -raw bucket_datalake 2>/dev/null) $$($(TF) output -raw bucket_documentos 2>/dev/null); do \
		echo "  vaciando $$B"; aws s3 rm "s3://$$B" --recursive --only-show-errors || true; \
	done
	$(TF) destroy -input=false -auto-approve
	@echo -e "$(AZUL)3/3 Comprobando que no quedo nada huerfano...$(FIN)"
	@$(MAKE) --no-print-directory verificar-limpieza

.PHONY: verificar-limpieza
verificar-limpieza:
	@echo ""
	@echo "Recursos con la etiqueta proyecto=cloud-demo que siguen existiendo:"
	@echo "(las instancias terminadas conservan sus etiquetas cerca de una"
	@echo " hora; lo que cuenta es que estas cifras sean 0, no lo que diga"
	@echo " resourcegroupstaggingapi, que va con retardo)"
	@echo -n "  Instancias EC2  : "; aws ec2 describe-instances --region $(REGION) \
		--filters "Name=tag:proyecto,Values=cloud-demo" "Name=instance-state-name,Values=running,stopped,pending" \
		--query 'length(Reservations[].Instances[])' --output text
	@echo -n "  Balanceadores   : "; aws elbv2 describe-load-balancers --region $(REGION) \
		--query 'length(LoadBalancers[?starts_with(LoadBalancerName,`qai-demo`)])' --output text
	@echo -n "  Volumenes EBS   : "; aws ec2 describe-volumes --region $(REGION) \
		--filters "Name=tag:proyecto,Values=cloud-demo" --query 'length(Volumes[])' --output text
	@echo -n "  IPs elasticas   : "; aws ec2 describe-addresses --region $(REGION) \
		--filters "Name=tag:proyecto,Values=cloud-demo" --query 'length(Addresses[])' --output text
	@echo -n "  Bases de datos  : "; aws rds describe-db-instances --region $(REGION) \
		--query 'length(DBInstances[?starts_with(DBInstanceIdentifier,`qai-demo`)])' --output text
	@echo ""
	@echo "Todo a 0 salvo ECR (las imagenes se conservan a proposito: ~0,10 USD/mes)."
