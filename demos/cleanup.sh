#!/usr/bin/env bash
# Cleanup — remove workloads and optionally delete the Kind cluster
# Run: bash demos/cleanup.sh

set -euo pipefail

CLUSTER_NAME="multi-model-ai"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BOLD='\033[1m'; RESET='\033[0m'

cd "$(dirname "$0")/.."

echo -e "\n${BOLD}Multi-Model AI — Cleanup${RESET}"
echo "─────────────────────────────────────"
echo ""
echo "  Options:"
echo "    1) Remove workloads only (keep cluster running)"
echo "    2) Delete Kind cluster entirely"
echo "    3) Cancel"
echo ""
printf "  Choice [1/2/3]: "
read -r CHOICE

case "$CHOICE" in
  1)
    echo -e "\n${YELLOW}Removing workloads...${RESET}"
    kubectl delete -f k8s/monitoring/ --ignore-not-found 2>/dev/null || true
    kubectl delete -f k8s/scaling/    --ignore-not-found 2>/dev/null || true
    kubectl delete -f k8s/ingress/ingress.yaml --ignore-not-found 2>/dev/null || true
    kubectl delete -f k8s/router/     --ignore-not-found 2>/dev/null || true
    kubectl delete -f k8s/models/     --ignore-not-found 2>/dev/null || true
    kubectl delete -f k8s/rbac/       --ignore-not-found 2>/dev/null || true
    echo -e "${GREEN}✓  Workloads removed. Cluster '$CLUSTER_NAME' still running.${RESET}"
    ;;
  2)
    echo -e "\n${RED}Deleting Kind cluster '$CLUSTER_NAME'...${RESET}"
    kind delete cluster --name "$CLUSTER_NAME"
    echo -e "${GREEN}✓  Cluster deleted.${RESET}"
    ;;
  3|*)
    echo "Cancelled."
    ;;
esac
