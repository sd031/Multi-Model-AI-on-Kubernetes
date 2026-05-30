"""
Model A - General Purpose LLM Simulation Service
FastAPI service exposing OpenAI-compatible endpoints with Prometheus metrics.
"""

import hashlib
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

MODEL_NAME = "model-a"
MODEL_TYPE = "general-llm"
PORT = 8001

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
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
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
# Response Templates
# ---------------------------------------------------------------------------

TEXT_RESPONSES: List[str] = [
    (
        "The topic of {topic} is a fascinating area that spans multiple disciplines. "
        "When we examine it carefully, we find that there are many layers of complexity "
        "and nuance. Researchers and practitioners have spent decades exploring the "
        "foundational principles and their real-world implications. The key insights "
        "reveal that understanding {topic} requires both theoretical grounding and "
        "practical experience."
    ),
    (
        "To understand {topic} fully, we must consider its historical context and "
        "evolution over time. From its earliest conceptualizations to modern "
        "interpretations, {topic} has undergone significant transformations. "
        "Contemporary perspectives emphasize the importance of interdisciplinary "
        "approaches and collaborative frameworks when studying {topic}."
    ),
    (
        "There are several important considerations when discussing {topic}. "
        "First, we should acknowledge the core principles that define this domain. "
        "Second, the practical applications of {topic} are vast and varied, touching "
        "nearly every aspect of modern life. Third, ongoing research continues to "
        "expand our understanding in meaningful and impactful ways."
    ),
    (
        "The relationship between {topic} and related fields is deeply interconnected. "
        "As we explore the nuances of {topic}, we discover that many seemingly "
        "disparate concepts share common underlying structures. This interconnectedness "
        "is what makes {topic} such a rich and rewarding area of study for experts "
        "and newcomers alike."
    ),
    (
        "When approaching {topic}, experts generally recommend starting with the "
        "fundamentals before moving to advanced concepts. A solid grounding in the "
        "basics of {topic} provides the scaffolding necessary to understand more "
        "complex ideas. The learning curve can be steep, but the rewards of mastery "
        "are substantial and long-lasting."
    ),
    (
        "The impact of {topic} on society and technology cannot be overstated. "
        "Over the past several decades, developments in {topic} have reshaped how "
        "we think, work, and communicate. Looking forward, experts anticipate that "
        "{topic} will continue to evolve rapidly, presenting both exciting opportunities "
        "and novel challenges for future generations."
    ),
    (
        "Analyzing {topic} from multiple perspectives yields a richer understanding "
        "than any single viewpoint can provide. Philosophical, scientific, and "
        "practical lenses each illuminate different facets of {topic}. The synthesis "
        "of these perspectives is where the most profound insights emerge, driving "
        "innovation and deeper comprehension in the field."
    ),
    (
        "A comprehensive answer to your question about {topic} involves examining "
        "both the macro and micro dimensions of the subject. At the macro level, "
        "{topic} shapes and is shaped by broader systemic forces. At the micro level, "
        "individual instances and case studies provide concrete illustrations of the "
        "abstract principles at work. Together, these perspectives form a complete picture."
    ),
    (
        "The debate surrounding {topic} continues to evolve as new evidence and "
        "perspectives emerge. Different schools of thought offer competing frameworks "
        "for understanding the core issues. What most experts agree on, however, is "
        "that a rigorous, evidence-based approach to {topic} is essential for making "
        "meaningful progress and arriving at reliable conclusions."
    ),
    (
        "In practice, working with {topic} requires a blend of creativity and "
        "analytical rigor. The most successful practitioners are those who can "
        "balance systematic methodologies with intuitive leaps. Whether you are "
        "new to {topic} or a seasoned expert, there is always more to discover "
        "and learn in this ever-expanding domain of knowledge."
    ),
]

# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------


_STOPWORDS = {
    "what", "when", "where", "which", "while", "with", "would", "should",
    "could", "about", "there", "their", "these", "those", "have", "does",
    "this", "that", "from", "into", "some", "more", "also", "then", "than",
    "will", "been", "were", "your", "tell", "give", "help", "make", "know",
    "much", "many", "very", "just", "even", "like", "want", "need", "best",
}


def generate_response(prompt: str, max_tokens: int, temperature: float) -> str:
    prompt_hash = hashlib.md5(prompt.encode("utf-8")).hexdigest()
    index = int(prompt_hash[:8], 16) % len(TEXT_RESPONSES)
    template = TEXT_RESPONSES[index]

    words = prompt.strip().split()
    topic_words = [
        w for w in words
        if len(w) > 3 and w.isalpha() and w.lower() not in _STOPWORDS
    ]
    topic = topic_words[-1].lower() if topic_words else "this subject"

    response = template.format(topic=topic)

    # Limit response by max_tokens // 4 words (rough token-to-word ratio)
    word_limit = max(10, max_tokens // 4)
    response_words = response.split()
    if len(response_words) > word_limit:
        response = " ".join(response_words[:word_limit]) + "..."

    return response


def simulate_latency(temperature: float) -> None:
    """Simulate model inference latency based on temperature."""
    time.sleep(0.1 + temperature * 0.4 + random.uniform(0, 0.1))


def count_tokens(text: str) -> int:
    """Rough token count approximation (words * 1.3)."""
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
    title="Model A - General Purpose LLM",
    description="OpenAI-compatible API simulating a general-purpose large language model.",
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
                "description": "General-purpose large language model",
            }
        ],
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatRequest):
    """
    OpenAI-compatible chat completions endpoint.
    Generates a response based on the last user message.
    """
    endpoint = "chat_completions"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        # Extract the last user message as the prompt
        user_messages = [m for m in request.messages if m.role == "user"]
        prompt = user_messages[-1].content if user_messages else request.messages[-1].content

        # Simulate inference latency
        simulate_latency(request.temperature)

        # Generate response
        response_text = generate_response(prompt, request.max_tokens, request.temperature)

        # Build token usage counts
        prompt_tokens = sum(count_tokens(m.content) for m in request.messages)
        completion_tokens = count_tokens(response_text)
        total_tokens = prompt_tokens + completion_tokens

        # Record success metrics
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
    OpenAI-compatible text completions endpoint.
    Generates a completion for the provided prompt.
    """
    endpoint = "completions"
    model_active_requests.labels(model=MODEL_NAME).inc()
    start_time = time.time()

    try:
        # Simulate inference latency
        simulate_latency(request.temperature)

        # Generate response
        response_text = generate_response(request.prompt, request.max_tokens, request.temperature)

        # Build token usage counts
        prompt_tokens = count_tokens(request.prompt)
        completion_tokens = count_tokens(response_text)
        total_tokens = prompt_tokens + completion_tokens

        # Record success metrics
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
