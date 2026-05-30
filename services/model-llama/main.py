"""
Model Llama - Real inference via Ollama
Thin OpenAI-compatible proxy that forwards requests to an Ollama backend
and exposes Prometheus metrics.
"""

import logging
import os
import time
import uuid

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("model-llama")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MODEL_NAME = "model-llama"
MODEL_TYPE = "llama-llm"
PORT = 8004

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama-svc:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:1b")
# CPU inference is slow — allow up to 5 minutes per request
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "300"))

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
    buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0],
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

model_healthy.labels(model=MODEL_NAME).set(1)

# ---------------------------------------------------------------------------
# FastAPI Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Model Llama",
    description=f"OpenAI-compatible proxy to Ollama ({OLLAMA_MODEL}). Serves real LLM inference.",
    version="2.0.0",
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def check_ollama_health() -> tuple[bool, str]:
    """Ping Ollama and verify the configured model is available."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{OLLAMA_URL}/api/tags")
            if resp.status_code != 200:
                return False, f"Ollama returned HTTP {resp.status_code}"
            tags = resp.json()
            model_names = [m.get("name", "") for m in tags.get("models", [])]
            # Model names in Ollama may or may not include the tag
            base = OLLAMA_MODEL.split(":")[0]
            if not any(base in name for name in model_names):
                return False, f"Model '{OLLAMA_MODEL}' not yet pulled (available: {model_names})"
            return True, "ok"
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    ollama_ok, ollama_msg = await check_ollama_health()
    status = "healthy" if ollama_ok else "degraded"
    if not ollama_ok:
        model_healthy.labels(model=MODEL_NAME).set(0)
    else:
        model_healthy.labels(model=MODEL_NAME).set(1)
    return {
        "status": status,
        "model": MODEL_NAME,
        "type": MODEL_TYPE,
        "version": "2.0.0",
        "ollama_url": OLLAMA_URL,
        "ollama_model": OLLAMA_MODEL,
        "ollama_status": ollama_msg,
    }


@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/v1/models")
async def list_models():
    return {
        "object": "list",
        "data": [
            {
                "id": MODEL_NAME,
                "object": "model",
                "created": 1700000000,
                "owned_by": "multi-model-ai",
                "type": MODEL_TYPE,
                "ollama_model": OLLAMA_MODEL,
                "description": f"Real Llama inference via Ollama ({OLLAMA_MODEL})",
            }
        ],
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    endpoint = "chat_completions"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        body = await request.json()
        body["model"] = OLLAMA_MODEL

        is_stream = body.get("stream", False)

        if is_stream:
            # Proxy the SSE stream directly from Ollama to the client
            async def stream_generator():
                async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT) as client:
                    async with client.stream(
                        "POST",
                        f"{OLLAMA_URL}/v1/chat/completions",
                        json=body,
                        headers={"Content-Type": "application/json"},
                    ) as ollama_resp:
                        async for chunk in ollama_resp.aiter_text():
                            yield chunk

            duration = time.time() - start_time
            model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="success").inc()
            model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
            return StreamingResponse(stream_generator(), media_type="text/event-stream")

        # Non-streaming: wait for the full response
        async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/v1/chat/completions",
                json=body,
                headers={"Content-Type": "application/json"},
            )
            resp.raise_for_status()

        result = resp.json()
        # Restore our service model name in the response
        result["model"] = MODEL_NAME

        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="success").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)

        logger.info(
            "chat_completions OK | tokens=%s | latency=%.2fs",
            result.get("usage", {}).get("total_tokens", "?"),
            duration,
        )
        return result

    except httpx.ConnectError:
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="error").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
        logger.error("Cannot connect to Ollama at %s", OLLAMA_URL)
        return JSONResponse(
            status_code=503,
            content={"error": {"message": f"Ollama backend unreachable at {OLLAMA_URL}", "type": "service_unavailable", "code": 503}},
        )
    except httpx.TimeoutException:
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="error").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
        logger.error("Ollama request timed out after %.0fs", OLLAMA_TIMEOUT)
        return JSONResponse(
            status_code=504,
            content={"error": {"message": f"Ollama inference timed out after {OLLAMA_TIMEOUT}s", "type": "timeout", "code": 504}},
        )
    except Exception as exc:
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="error").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
        logger.exception("Unexpected error in %s", endpoint)
        return JSONResponse(
            status_code=500,
            content={"error": {"message": str(exc), "type": "internal_error", "code": 500}},
        )
    finally:
        model_active_requests.labels(model=MODEL_NAME).dec()


@app.post("/v1/completions")
async def completions(request: Request):
    endpoint = "completions"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        body = await request.json()
        # Convert text completion to chat format for Ollama
        prompt = body.get("prompt", "")
        chat_body = {
            "model": OLLAMA_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": body.get("max_tokens", 256),
            "temperature": body.get("temperature", 0.7),
            "stream": False,
        }

        async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/v1/chat/completions",
                json=chat_body,
                headers={"Content-Type": "application/json"},
            )
            resp.raise_for_status()

        chat_result = resp.json()
        text = chat_result.get("choices", [{}])[0].get("message", {}).get("content", "")

        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="success").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)

        return {
            "id": f"cmpl-{uuid.uuid4().hex[:12]}",
            "object": "text_completion",
            "created": int(time.time()),
            "model": MODEL_NAME,
            "choices": [{"text": text, "index": 0, "logprobs": None, "finish_reason": "stop"}],
            "usage": chat_result.get("usage", {}),
        }

    except Exception as exc:
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="error").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)
        logger.exception("Unexpected error in %s", endpoint)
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
