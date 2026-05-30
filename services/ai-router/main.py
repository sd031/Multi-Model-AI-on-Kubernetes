"""
AI Router Service
Intelligent routing layer that dispatches incoming requests to the appropriate
backend model (model-a, model-b, or model-c) based on content analysis,
explicit header hints, and circuit-breaker state.
"""

import asyncio
import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Union

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ai-router")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MODEL_A_URL = os.getenv("MODEL_A_URL", "http://model-a-svc:8001")
MODEL_B_URL = os.getenv("MODEL_B_URL", "http://model-b-svc:8002")
MODEL_C_URL = os.getenv("MODEL_C_URL", "http://model-c-svc:8003")
MODEL_LLAMA_URL = os.getenv("MODEL_LLAMA_URL", "http://model-llama-svc:8004")

PORT = 8080

# Circuit breaker settings
CIRCUIT_BREAKER_FAILURE_THRESHOLD = 3
CIRCUIT_BREAKER_RECOVERY_TIMEOUT = 30  # seconds

# Backend timeout
BACKEND_TIMEOUT = 30.0  # seconds

# Model name constants
MODEL_A = "model-a"
MODEL_B = "model-b"
MODEL_C = "model-c"
MODEL_LLAMA = "model-llama"

MODEL_URLS: Dict[str, str] = {
    MODEL_A: MODEL_A_URL,
    MODEL_B: MODEL_B_URL,
    MODEL_C: MODEL_C_URL,
    MODEL_LLAMA: MODEL_LLAMA_URL,
}

# Code-detection keywords
CODE_KEYWORDS = [
    "code",
    "function",
    "def ",
    "class ",
    "import ",
    "algorithm",
    "implement",
    "write a",
    "debug",
    "fix the",
    "script",
    "program",
]

# Creative/reasoning keywords that route to model-llama
CREATIVE_KEYWORDS = [
    "story",
    "poem",
    "essay",
    "creative",
    "narrative",
    "fiction",
    "imagine",
    "summarize",
    "summary",
    "analyze",
    "analysis",
    "compare",
    "pros and cons",
    "reasoning",
    "explain why",
    "explain how",
    "blog post",
    "article",
]

# ---------------------------------------------------------------------------
# Prometheus Metrics
# ---------------------------------------------------------------------------

router_requests_total = Counter(
    "router_requests_total",
    "Total requests processed by the router",
    ["model", "endpoint", "status", "routing_strategy"],
)

router_request_duration_seconds = Histogram(
    "router_request_duration_seconds",
    "End-to-end request duration at the router",
    ["model", "endpoint"],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0],
)

router_active_requests = Gauge(
    "router_active_requests",
    "Number of requests currently being processed by the router",
)

router_circuit_state = Gauge(
    "router_circuit_state",
    "Circuit breaker state per model (1=closed/healthy, 0=open/tripped)",
    ["model"],
)

router_routing_decisions_total = Counter(
    "router_routing_decisions_total",
    "Number of routing decisions per model and strategy",
    ["model", "strategy"],
)

# Initialise circuit state gauges
for _model in (MODEL_A, MODEL_B, MODEL_C, MODEL_LLAMA):
    router_circuit_state.labels(model=_model).set(1)

# ---------------------------------------------------------------------------
# Circuit Breaker
# ---------------------------------------------------------------------------


