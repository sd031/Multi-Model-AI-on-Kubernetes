#!/usr/bin/env bash
# Demo 05 — HPA Auto-Scaling
#
# Demonstrates Kubernetes Horizontal Pod Autoscaler triggering scale-up
# by generating load on model-a, then watching pods multiply, then scale down.
#
# Run: bash demos/05-demo-scaling.sh
#      or: make demo-scaling

set -euo pipefail

ROUTER_URL="${ROUTER_URL:-http://localhost:30080}"
NAMESPACE="ai-models"
TARGET_DEPLOYMENT="model-a"
LOAD_DURATION=60      # seconds to run load generator
CONCURRENT=10         # concurrent requests
INTERVAL=0.1          # seconds between requests per worker

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[1;34m'; CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'

banner() {
  echo -e "${BOLD}${BLUE}"
  echo "╔══════════════════════════════════════════════════════════════╗"
  echo "║        Multi-Model AI — Scaling Demo                        ║"
  echo "║  HPA auto-scales pods under load, then scales back down     ║"
  echo "╚══════════════════════════════════════════════════════════════╝"
  echo -e "${RESET}"
}

section() { echo -e "\n${BOLD}${CYAN}── $* ──────────────────────────────────────────${RESET}"; }
step()    { echo -e "${YELLOW}▶  $*${RESET}"; }
ok()      { echo -e "${GREEN}✓  $*${RESET}"; }
info()    { echo -e "   $*"; }

cd "$(dirname "$0")/.."

banner

section "Pre-flight check"
step "Verifying router reachability..."
if ! curl -sf "${ROUTER_URL}/health" -o /dev/null --max-time 5; then
  echo -e "${RED}Router not reachable at $ROUTER_URL${RESET}"
  echo "Try: make pf-router  (then ROUTER_URL=http://localhost:8080 bash $0)"
  exit 1
fi
ok "Router healthy"

step "Current pod count for $TARGET_DEPLOYMENT"
kubectl get pods -n "$NAMESPACE" -l "app=$TARGET_DEPLOYMENT" --no-headers | wc -l | xargs echo "  Pods:"
kubectl get hpa -n "$NAMESPACE" "$TARGET_DEPLOYMENT-hpa" 2>/dev/null || \
  kubectl get hpa -n "$NAMESPACE" 2>/dev/null

echo ""
echo -e "  ${BOLD}Before scaling:${RESET}"
kubectl get pods -n "$NAMESPACE" -l "app=$TARGET_DEPLOYMENT" -o wide

echo ""
echo -e "${BOLD}  Press [Enter] to start load generation...${RESET}"
read -r

# ── Generate Load ─────────────────────────────────────────────────────────
section "Generating load on $TARGET_DEPLOYMENT (${LOAD_DURATION}s, ${CONCURRENT} concurrent)"
step "Launching background load generator..."

PAYLOAD='{"model":"auto","messages":[{"role":"user","content":"Explain how distributed databases handle consistency."}]}'

load_worker() {
  local end_time=$((SECONDS + LOAD_DURATION))
  local count=0
  while [ $SECONDS -lt $end_time ]; do
    curl -sf -X POST "${ROUTER_URL}/api/v1/chat/completions" \
      -H "Content-Type: application/json" \
      -d "$PAYLOAD" -o /dev/null 2>/dev/null && count=$((count+1)) || true
    sleep "$INTERVAL"
  done
  echo "Worker done: $count requests"
}

# Launch concurrent workers
PIDS=()
for i in $(seq 1 $CONCURRENT); do
  load_worker &
  PIDS+=($!)
done

ok "Load generation started (PIDs: ${PIDS[*]})"
echo ""
echo -e "  Watching pod count (updates every 10s)..."
echo -e "  ${YELLOW}Note: HPA triggers after ~30s when CPU > 70%${RESET}"
echo ""

# Watch pod scaling for the duration
START=$SECONDS
while [ $((SECONDS - START)) -lt $LOAD_DURATION ]; do
  ELAPSED=$((SECONDS - START))
  POD_COUNT=$(kubectl get pods -n "$NAMESPACE" -l "app=$TARGET_DEPLOYMENT" --no-headers 2>/dev/null | grep -c Running || echo 0)
  HPA_INFO=$(kubectl get hpa -n "$NAMESPACE" 2>/dev/null | grep "$TARGET_DEPLOYMENT" | awk '{print "Replicas: "$6"/"$5"  CPU: "$3}' 2>/dev/null || echo "HPA info loading...")
  printf "\r  [%3ds/%ds] Pods running: %-2s  %s     " \
    "$ELAPSED" "$LOAD_DURATION" "$POD_COUNT" "$HPA_INFO"
  sleep 5
done
echo ""

# Stop load workers
ok "Load generation complete. Stopping workers..."
for pid in "${PIDS[@]}"; do
  kill "$pid" 2>/dev/null || true
done
wait 2>/dev/null || true

section "Post-load pod count"
kubectl get pods -n "$NAMESPACE" -l "app=$TARGET_DEPLOYMENT" -o wide
echo ""
kubectl get hpa -n "$NAMESPACE" 2>/dev/null || true

section "Watching scale-down (wait for stabilization window: ~120s)"
step "HPA will scale down after CPU drops below threshold..."
echo ""
echo "  Watching every 15 seconds. Press Ctrl+C to exit early."
echo ""

for i in $(seq 1 8); do
  POD_COUNT=$(kubectl get pods -n "$NAMESPACE" -l "app=$TARGET_DEPLOYMENT" --no-headers 2>/dev/null | wc -l | tr -d ' ')
  printf "  [%3ds] Pods: %s  " $((i * 15)) "$POD_COUNT"
  kubectl get hpa -n "$NAMESPACE" 2>/dev/null | grep "$TARGET_DEPLOYMENT" | awk '{printf "HPA: %s/%s  CPU: %s\n", $6,$5,$3}' 2>/dev/null || echo ""
  sleep 15
done

section "Final state"
kubectl get pods -n "$NAMESPACE" -o wide
echo ""
kubectl get hpa -n "$NAMESPACE" 2>/dev/null || true

echo -e "\n${BOLD}${GREEN}"
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║  Scaling Demo Complete!                                      ║"
echo "║                                                              ║"
echo "║  What we saw:                                                ║"
echo "║  • Initial: min replicas (1 pod)                             ║"
echo "║  • Under load: HPA scales up to handle traffic              ║"
echo "║  • After load: HPA scales back down (stabilization window)  ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo -e "${RESET}"
echo "  Next: make demo-monitoring"
echo ""
