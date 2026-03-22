"""
FaktCheckr – Verification Service (Port 8003)
Orchestrates the full fact-checking pipeline:
  claim extraction → retrieval → confidence scoring → verdict
"""

import uuid
import time
import logging
import asyncio
from typing import List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx

from scorer import ConfidenceScorer
from ai_verifier import GeminiVerifier          # ← HuggingFace verifier (drop-in replacement)
from factcheck_scraper import FactCheckScraper  # ← NEW

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s – %(message)s")
logger = logging.getLogger("verification-service")

app = FastAPI(
    title="FaktCheckr – Verification Service",
    description="End-to-end fact verification pipeline orchestrator",
    version="1.0.0",
)

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

scorer = ConfidenceScorer()
gemini   = GeminiVerifier()          # ← HuggingFace-backed verifier
factcheck = FactCheckScraper()       # ← NEW

import os
CLAIM_SERVICE_URL = os.getenv("CLAIM_SERVICE_URL", "http://claim-service:8001")
RETRIEVAL_SERVICE_URL = os.getenv("RETRIEVAL_SERVICE_URL", "http://retrieval-service:8002")
NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://notification-service:8004")

HTTP_TIMEOUT = 30.0

_metrics = {
    "total_verifications": 0,
    "true_count": 0,
    "false_count": 0,
    "misleading_count": 0,
    "unverified_count": 0,
    "total_latency_ms": 0,
    # ── NEW counters ────────────────────────────────────
    "retrieval_hits": 0,       # claims resolved by FAISS retrieval
    "ai_fallbacks": 0,         # claims sent to Groq/Llama fallback
    "factcheck_hits": 0,       # FactCheck.org returned a result
}


# ── Schemas ────────────────────────────────────────────────
class VerifyRequest(BaseModel):
    text: str
    language: Optional[str] = "auto"
    notify: Optional[bool] = True
    request_id: Optional[str] = None


class ClaimVerdict(BaseModel):
    claim_id: str
    raw_claim: str
    normalized_claim: str
    verdict: str          # TRUE / FALSE / MISLEADING / UNVERIFIED
    confidence: float     # 0.0 – 1.0
    explanation: str
    source: str
    matched_claim: Optional[str]
    similarity_score: float
    language_detected: str
    enhanced_sources: List[str] = []   # ← NEW: e.g. ["Gemini", "FactCheck.org"]
    factcheck_url: Optional[str] = None  # ← NEW: link to FactCheck.org article


# ── NEW: AI + FactCheck.org fallback ──────────────────────
async def _ai_fallback_verdict(raw_claim: str, request_id: str) -> dict:
    """
    Called when FAISS retrieval returns no confident match.
    Runs Gemini and FactCheck.org IN PARALLEL, then combines results.

    Combination rules:
    - Both agree on verdict → high confidence (avg + 0.10 bonus, capped 0.95)
    - Only one source has a verdict → medium confidence (that source's score * 0.85)
    - Neither resolves → UNVERIFIED / 0.0
    """
    logger.info(f"[{request_id}] Retrieval miss → launching AI+FactCheck fallback for: '{raw_claim[:60]}'")
    _metrics["ai_fallbacks"] += 1

    # ── Run both sources in parallel ──────────────────────
    ai_task = asyncio.create_task(gemini.verify(raw_claim))
    fc_task = asyncio.create_task(factcheck.search(raw_claim))
    ai_result, fc_result = await asyncio.gather(ai_task, fc_task, return_exceptions=True)

    # Handle unexpected exceptions from gather
    if isinstance(ai_result, Exception):
        logger.error(f"[{request_id}] Gemini task exception: {ai_result}")
        ai_result = {"verdict": "UNVERIFIED", "confidence": 0.0, "explanation": str(ai_result), "sources": []}
    if isinstance(fc_result, Exception):
        logger.error(f"[{request_id}] FactCheck task exception: {fc_result}")
        fc_result = {"found": False, "verdict": "UNVERIFIED", "confidence": 0.0, "sources": []}

    if fc_result.get("found"):
        _metrics["factcheck_hits"] += 1

    # ── Combination logic ─────────────────────────────────
    ai_verdict   = ai_result.get("verdict", "UNVERIFIED")
    ai_conf      = float(ai_result.get("confidence", 0.0))
    fc_verdict   = fc_result.get("verdict", "UNVERIFIED")
    fc_conf      = float(fc_result.get("confidence", 0.0))
    fc_found     = fc_result.get("found", False)

    ai_resolved  = ai_verdict  != "UNVERIFIED" and ai_conf  > 0.3
    fc_resolved  = fc_verdict  != "UNVERIFIED" and fc_conf  > 0.3 and fc_found

    if ai_resolved and fc_resolved:
        if ai_verdict == fc_verdict:
            # ✅ Both agree → high confidence
            final_verdict = ai_verdict
            final_conf    = round(min((ai_conf + fc_conf) / 2 + 0.10, 0.95), 3)
            explanation   = ai_result.get("explanation", "")
            explanation   = f"[AI+FactCheck agree] {explanation}"
            sources       = ai_result.get("sources", []) + fc_result.get("sources", [])
        else:
            # ⚠️ Disagree → trust Gemini (more context), lower confidence
            final_verdict = ai_verdict
            final_conf    = round(ai_conf * 0.75, 3)
            explanation   = (
                f"[AI+FactCheck disagree] HuggingFace AI: {ai_verdict}; "
                f"FactCheck.org: {fc_verdict}. "
                f"{ai_result.get('explanation', '')}"
            )
            sources = ai_result.get("sources", []) + fc_result.get("sources", [])

    elif ai_resolved:
        # Only Gemini has an answer
        final_verdict = ai_verdict
        final_conf    = round(ai_conf * 0.85, 3)
        explanation   = f"[AI only] {ai_result.get('explanation', '')}"
        sources       = ai_result.get("sources", [])

    elif fc_resolved:
        # Only FactCheck.org has an answer
        final_verdict = fc_verdict
        final_conf    = round(fc_conf * 0.85, 3)
        explanation   = f"[FactCheck.org] {fc_result.get('summary', '')}"
        sources       = fc_result.get("sources", [])

    else:
        # Neither resolved – give a clear, actionable explanation
        if not gemini.is_enabled() and not factcheck.is_enabled():
            explanation = (
                "AI fallback is not configured. "
                "Set GROQ_API_KEY in /secrets/.env to enable Groq verification. "
                "Get a free token at https://huggingface.co/settings/tokens"
            )
        elif not gemini.is_enabled():
            explanation = (
                "Groq AI is not configured (GROQ_API_KEY missing) and "
                "FactCheck.org returned no results for this claim. "
                "Set GROQ_API_KEY in /secrets/.env for AI-powered fallback."
            )
        else:
            explanation = (
                "Neither HuggingFace AI nor FactCheck.org could resolve this claim. "
                "Consider adding it to data/sample_claims.json for future lookups."
            )
        final_verdict = "UNVERIFIED"
        final_conf    = 0.0
        sources       = []

    return {
        "verdict":          final_verdict,
        "confidence":       final_conf,
        "explanation":      explanation[:400],
        "source":           ", ".join(sources),
        "enhanced_sources": sources,
        "matched_claim":    None,
        "similarity_score": 0.0,
        "factcheck_url":    fc_result.get("url") if fc_found else None,
        "factcheck_title":  fc_result.get("title", ""),
    }


