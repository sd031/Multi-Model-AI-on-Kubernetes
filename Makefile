##
## Multi-Model AI on Kubernetes — Makefile
## Local development using Kind (Kubernetes in Docker)
##

CLUSTER_NAME    := multi-model-ai
KIND_CONFIG     := k8s/cluster/kind-config.yaml
REGISTRY_PREFIX := multi-model-ai
VERSION         := v1.0

MODELS := model-a model-b model-c model-llama ai-router

.PHONY: all setup teardown build load deploy demo-routing demo-scaling port-forward clean help

## ─────────────────────────────────────────────────────────────────────────────
## Core targets
## ─────────────────────────────────────────────────────────────────────────────

all: setup build load deploy
	@echo ""
	@echo "✅  Multi-Model AI cluster is ready!"
	@echo ""
	@echo "  Router API  : http://localhost:30080/api/v1/chat/completions"
	@echo "  Prometheus  : http://localhost:30090"
	@echo "  Grafana     : http://localhost:30080/grafana  (admin/admin)"
	@echo ""
	@echo "Run 'make demo-routing'   to see intelligent request routing"
	@echo "Run 'make demo-scaling'   to trigger HPA auto-scaling"
	@echo "Run 'make demo-monitoring' to open monitoring dashboards"
	@echo "Run 'make logs'           to tail all service logs"

## Create the Kind cluster
cluster-create:
	@echo "── Creating Kind cluster '$(CLUSTER_NAME)' ──────────────────────"
	@kind get clusters 2>/dev/null | grep -q "^$(CLUSTER_NAME)$$" \
		&& echo "  Cluster already exists, skipping." \
		|| kind create cluster --name $(CLUSTER_NAME) --config $(KIND_CONFIG)
	@kubectl cluster-info --context kind-$(CLUSTER_NAME)

## Install NGINX ingress controller inside the cluster
ingress-install:
	@echo "── Installing NGINX Ingress Controller ──────────────────────────"
	@kubectl apply -f k8s/ingress/ingress-nginx.yaml
	@echo "  Waiting for ingress-nginx pods to be ready..."
	@kubectl wait --namespace ingress-nginx \
		--for=condition=ready pod \
		--selector=app.kubernetes.io/component=controller \
		--timeout=120s 2>/dev/null || true

## Create namespaces
namespaces:
	@echo "── Creating namespaces ──────────────────────────────────────────"
	@kubectl apply -f k8s/namespaces/namespaces.yaml

## Full setup: cluster + ingress + namespaces
setup: cluster-create ingress-install namespaces
	@echo "── Cluster setup complete ───────────────────────────────────────"

## ─────────────────────────────────────────────────────────────────────────────
## Docker image management
## ─────────────────────────────────────────────────────────────────────────────

## Build all Docker images
build:
	@echo "── Building Docker images ───────────────────────────────────────"
	@for svc in $(MODELS); do \
		echo "  Building $(REGISTRY_PREFIX)/$$svc:$(VERSION)..."; \
		docker build -t $(REGISTRY_PREFIX)/$$svc:$(VERSION) services/$$svc/; \
	done
	@echo "  All images built."

## Load images into Kind cluster (avoids Docker Hub pulls)
load:
	@echo "── Loading images into Kind cluster ─────────────────────────────"
	@for svc in $(MODELS); do \
		echo "  Loading $(REGISTRY_PREFIX)/$$svc:$(VERSION)..."; \
		kind load docker-image $(REGISTRY_PREFIX)/$$svc:$(VERSION) --name $(CLUSTER_NAME); \
	done
	@echo "  All images loaded."

## Build + load in one step
push: build load

## ─────────────────────────────────────────────────────────────────────────────
## Deployment
## ─────────────────────────────────────────────────────────────────────────────

## Deploy RBAC resources
deploy-rbac:
	@kubectl apply -f k8s/rbac/

## Deploy Ollama inference backend (pulls image from Docker Hub, downloads model on first run)
deploy-ollama:
	@echo "── Deploying Ollama backend ──────────────────────────────────────"
	@kubectl apply -f k8s/ollama/
	@echo "  Waiting for Ollama pod to start (first run downloads ~1.3 GB model, may take several minutes)..."
	@kubectl rollout status deployment/ollama -n ai-models --timeout=600s

## Deploy models
deploy-models:
	@echo "── Deploying AI models ──────────────────────────────────────────"
	@kubectl apply -f k8s/models/
	@echo "  Waiting for model pods to be ready..."
	@kubectl rollout status deployment/model-a -n ai-models --timeout=120s
	@kubectl rollout status deployment/model-b -n ai-models --timeout=120s
	@kubectl rollout status deployment/model-c -n ai-models --timeout=120s
	@kubectl rollout status deployment/model-llama -n ai-models --timeout=120s

## Deploy router
deploy-router:
	@echo "── Deploying AI Router ──────────────────────────────────────────"
	@kubectl apply -f k8s/router/
	@kubectl rollout status deployment/ai-router -n ai-models --timeout=120s

## Deploy ingress routes
deploy-ingress:
	@echo "── Configuring Ingress routes ───────────────────────────────────"
	@kubectl apply -f k8s/ingress/ingress.yaml

## Deploy HPA (Horizontal Pod Autoscaler)
deploy-hpa:
	@echo "── Applying HPA policies ────────────────────────────────────────"
	@kubectl apply -f k8s/scaling/

