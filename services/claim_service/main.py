"""
FaktCheckr – Claim Service (Port 8001)
Handles claim extraction and normalization from raw text input.
"""

import uuid
import time
import logging
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from extractor import ClaimExtractor
from normalizer import ClaimNormalizer
from cache import ClaimCache

# ── Logging ────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s – %(message)s")
logger = logging.getLogger("claim-service")

# ── App ────────────────────────────────────────────────────
app = FastAPI(
    title="FaktCheckr – Claim Service",
    description="Extracts and normalizes claims from raw vernacular/code-mixed text",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

extractor = ClaimExtractor()
normalizer = ClaimNormalizer()
cache = ClaimCache()

# ── Metrics store (in-memory) ──────────────────────────────
_metrics = {"total_requests": 0, "total_claims_extracted": 0, "total_latency_ms": 0}


# ── Schemas ────────────────────────────────────────────────
class TextInput(BaseModel):
    text: str
    language: Optional[str] = "auto"
    request_id: Optional[str] = None


class ClaimOutput(BaseModel):
    claim_id: str
    raw_claim: str
    normalized_claim: str
    language_detected: str
    confidence: float


class ExtractResponse(BaseModel):
    request_id: str
    input_text: str
    claims: List[ClaimOutput]
    processing_time_ms: float
    cached: bool


# ── Routes ─────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok", "service": "claim-service"}


@app.get("/metrics")
def metrics():
    return {
        "service": "claim-service",
        **_metrics,
        "avg_latency_ms": (
            _metrics["total_latency_ms"] / _metrics["total_requests"]
            if _metrics["total_requests"] > 0 else 0
        ),
    }


@app.post("/extract", response_model=ExtractResponse)
def extract_claims(payload: TextInput, request: Request):
    start = time.time()
    _metrics["total_requests"] += 1

    request_id = payload.request_id or str(uuid.uuid4())
    logger.info(f"[{request_id}] Extracting claims from: {payload.text[:80]}...")

    # Check cache first
    cached_result = cache.get(payload.text)
    if cached_result:
        logger.info(f"[{request_id}] Cache HIT")
        cached_result["cached"] = True
        cached_result["request_id"] = request_id
        return cached_result

    # Extract claims
    raw_claims = extractor.extract(payload.text)
    logger.info(f"[{request_id}] Extracted {len(raw_claims)} claims")

    claims_out = []
    for raw in raw_claims:
        normalized = normalizer.normalize(raw["text"])
        lang = raw.get("language", "en")
        claims_out.append(
            ClaimOutput(
                claim_id=str(uuid.uuid4()),
                raw_claim=raw["text"],
                normalized_claim=normalized,
                language_detected=lang,
                confidence=raw.get("confidence", 0.8),
            )
        )

    elapsed = (time.time() - start) * 1000
    _metrics["total_claims_extracted"] += len(claims_out)
    _metrics["total_latency_ms"] += elapsed

    result = ExtractResponse(
        request_id=request_id,
        input_text=payload.text,
        claims=claims_out,
        processing_time_ms=round(elapsed, 2),
        cached=False,
    )

    # Store in cache
    cache.set(payload.text, result.dict())

    return result


@app.post("/normalize")
def normalize_text(payload: TextInput):
    """Normalize a single piece of text without full claim extraction."""
    normalized = normalizer.normalize(payload.text)
    return {"original": payload.text, "normalized": normalized}