class CircuitBreaker:
    """
    Per-model circuit breaker tracking consecutive failures.
    Opens (trips) after CIRCUIT_BREAKER_FAILURE_THRESHOLD consecutive failures
    and auto-recovers after CIRCUIT_BREAKER_RECOVERY_TIMEOUT seconds.
    """

    def __init__(self) -> None:
        # {model_name: {"failures": int, "opened_at": float | None}}
        self._state: Dict[str, Dict[str, Any]] = {
            name: {"failures": 0, "opened_at": None}
            for name in (MODEL_A, MODEL_B, MODEL_C, MODEL_LLAMA)
        }

    def get_circuit_state(self, model_name: str) -> str:
        """Return 'closed' (healthy) or 'open' (tripped)."""
        entry = self._state.get(model_name)
        if entry is None:
            return "closed"

        if entry["opened_at"] is None:
            return "closed"

        elapsed = time.time() - entry["opened_at"]
        if elapsed >= CIRCUIT_BREAKER_RECOVERY_TIMEOUT:
            # Auto-reset after recovery timeout (half-open → allow one attempt)
            entry["opened_at"] = None
            entry["failures"] = 0
            router_circuit_state.labels(model=model_name).set(1)
            logger.info("Circuit breaker RESET for %s after recovery timeout", model_name)
            return "closed"

        return "open"

    def record_success(self, model_name: str) -> None:
        """Reset failure count on a successful call."""
        if model_name in self._state:
            self._state[model_name]["failures"] = 0
            self._state[model_name]["opened_at"] = None
            router_circuit_state.labels(model=model_name).set(1)

    def record_failure(self, model_name: str) -> None:
        """Increment failure count; trip the circuit if threshold is reached."""
        if model_name not in self._state:
            return
        self._state[model_name]["failures"] += 1
        failures = self._state[model_name]["failures"]
        if failures >= CIRCUIT_BREAKER_FAILURE_THRESHOLD:
            if self._state[model_name]["opened_at"] is None:
                self._state[model_name]["opened_at"] = time.time()
                router_circuit_state.labels(model=model_name).set(0)
                logger.warning(
                    "Circuit breaker OPENED for %s after %d failures", model_name, failures
                )

    def get_all_states(self) -> Dict[str, Dict[str, Any]]:
        """Return a snapshot of all circuit states for admin inspection."""
        result = {}
        for model_name in (MODEL_A, MODEL_B, MODEL_C, MODEL_LLAMA):
            state = self.get_circuit_state(model_name)
            entry = self._state[model_name]
            result[model_name] = {
                "state": state,
                "consecutive_failures": entry["failures"],
                "opened_at": entry["opened_at"],
                "seconds_until_recovery": (
                    max(0.0, CIRCUIT_BREAKER_RECOVERY_TIMEOUT - (time.time() - entry["opened_at"]))
                    if entry["opened_at"] is not None
                    else None
                ),
            }
        return result


circuit_breaker = CircuitBreaker()

# ---------------------------------------------------------------------------
# Routing Engine
# ---------------------------------------------------------------------------


def detect_code_request(text: str) -> bool:
    """Return True if the text appears to be requesting code generation."""
    lower = text.lower()
    return any(kw in lower for kw in CODE_KEYWORDS)


def detect_creative_request(text: str) -> bool:
    """Return True if the text appears to be a creative writing or reasoning request."""
    lower = text.lower()
    return any(kw in lower for kw in CREATIVE_KEYWORDS)


class RouterEngine:
    """
    Encapsulates all routing logic.

    Priority order:
      1. Explicit X-Model header.
      2. request_type == "embeddings"  → model-c.
      3. Creative/reasoning keywords detected → model-llama.
      4. request_type == "code" OR code keywords detected → model-b.
      5. Default → model-a.
    """

    def __init__(self) -> None:
        # Routing statistics: {model_name: count}
        self.routing_stats: Dict[str, int] = {MODEL_A: 0, MODEL_B: 0, MODEL_C: 0, MODEL_LLAMA: 0}

    def route_request(
        self,
        request_type: str,
        messages_or_prompt: str,
        headers: Dict[str, str],
    ) -> tuple[str, str]:
        """
        Determine which backend model to use.

        Returns:
            (model_name, strategy) where strategy is one of:
            explicit | type_based | creative_detected | code_detected | default
        """
        # 1. Explicit header override
        explicit_model = headers.get("x-model", "").lower().strip()
        if explicit_model in MODEL_URLS:
            self.routing_stats[explicit_model] = self.routing_stats.get(explicit_model, 0) + 1
            return explicit_model, "explicit"

        # 2. Embedding requests always go to model-c
        if request_type == "embeddings":
            self.routing_stats[MODEL_C] = self.routing_stats.get(MODEL_C, 0) + 1
            return MODEL_C, "type_based"

        # 3. Creative writing or reasoning → model-llama
        if detect_creative_request(messages_or_prompt):
            self.routing_stats[MODEL_LLAMA] = self.routing_stats.get(MODEL_LLAMA, 0) + 1
            return MODEL_LLAMA, "creative_detected"

        # 4. Explicit code request type or code keywords → model-b
        if request_type == "code" or detect_code_request(messages_or_prompt):
            self.routing_stats[MODEL_B] = self.routing_stats.get(MODEL_B, 0) + 1
            return MODEL_B, "code_detected" if request_type != "code" else "type_based"

        # 5. Default: general-purpose model
        self.routing_stats[MODEL_A] = self.routing_stats.get(MODEL_A, 0) + 1
        return MODEL_A, "default"

    def get_stats(self) -> Dict[str, Any]:
        """Return current routing statistics."""
        total = sum(self.routing_stats.values()) or 1
        return {
            model: {
                "requests": count,
                "percentage": round(count / total * 100, 1),
            }
            for model, count in self.routing_stats.items()
        }