class VerifyResponse(BaseModel):
    request_id: str
    input_text: str
    verdicts: List[ClaimVerdict]
    overall_verdict: str
    overall_confidence: float
    processing_time_ms: float
    notified: bool


# ── Helpers ────────────────────────────────────────────────
async def _call_claim_service(text: str, request_id: str) -> dict:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{CLAIM_SERVICE_URL}/extract",
            json={"text": text, "request_id": request_id},
        )
        resp.raise_for_status()
        return resp.json()


async def _call_retrieval_service(query: str, request_id: str) -> dict:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        resp = await client.post(
            f"{RETRIEVAL_SERVICE_URL}/search",
            json={"query": query, "top_k": 3, "threshold": 0.2, "request_id": request_id},
        )
        resp.raise_for_status()
        return resp.json()


async def _send_notification(verdict_data: dict, request_id: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{NOTIFICATION_SERVICE_URL}/notify",
                json={"verdicts": verdict_data, "request_id": request_id},
            )
            return resp.status_code == 200
    except Exception as e:
        logger.warning(f"[{request_id}] Notification failed: {e}")
        return False


# ── Routes ─────────────────────────────────────────────────
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "verification-service",
        "groq_enabled": gemini.is_enabled(),         # Groq/Llama verifier
        "factcheck_enabled": factcheck.is_enabled(),
    }


@app.get("/metrics")
def metrics():
    total = _metrics["total_verifications"]
    return {
        "service": "verification-service",
        **_metrics,
        "avg_latency_ms": _metrics["total_latency_ms"] / total if total > 0 else 0,
    }


