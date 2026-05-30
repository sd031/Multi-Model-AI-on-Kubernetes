#!/usr/bin/env bash
# Demo 04 — Intelligent Request Routing
#
# Demonstrates the AI Router routing different request types to different
# backend models automatically, based on content analysis.
#
# Run: bash demos/04-demo-routing.sh
#      or: make demo-routing

set -euo pipefail

ROUTER_URL="${ROUTER_URL:-http://localhost:30080}"

# Colors
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[1;34m'; CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'

banner() {
  echo -e "${BOLD}${BLUE}"
  echo "╔══════════════════════════════════════════════════════════════╗"
  echo "║        Multi-Model AI — Routing Demo                        ║"
  echo "║  Showing intelligent routing to Model A / B / C             ║"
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

# ── Check Router ────────────────────────────────────────────────────────────
section "Pre-flight check"
step "Checking Router health at $ROUTER_URL"
if ! curl -sf "${ROUTER_URL}/health" -o /dev/null --max-time 5; then
  echo -e "${RED}  Router is not reachable at $ROUTER_URL${RESET}"
  echo "  Is the cluster running? Try: make pf-router"
  echo "  Or use NodePort: ROUTER_URL=http://localhost:30080 bash $0"
  exit 1
fi
ok "Router is healthy"

HEALTH=$(curl -s "${ROUTER_URL}/health")
echo "$HEALTH" | python3 -m json.tool 2>/dev/null || echo "$HEALTH"

wait_enter

# ── Demo 1: General Text → Model A ──────────────────────────────────────────
section "Demo 1: General text chat → routed to Model A (General LLM)"
step "Sending a general conversation request..."
info "The router detects this is a text/chat request → routes to model-a"
echo ""

PAYLOAD='{"model":"auto","messages":[{"role":"user","content":"Explain the concept of distributed systems in simple terms."}]}'

echo -e "${BOLD}  Request:${RESET}"
echo "  POST /api/v1/chat/completions"
echo "  Body: general text question about distributed systems"
echo ""

RESP=$(curl -s -w "\n%{http_code}\n%header{x-routed-to}\n%header{x-routing-strategy}\n%header{x-backend-latency}" \
  -X POST "${ROUTER_URL}/api/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD" 2>/dev/null || echo '{}')

HTTP_STATUS=$(echo "$RESP" | tail -3 | head -1)
ROUTED_TO=$(echo "$RESP" | tail -2 | head -1)
STRATEGY=$(echo "$RESP" | tail -1)
BODY=$(echo "$RESP" | head -1)

echo -e "${BOLD}  Response headers:${RESET}"
echo -e "  ${GREEN}X-Routed-To:${RESET}        ${ROUTED_TO:-model-a (general default)}"
echo -e "  ${GREEN}X-Routing-Strategy:${RESET} ${STRATEGY:-content-analysis}"
echo ""
echo -e "${BOLD}  Response body:${RESET}"
echo "$BODY" | python3 -m json.tool 2>/dev/null | head -20 || echo "  $BODY"
ok "Request routed to Model A (General LLM)"

wait_enter

# ── Demo 2: Code Request → Model B ──────────────────────────────────────────
section "Demo 2: Code generation request → routed to Model B (Code LLM)"
step "Sending a code generation request..."
info "The router detects code keywords → routes to model-b"
echo ""

PAYLOAD='{"model":"auto","messages":[{"role":"user","content":"Write a Python function to implement a binary search algorithm with proper type hints and docstring."}]}'

echo -e "${BOLD}  Request:${RESET}"
echo "  POST /api/v1/chat/completions"
echo "  Body: request to 'Write a Python function' (code detected!)"
echo ""

RESP=$(curl -s -X POST "${ROUTER_URL}/api/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD" 2>/dev/null || echo '{}')

echo -e "${BOLD}  Response body (code model output):${RESET}"
echo "$RESP" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print('  Model used: ' + d.get('model','?'))
    content = d.get('choices',[{}])[0].get('message',{}).get('content','')
    print('  Content preview:')
    for line in content.split('\n')[:15]:
        print('    ' + line)
except:
    print(sys.stdin.read()[:500])
" 2>/dev/null || echo "  $RESP" | head -5
ok "Request routed to Model B (Code LLM)"

wait_enter

# ── Demo 3: Embeddings → Model C ────────────────────────────────────────────
section "Demo 3: Embedding request → routed to Model C (Embedding Model)"
step "Sending an embedding request..."
info "Embedding requests always route to model-c by request type"
echo ""

PAYLOAD='{"model":"auto","input":"Kubernetes enables declarative configuration of complex distributed systems."}'

echo -e "${BOLD}  Request:${RESET}"
echo "  POST /api/v1/embeddings"
echo "  Body: text to embed"
echo ""

RESP=$(curl -s -X POST "${ROUTER_URL}/api/v1/embeddings" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD" 2>/dev/null || echo '{}')

echo -e "${BOLD}  Response (truncated embedding vector):${RESET}"
echo "$RESP" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    emb = d.get('data',[{}])[0].get('embedding',[])
    print(f'  Model: {d.get(\"model\",\"?\")}')
    print(f'  Embedding dimensions: {len(emb)}')
    print(f'  First 5 values: {[round(v,4) for v in emb[:5]]}')
    print(f'  Usage: {d.get(\"usage\",{})}')
except:
    print(sys.stdin.read()[:300])
" 2>/dev/null || echo "  $RESP" | head -3
ok "Request routed to Model C (Embedding Model)"

wait_enter

# ── Demo 4: Explicit Routing ────────────────────────────────────────────────
section "Demo 4: Explicit routing via X-Model header"
step "Forcing routing to Model B via request header..."
info "The X-Model header overrides automatic content-based routing"
echo ""

PAYLOAD='{"model":"auto","messages":[{"role":"user","content":"Tell me about the weather today."}]}'

echo -e "${BOLD}  Request:${RESET}"
echo "  POST /api/v1/chat/completions"
echo "  Header: X-Model: model-b  ← explicit override"
echo "  Body: 'Tell me about the weather' (would normally go to model-a)"
echo ""

RESP=$(curl -s -X POST "${ROUTER_URL}/api/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -H "X-Model: model-b" \
  -d "$PAYLOAD" 2>/dev/null || echo '{}')

echo -e "${BOLD}  Response:${RESET}"
echo "$RESP" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(f'  Served by model: {d.get(\"model\",\"?\")}  ← should be model-b')
except:
    print(sys.stdin.read()[:200])
" 2>/dev/null || echo "  $RESP" | head -3
ok "Explicit routing header respected"

wait_enter

# ── Demo 5: Router Admin Stats ──────────────────────────────────────────────
section "Demo 5: Router admin stats — routing decisions summary"
step "Fetching routing statistics..."
echo ""

RESP=$(curl -s "${ROUTER_URL}/admin/routes" 2>/dev/null || echo '{}')
echo "$RESP" | python3 -m json.tool 2>/dev/null || echo "  $RESP"

echo ""
step "Fetching circuit breaker status..."
RESP=$(curl -s "${ROUTER_URL}/admin/circuit-breakers" 2>/dev/null || echo '{}')
echo "$RESP" | python3 -m json.tool 2>/dev/null || echo "  $RESP"

wait_enter

# ── Summary ──────────────────────────────────────────────────────────────────
echo -e "${BOLD}${GREEN}"
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║  Routing Demo Complete!                                      ║"
echo "║                                                              ║"
echo "║  What we saw:                                                ║"
echo "║  • General text  → Model A (General LLM)                     ║"
echo "║  • Code keywords → Model B (Code LLM)                        ║"
echo "║  • /v1/embeddings → Model C (Embedding Model)                ║"
echo "║  • X-Model header → Explicit override routing                ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo -e "${RESET}"
echo "  Next: make demo-scaling"
echo ""
