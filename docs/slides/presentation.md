---
marp: true
theme: default
class: lead
paginate: true
backgroundColor: #0f172a
color: #e2e8f0
style: |
  section {
    font-family: 'Segoe UI', system-ui, sans-serif;
    background: #0f172a;
    color: #e2e8f0;
  }
  h1 { color: #38bdf8; font-size: 2.2em; }
  h2 { color: #7dd3fc; border-bottom: 2px solid #1e40af; padding-bottom: 8px; }
  h3 { color: #93c5fd; }
  code { background: #1e293b; color: #86efac; border-radius: 4px; padding: 2px 6px; }
  pre { background: #1e293b; border-left: 4px solid #3b82f6; border-radius: 8px; padding: 16px; }
  pre code { background: transparent; }
  strong { color: #fbbf24; }
  .columns { display: grid; grid-template-columns: 1fr 1fr; gap: 2em; }
  table { border-collapse: collapse; width: 100%; }
  th { background: #1e40af; color: #e2e8f0; padding: 8px; }
  td { padding: 8px; border-bottom: 1px solid #334155; }
  blockquote { border-left: 4px solid #38bdf8; padding-left: 1em; color: #94a3b8; }
---

# Multi-Model AI on Kubernetes

### Routing · Scaling · Observability

**Running locally with Kind**

```bash
git clone <repo> && make all
# ✅ cluster ready in ~3 minutes
```

---

## Agenda

1. **Why Multi-Model?** — specialized models beat one-size-fits-all
2. **Architecture** — components and data flow
3. **Demo: Routing** — smart request routing
4. **Demo: Scaling** — HPA auto-scaling under load
5. **Demo: Monitoring** — Prometheus + Grafana dashboards
6. **Running Locally** — Kind cluster quickstart

---

## Why Multi-Model?

> *Different tasks need different models*

| Task | Best Model | Why |
|---|---|---|
| General Q&A, chat | **General LLM** | Broad knowledge, long context |
| Code generation | **Code LLM** | Trained on code, lower latency |
| Semantic search | **Embedding Model** | Dense vectors, blazing fast |

**Single-model routing wastes resources** — a chat model doing embeddings is slow and expensive. Specialization = efficiency.

---

## Architecture

```
Client
  │  POST /api/v1/chat/completions
  ▼
NGINX Ingress (Kind NodePort :30080)
  │
  ▼
┌─────────────────────────────────┐
│         AI Router               │
│  ┌─────────────────────────┐    │
│  │   Routing Engine         │    │
│  │   • Explicit header?     │    │
│  │   • Embeddings request?  │    │
│  │   • Code keywords?       │    │
│  │   • Default → model-a    │    │
│  └─────────────────────────┘    │
│  Circuit Breaker · Metrics       │
└────────┬────────┬────────┬───────┘
         │        │        │
    Model A   Model B   Model C
    (General) (Code)  (Embedding)
     HPA 1-5  HPA 1-3  HPA 1-5
```

---

## The Three Models

### Model A — General LLM
- Text generation, conversational AI
- Port **8001** | Latency 100–500ms
- HPA: **min 1 → max 5** | CPU target 70%

### Model B — Code LLM
- Code generation, multi-language
- Port **8002** | Latency 50–250ms (faster)
- HPA: **min 1 → max 3** | CPU target 60%

### Model C — Embedding Model
- 1536-dim dense vectors
- Port **8003** | Latency 10–30ms
- HPA: **min 1 → max 5** | CPU target 80%

---

## The AI Router

The **only service exposed externally** — acts as an intelligent API gateway.

```python
# Routing priority order:
# 1. Explicit header  →  X-Model: model-b
# 2. Embedding type   →  POST /v1/embeddings
# 3. Code detection   →  "Write a Python function..."
# 4. Default          →  model-a
```

**Response headers reveal routing decisions:**
```http
X-Routed-To: model-b
X-Routing-Strategy: code-detected
X-Backend-Latency: 127ms
```

**Circuit Breaker**: 3 failures → open for 30s → fallback

---

## Demo: Routing

### General text → Model A

```bash
curl -X POST http://localhost:30080/api/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role":"user","content":"Explain microservices"}]}'
# → X-Routed-To: model-a
```

### Code request → Model B (auto-detected)

```bash
curl -X POST http://localhost:30080/api/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role":"user","content":"Write a Python binary search"}]}'
# → X-Routed-To: model-b  (keyword: "Write" + "Python")
```

### Embeddings → Model C (always)

```bash
curl -X POST http://localhost:30080/api/v1/embeddings \
  -d '{"input": "semantic search query"}'
# → X-Routed-To: model-c  (endpoint type)
```

---

## Demo: Explicit Routing Override

Override automatic routing with the `X-Model` header:

```bash
# Force any request to model-b
curl -X POST http://localhost:30080/api/v1/chat/completions \
  -H "X-Model: model-b" \
  -d '{"messages":[{"role":"user","content":"What is the weather?"}]}'
# → X-Routing-Strategy: explicit
# → X-Routed-To: model-b
```

**Use cases:**
- A/B testing different models
- Pinning a user session to a specific model
- Bypassing auto-detection for edge cases

---

## Demo: Horizontal Pod Autoscaling

```
Load Generator → Router → Model A
                              │
      ┌───────────────────────┘
      │  HPA detects CPU > 70%
      │  stabilizationWindow: 30s
      ▼
  Pods: 1 → 2 → 3 → 5
      │
      │  Load stops
      │  stabilizationWindow: 120s (prevent flapping)
      ▼
  Pods: 5 → 3 → 1
```

```bash
make demo-scaling
# Runs 60s of concurrent requests, watches pod scaling
# Then watches scale-down over 120s
```

---

## HPA Configuration

```yaml
# k8s/scaling/hpa-model-a.yaml
spec:
  minReplicas: 1
  maxReplicas: 5
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 30    # react fast
    scaleDown:
      stabilizationWindowSeconds: 120   # slow down to avoid flapping
```

---

## Demo: Monitoring Stack

### Prometheus (`:30090`)

```promql
# Request rate per model (last 1 minute)
rate(model_requests_total[1m])

# P99 latency per model
histogram_quantile(0.99,
  rate(model_request_duration_seconds_bucket[5m])
)

# Circuit breaker status (1=closed, 0=open)
router_circuit_state
```

### Grafana (`:30300`) — admin/admin

**Dashboard: Multi-Model AI Dashboard**
- Request Rate · P99 Latency · Active Requests
- Model Health · Routing Decisions Pie · Circuit State

---

## Metrics Architecture

```
model-a /metrics ──┐
model-b /metrics ──┼──▶ Prometheus ──▶ Grafana
model-c /metrics ──┤         │
ai-router /metrics─┘    Alert Manager
                         (extensible)
```

**Key metrics exposed:**
| Metric | Type | Purpose |
|---|---|---|
| `model_requests_total` | Counter | Traffic per model |
| `model_request_duration_seconds` | Histogram | Latency (P50/P95/P99) |
| `model_active_requests` | Gauge | Concurrency |
| `router_routing_decisions_total` | Counter | Strategy breakdown |
| `router_circuit_state` | Gauge | Health per model |

---

## Local Setup — Kind

**Kind** = Kubernetes IN Docker. Runs a full cluster in containers.

```
┌─────────────────────────────────────────┐
│           Docker (your laptop)           │
│                                          │
│  ┌──────────────────────────────────┐   │
│  │   Kind Kubernetes Cluster         │   │
│  │                                   │   │
│  │   control-plane  worker1  worker2 │   │
│  │        │                          │   │
│  │   port 80 → hostPort 30080        │   │
│  └──────────────────────────────────┘   │
└─────────────────────────────────────────┘
```

Images loaded with `kind load docker-image` — **no registry needed**.

---

## Quickstart

```bash
# Prerequisites: Docker, Kind, kubectl
brew install kind kubectl  # or apt/choco

# Clone and run everything
git clone <repo>
cd milti_model_ai_on_kubernetes

make all
# Runs: cluster-create → build images → load → deploy
```

**Or step by step:**
```bash
make setup          # create Kind cluster + ingress
make build          # docker build all 4 services
make load           # kind load docker-image
make deploy         # kubectl apply all manifests
make demo-routing   # 🎯 routing demo
make demo-scaling   # 📈 scaling demo
make demo-monitoring # 📊 monitoring
```

---

## Project Structure

```
milti_model_ai_on_kubernetes/
├── services/
│   ├── model-a/        General LLM (FastAPI, port 8001)
│   ├── model-b/        Code LLM   (FastAPI, port 8002)
│   ├── model-c/        Embeddings (FastAPI, port 8003)
│   └── ai-router/      Smart router (FastAPI, port 8080)
├── k8s/
│   ├── cluster/        Kind config
│   ├── models/         Deployments + Services
│   ├── router/         Router Deployment + NodePort
│   ├── ingress/        NGINX controller + Ingress
│   ├── scaling/        HPA for all models
│   ├── monitoring/     Prometheus + Grafana
│   └── rbac/           Prometheus RBAC
├── demos/              Shell demo scripts
├── docs/slides/        This presentation (Marp)
├── Makefile            One-command everything
└── ARCHITECTURE.md     Detailed architecture docs
```

---

## Key Concepts Demonstrated

| Concept | Implementation |
|---|---|
| **Multi-model routing** | Content-based, type-based, header-based |
| **Circuit breaking** | Per-model failure tracking + auto-recovery |
| **Horizontal scaling** | Kubernetes HPA with CPU metrics |
| **Scale-up speed** | 30s stabilization window |
| **Scale-down safety** | 120s stabilization window |
| **Observability** | Prometheus scraping + Grafana dashboards |
| **Local development** | Kind with `imagePullPolicy: Never` |
| **OpenAI compatibility** | Drop-in compatible API endpoints |

---

## Extending the Project

**Add a real model (Ollama):**
```yaml
# Replace mock service with Ollama
image: ollama/ollama
args: ["serve"]
# Pull model on startup:
# ollama pull llama3.2:1b
```

**Add weighted routing:**
```python
# In RouterEngine.route_request:
# Route 80% to model-a, 20% to model-a-v2
if random.random() < 0.2:
    return "model-a-v2"
```

**Add GPU nodes:**
```yaml
# kind-config.yaml: add GPU device mount
# Deployment: add resource limits nvidia.com/gpu: 1
```

---

## Summary

**Multi-Model AI on Kubernetes** shows how to:

1. **Route** requests intelligently based on content, type, and headers
2. **Scale** each model independently based on actual load
3. **Control** and observe the system via metrics and dashboards
4. **Run** it all locally with Kind — no cloud account needed

```bash
make all && make demo-routing
```

> The same architecture scales to production:
> swap Kind for EKS/GKE, swap mock models for real LLMs,
> and the routing + scaling + observability patterns remain identical.

---

# Thank You

**Links:**
- Kind: https://kind.sigs.k8s.io
- Kubernetes HPA: https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/
- Prometheus: https://prometheus.io
- Marp (these slides): https://marp.app

```bash
# Render these slides:
npx @marp-team/marp-cli docs/slides/presentation.md --html -o slides.html
# or as PDF:
npx @marp-team/marp-cli docs/slides/presentation.md -o slides.pdf
```
