"""
Model B - Code-Specialized LLM Simulation Service
FastAPI service exposing OpenAI-compatible endpoints optimized for code generation,
with Prometheus metrics and language detection.
"""

import random
import time
import uuid
from typing import List, Optional

import uvicorn
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MODEL_NAME = "model-b"
MODEL_TYPE = "code-llm"
PORT = 8002

# ---------------------------------------------------------------------------
# Prometheus Metrics
# ---------------------------------------------------------------------------

model_requests_total = Counter(
    "model_requests_total",
    "Total number of requests handled by the model",
    ["model", "endpoint", "status"],
)

model_request_duration_seconds = Histogram(
    "model_request_duration_seconds",
    "Request duration in seconds",
    ["model", "endpoint"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5],
)

model_active_requests = Gauge(
    "model_active_requests",
    "Number of currently active requests",
    ["model"],
)

model_healthy = Gauge(
    "model_healthy",
    "Whether the model is healthy (1=healthy, 0=unhealthy)",
    ["model"],
)

# Mark model as healthy on startup
model_healthy.labels(model=MODEL_NAME).set(1)

# ---------------------------------------------------------------------------
# Code Response Templates
# ---------------------------------------------------------------------------

CODE_RESPONSES: dict = {
    "python": '''\
def process_data(data: list, threshold: float = 0.5) -> dict:
    """
    Process a list of numeric data items and return summary statistics.

    Args:
        data: List of numeric values to process.
        threshold: Filtering threshold for outlier removal.

    Returns:
        Dictionary containing count, mean, min, max, and filtered values.
    """
    if not data:
        return {"count": 0, "mean": 0.0, "min": None, "max": None, "filtered": []}

    filtered = [x for x in data if isinstance(x, (int, float)) and x >= threshold]
    count = len(filtered)
    mean_val = sum(filtered) / count if count > 0 else 0.0

    return {
        "count": count,
        "mean": round(mean_val, 4),
        "min": min(filtered) if filtered else None,
        "max": max(filtered) if filtered else None,
        "filtered": filtered,
    }


class DataPipeline:
    """A simple data processing pipeline."""

    def __init__(self, name: str):
        self.name = name
        self._steps: list = []

    def add_step(self, fn) -> "DataPipeline":
        """Chain a processing step."""
        self._steps.append(fn)
        return self

    def run(self, data):
        """Execute all pipeline steps in order."""
        result = data
        for step in self._steps:
            result = step(result)
        return result
''',
    "javascript": '''\
/**
 * Fetches paginated data from an API endpoint and aggregates results.
 *
 * @param {string} baseUrl - The base URL of the API.
 * @param {number} [maxPages=5] - Maximum number of pages to fetch.
 * @returns {Promise<Array>} Aggregated array of results.
 */
async function fetchPaginatedData(baseUrl, maxPages = 5) {
  const allResults = [];
  let page = 1;

  while (page <= maxPages) {
    try {
      const response = await fetch(`${baseUrl}?page=${page}&limit=100`);
      if (!response.ok) {
        throw new Error(`HTTP error: ${response.status}`);
      }
      const { data, hasNextPage } = await response.json();
      allResults.push(...data);

      if (!hasNextPage) break;
      page++;
    } catch (error) {
      console.error(`Failed to fetch page ${page}:`, error.message);
      break;
    }
  }

  return allResults;
}

/**
 * Debounce utility — delays invoking `fn` until after `delay` ms have elapsed
 * since the last invocation.
 *
 * @param {Function} fn - Function to debounce.
 * @param {number} delay - Delay in milliseconds.
 * @returns {Function} Debounced function.
 */
function debounce(fn, delay) {
  let timer = null;
  return function (...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), delay);
  };
}

module.exports = { fetchPaginatedData, debounce };
''',
    "go": '''\
package main

import (
\t"context"
\t"encoding/json"
\t"fmt"
\t"log"
\t"net/http"
\t"time"
)

// Item represents a generic data record.
type Item struct {
\tID        int       `json:"id"`
\tName      string    `json:"name"`
\tCreatedAt time.Time `json:"created_at"`
}

// APIClient wraps an HTTP client with base URL and timeout.
type APIClient struct {
\tBaseURL    string
\tHTTPClient *http.Client
}

// NewAPIClient creates a new APIClient with the given base URL and timeout.
func NewAPIClient(baseURL string, timeout time.Duration) *APIClient {
\treturn &APIClient{
\t\tBaseURL: baseURL,
\t\tHTTPClient: &http.Client{Timeout: timeout},
\t}
}

// GetItems fetches a list of items from the API.
func (c *APIClient) GetItems(ctx context.Context) ([]Item, error) {
\treq, err := http.NewRequestWithContext(ctx, http.MethodGet, c.BaseURL+"/items", nil)
\tif err != nil {
\t\treturn nil, fmt.Errorf("creating request: %w", err)
\t}

\tresp, err := c.HTTPClient.Do(req)
\tif err != nil {
\t\treturn nil, fmt.Errorf("executing request: %w", err)
\t}
\tdefer resp.Body.Close()

\tif resp.StatusCode != http.StatusOK {
\t\treturn nil, fmt.Errorf("unexpected status: %d", resp.StatusCode)
\t}

\tvar items []Item
\tif err := json.NewDecoder(resp.Body).Decode(&items); err != nil {
\t\treturn nil, fmt.Errorf("decoding response: %w", err)
\t}
\treturn items, nil
}

func main() {
\tclient := NewAPIClient("https://api.example.com", 10*time.Second)
\tctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
\tdefer cancel()

\titems, err := client.GetItems(ctx)
\tif err != nil {
\t\tlog.Fatalf("Error fetching items: %v", err)
\t}
\tlog.Printf("Fetched %d items", len(items))
}
''',
    "bash": '''\
#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# deploy.sh — Build, tag, and push a Docker image, then roll out to Kubernetes.
# Usage: ./deploy.sh <image-name> <tag> <namespace>
# ---------------------------------------------------------------------------

set -euo pipefail

IMAGE_NAME="${1:?Usage: $0 <image-name> <tag> <namespace>}"
TAG="${2:?Missing tag}"
NAMESPACE="${3:-default}"
REGISTRY="${DOCKER_REGISTRY:-registry.example.com}"

FULL_IMAGE="${REGISTRY}/${IMAGE_NAME}:${TAG}"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

# ---- Build ----------------------------------------------------------------
log "Building Docker image: ${FULL_IMAGE}"
docker build --platform linux/amd64 -t "${FULL_IMAGE}" .

# ---- Push -----------------------------------------------------------------
log "Pushing image to registry..."
docker push "${FULL_IMAGE}"

# ---- Deploy ---------------------------------------------------------------
log "Updating Kubernetes deployment in namespace '${NAMESPACE}'..."
kubectl set image deployment/"${IMAGE_NAME}" \
  "${IMAGE_NAME}=${FULL_IMAGE}" \
  --namespace "${NAMESPACE}"

# ---- Rollout status -------------------------------------------------------
log "Waiting for rollout to complete..."
if kubectl rollout status deployment/"${IMAGE_NAME}" \
     --namespace "${NAMESPACE}" \
     --timeout=120s; then
  log "Deployment successful: ${FULL_IMAGE}"
else
  log "ERROR: Rollout failed. Rolling back..."
  kubectl rollout undo deployment/"${IMAGE_NAME}" --namespace "${NAMESPACE}"
  exit 1
fi
''',
    "general": '''\
# ---------------------------------------------------------------------------
# Solution outline
# ---------------------------------------------------------------------------
# 1. Parse and validate the input data.
# 2. Apply the core transformation / algorithm logic:
#    a. Initialise data structures (hash map / sorted list / graph).
#    b. Iterate over input, updating state incrementally.
#    c. Handle edge cases: empty input, duplicates, boundary values.
# 3. Aggregate or reduce intermediate results into the final output.
# 4. Return / emit the result with appropriate error handling.

# Pseudocode
# ----------
# function solve(input):
#     validate(input)
#     result = initialise()
#     for each item in input:
#         result = update(result, item)
#     return finalise(result)

# NOTE: Replace this template with language-specific implementation.
# Common patterns: sliding window, two-pointer, BFS/DFS, dynamic programming.
''',
}

