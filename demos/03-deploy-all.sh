#!/usr/bin/env bash
# Demo 03 — Deploy all workloads to the Kind cluster
# Run: bash demos/03-deploy-all.sh

set -euo pipefail

NAMESPACE="ai-models"
MON_NS="monitoring"

print_step()  { echo -e "\n\033[1;34m▶  $*\033[0m"; }
print_ok()    { echo -e "\033[1;32m✓  $*\033[0m"; }
print_info()  { echo -e "\033[0;37m   $*\033[0m"; }

cd "$(dirname "$0")/.."

wait_rollout() {
  local name=$1 ns=${2:-$NAMESPACE}
  print_info "Waiting for $name..."
  kubectl rollout status deployment/"$name" -n "$ns" --timeout=120s
  print_ok "$name is ready"
}

print_step "Applying RBAC"
kubectl apply -f k8s/rbac/

print_step "Deploying AI Models"
kubectl apply -f k8s/models/
wait_rollout model-a
wait_rollout model-b
wait_rollout model-c

print_step "Deploying AI Router"
kubectl apply -f k8s/router/
wait_rollout ai-router

print_step "Applying Ingress routes"
kubectl apply -f k8s/ingress/ingress.yaml

print_step "Applying HPA policies"
kubectl apply -f k8s/scaling/
kubectl get hpa -n "$NAMESPACE"

print_step "Deploying Monitoring stack"
kubectl apply -f k8s/monitoring/
wait_rollout prometheus "$MON_NS"
wait_rollout grafana "$MON_NS"

print_step "Final status"
echo ""
echo "── Pods (ai-models) ─────────────────────────────────────────────"
kubectl get pods -n "$NAMESPACE" -o wide
echo ""
echo "── Pods (monitoring) ────────────────────────────────────────────"
kubectl get pods -n "$MON_NS" -o wide
echo ""
echo "── Services ─────────────────────────────────────────────────────"
kubectl get svc -n "$NAMESPACE"
echo ""

echo -e "\033[1;32m"
echo "═══════════════════════════════════════════════════════════════"
echo "  All workloads deployed and ready!"
echo "═══════════════════════════════════════════════════════════════"
echo -e "\033[0m"
echo "  Access points (NodePort via Kind):"
echo "    Router API  : http://localhost:30080"
echo "    Prometheus  : http://localhost:30090"
echo "    Grafana     : http://localhost:30300  (admin/admin)"
echo ""
echo "  Quick test:"
echo "    curl -s http://localhost:30080/health | jq ."
echo ""
echo "  Run the demos:"
echo "    make demo-routing"
echo "    make demo-scaling"
echo "    make demo-monitoring"
echo ""
