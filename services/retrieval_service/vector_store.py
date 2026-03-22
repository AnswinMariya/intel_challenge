"""
FaktCheckr – Vector Store
FAISS-based vector similarity search with TF-IDF embeddings.
Falls back to cosine similarity on TF-IDF if FAISS unavailable.
"""

import json
import logging
import os
import re
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("retrieval-service.vector_store")

# ── Data path ─────────────────────────────────────────────
DATA_PATH = Path(os.getenv("DATA_PATH", "/data/sample_claims.json"))
if not DATA_PATH.exists():
    # Fallback for local dev
    DATA_PATH = Path(__file__).parent.parent.parent / "data" / "sample_claims.json"


# ── Lightweight TF-IDF embedder (no ML deps required) ─────
class TFIDFEmbedder:
    """
    Minimal TF-IDF vectorizer that works without scikit-learn.
    Sufficient for a fact-checking MVP with a small corpus.

    TODO (Tier 1 upgrade): Replace with sentence-transformers for better recall
    TODO (Tier 3): Multilingual embeddings (LaBSE, mUSE)
    """

    def __init__(self):
        self.vocab: Dict[str, int] = {}
        self.idf: Dict[str, float] = {}
        self._fitted = False

    def _tokenize(self, text: str) -> List[str]:
        text = text.lower()
        text = re.sub(r"[^\w\s\u0900-\u097F]", " ", text)
        return [t for t in text.split() if len(t) > 1]

    def fit(self, documents: List[str]) -> None:
        n = len(documents)
        df: Dict[str, int] = {}
        all_tokens = []

        for doc in documents:
            tokens = set(self._tokenize(doc))
            for t in tokens:
                df[t] = df.get(t, 0) + 1
            all_tokens.extend(tokens)

        # Build vocab
        unique_tokens = sorted(set(all_tokens))
        self.vocab = {t: i for i, t in enumerate(unique_tokens)}

        # Compute IDF
        for term, freq in df.items():
            self.idf[term] = math.log((n + 1) / (freq + 1)) + 1.0

        self._fitted = True
        logger.info(f"TF-IDF fitted on {n} docs, vocab size={len(self.vocab)}")

    def transform(self, text: str) -> List[float]:
        if not self._fitted:
            raise RuntimeError("Embedder not fitted yet")

        tokens = self._tokenize(text)
        tf: Dict[str, float] = {}
        for t in tokens:
            tf[t] = tf.get(t, 0) + 1
        total = len(tokens) or 1

        vec = [0.0] * len(self.vocab)
        for term, count in tf.items():
            if term in self.vocab:
                idx = self.vocab[term]
                idf = self.idf.get(term, 1.0)
                vec[idx] = (count / total) * idf

        # L2 normalize
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]


def _cosine(a: List[float], b: List[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


# ── Try to import FAISS ────────────────────────────────────
try:
    import faiss
    import numpy as np
    FAISS_AVAILABLE = True
    logger.info("FAISS available – using FAISS index")
except ImportError:
    FAISS_AVAILABLE = False
    logger.info("FAISS not available – using pure-Python cosine similarity")


class VectorStore:
    """
    Manages a searchable index of fact-checked claims.

    Startup: loads sample_claims.json and indexes all claims.
    Search: finds nearest neighbours by TF-IDF cosine similarity.
    """

    def __init__(self):
        self.embedder = TFIDFEmbedder()
        self.claims: List[Dict[str, Any]] = []
        self.embeddings: List[List[float]] = []
        self._faiss_index = None

        self._load_and_index()

    def _load_and_index(self) -> None:
        if not DATA_PATH.exists():
            logger.warning(f"Data file not found: {DATA_PATH}. Starting with empty index.")
            return

        with open(DATA_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        logger.info(f"Loaded {len(data)} claims from {DATA_PATH}")

        # Fit embedder on all claim texts
        texts = [c.get("normalized", c["claim"]) for c in data]
        self.embedder.fit(texts)

        # Index each claim
        for item in data:
            text = item.get("normalized", item["claim"])
            embedding = self.embedder.transform(text)
            self.claims.append(item)
            self.embeddings.append(embedding)

        # Build FAISS index if available
        if FAISS_AVAILABLE and self.embeddings:
            dim = len(self.embeddings[0])
            matrix = np.array(self.embeddings, dtype="float32")
            self._faiss_index = faiss.IndexFlatIP(dim)  # Inner Product = cosine (normalized)
            self._faiss_index.add(matrix)
            logger.info(f"FAISS index built: {self._faiss_index.ntotal} vectors, dim={dim}")

    def search(
        self, query: str, top_k: int = 3, threshold: float = 0.2
    ) -> List[Dict[str, Any]]:
        if not self.claims:
            return []

        q_vec = self.embedder.transform(query)

        if FAISS_AVAILABLE and self._faiss_index is not None:
            results = self._faiss_search(q_vec, top_k, threshold)
        else:
            results = self._python_search(q_vec, top_k, threshold)

        return results

    def _faiss_search(
        self, q_vec: List[float], top_k: int, threshold: float
    ) -> List[Dict[str, Any]]:
        import numpy as np
        q = np.array([q_vec], dtype="float32")
        scores, indices = self._faiss_index.search(q, min(top_k, len(self.claims)))
        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1 or score < threshold:
                continue
            claim = self.claims[idx].copy()
            claim["similarity"] = float(score)
            results.append(claim)
        return results

    def _python_search(
        self, q_vec: List[float], top_k: int, threshold: float
    ) -> List[Dict[str, Any]]:
        scored = []
        for i, emb in enumerate(self.embeddings):
            sim = _cosine(q_vec, emb)
            if sim >= threshold:
                scored.append((sim, i))

        scored.sort(key=lambda x: -x[0])
        results = []
        for sim, idx in scored[:top_k]:
            claim = self.claims[idx].copy()
            claim["similarity"] = round(sim, 4)
            results.append(claim)
        return results

    def add(
        self,
        claim_id: str,
        claim: str,
        normalized: str,
        metadata: Dict[str, Any],
    ) -> None:
        """Add a new claim to the index at runtime."""
        entry = {
            "id": claim_id,
            "claim": claim,
            "normalized": normalized,
            **metadata,
        }
        self.claims.append(entry)
        # Re-fit isn't ideal but works for small collections
        all_texts = [c.get("normalized", c["claim"]) for c in self.claims]
        self.embedder.fit(all_texts)
        self.embeddings = [self.embedder.transform(t) for t in all_texts]

        if FAISS_AVAILABLE:
            import numpy as np
            dim = len(self.embeddings[0])
            matrix = np.array(self.embeddings, dtype="float32")
            self._faiss_index = faiss.IndexFlatIP(dim)
            self._faiss_index.add(matrix)

        logger.info(f"Indexed new claim: {claim_id}")

    def size(self) -> int:
        return len(self.claims)

    def list_claims(self) -> List[Dict]:
        return [{"id": c.get("id"), "claim": c["claim"], "label": c.get("label")} for c in self.claims]
