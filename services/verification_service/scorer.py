"""
FaktCheckr – Confidence Scorer
Computes final verdict and confidence from retrieval results.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("verification-service.scorer")

# Thresholds
HIGH_SIMILARITY = 0.65
MEDIUM_SIMILARITY = 0.40
LOW_SIMILARITY = 0.20

# Verdict labels
VERDICT_TRUE = "TRUE"
VERDICT_FALSE = "FALSE"
VERDICT_MISLEADING = "MISLEADING"
VERDICT_UNVERIFIED = "UNVERIFIED"


class ConfidenceScorer:
    """
    Determines verdict and confidence score from retrieval results.

    Logic:
    - High similarity (≥0.65) + matched label → adopt matched label with high confidence
    - Medium similarity (0.40–0.64) → adopt with reduced confidence
    - Low similarity (0.20–0.39) → UNVERIFIED with low confidence
    - No results → UNVERIFIED / 0.0

    TODO (Tier 2): Weight by source credibility
    TODO (Tier 3): LLM-based re-ranking for ambiguous cases
    """

    def score(
        self,
        claim: Dict[str, Any],
        retrieval_results: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Produce a verdict for a single claim given retrieval results.

        Args:
            claim: Extracted claim dict (claim_id, raw_claim, normalized_claim, ...)
            retrieval_results: List of matching claims from vector store

        Returns:
            Dict with: verdict, confidence, explanation, source, matched_claim, similarity_score
        """
        if not retrieval_results:
            return {
                "verdict": VERDICT_UNVERIFIED,
                "confidence": 0.0,
                "explanation": "No matching claims found in the knowledge base.",
                "source": "",
                "matched_claim": None,
                "similarity_score": 0.0,
            }

        # Take top result
        top = retrieval_results[0]
        sim = top.get("similarity_score", top.get("similarity", 0.0))
        db_label = top.get("label", "UNVERIFIED").upper()
        db_confidence = float(top.get("confidence", 0.8))
        source = top.get("source", "")
        explanation = top.get("explanation", "")
        matched_claim = top.get("claim", "")

        # ── Confidence computation ─────────────────────────
        if sim >= HIGH_SIMILARITY:
            confidence = round(sim * db_confidence, 3)
            verdict = self._map_label(db_label)
        elif sim >= MEDIUM_SIMILARITY:
            # Moderate match – reduce confidence
            confidence = round(sim * db_confidence * 0.7, 3)
            verdict = self._map_label(db_label)
            explanation = f"[Moderate match] {explanation}"
        elif sim >= LOW_SIMILARITY:
            confidence = round(sim * 0.5, 3)
            verdict = VERDICT_UNVERIFIED
            explanation = f"[Low similarity – {sim:.2f}] Similar claim found but match is weak."
        else:
            confidence = 0.0
            verdict = VERDICT_UNVERIFIED
            explanation = "No sufficiently similar claim found in knowledge base."
            source = ""
            matched_claim = None

        logger.info(
            f"Claim '{claim.get('raw_claim', '')[:40]}' → "
            f"{verdict} (conf={confidence}, sim={sim:.3f})"
        )

        return {
            "verdict": verdict,
            "confidence": confidence,
            "explanation": explanation,
            "source": source,
            "matched_claim": matched_claim,
            "similarity_score": round(float(sim), 4),
        }

    def aggregate(self, verdicts: List[Any]) -> Tuple[str, float]:
        """
        Compute overall verdict from a list of per-claim verdicts.

        Strategy: majority vote weighted by confidence.
        """
        if not verdicts:
            return VERDICT_UNVERIFIED, 0.0

        vote_weights: Dict[str, float] = {}
        for v in verdicts:
            label = v.verdict if hasattr(v, "verdict") else v.get("verdict", VERDICT_UNVERIFIED)
            conf = v.confidence if hasattr(v, "confidence") else v.get("confidence", 0.0)
            vote_weights[label] = vote_weights.get(label, 0.0) + conf

        overall_verdict = max(vote_weights, key=vote_weights.get)
        total_weight = sum(vote_weights.values())
        overall_confidence = vote_weights[overall_verdict] / total_weight if total_weight > 0 else 0.0

        return overall_verdict, round(overall_confidence, 3)

    @staticmethod
    def _map_label(label: str) -> str:
        """Normalize label strings from the database."""
        label = label.upper().strip()
        if label in ("TRUE", "CORRECT", "VERIFIED", "FACT"):
            return VERDICT_TRUE
        if label in ("FALSE", "INCORRECT", "DEBUNKED", "FAKE", "MYTH"):
            return VERDICT_FALSE
        if label in ("MISLEADING", "PARTIALLY TRUE", "PARTLY TRUE", "MIXED"):
            return VERDICT_MISLEADING
        return VERDICT_UNVERIFIED
