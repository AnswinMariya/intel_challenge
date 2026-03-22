"""
FaktCheckr – Claim Extractor
Extracts factual claims from raw text using NLP + rule-based approach.
Supports vernacular and code-mixed text.
"""

import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger("claim-service.extractor")


# ── Language detection (lightweight) ──────────────────────
HINDI_PATTERN = re.compile(r"[\u0900-\u097F]")  # Devanagari block
URDU_PATTERN = re.compile(r"[\u0600-\u06FF]")   # Arabic/Urdu block


def detect_language(text: str) -> str:
    if HINDI_PATTERN.search(text):
        return "hi"
    if URDU_PATTERN.search(text):
        return "ur"
    return "en"


# ── Claim indicator patterns ───────────────────────────────
CLAIM_INDICATORS = [
    # English claim markers
    r"\b(is|are|was|were|has|have|had|can|could|will|would|does|did)\b",
    r"\b(causes?|leads? to|results? in|linked to|associated with)\b",
    r"\b(proved?|proven|confirmed|debunked|false|true|fact|myth)\b",
    r"\b(never|always|every|all|none|no one|everyone)\b",
    r"\b(according to|studies show|research (shows|found|confirms))\b",
    r"\b(\d+%|\d+ percent)\b",  # statistics
]

# Sentence boundary splitter
SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+")

# Minimum claim length (chars)
MIN_CLAIM_LEN = 15

# Filler phrases to skip (not real claims)
SKIP_PHRASES = [
    r"^(hi|hello|hey|ok|okay|thanks|thank you|please|dear|namaste)[\s,!]*$",
    r"^(what|who|when|where|why|how)\b.*\?$",  # pure questions
]


class ClaimExtractor:
    """
    Extracts factual claim candidates from text.

    Strategy:
    1. Split into sentences
    2. Filter by claim indicators
    3. Return candidates with confidence scores

    TODO (Tier 2): Integrate spaCy NER for better entity-aware extraction
    TODO (Tier 3): Neural claim boundary detection model
    """

    def __init__(self):
        self._indicator_re = re.compile(
            "|".join(CLAIM_INDICATORS), re.IGNORECASE
        )
        self._skip_re = [re.compile(p, re.IGNORECASE) for p in SKIP_PHRASES]
        logger.info("ClaimExtractor initialized (rule-based mode)")

    def extract(self, text: str) -> List[Dict[str, Any]]:
        """
        Extract claims from raw text.

        Args:
            text: Raw input text (can be multilingual/code-mixed)

        Returns:
            List of dicts with keys: text, language, confidence
        """
        if not text or not text.strip():
            return []

        lang = detect_language(text)
        sentences = self._split_sentences(text)
        claims = []

        for sent in sentences:
            sent = sent.strip()
            if len(sent) < MIN_CLAIM_LEN:
                continue
            if self._should_skip(sent):
                continue

            confidence = self._score_claim(sent)
            if confidence > 0.3:
                claims.append({
                    "text": sent,
                    "language": lang,
                    "confidence": round(confidence, 2),
                })

        # If no claims found, treat entire text as one claim (fallback)
        if not claims and len(text.strip()) >= MIN_CLAIM_LEN:
            claims.append({
                "text": text.strip(),
                "language": lang,
                "confidence": 0.5,
            })

        logger.debug(f"Extracted {len(claims)} claims from text")
        return claims

    def _split_sentences(self, text: str) -> List[str]:
        """Split text into sentences using punctuation boundaries."""
        # Handle Hindi danda (।) and common punctuation
        parts = re.split(r"(?<=[.!?।\n])\s*", text)
        return [p.strip() for p in parts if p.strip()]

    def _should_skip(self, sentence: str) -> bool:
        """Return True if sentence is not a factual claim candidate."""
        for pattern in self._skip_re:
            if pattern.match(sentence):
                return True
        return False

    def _score_claim(self, sentence: str) -> float:
        """
        Score how likely a sentence is a factual claim (0–1).
        Higher = more likely to be a verifiable claim.
        """
        score = 0.4  # base score

        # Boost for claim indicators
        matches = self._indicator_re.findall(sentence)
        score += min(len(matches) * 0.1, 0.4)

        # Boost for proper nouns (capitalized words mid-sentence)
        words = sentence.split()
        if len(words) > 2:
            caps = sum(1 for w in words[1:] if w and w[0].isupper())
            score += min(caps * 0.05, 0.15)

        # Boost for numbers/statistics
        if re.search(r"\d", sentence):
            score += 0.1

        # Slight penalty for very long sentences (less claim-like)
        if len(sentence) > 200:
            score -= 0.1

        return min(score, 1.0)