## Deploy monitoring stack
deploy-monitoring:
	@echo "── Deploying Prometheus + Grafana ───────────────────────────────"
	@kubectl apply -f k8s/monitoring/
	@echo "  Waiting for Prometheus..."
	@kubectl rollout status deployment/prometheus -n monitoring --timeout=120s
	@echo "  Waiting for Grafana..."
	@kubectl rollout status deployment/grafana -n monitoring --timeout=120s

## Full deploy
deploy: deploy-rbac deploy-ollama deploy-models deploy-router deploy-ingress deploy-hpa deploy-monitoring
	@echo "── All workloads deployed ───────────────────────────────────────"
	@make status

## ─────────────────────────────────────────────────────────────────────────────
## Status & observability
## ─────────────────────────────────────────────────────────────────────────────

status:
	@echo ""
	@echo "═══════════════════════════════════════════════════════════════════"
	@echo "  Cluster: $(CLUSTER_NAME)"
	@echo "═══════════════════════════════════════════════════════════════════"
	@echo ""
	@echo "── Pods (ai-models namespace) ───────────────────────────────────"
	@kubectl get pods -n ai-models -o wide 2>/dev/null || true
	@echo ""
	@echo "── Pods (monitoring namespace) ──────────────────────────────────"
	@kubectl get pods -n monitoring -o wide 2>/dev/null || true
	@echo ""
	@echo "── Services ─────────────────────────────────────────────────────"
	@kubectl get svc -n ai-models 2>/dev/null || true
	@echo ""
	@echo "── HPA ──────────────────────────────────────────────────────────"
	@kubectl get hpa -n ai-models 2>/dev/null || true
	@echo ""

logs:
	@echo "── Streaming logs from ai-router ────────────────────────────────"
	@kubectl logs -n ai-models -l app=ai-router --tail=50 -f

logs-models:
	@kubectl logs -n ai-models -l "app in (model-a,model-b,model-c,model-llama)" --tail=20 -f

## Watch pod count (useful during scaling demo)
watch-pods:
	@watch -n2 kubectl get pods -n ai-models -o wide

## ─────────────────────────────────────────────────────────────────────────────
## Port-forwarding shortcuts
## ─────────────────────────────────────────────────────────────────────────────

pf-router:
	@echo "Forwarding localhost:8080 → ai-router-svc:8080"
	@kubectl port-forward svc/ai-router-svc 8080:8080 -n ai-models

pf-prometheus:
	@echo "Forwarding localhost:9090 → prometheus-svc:9090"
	@kubectl port-forward svc/prometheus-svc 9090:9090 -n monitoring

pf-grafana:
	@echo "Forwarding localhost:3000 → grafana-svc:3000  (admin/admin)"
	@kubectl port-forward svc/grafana-svc 3000:3000 -n monitoring

## ─────────────────────────────────────────────────────────────────────────────
## Demos
## ─────────────────────────────────────────────────────────────────────────────

demo-routing:
	@bash demos/04-demo-routing.sh

demo-scaling:
	@bash demos/05-demo-scaling.sh

demo-monitoring:
	@bash demos/06-demo-monitoring.sh

demo-all:
	@bash demos/04-demo-routing.sh
	@bash demos/05-demo-scaling.sh
	@bash demos/06-demo-monitoring.sh

## ─────────────────────────────────────────────────────────────────────────────
## Cleanup
## ─────────────────────────────────────────────────────────────────────────────

delete-workloads:
	@kubectl delete -f k8s/monitoring/ --ignore-not-found
	@kubectl delete -f k8s/scaling/    --ignore-not-found
	@kubectl delete -f k8s/ingress/    --ignore-not-found
	@kubectl delete -f k8s/router/     --ignore-not-found
	@kubectl delete -f k8s/models/     --ignore-not-found
	@kubectl delete -f k8s/ollama/     --ignore-not-found
	@kubectl delete -f k8s/rbac/       --ignore-not-found

teardown:
	@echo "── Deleting Kind cluster '$(CLUSTER_NAME)' ──────────────────────"
	@kind delete cluster --name $(CLUSTER_NAME)
	@echo "  Cluster deleted."

clean: delete-workloads
	@echo "  Workloads removed. Cluster still running."

## ─────────────────────────────────────────────────────────────────────────────
## Help
## ─────────────────────────────────────────────────────────────────────────────

help:
	@echo ""
	@echo "Multi-Model AI on Kubernetes — available targets"
	@echo "────────────────────────────────────────────────"
	@echo "  make all              Full setup: cluster + build + deploy"
	@echo "  make setup            Create Kind cluster + ingress + namespaces"
	@echo "  make build            Build all Docker images"
	@echo "  make load             Load images into Kind"
	@echo "  make deploy           Deploy all workloads to cluster"
	@echo "  make status           Show pods, services, HPA"
	@echo "  make demo-routing     Run routing demo"
	@echo "  make demo-scaling     Run HPA scaling demo"
	@echo "  make demo-monitoring  Show monitoring endpoints"
	@echo "  make pf-router        Port-forward router → localhost:8080"
	@echo "  make pf-grafana       Port-forward Grafana → localhost:3000"
	@echo "  make pf-prometheus    Port-forward Prometheus → localhost:9090"
	@echo "  make logs             Tail ai-router logs"
	@echo "  make watch-pods       Watch pod count (for scaling demo)"
	@echo "  make clean            Remove workloads (keep cluster)"
	@echo "  make teardown         Delete Kind cluster entirely"
	@echo ""