router_engine = RouterEngine()

# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    model: Optional[str] = None
    messages: List[Message]
    max_tokens: int = Field(default=256, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    stream: bool = False


class CompletionRequest(BaseModel):
    model: Optional[str] = None
    prompt: str
    max_tokens: int = Field(default=256, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


class EmbeddingRequest(BaseModel):
    model: Optional[str] = None
    input: Union[str, List[str]]
    encoding_format: str = "float"


# ---------------------------------------------------------------------------
# FastAPI Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="AI Router",
    description=(
        "Intelligent request router that dispatches to model-a (general LLM), "
        "model-b (code LLM), model-c (embeddings), or model-llama (creative/reasoning LLM) "
        "based on content analysis and circuit-breaker state."
    ),
    version="1.0.0",
)

# ---------------------------------------------------------------------------
# Helper: forward request to backend
# ---------------------------------------------------------------------------


async def forward_to_backend(
    model_name: str,
    endpoint_path: str,
    payload: Dict[str, Any],
    request_headers: Dict[str, str],
) -> tuple[Dict[str, Any], float]:
    """
    Forward a JSON payload to the selected backend model.

    Returns:
        (response_json, backend_latency_seconds)

    Raises:
        httpx.HTTPStatusError  – on non-2xx responses
        httpx.RequestError     – on network failures / timeouts
    """
    base_url = MODEL_URLS[model_name]
    url = f"{base_url}{endpoint_path}"

    # Strip hop-by-hop and routing-specific headers before forwarding
    forward_headers = {
        k: v
        for k, v in request_headers.items()
        if k.lower() not in ("host", "content-length", "x-model", "x-routed-to")
    }
    forward_headers["content-type"] = "application/json"

    backend_start = time.time()
    async with httpx.AsyncClient(timeout=BACKEND_TIMEOUT) as client:
        response = await client.post(url, json=payload, headers=forward_headers)
        response.raise_for_status()

    backend_latency = time.time() - backend_start
    return response.json(), backend_latency


async def try_route_with_fallback(
    primary_model: str,
    strategy: str,
    endpoint_path: str,
    payload: Dict[str, Any],
    request_headers: Dict[str, str],
    fallback_models: List[str],
) -> tuple[Dict[str, Any], float, str, str]:
    """
    Attempt the primary model; if its circuit is open or the call fails,
    try each fallback in order.

    Returns:
        (response_json, backend_latency, actual_model_used, final_strategy)
    """
    candidates = [primary_model] + [m for m in fallback_models if m != primary_model]

    for candidate in candidates:
        if circuit_breaker.get_circuit_state(candidate) == "open":
            logger.warning("Circuit OPEN for %s, skipping", candidate)
            continue

        try:
            resp, latency = await forward_to_backend(
                candidate, endpoint_path, payload, request_headers
            )
            circuit_breaker.record_success(candidate)
            final_strategy = strategy if candidate == primary_model else "fallback"
            return resp, latency, candidate, final_strategy
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            logger.error("Backend call to %s failed: %s", candidate, exc)
            circuit_breaker.record_failure(candidate)

    raise RuntimeError("All available models are unavailable or circuit-open")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    """
    Aggregate health check: queries all three backend /health endpoints
    and returns an overall status summary.
    """
    model_statuses: Dict[str, Any] = {}
    overall = "healthy"

    async with httpx.AsyncClient(timeout=5.0) as client:
        for model_name, base_url in MODEL_URLS.items():
            try:
                resp = await client.get(f"{base_url}/health")
                if resp.status_code == 200:
                    model_statuses[model_name] = {"status": "healthy", "details": resp.json()}
                else:
                    model_statuses[model_name] = {"status": "unhealthy", "http_status": resp.status_code}
                    overall = "degraded"
            except Exception as exc:
                model_statuses[model_name] = {"status": "unreachable", "error": str(exc)}
                overall = "degraded"

    return {
        "status": overall,
        "service": "ai-router",
        "version": "1.0.0",
        "backends": model_statuses,
        "circuit_breakers": {
            name: circuit_breaker.get_circuit_state(name)
            for name in (MODEL_A, MODEL_B, MODEL_C, MODEL_LLAMA)
        },
    }


@app.get("/metrics")
async def metrics():
    """Expose Prometheus metrics in text format."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/admin/routes")
async def admin_routes():
    """Return the current routing table and per-model request statistics."""
    return {
        "routing_table": {
            "embeddings": {"model": MODEL_C, "strategy": "type_based"},
            "creative_detected": {"model": MODEL_LLAMA, "strategy": "creative_detected"},
            "code_detected": {"model": MODEL_B, "strategy": "code_detected"},
            "explicit_header": {"model": "<X-Model header value>", "strategy": "explicit"},
            "default": {"model": MODEL_A, "strategy": "default"},
        },
        "code_keywords": CODE_KEYWORDS,
        "creative_keywords": CREATIVE_KEYWORDS,
        "model_urls": MODEL_URLS,
        "routing_statistics": router_engine.get_stats(),
    }


@app.get("/admin/circuit-breakers")
async def admin_circuit_breakers():
    """Return the current state of all circuit breakers."""
    return {
        "threshold": CIRCUIT_BREAKER_FAILURE_THRESHOLD,
        "recovery_timeout_seconds": CIRCUIT_BREAKER_RECOVERY_TIMEOUT,
        "circuits": circuit_breaker.get_all_states(),
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    """
    Route a chat completion request to model-a or model-b based on content.
    Supports X-Model header for explicit routing.
    """
    endpoint = "chat_completions"
    router_active_requests.inc()
    start_time = time.time()

    try:
        body = await request.json()
        headers = dict(request.headers)

        # Extract text for routing analysis
        messages = body.get("messages", [])
        user_texts = " ".join(
            m.get("content", "") for m in messages if m.get("role") == "user"
        )

        # Determine route
        target_model, strategy = router_engine.route_request(
            request_type="chat",
            messages_or_prompt=user_texts,
            headers=headers,
        )
        router_routing_decisions_total.labels(model=target_model, strategy=strategy).inc()

        # Execute with fallback (model-a is ultimate fallback for chat)
        fallbacks = [MODEL_A] if target_model != MODEL_A else []
        response_json, backend_latency, actual_model, final_strategy = (
            await try_route_with_fallback(
                primary_model=target_model,
                strategy=strategy,
                endpoint_path="/v1/chat/completions",
                payload=body,
                request_headers=headers,
                fallback_models=fallbacks,
            )
        )

        # Record metrics
        duration = time.time() - start_time
        router_requests_total.labels(
            model=actual_model, endpoint=endpoint, status="success", routing_strategy=final_strategy
        ).inc()
        router_request_duration_seconds.labels(model=actual_model, endpoint=endpoint).observe(duration)

        # Build response with routing metadata headers
        json_response = JSONResponse(content=response_json)
        json_response.headers["X-Routed-To"] = actual_model
        json_response.headers["X-Routing-Strategy"] = final_strategy
        json_response.headers["X-Backend-Latency"] = f"{backend_latency:.4f}s"
        json_response.headers["X-Request-Id"] = uuid.uuid4().hex
        return json_response

    except RuntimeError as exc:
        duration = time.time() - start_time
        router_requests_total.labels(
            model="none", endpoint=endpoint, status="error", routing_strategy="unknown"
        ).inc()
        router_request_duration_seconds.labels(model="none", endpoint=endpoint).observe(duration)
        logger.error("All backends unavailable for %s: %s", endpoint, exc)
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "message": "All backend models are currently unavailable. Please try again later.",
                    "type": "service_unavailable",
                    "code": 503,
                }
            },
        )
    except Exception as exc:
        duration = time.time() - start_time
        router_requests_total.labels(
            model="none", endpoint=endpoint, status="error", routing_strategy="unknown"
        ).inc()
        router_request_duration_seconds.labels(model="none", endpoint=endpoint).observe(duration)
        logger.exception("Unexpected error in %s", endpoint)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": str(exc), "type": "internal_error", "code": 500}},
        )
    finally:
        router_active_requests.dec()


@app.post("/v1/completions")
async def completions(request: Request):
    """
    Route a text completion request to model-a or model-b based on content.
    Supports X-Model header for explicit routing.
    """
    endpoint = "completions"
    router_active_requests.inc()
    start_time = time.time()

    try:
        body = await request.json()
        headers = dict(request.headers)

        prompt_text = body.get("prompt", "")

        # Determine route
        target_model, strategy = router_engine.route_request(
            request_type="completion",
            messages_or_prompt=prompt_text,
            headers=headers,
        )
        router_routing_decisions_total.labels(model=target_model, strategy=strategy).inc()

        # Execute with fallback
        fallbacks = [MODEL_A] if target_model != MODEL_A else []
        response_json, backend_latency, actual_model, final_strategy = (
            await try_route_with_fallback(
                primary_model=target_model,
                strategy=strategy,
                endpoint_path="/v1/completions",
                payload=body,
                request_headers=headers,
                fallback_models=fallbacks,
            )
        )

        # Record metrics
        duration = time.time() - start_time
        router_requests_total.labels(
            model=actual_model, endpoint=endpoint, status="success", routing_strategy=final_strategy
        ).inc()
        router_request_duration_seconds.labels(model=actual_model, endpoint=endpoint).observe(duration)

        json_response = JSONResponse(content=response_json)
        json_response.headers["X-Routed-To"] = actual_model
        json_response.headers["X-Routing-Strategy"] = final_strategy
        json_response.headers["X-Backend-Latency"] = f"{backend_latency:.4f}s"
        json_response.headers["X-Request-Id"] = uuid.uuid4().hex
        return json_response

    except RuntimeError as exc:
        duration = time.time() - start_time
        router_requests_total.labels(
            model="none", endpoint=endpoint, status="error", routing_strategy="unknown"
        ).inc()
        router_request_duration_seconds.labels(model="none", endpoint=endpoint).observe(duration)
        logger.error("All backends unavailable for %s: %s", endpoint, exc)
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "message": "All backend models are currently unavailable. Please try again later.",
                    "type": "service_unavailable",
                    "code": 503,
                }
            },
        )
    except Exception as exc:
        duration = time.time() - start_time
        router_requests_total.labels(
            model="none", endpoint=endpoint, status="error", routing_strategy="unknown"
        ).inc()
        router_request_duration_seconds.labels(model="none", endpoint=endpoint).observe(duration)
        logger.exception("Unexpected error in %s", endpoint)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": str(exc), "type": "internal_error", "code": 500}},
        )
    finally:
        router_active_requests.dec()


@app.post("/v1/embeddings")
async def embeddings(request: Request):
    """
    Route an embeddings request exclusively to model-c.
    Falls back to a 503 if model-c is unavailable.
    """
    endpoint = "embeddings"
    router_active_requests.inc()
    start_time = time.time()

    try:
        body = await request.json()
        headers = dict(request.headers)

        # Embeddings always route to model-c
        strategy = "type_based"
        target_model = MODEL_C
        router_routing_decisions_total.labels(model=target_model, strategy=strategy).inc()

        if circuit_breaker.get_circuit_state(MODEL_C) == "open":
            raise RuntimeError(f"{MODEL_C} circuit breaker is open")

        try:
            response_json, backend_latency = await forward_to_backend(
                MODEL_C, "/v1/embeddings", body, headers
            )
            circuit_breaker.record_success(MODEL_C)
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            circuit_breaker.record_failure(MODEL_C)
            raise RuntimeError(f"model-c unavailable: {exc}") from exc

        # Record metrics
        duration = time.time() - start_time
        router_requests_total.labels(
            model=MODEL_C, endpoint=endpoint, status="success", routing_strategy=strategy
        ).inc()
        router_request_duration_seconds.labels(model=MODEL_C, endpoint=endpoint).observe(duration)

        json_response = JSONResponse(content=response_json)
        json_response.headers["X-Routed-To"] = MODEL_C
        json_response.headers["X-Routing-Strategy"] = strategy
        json_response.headers["X-Backend-Latency"] = f"{backend_latency:.4f}s"
        json_response.headers["X-Request-Id"] = uuid.uuid4().hex
        return json_response

    except RuntimeError as exc:
        duration = time.time() - start_time
        router_requests_total.labels(
            model=MODEL_C, endpoint=endpoint, status="error", routing_strategy="type_based"
        ).inc()
        router_request_duration_seconds.labels(model=MODEL_C, endpoint=endpoint).observe(duration)
        logger.error("Embedding backend unavailable: %s", exc)
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "message": "Embedding model (model-c) is currently unavailable.",
                    "type": "service_unavailable",
                    "code": 503,
                }
            },
        )
    except Exception as exc:
        duration = time.time() - start_time
        router_requests_total.labels(
            model=MODEL_C, endpoint=endpoint, status="error", routing_strategy="type_based"
        ).inc()
        router_request_duration_seconds.labels(model=MODEL_C, endpoint=endpoint).observe(duration)
        logger.exception("Unexpected error in %s", endpoint)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": str(exc), "type": "internal_error", "code": 500}},
        )
    finally:
        router_active_requests.dec()


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
