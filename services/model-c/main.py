"""
Model C - Embedding Model Simulation Service
FastAPI service generating deterministic, normalized text embeddings
using NumPy, with OpenAI-compatible API and Prometheus metrics.
"""

import hashlib
import random
import time
import uuid
from typing import List, Union

import numpy as np
import uvicorn
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MODEL_NAME = "model-c"
MODEL_TYPE = "embedding"
PORT = 8003
EMBEDDING_DIM = 1536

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
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5],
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
# Embedding Generation
# ---------------------------------------------------------------------------


def generate_embedding(text: str) -> List[float]:
    """
    Generate a deterministic, unit-normalised embedding vector for the given text.

    Process:
    1.  Compute SHA-256 digest of the UTF-8 encoded text.
    2.  Convert the first 8 hex characters to an integer seed.
    3.  Seed NumPy's random number generator for reproducibility.
    4.  Draw EMBEDDING_DIM samples from a standard normal distribution.
    5.  Normalise to a unit vector (L2 norm = 1).
    6.  Return as a Python list of floats rounded to 6 decimal places.
    """
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    seed = int(digest[:8], 16)

    rng = np.random.RandomState(seed)  # type: ignore[attr-defined]
    vector = rng.randn(EMBEDDING_DIM)

    # L2 normalisation
    norm = np.linalg.norm(vector)
    if norm > 0:
        vector = vector / norm

    return [round(float(v), 6) for v in vector]


def simulate_latency() -> None:
    """Simulate very low embedding inference latency."""
    time.sleep(0.01 + random.uniform(0, 0.02))


def estimate_tokens(text: str) -> int:
    """Rough token count: characters / 4, minimum 1."""
    return max(1, len(text) // 4)


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class EmbeddingRequest(BaseModel):
    model: str = MODEL_NAME
    input: Union[str, List[str]]
    encoding_format: str = Field(default="float", pattern="^(float|base64)$")


# ---------------------------------------------------------------------------
# FastAPI Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Model C - Embedding Model",
    description="OpenAI-compatible text embedding API with deterministic vector generation.",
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
        "embedding_dim": EMBEDDING_DIM,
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
                "description": f"Text embedding model producing {EMBEDDING_DIM}-dimensional vectors",
                "embedding_dim": EMBEDDING_DIM,
            }
        ],
    }


@app.post("/v1/embeddings")
async def create_embeddings(request: EmbeddingRequest):
    """
    OpenAI-compatible embeddings endpoint.

    Accepts a single string or a list of strings and returns a list of
    embedding objects, one per input text.
    """
    endpoint = "embeddings"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        # Normalise input to a list
        texts: List[str] = (
            [request.input] if isinstance(request.input, str) else list(request.input)
        )

        if not texts:
            return JSONResponse(
                status_code=400,
                content={"error": {"message": "input must not be empty", "type": "invalid_request_error", "code": 400}},
            )

        # Simulate latency (once per batch, not per item)
        simulate_latency()

        # Generate embeddings
        embedding_data = []
        total_prompt_tokens = 0

        for idx, text in enumerate(texts):
            if not isinstance(text, str) or not text:
                return JSONResponse(
                    status_code=400,
                    content={
                        "error": {
                            "message": f"input[{idx}] must be a non-empty string",
                            "type": "invalid_request_error",
                            "code": 400,
                        }
                    },
                )
            embedding_vector = generate_embedding(text)
            token_count = estimate_tokens(text)
            total_prompt_tokens += token_count

            embedding_data.append(
                {
                    "object": "embedding",
                    "index": idx,
                    "embedding": embedding_vector,
                }
            )

        # Record metrics
        duration = time.time() - start_time
        model_requests_total.labels(model=MODEL_NAME, endpoint=endpoint, status="success").inc()
        model_request_duration_seconds.labels(model=MODEL_NAME, endpoint=endpoint).observe(duration)

        return {
            "object": "list",
            "data": embedding_data,
            "model": MODEL_NAME,
            "usage": {
                "prompt_tokens": total_prompt_tokens,
                "total_tokens": total_prompt_tokens,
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