@app.post("/verify", response_model=VerifyResponse)
async def verify(payload: VerifyRequest):
    start = time.time()
    _metrics["total_verifications"] += 1
    request_id = payload.request_id or str(uuid.uuid4())

    logger.info(f"[{request_id}] Verifying: '{payload.text[:80]}'")

    # ── Step 1: Extract claims ─────────────────────────────
    try:
        claim_response = await _call_claim_service(payload.text, request_id)
    except Exception as e:
        logger.error(f"[{request_id}] Claim service error: {e}")
        raise HTTPException(status_code=502, detail=f"Claim service unavailable: {e}")

    claims = claim_response.get("claims", [])
    if not claims:
        raise HTTPException(status_code=422, detail="No claims could be extracted from the text")

    # ── Step 2: Retrieve + verify each claim ──────────────
    verdicts: List[ClaimVerdict] = []

    for claim in claims:
        normalized = claim["normalized_claim"]
        lang = claim.get("language_detected", "en")

        try:
            retrieval_response = await _call_retrieval_service(normalized, request_id)
        except Exception as e:
            logger.warning(f"[{request_id}] Retrieval failed for claim: {e}")
            verdicts.append(
                ClaimVerdict(
                    claim_id=claim["claim_id"],
                    raw_claim=claim["raw_claim"],
                    normalized_claim=normalized,
                    verdict="UNVERIFIED",
                    confidence=0.0,
                    explanation="Retrieval service unavailable",
                    source="",
                    matched_claim=None,
                    similarity_score=0.0,
                    language_detected=lang,
                )
            )
            continue

        results = retrieval_response.get("results", [])

        # ── Step 3: Score retrieval result ────────────────
        verdict = scorer.score(claim, results)

        # ── Fallback to AI + FactCheck.org ────────────────
        # Trigger whenever retrieval is not confidently resolved.
        # Threshold deliberately low (0.50) so borderline matches
        # still get AI confirmation instead of silently returning UNVERIFIED.
        use_fallback = (
            verdict["verdict"] == "UNVERIFIED"
            or verdict["confidence"] < 0.50
        )

        enhanced_sources: List[str] = []
        factcheck_url: Optional[str] = None

        if use_fallback:
            fallback = await _ai_fallback_verdict(claim["raw_claim"], request_id)

            ai_key_missing  = not gemini.is_enabled() and not factcheck.is_enabled()
            hf_error        = fallback.get("hf_error")   # None = success, str = error msg
            fallback_better = fallback["confidence"] > verdict["confidence"]

            # Log HF errors prominently so they are visible in docker logs
            if hf_error and gemini.is_enabled():
                logger.error(
                    f"[{request_id}] ⚠️  HuggingFace AI FAILED: {hf_error}. "
                    f"Retrieval verdict will be used instead. "
                    f"Run: docker-compose logs verification-service | grep HuggingFace"
                )

            if fallback_better:
                # ✅ Fallback resolved – adopt it
                verdict = fallback
                enhanced_sources = fallback.get("enhanced_sources", [])
                factcheck_url    = fallback.get("factcheck_url")
                logger.info(
                    f"[{request_id}] Adopted AI fallback: "
                    f"{verdict['verdict']} (conf={verdict['confidence']})"
                )
            elif ai_key_missing:
                # ⚠️ No API key configured at all
                verdict = {
                    **verdict,
                    "explanation": (
                        "Claim not found in local knowledge base. "
                        "Set GROQ_API_KEY in /secrets/.env to enable Groq verification. "
                        "Get a free token at https://huggingface.co/settings/tokens"
                    ),
                }
                logger.info(f"[{request_id}] UNVERIFIED – GROQ_API_KEY not configured")
            elif hf_error:
                # ⚠️ HF key set but API call failed – show error in explanation
                verdict = {
                    **verdict,
                    "explanation": (
                        verdict["explanation"]
                        + f" | HuggingFace error: {hf_error[:150]}"
                    ),
                }
                logger.warning(
                    f"[{request_id}] HuggingFace failed, kept retrieval verdict. "
                    f"Error: {hf_error[:200]}"
                )
            else:
                # Fallback ran but retrieval was already more confident
                fallback_note = fallback.get("explanation", "")
                if fallback_note and fallback_note not in verdict["explanation"]:
                    verdict = {
                        **verdict,
                        "explanation": (
                            verdict["explanation"]
                            + (f" | AI: {fallback_note}" if fallback_note else "")
                        ).strip(" |"),
                    }
                enhanced_sources = fallback.get("enhanced_sources", [])
                logger.info(
                    f"[{request_id}] Kept retrieval verdict "
                    f"(retrieval conf={verdict['confidence']:.2f} >= "
                    f"fallback conf={fallback['confidence']:.2f})"
                )
        else:
            _metrics["retrieval_hits"] += 1

        verdicts.append(
            ClaimVerdict(
                claim_id=claim["claim_id"],
                raw_claim=claim["raw_claim"],
                normalized_claim=normalized,
                verdict=verdict["verdict"],
                confidence=verdict["confidence"],
                explanation=verdict["explanation"],
                source=verdict["source"],
                matched_claim=verdict.get("matched_claim"),
                similarity_score=verdict["similarity_score"],
                language_detected=lang,
                enhanced_sources=enhanced_sources,
                factcheck_url=factcheck_url,
            )
        )

        # Update metrics
        v = verdict["verdict"].lower()
        if "true" in v:
            _metrics["true_count"] += 1
        elif "false" in v:
            _metrics["false_count"] += 1
        elif "mislead" in v:
            _metrics["misleading_count"] += 1
        else:
            _metrics["unverified_count"] += 1

    # ── Step 4: Compute overall verdict ───────────────────
    overall_verdict, overall_confidence = scorer.aggregate(verdicts)

    elapsed = (time.time() - start) * 1000
    _metrics["total_latency_ms"] += elapsed

    # ── Step 5: Notify ─────────────────────────────────────
    notified = False
    if payload.notify and verdicts:
        notify_payload = [v.dict() for v in verdicts]
        notified = await _send_notification(notify_payload, request_id)

    return VerifyResponse(
        request_id=request_id,
        input_text=payload.text,
        verdicts=verdicts,
        overall_verdict=overall_verdict,
        overall_confidence=round(overall_confidence, 3),
        processing_time_ms=round(elapsed, 2),
        notified=notified,
    )
