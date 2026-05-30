#!/usr/bin/env bash
# Demo 01 — Create the Kind cluster
# Run: bash demos/01-setup-cluster.sh

set -euo pipefail

CLUSTER_NAME="multi-model-ai"
KIND_CONFIG="k8s/cluster/kind-config.yaml"

print_step() { echo -e "\n\033[1;34m▶  $*\033[0m"; }
print_ok()   { echo -e "\033[1;32m✓  $*\033[0m"; }
print_info() { echo -e "\033[0;37m   $*\033[0m"; }

cd "$(dirname "$0")/.."

print_step "Checking prerequisites"
for cmd in kind kubectl docker; do
  if command -v "$cmd" &>/dev/null; then
    print_ok "$cmd found: $(command -v $cmd)"
  else
    echo "  ✗  '$cmd' not found. Please install it first." >&2
    exit 1
  fi
done

print_info "Docker: $(docker version --format '{{.Server.Version}}' 2>/dev/null)"
print_info "kind:   $(kind version)"
print_info "kubectl: $(kubectl version --client --short 2>/dev/null || kubectl version --client)"

print_step "Creating Kind cluster '$CLUSTER_NAME'"
if kind get clusters 2>/dev/null | grep -q "^${CLUSTER_NAME}$"; then
  print_ok "Cluster '$CLUSTER_NAME' already exists — skipping create"
else
  kind create cluster --name "$CLUSTER_NAME" --config "$KIND_CONFIG"
  print_ok "Cluster created"
fi

print_step "Verifying cluster connectivity"
kubectl cluster-info --context "kind-${CLUSTER_NAME}"

print_step "Cluster nodes"
kubectl get nodes -o wide

print_step "Installing NGINX Ingress Controller"
kubectl apply -f k8s/ingress/ingress-nginx.yaml

print_info "Waiting for ingress controller to be ready (up to 2 minutes)..."
kubectl wait --namespace ingress-nginx \
  --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller \
  --timeout=120s 2>/dev/null && print_ok "Ingress controller ready" || print_info "Ingress controller starting (may still be pulling image)"

print_step "Creating namespaces"
kubectl apply -f k8s/namespaces/namespaces.yaml
kubectl get namespaces ai-models monitoring

echo -e "\n\033[1;32m═══════════════════════════════════════════════════════\033[0m"
echo -e "\033[1;32m  Cluster '$CLUSTER_NAME' is ready!\033[0m"
echo -e "\033[1;32m═══════════════════════════════════════════════════════\033[0m"
echo ""
echo "  Next steps:"
echo "    make build    ← build Docker images"
echo "    make load     ← load images into Kind"
echo "    make deploy   ← deploy all workloads"
echo "  or simply: make all"
echo ""
