# Multi-Model AI on Kubernetes

A complete local demo showing how to deploy, route between, auto-scale, and monitor multiple specialized AI models on Kubernetes using **Kind** (Kubernetes IN Docker).

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  Client → NGINX Ingress → AI Router → Model A (General LLM, HPA 1→5)       │
│                                     → Model B (Code LLM,    HPA 1→3)       │
│                                     → Model C (Embeddings,  HPA 1→5)       │
│                        Prometheus ← all /metrics → Grafana                  │
└─────────────────────────────────────────────────────────────────────────────┘
```

**Three demos included:**
- **Routing** — content-aware routing (text/code/embeddings) with header override
- **Scaling** — HPA auto-scales pods under load, then scales back down
- **Monitoring** — Prometheus metrics + Grafana dashboard

**Zero cloud account needed** — runs entirely on your laptop.

---

## Prerequisites

| Tool | Version | Install |
|---|---|---|
| Docker | 20.10+ | https://docs.docker.com/get-docker/ |
| Kind | 0.22+ | `brew install kind` / https://kind.sigs.k8s.io |
| kubectl | 1.28+ | `brew install kubectl` |
| make | any | pre-installed on macOS/Linux |
| Python 3 | 3.8+ | for demo scripts only |

---

## Quickstart (3 minutes)

```bash
# 1. Clone
git clone https://github.com/sd031/Multi-Model-AI-on-Kubernetes.git milti_model_ai_on_kubernetes
cd milti_model_ai_on_kubernetes

# 2. Run everything: creates cluster, builds images, deploys workloads
make all
```

When done you'll see:

```
✅  Multi-Model AI cluster is ready!

  Router API  : http://localhost:30080/api/v1/chat/completions
  Prometheus  : http://localhost:30090
  Grafana     : http://localhost:30300  (admin/admin)
```

---

## Step-by-Step

```bash
make setup          # 1. Create Kind cluster + install NGINX ingress
make build          # 2. Build the 4 Docker images locally
make load           # 3. Load images into Kind (no registry needed)
make deploy         # 4. Apply all Kubernetes manifests
make status         # 5. Show pod/service/HPA status
```

---

## Running the Demos

### Demo 1 — Intelligent Routing

```bash
make demo-routing
# or: bash demos/04-demo-routing.sh
```

Shows:
- General text → routes to **Model A** (general LLM)
- Code request → routes to **Model B** (code LLM, auto-detected)
- Embedding request → routes to **Model C** (always)
- `X-Model` header → **explicit override** routing

Quick manual test:
```bash
# General chat → Model A
curl -s -X POST http://localhost:30080/api/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Explain Kubernetes in simple terms"}]}' \
  | python3 -m json.tool

# Code request → Model B (auto-detected from "def" / "Python")
curl -s -X POST http://localhost:30080/api/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Write a Python function to sort a list"}]}' \
  | python3 -m json.tool

# Embeddings → Model C
curl -s -X POST http://localhost:30080/api/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"input":"semantic similarity search example"}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'dims={len(d[\"data\"][0][\"embedding\"])}')"

# Explicit model override via header
curl -s -X POST http://localhost:30080/api/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "X-Model: model-b" \
  -d '{"messages":[{"role":"user","content":"Hello world"}]}' \
  | python3 -m json.tool
```

### Demo 2 — Auto-Scaling (HPA)

```bash
make demo-scaling
# or: bash demos/05-demo-scaling.sh
```

Generates load on Model A for 60 seconds, watches pods scale from 1 → up to 5, then watches the scale-down after load stops (120s stabilization window).

Watch pods scale in real time:
```bash
make watch-pods
# or: watch -n2 kubectl get pods -n ai-models
```

### Demo 3 — Monitoring

```bash
make demo-monitoring
# or: bash demos/06-demo-monitoring.sh
```

Opens Prometheus and Grafana, queries metrics, shows PromQL examples.

| URL | Credentials |
|---|---|
| http://localhost:30090 | — |
| http://localhost:30300 | admin / admin |

Grafana dashboard: **Dashboards → Multi-Model AI Dashboard**

---

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full architecture with component details, data flow diagrams, and metrics reference.

```
Client
  │
NGINX Ingress (:30080)
  │
AI Router (routing + circuit breaker + metrics)
  ├── Model A — General LLM  (text/chat)   HPA 1→5
  ├── Model B — Code LLM     (code)         HPA 1→3
  └── Model C — Embeddings   (vectors)      HPA 1→5