# ---------------------------------------------------------------------------
# Language Detection
# ---------------------------------------------------------------------------

LANGUAGE_KEYWORDS: dict = {
    "python": ["python", "def ", "pip ", "import numpy", "import pandas", "flask", "django", "fastapi", "pydantic"],
    "javascript": ["javascript", " js ", "npm ", "node ", "typescript", "react", "vue", "angular", "const ", "let ", "var "],
    "go": ["golang", " go ", "func main", "package main", ":= ", "goroutine", "channel", "defer "],
    "bash": ["bash", "shell", "#!/", "grep ", "awk ", "sed ", "chmod", "curl ", "wget ", "apt-get"],
}


def detect_language(prompt: str) -> str:
    """
    Detect the programming language being requested in the prompt.
    Returns one of: python, javascript, go, bash, general.
    """
    lower_prompt = prompt.lower()
    for language, keywords in LANGUAGE_KEYWORDS.items():
        if any(kw in lower_prompt for kw in keywords):
            return language
    return "general"


# ---------------------------------------------------------------------------
# Code Generation
# ---------------------------------------------------------------------------


def generate_code_response(prompt: str, language: str, max_tokens: int) -> str:
    """
    Return a code sample for the detected language, wrapped in a markdown
    fenced code block and trimmed to the max_tokens word budget.
    """
    code_body = CODE_RESPONSES.get(language, CODE_RESPONSES["general"])

    # Trim code body to approximate word limit
    word_limit = max(20, max_tokens // 4)
    lines = code_body.splitlines()
    result_lines: List[str] = []
    word_count = 0
    for line in lines:
        result_lines.append(line)
        word_count += len(line.split())
        if word_count >= word_limit:
            break

    trimmed_code = "\n".join(result_lines)
    return f"```{language}\n{trimmed_code}\n```"


def simulate_latency(temperature: float) -> None:
    """Simulate model inference latency (lower than model-a, code generation is faster)."""
    time.sleep(0.05 + temperature * 0.2 + random.uniform(0, 0.05))


def count_tokens(text: str) -> int:
    """Rough token count approximation."""
    return max(1, int(len(text.split()) * 1.3))


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    model: str = MODEL_NAME
    messages: List[Message]
    max_tokens: int = Field(default=256, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    stream: bool = False


class CompletionRequest(BaseModel):
    model: str = MODEL_NAME
    prompt: str
    max_tokens: int = Field(default=256, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


# ---------------------------------------------------------------------------
# FastAPI Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Model B - Code-Specialized LLM",
    description="OpenAI-compatible API simulating a code-specialized large language model.",
    version="1.0.0",
)


@app.get("/health")
async def health():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "model": MODEL_NAME,
        "type": MODEL_TYPE,
        "version": "1.0.0",
    }


@app.get("/metrics")
async def metrics():
    """Expose Prometheus metrics in text format."""
    return Response(
        content=generate_latest(),
        media_type=CONTENT_TYPE_LATEST,
    )


@app.get("/v1/models")
async def list_models():
    """List available models."""
    return {
        "object": "list",
        "data": [
            {
                "id": MODEL_NAME,
                "object": "model",
                "created": 1700000000,
                "owned_by": "multi-model-ai",
                "type": MODEL_TYPE,
                "description": "Code-specialized large language model",
                "supported_languages": list(CODE_RESPONSES.keys()),
            }
        ],
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatRequest):
    """
    OpenAI-compatible chat completions endpoint (code-specialized).
    Detects the programming language from the conversation and returns
    appropriate code samples.
    """
    endpoint = "chat_completions"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        # Extract the last user message
        user_messages = [m for m in request.messages if m.role == "user"]
        prompt = user_messages[-1].content if user_messages else request.messages[-1].content

        # Detect language
        language = detect_language(prompt)

        # Simulate inference latency
        simulate_latency(request.temperature)

        # Generate code response
        response_text = generate_code_response(prompt, language, request.max_tokens)

        # Token counts
        prompt_tokens = sum(count_tokens(m.content) for m in request.messages)
        completion_tokens = count_tokens(response_text)
        total_tokens = prompt_tokens + completion_tokens

        # Record metrics
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="success").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)

        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": MODEL_NAME,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": response_text,
                    },
                    "finish_reason": "stop",
                    "language": language,
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
        }

    except Exception as exc:
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="error").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": str(exc), "type": "internal_error", "code": 500}},
        )
    finally:
        model_active_requests.labels(model=MODEL_NAME).dec()


@app.post("/v1/completions")
async def completions(request: CompletionRequest):
    """
    OpenAI-compatible text completions endpoint (code-specialized).
    """
    endpoint = "completions"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        # Detect language from prompt
        language = detect_language(request.prompt)

        # Simulate inference latency
        simulate_latency(request.temperature)

        # Generate code response
        response_text = generate_code_response(request.prompt, language, request.max_tokens)

        # Token counts
        prompt_tokens = count_tokens(request.prompt)
        completion_tokens = count_tokens(response_text)
        total_tokens = prompt_tokens + completion_tokens

        # Record metrics
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="success").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)

        return {
            "id": f"cmpl-{uuid.uuid4().hex[:12]}",
            "object": "text_completion",
            "created": int(time.time()),
            "model": MODEL_NAME,
            "choices": [
                {
                    "text": response_text,
                    "index": 0,
                    "logprobs": None,
                    "finish_reason": "stop",
                    "language": language,
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
        }

    except Exception as exc:
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="error").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": str(exc), "type": "internal_error", "code": 500}},
        )
    finally:
        model_active_requests.labels(model=MODEL_NAME).dec()


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
