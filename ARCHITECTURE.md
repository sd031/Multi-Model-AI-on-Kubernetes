# Architecture — Multi-Model AI on Kubernetes

## Overview

This project runs multiple specialized AI model services on a local Kubernetes cluster (Kind), with intelligent request routing, horizontal auto-scaling, and a full observability stack.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          Kind Kubernetes Cluster                            │
│                       (1 control-plane + 2 workers)                        │
│                                                                             │
│  ┌──────────┐   HTTP    ┌──────────────────────────────────────────────┐   │
│  │  Client  │──────────▶│         NGINX Ingress Controller             │   │
│  │ (curl /  │           │          (hostPort 30080/30443)              │   │
│  │ browser) │           └─────────────────────┬────────────────────────┘   │
│  └──────────┘                                 │ /api/*                     │
│                                               ▼                            │
│                          ┌────────────────────────────────────────┐        │
│                          │           AI Router Service             │        │
│                          │        (ai-router, port 8080)           │        │
│                          │                                         │        │
│                          │  Routing Engine:                        │        │
│                          │  1. X-Model header? → explicit route   │        │
│                          │  2. /v1/embeddings?  → model-c         │        │
│                          │  3. code keywords?   → model-b         │        │
│                          │  4. default          → model-a         │        │
│                          │                                         │        │
│                          │  Circuit Breaker (per model)            │        │
│                          │  Load Stats + Prometheus metrics        │        │
│                          └────────┬──────────┬──────────┬──────────┘        │
│                                   │          │          │                   │
│              ┌────────────────────▼─┐  ┌─────▼────┐  ┌─▼───────────────┐   │
│              │     Model A          │  │ Model B  │  │    Model C       │   │
│              │  General LLM         │  │ Code LLM │  │ Embedding Model  │   │
│              │  port: 8001          │  │ port:8002│  │  port: 8003      │   │
│              │  HPA: 1→5 pods       │  │ HPA:1→3  │  │  HPA: 1→5 pods  │   │
│              │  CPU target: 70%     │  │ CPU:60%  │  │  CPU target:80% │   │
│              └──────────────────────┘  └──────────┘  └─────────────────┘   │
│                                                                             │
│  ┌──────────────────────────────────────────────────────────────────────┐   │
│  │                        Monitoring Namespace                          │   │
│  │                                                                      │   │
│  │   ┌─────────────┐    scrapes     ┌─────────────┐                    │   │
│  │   │  Prometheus │◀───────────────│  All pods   │                    │   │
│  │   │  port 9090  │   /metrics     │  /metrics   │                    │   │
│  │   └──────┬──────┘                └─────────────┘                    │   │
│  │          │  datasource                                               │   │
│  │   ┌──────▼──────┐                                                   │   │
│  │   │   Grafana   │                                                   │   │
│  │   │  port 3000  │                                                   │   │
│  │   └─────────────┘                                                   │   │
│  └──────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Components

### 1. AI Router (`services/ai-router`)

The central gateway — the only service exposed externally.

| Aspect | Detail |
|---|---|
| Port | 8080 (NodePort 30080) |
| API | OpenAI-compatible (`/v1/chat/completions`, `/v1/completions`, `/v1/embeddings`) |
| Admin | `/admin/routes`, `/admin/circuit-breakers` |
| Image | `multi-model-ai/ai-router:v1.0` |

**Routing decision tree:**

```
POST /v1/chat/completions
  ├── X-Model: model-b → forward to model-b (explicit)
  ├── X-Model: model-c → forward to model-c (explicit)
  ├── detect_code(messages) = true → forward to model-b (code-detected)
  └── default → forward to model-a (general)

POST /v1/embeddings
  └── always → forward to model-c

POST /v1/completions
  ├── X-Model header → explicit
  ├── detect_code(prompt) → model-b
  └── default → model-a
```

**Circuit Breaker** (per backend model):
- State: `CLOSED` (healthy) or `OPEN` (disabled)
- Opens after 3 consecutive failures
- Auto-resets after 30 seconds
- Falls back to model-a for chat if target model is open

---

### 2. Model A — General LLM (`services/model-a`)

| Aspect | Detail |
|---|---|
| Port | 8001 |
| Type | Text generation, chat completion |
| Latency profile | 100–500ms (simulated) |
| HPA | min=1, max=5, CPU target=70% |

Endpoints: `POST /v1/chat/completions`, `POST /v1/completions`, `GET /health`, `GET /metrics`

---

### 3. Model B — Code LLM (`services/model-b`)

| Aspect | Detail |
|---|---|
| Port | 8002 |
| Type | Code generation, code completion |
| Languages | Python, JavaScript, Go, Bash |
| Latency profile | 50–250ms (faster — specialized) |
| HPA | min=1, max=3, CPU target=60% |

Detects target language from prompt keywords and returns syntax-highlighted code blocks.

---

### 4. Model C — Embedding Model (`services/model-c`)

| Aspect | Detail |
|---|---|
| Port | 8003 |
| Type | Text embeddings |
| Dimensions | 1536 |
| Latency profile | 10–30ms (very fast) |
| HPA | min=1, max=5, CPU target=80% |

Returns deterministic unit-normalized float vectors using hash-seeded random generation.

---

## Kubernetes Resources

### Namespaces

| Namespace | Purpose |
|---|---|
| `ai-models` | All model deployments, router, HPAs, ingress |
| `monitoring` | Prometheus, Grafana |
| `ingress-nginx` | NGINX ingress controller |

### Kind Cluster (`k8s/cluster/kind-config.yaml`)

```
Control Plane (ingress-ready=true)
  └── Port mapping: 80 → 30080, 443 → 30443
Worker Node 1
Worker Node 2
```

### HPA Behavior

```
Scale-Up:   stabilizationWindow=30s  → fast response to load
Scale-Down: stabilizationWindow=120s → slow scale-down to avoid flapping
```

---

## Request Flow

```
Client
  │
  │  POST http://localhost:30080/api/v1/chat/completions
  │  {"messages": [{"role": "user", "content": "Write a Python sort function"}]}
  │
  ▼
NGINX Ingress
  │  rewrite: /api/(.*) → /$1
  │
  ▼
AI Router (ai-router-svc:8080)
  │  1. Parse body
  │  2. detect_code("Write a Python sort function") → TRUE
  │  3. Check circuit breaker: model-b → CLOSED
  │  4. Forward to model-b-svc:8002
  │
  ▼
Model B (model-b-svc:8002)
  │  detect_language("Python sort") → python
  │  generate code response
  │
  ▼
AI Router
  │  Add headers: X-Routed-To: model-b, X-Routing-Strategy: code-detected
  │  Update Prometheus counter
  │
  ▼
Client
  Response: { "model": "model-b", "choices": [{ "message": { "content": "```python\ndef sort..." } }] }
```

---

## Metrics

All services expose Prometheus metrics at `GET /metrics`.

| Metric | Type | Labels | Description |
|---|---|---|---|
| `model_requests_total` | Counter | model, endpoint, status | Total requests per model |
| `model_request_duration_seconds` | Histogram | model, endpoint | Request latency |
| `model_active_requests` | Gauge | model | In-flight requests |
| `model_healthy` | Gauge | model | 1=healthy, 0=unhealthy |
| `router_requests_total` | Counter | model, endpoint, status, routing_strategy | Router-level request count |
| `router_request_duration_seconds` | Histogram | model, endpoint | End-to-end router latency |
| `router_active_requests` | Gauge | — | Total in-flight at router |
| `router_circuit_state` | Gauge | model | 1=closed, 0=open |
| `router_routing_decisions_total` | Counter | model, strategy | Routing decision breakdown |

---

## Port Reference

| Service | Internal Port | NodePort (Kind) | Access |
|---|---|---|---|
| AI Router | 8080 | 30080 | `http://localhost:30080` |
| Prometheus | 9090 | 30090 | `http://localhost:30090` |
| Grafana | 3000 | 30300 | `http://localhost:30300` |
| Model A | 8001 | — | Internal only |
| Model B | 8002 | — | Internal only |
| Model C | 8003 | — | Internal only |
