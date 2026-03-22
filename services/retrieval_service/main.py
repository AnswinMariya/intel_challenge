"""
FaktCheckr – Retrieval Service (Port 8002)
Manages FAISS vector index for claim retrieval.
"""

import uuid
import time
import logging
from typing import List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from vector_store import VectorStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s – %(message)s")
logger = logging.getLogger("retrieval-service")

app = FastAPI(
    title="FaktCheckr – Retrieval Service",
    description="FAISS-based claim retrieval from fact-check knowledge base",
    version="1.0.0",
)

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# Initialise vector store (loads + indexes sample_claims.json on startup)
vector_store = VectorStore()

_metrics = {"total_queries": 0, "total_latency_ms": 0, "index_size": 0}


# ── Schemas ────────────────────────────────────────────────
class SearchRequest(BaseModel):
    query: str
    top_k: Optional[int] = 3
    threshold: Optional[float] = 0.3
    request_id: Optional[str] = None


class SearchResult(BaseModel):
    claim_id: str
    claim: str
    label: str
    confidence: float
    source: str
    explanation: str
    similarity_score: float


class SearchResponse(BaseModel):
    request_id: str
    query: str
    results: List[SearchResult]
    total_found: int
    processing_time_ms: float


class IndexRequest(BaseModel):
    claim_id: str
    claim: str
    normalized_claim: str
    label: str
    confidence: float
    source: str
    explanation: str


# ── Routes ─────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok", "service": "retrieval-service", "index_size": vector_store.size()}


@app.get("/metrics")
def metrics():
    _metrics["index_size"] = vector_store.size()
    return {
        "service": "retrieval-service",
        **_metrics,
        "avg_latency_ms": (
            _metrics["total_latency_ms"] / _metrics["total_queries"]
            if _metrics["total_queries"] > 0 else 0
        ),
    }


@app.post("/search", response_model=SearchResponse)
def search(payload: SearchRequest):
    start = time.time()
    _metrics["total_queries"] += 1
    request_id = payload.request_id or str(uuid.uuid4())

    logger.info(f"[{request_id}] Searching: '{payload.query[:60]}'")

    results = vector_store.search(
        query=payload.query,
        top_k=payload.top_k,
        threshold=payload.threshold,
    )

    elapsed = (time.time() - start) * 1000
    _metrics["total_latency_ms"] += elapsed

    search_results = [
        SearchResult(
            claim_id=r["id"],
            claim=r["claim"],
            label=r["label"],
            confidence=r["confidence"],
            source=r["source"],
            explanation=r["explanation"],
            similarity_score=round(r["similarity"], 4),
        )
        for r in results
    ]

    return SearchResponse(
        request_id=request_id,
        query=payload.query,
        results=search_results,
        total_found=len(search_results),
        processing_time_ms=round(elapsed, 2),
    )


@app.post("/index")
def index_claim(payload: IndexRequest):
    """Add a new claim to the index."""
    vector_store.add(
        claim_id=payload.claim_id,
        claim=payload.claim,
        normalized=payload.normalized_claim,
        metadata={
            "label": payload.label,
            "confidence": payload.confidence,
            "source": payload.source,
            "explanation": payload.explanation,
        },
    )
    return {"status": "indexed", "claim_id": payload.claim_id, "index_size": vector_store.size()}


@app.get("/index/stats")
def index_stats():
    return {"index_size": vector_store.size(), "claims": vector_store.list_claims()}
