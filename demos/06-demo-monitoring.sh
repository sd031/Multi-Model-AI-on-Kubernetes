#!/usr/bin/env bash
# Demo 06 — Monitoring with Prometheus & Grafana
#
# Shows how to access the monitoring stack, view metrics, and use dashboards.
# Run: bash demos/06-demo-monitoring.sh
#      or: make demo-monitoring

set -euo pipefail

PROMETHEUS_URL="${PROMETHEUS_URL:-http://localhost:30090}"
GRAFANA_URL="${GRAFANA_URL:-http://localhost:30300}"
ROUTER_URL="${ROUTER_URL:-http://localhost:30080}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[1;34m'; CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'

banner() {
  echo -e "${BOLD}${BLUE}"
  echo "╔══════════════════════════════════════════════════════════════╗"
  echo "║        Multi-Model AI — Monitoring Demo                     ║"
  echo "║  Prometheus metrics + Grafana dashboards                    ║"
  echo "╚══════════════════════════════════════════════════════════════╝"
  echo -e "${RESET}"
}

section() { echo -e "\n${BOLD}${CYAN}── $* ──────────────────────────────────────────${RESET}"; }
step()    { echo -e "${YELLOW}▶  $*${RESET}"; }
ok()      { echo -e "${GREEN}✓  $*${RESET}"; }
info()    { echo -e "   $*"; }

wait_enter() {
  echo -e "\n${BOLD}  Press [Enter] to continue...${RESET}"
  read -r
}

cd "$(dirname "$0")/.."

banner

section "Access URLs"
echo ""
echo -e "  ${BOLD}Prometheus:${RESET}  $PROMETHEUS_URL"
echo -e "  ${BOLD}Grafana:${RESET}     $GRAFANA_URL  (admin / admin)"
echo -e "  ${BOLD}Router API:${RESET}  $ROUTER_URL"
echo ""
echo "  (If using NodePort you can access these in your browser directly.)"
echo "  (If not, run: make pf-prometheus  OR  make pf-grafana)"

wait_enter

# ── Prometheus Metrics ──────────────────────────────────────────────────────
section "Querying Prometheus directly"
step "Checking Prometheus targets..."

TARGETS=$(curl -s "${PROMETHEUS_URL}/api/v1/targets" 2>/dev/null || echo '{"status":"down"}')
echo "$TARGETS" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    active = d.get('data',{}).get('activeTargets',[])
    print(f'  Total active targets: {len(active)}')
    for t in active[:8]:
        labels = t.get('labels',{})
        health = t.get('health','?')
        job = labels.get('job','?')
        instance = labels.get('instance','?')
        icon = '✓' if health == 'up' else '✗'
        print(f'    {icon}  [{health:4}]  job={job}  instance={instance}')
except Exception as e:
    print(f'  Could not reach Prometheus at $PROMETHEUS_URL: {e}')
" 2>/dev/null || info "Prometheus not reachable — check port-forward"

wait_enter

step "Querying request rate metrics..."
echo ""
echo -e "  ${BOLD}PromQL: rate(model_requests_total[1m])${RESET}"
QUERY=$(python3 -c "import urllib.parse; print(urllib.parse.quote('rate(model_requests_total[1m])'))" 2>/dev/null || echo "rate%28model_requests_total%5B1m%5D%29")
RESULT=$(curl -s "${PROMETHEUS_URL}/api/v1/query?query=${QUERY}" 2>/dev/null || echo '{}')
echo "$RESULT" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    results = d.get('data',{}).get('result',[])
    if results:
        print(f'  Found {len(results)} time series:')
        for r in results:
            metric = r.get('metric',{})
            val = r.get('value',[None,None])[1]
            print(f'    model={metric.get(\"model\",\"?\")} endpoint={metric.get(\"endpoint\",\"?\")}  rate={float(val or 0):.4f} req/s')
    else:
        print('  No data yet — send some requests first (make demo-routing)')
