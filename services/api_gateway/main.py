"""
FaktCheckr – API Gateway (Port 8000)
Single public-facing entry point. Proxies requests to internal microservices.
Provides /verify, /health, /metrics aggregation, and request ID tracking.
"""

import uuid
import time
import logging
from typing import Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
import httpx
import os
import os as _os

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s – %(message)s")
logger = logging.getLogger("api-gateway")

app = FastAPI(
    title="FaktCheckr – API Gateway",
    description=(
        "🔎 FaktCheckr: Automated Vernacular Fact-Checker\n\n"
        "Accepts raw text (English, Hindi, code-mixed), extracts claims, "
        "verifies them against a knowledge base, and sends Telegram alerts.\n\n"
        "**Pipeline:** Input → Claim Extraction → Normalization → Retrieval → "
        "Confidence Scoring → Notification"
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if _os.path.exists("/frontend"):
    app.mount("/static", StaticFiles(directory="/frontend"), name="static")

@app.get("/ui", include_in_schema=False)
def frontend():
    return FileResponse("/frontend/index.html")

VERIFICATION_SERVICE_URL = os.getenv("VERIFICATION_SERVICE_URL", "http://verification-service:8003")
CLAIM_SERVICE_URL = os.getenv("CLAIM_SERVICE_URL", "http://claim-service:8001")
RETRIEVAL_SERVICE_URL = os.getenv("RETRIEVAL_SERVICE_URL", "http://retrieval-service:8002")
NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://notification-service:8004")

HTTP_TIMEOUT = 60.0

_metrics = {
    "gateway_requests": 0,
    "gateway_errors": 0,
    "total_latency_ms": 0,
}


# ── Middleware: Request ID injection ──────────────────────
@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    start = time.time()
    response = await call_next(request)
    elapsed = (time.time() - start) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Processing-Time-Ms"] = str(round(elapsed, 2))
    return response


# ── Schemas ────────────────────────────────────────────────
class VerifyRequest(BaseModel):
    text: str
    language: Optional[str] = "auto"
    notify: Optional[bool] = True

    class Config:
        json_schema_extra = {
            "example": {
                "text": "COVID-19 vaccine causes autism in children. Also 5G towers spread coronavirus.",
                "language": "auto",
                "notify": True,
            }
        }


# ── Routes ─────────────────────────────────────────────────
@app.get("/", tags=["Info"])
def root():
    return {
        "service": "FaktCheckr API Gateway",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
        "metrics": "/metrics",
        "verify_endpoint": "POST /verify",
        "pipeline": [
            "1. POST /verify with your text",
            "2. Claim extraction (claim-service:8001)",
            "3. Vector retrieval (retrieval-service:8002)",
            "4. Verdict scoring (verification-service:8003)",
            "5. Telegram alert (notification-service:8004)",
        ],
    }


@app.get("/health", tags=["Health"])
async def health():
    """Aggregate health check across all services."""
    services = {
        "claim-service": CLAIM_SERVICE_URL,
        "retrieval-service": RETRIEVAL_SERVICE_URL,
        "verification-service": VERIFICATION_SERVICE_URL,
        "notification-service": NOTIFICATION_SERVICE_URL,
    }
    results = {}
    all_ok = True

    async with httpx.AsyncClient(timeout=5.0) as client:
        for name, url in services.items():
            try:
                r = await client.get(f"{url}/health")
                results[name] = {"status": "ok" if r.status_code == 200 else "degraded"}
            except Exception as e:
                results[name] = {"status": "unreachable", "error": str(e)}
                all_ok = False

    return {
        "status": "ok" if all_ok else "degraded",
        "gateway": "ok",
        "services": results,
    }


@app.get("/metrics", tags=["Metrics"])
async def metrics():
    """Aggregate metrics from all services."""
    services = {
        "claim-service": CLAIM_SERVICE_URL,
        "retrieval-service": RETRIEVAL_SERVICE_URL,
        "verification-service": VERIFICATION_SERVICE_URL,
        "notification-service": NOTIFICATION_SERVICE_URL,
    }
    all_metrics = {"gateway": _metrics}

    async with httpx.AsyncClient(timeout=5.0) as client:
        for name, url in services.items():
            try:
                r = await client.get(f"{url}/metrics")
                all_metrics[name] = r.json() if r.status_code == 200 else {"error": "unavailable"}
            except Exception:
                all_metrics[name] = {"error": "unreachable"}

    return all_metrics


@app.post("/verify", tags=["Fact Checking"])
async def verify(payload: VerifyRequest, request: Request):
    """
    **Main endpoint** – verify claims in any text.

    Accepts English, Hindi (Devanagari), Hinglish (code-mixed), and other languages.

    **Pipeline:**
    1. Extract factual claims from input text
    2. Normalize and vectorize each claim
    3. Retrieve similar claims from fact-check knowledge base
    4. Score and assign verdict (TRUE / FALSE / MISLEADING / UNVERIFIED)
    5. Send Telegram notification (if configured)

    Returns structured verdicts with confidence scores and sources.
    """
    _metrics["gateway_requests"] += 1
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    start = time.time()

    logger.info(f"[{request_id}] Gateway: verify request – '{payload.text[:60]}'")

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            resp = await client.post(
                f"{VERIFICATION_SERVICE_URL}/verify",
                json={
                    "text": payload.text,
                    "language": payload.language,
                    "notify": payload.notify,
                    "request_id": request_id,
                },
            )
            resp.raise_for_status()
            result = resp.json()

    except httpx.TimeoutException:
        _metrics["gateway_errors"] += 1
        raise HTTPException(status_code=504, detail="Verification service timed out")
    except httpx.HTTPStatusError as e:
        _metrics["gateway_errors"] += 1
        raise HTTPException(status_code=e.response.status_code, detail=str(e))
    except Exception as e:
        _metrics["gateway_errors"] += 1
        logger.error(f"[{request_id}] Gateway error: {e}")
        raise HTTPException(status_code=502, detail=f"Service error: {e}")

    elapsed = (time.time() - start) * 1000
    _metrics["total_latency_ms"] += elapsed

    return result


@app.get("/index/stats", tags=["Knowledge Base"])
async def index_stats():
    """Show current state of the fact-check knowledge base."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{RETRIEVAL_SERVICE_URL}/index/stats")
        return resp.json()