Prometheus (:30090) ← scrapes all /metrics endpoints
Grafana    (:30300) ← queries Prometheus
```

### Routing Logic

The AI Router inspects each request and routes by priority:

1. **Explicit** — `X-Model: model-b` header present
2. **Type-based** — `POST /v1/embeddings` → always Model C
3. **Code-detected** — message contains code keywords → Model B
4. **Default** — everything else → Model A

### Circuit Breaker

If a backend model fails 3 times consecutively it's marked `OPEN` for 30 seconds and requests fall back to Model A. Check state at:

```bash
curl http://localhost:30080/admin/circuit-breakers | python3 -m json.tool
```

---

## Kubernetes Resources

| Resource | Count | Namespace |
|---|---|---|
| Deployments | 4 (model-a, model-b, model-c, ai-router) | ai-models |
| Services | 4 (ClusterIP × 3, NodePort × 1) | ai-models |
| HPAs | 3 | ai-models |
| Ingress | 1 | ai-models |
| Deployments | 2 (prometheus, grafana) | monitoring |
| ConfigMaps | 4 | monitoring |
| ClusterRole | 1 (prometheus) | cluster-scoped |

---

## Project Structure

```
milti_model_ai_on_kubernetes/
├── Makefile                      # All commands (make all, make demo-routing, …)
├── ARCHITECTURE.md               # Full architecture docs
├── README.md                     # This file
├── .gitignore
│
├── services/                     # FastAPI services (Python)
│   ├── model-a/                  # General LLM simulator
│   │   ├── main.py
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   ├── model-b/                  # Code LLM simulator
│   ├── model-c/                  # Embedding model simulator
│   └── ai-router/                # Smart routing gateway
│
├── k8s/                          # Kubernetes manifests
│   ├── cluster/kind-config.yaml  # 3-node Kind cluster
│   ├── namespaces/
│   ├── models/                   # Deployment + Service per model
│   ├── router/                   # Router Deployment + NodePort
│   ├── ingress/                  # NGINX controller + Ingress
│   ├── scaling/                  # HPA for each model
│   ├── monitoring/               # Prometheus + Grafana
│   └── rbac/                     # Prometheus RBAC
│
├── demos/                        # Interactive shell demos
│   ├── 01-setup-cluster.sh
│   ├── 02-build-and-load.sh
│   ├── 03-deploy-all.sh
│   ├── 04-demo-routing.sh        # ← routing demo
│   ├── 05-demo-scaling.sh        # ← scaling demo
│   ├── 06-demo-monitoring.sh     # ← monitoring demo
│   └── cleanup.sh
│
└── docs/
    └── slides/
        └── presentation.md       # Marp presentation (20 slides)
```

---

## Useful Commands

```bash
make status          # pods, services, HPA overview
make logs            # tail ai-router logs
make logs-models     # tail model pod logs
make watch-pods      # watch pod count (for scaling demo)

make pf-router       # port-forward router → localhost:8080
make pf-prometheus   # port-forward Prometheus → localhost:9090
make pf-grafana      # port-forward Grafana → localhost:3000

make clean           # remove workloads (keep cluster)
make teardown        # delete Kind cluster entirely
```

---

## Rendering the Slides

The presentation is in [docs/slides/presentation.md](docs/slides/presentation.md) (Marp format — 20 slides).

```bash
# Install Marp CLI
npm install -g @marp-team/marp-cli

# Render to HTML (open in browser)
npx @marp-team/marp-cli docs/slides/presentation.md --html -o docs/slides/slides.html
open docs/slides/slides.html

# Render to PDF
npx @marp-team/marp-cli docs/slides/presentation.md -o docs/slides/slides.pdf

# Live preview while editing
npx @marp-team/marp-cli --preview docs/slides/presentation.md
```

Or use the VS Code Marp extension: `ext install marp-team.marp-vscode`

---

## Extending

### Use real models (Ollama)

Replace mock services with [Ollama](https://ollama.ai):

```yaml
# k8s/models/model-a.yaml — replace the container image
image: ollama/ollama
args: ["serve"]
# Add an init container to pull the model
initContainers:
- name: pull-model
  image: ollama/ollama
  command: ["ollama", "pull", "llama3.2:1b"]
```

### Add a new model

1. Create `services/model-d/` with a FastAPI service exposing `/health`, `/metrics`, and `/v1/chat/completions`
2. Add `k8s/models/model-d.yaml` (Deployment + Service)
3. Add routing rule in `services/ai-router/main.py`
4. Add HPA in `k8s/scaling/hpa-model-d.yaml`

### Production differences

| Local (Kind) | Production |
|---|---|
| `imagePullPolicy: Never` | `imagePullPolicy: Always` with registry |
| NodePort | LoadBalancer or Ingress with cert-manager |
| In-cluster Prometheus | Managed monitoring (Datadog, CloudWatch) |
| Mock models | Real LLM inference (GPU nodes) |
| Single cluster | Multi-zone, multi-region |

---

## License

MIT
# Multi-Model-AI-on-Kubernetes
