"""
FaktCheckr – Claim Normalizer
Cleans and normalizes claim text for consistent vector embedding.
"""

import re
import unicodedata
import logging
from typing import Optional

logger = logging.getLogger("claim-service.normalizer")

# Common stopwords (English + Hindi romanized)
STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "in", "on", "at", "to", "for", "of", "and", "or", "but", "not",
    "this", "that", "these", "those", "it", "its",
    # Hindi romanized common words
    "hai", "hain", "tha", "thi", "the", "se", "ke", "ki", "ka",
    "mein", "ko", "ne", "par", "aur", "nahi", "kya",
}

# Contraction map
CONTRACTIONS = {
    "can't": "cannot", "won't": "will not", "isn't": "is not",
    "aren't": "are not", "wasn't": "was not", "weren't": "were not",
    "don't": "do not", "doesn't": "does not", "didn't": "did not",
    "it's": "it is", "that's": "that is", "there's": "there is",
}


class ClaimNormalizer:
    """
    Normalizes claim text for retrieval matching.

    Pipeline:
    1. Unicode normalization
    2. Lowercase
    3. Expand contractions
    4. Remove special chars (keep alphanumeric + spaces)
    5. Remove stopwords
    6. Deduplicate tokens
    7. Truncate to max length

    TODO (Tier 2): Add transliteration (Hindi → Latin) for better matching
    TODO (Tier 3): Use multilingual sentence embeddings (LaBSE, mUSE)
    """

    MAX_TOKENS = 30  # max tokens in normalized form

    def __init__(self):
        logger.info("ClaimNormalizer initialized")

    def normalize(self, text: str, remove_stopwords: bool = True) -> str:
        """
        Normalize claim text for vector storage and retrieval.

        Args:
            text: Raw claim text
            remove_stopwords: Whether to strip stopwords (default True)

        Returns:
            Normalized string
        """
        if not text:
            return ""

        # Step 1: Unicode NFC normalization
        text = unicodedata.normalize("NFC", text)

        # Step 2: Lowercase
        text = text.lower()

        # Step 3: Expand contractions
        for contraction, expansion in CONTRACTIONS.items():
            text = text.replace(contraction, expansion)

        # Step 4: Remove URLs
        text = re.sub(r"https?://\S+|www\.\S+", "", text)

        # Step 5: Remove special chars, keep letters/digits/spaces
        # Also keep Devanagari characters for Hindi
        text = re.sub(r"[^\w\s\u0900-\u097F]", " ", text)

        # Step 6: Collapse whitespace
        text = re.sub(r"\s+", " ", text).strip()

        # Step 7: Tokenize
        tokens = text.split()

        # Step 8: Remove stopwords (optional)
        if remove_stopwords:
            tokens = [t for t in tokens if t not in STOPWORDS and len(t) > 1]

        # Step 9: Deduplicate while preserving order
        seen = set()
        unique_tokens = []
        for t in tokens:
            if t not in seen:
                seen.add(t)
                unique_tokens.append(t)

        # Step 10: Truncate
        tokens = unique_tokens[: self.MAX_TOKENS]

        normalized = " ".join(tokens)
        logger.debug(f"Normalized: '{text[:50]}' → '{normalized[:50]}'")
        return normalized

    def normalize_for_cache_key(self, text: str) -> str:
        """Create a compact cache key from text (more aggressive normalization)."""
        normalized = self.normalize(text, remove_stopwords=True)
        # Further compress: take first 10 tokens only
        tokens = normalized.split()[:10]
        return " ".join(tokens)