except:
    print('  Could not parse response')
" 2>/dev/null || info "No data"

echo ""
step "Querying latency (P99)..."
echo -e "  ${BOLD}PromQL: histogram_quantile(0.99, rate(model_request_duration_seconds_bucket[5m]))${RESET}"
QUERY2=$(python3 -c "import urllib.parse; print(urllib.parse.quote('histogram_quantile(0.99, rate(model_request_duration_seconds_bucket[5m]))'))" 2>/dev/null || echo "histogram_quantile%280.99%2C+rate%28model_request_duration_seconds_bucket%5B5m%5D%29%29")
RESULT2=$(curl -s "${PROMETHEUS_URL}/api/v1/query?query=${QUERY2}" 2>/dev/null || echo '{}')
echo "$RESULT2" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    results = d.get('data',{}).get('result',[])
    if results:
        for r in results:
            metric = r.get('metric',{})
            val = r.get('value',[None,None])[1]
            print(f'    model={metric.get(\"model\",\"?\")}  P99 latency={float(val or 0)*1000:.1f}ms')
    else:
        print('  No data yet')
except:
    print('  Could not parse')
" 2>/dev/null || info "No data"

wait_enter

# ── Direct /metrics endpoints ───────────────────────────────────────────────
section "Viewing raw Prometheus metrics from the Router"
step "Fetching /metrics from ai-router..."
echo ""

METRICS=$(curl -s "${ROUTER_URL}/metrics" 2>/dev/null | grep "^router_" | head -20 || echo "# No metrics available")
if [ -n "$METRICS" ]; then
  echo "$METRICS"
else
  info "Router metrics not available (check port-forward or NodePort)"
fi

wait_enter

# ── Grafana Dashboard ───────────────────────────────────────────────────────
section "Grafana Dashboard"
echo ""
echo -e "  ${BOLD}${GREEN}Open in browser:${RESET}"
echo -e "  ${CYAN}${GRAFANA_URL}${RESET}"
echo ""
echo "  Login: admin / admin"
echo ""
echo "  Navigate to:  Dashboards → Multi-Model AI Dashboard"
echo ""
echo "  The dashboard shows:"
echo "    • Request Rate by Model       — which model handles most traffic"
echo "    • Request Latency P99         — tail latency per model"
echo "    • Active Requests             — real-time in-flight requests"
echo "    • Model Health Status         — health of each backend"
echo "    • Routing Decisions           — breakdown by routing strategy"
echo "    • Circuit Breaker Status      — open/closed state per model"
echo ""

if command -v open &>/dev/null; then
  echo -e "  ${BOLD}Opening Grafana in your browser...${RESET}"
  open "${GRAFANA_URL}" 2>/dev/null || true
elif command -v xdg-open &>/dev/null; then
  xdg-open "${GRAFANA_URL}" 2>/dev/null || true
fi

wait_enter

# ── Pod Metrics ─────────────────────────────────────────────────────────────
section "Kubernetes resource usage"
step "Current pod resource usage (requires metrics-server)..."
kubectl top pods -n ai-models 2>/dev/null || info "metrics-server not installed — HPA uses it for CPU-based scaling"
echo ""
kubectl get hpa -n ai-models 2>/dev/null || true

echo -e "\n${BOLD}${GREEN}"
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║  Monitoring Demo Complete!                                   ║"
echo "║                                                              ║"
echo "║  Key metrics tracked:                                        ║"
echo "║  • model_requests_total       per model, endpoint, status    ║"
echo "║  • model_request_duration_*   histogram for latency          ║"
echo "║  • model_active_requests      concurrent in-flight count     ║"
echo "║  • model_healthy              binary health indicator        ║"
echo "║  • router_routing_decisions_total  by strategy               ║"
echo "║  • router_circuit_state       circuit breaker state          ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo -e "${RESET}"
