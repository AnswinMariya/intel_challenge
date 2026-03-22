"""
FaktCheckr – FactCheck.org Scraper
=====================================
Searches FactCheck.org for a claim and extracts:
  - article title
  - summary / snippet
  - verdict (if detectable in the text)
  - article URL

Uses requests + BeautifulSoup with a realistic User-Agent.
All network calls have timeouts and full error handling.

Usage (internal – called by main.py):
    scraper = FactCheckScraper()
    result = await scraper.search("COVID vaccine causes autism")
    # {
    #   "found": True,
    #   "verdict": "FALSE",
    #   "confidence": 0.72,
    #   "title": "No, COVID Vaccines Don't Cause Autism",
    #   "summary": "...",
    #   "url": "https://www.factcheck.org/...",
    #   "sources": ["FactCheck.org"]
    # }
"""

import asyncio
import logging
import re
from typing import Optional
from urllib.parse import quote_plus

logger = logging.getLogger("verification-service.factcheck_scraper")

# ── Constants ────────────────────────────────────────────
FACTCHECK_SEARCH_URL = "https://www.factcheck.org/?s={query}"
REQUEST_TIMEOUT = 12          # seconds for HTTP request
MAX_RESULT_CHARS = 400        # max chars to keep from snippet
USER_AGENT = (
    "Mozilla/5.0 (compatible; FaktCheckr/1.0; "
    "+https://github.com/yourname/faktcheckr)"
)

# Keywords that signal a FALSE verdict in article text
FALSE_SIGNALS = [
    "false", "fake", "misleading", "debunked", "wrong", "incorrect",
    "no evidence", "not true", "not accurate", "fabricated", "hoax",
    "misinformation", "disinformation", "baseless", "unsupported",
]
# Keywords that signal a TRUE verdict
TRUE_SIGNALS = [
    "true", "accurate", "correct", "confirmed", "verified",
    "factual", "real", "legitimate",
]
# Keywords that signal MISLEADING
MISLEADING_SIGNALS = [
    "misleading", "missing context", "half true", "partially",
    "exaggerated", "out of context", "spin",
]


def _infer_verdict_from_text(text: str) -> tuple[str, float]:
    """
    Heuristically infer a verdict and confidence from article text/title.
    Returns (verdict, confidence).
    """
    text_lower = text.lower()

    # Score each category
    false_score = sum(1 for kw in FALSE_SIGNALS if kw in text_lower)
    true_score = sum(1 for kw in TRUE_SIGNALS if kw in text_lower)
    mislead_score = sum(1 for kw in MISLEADING_SIGNALS if kw in text_lower)

    total = false_score + true_score + mislead_score
    if total == 0:
        return "UNVERIFIED", 0.4

    # Pick strongest signal; confidence scales with signal dominance
    best = max(
        [("FALSE", false_score), ("TRUE", true_score), ("MISLEADING", mislead_score)],
        key=lambda x: x[1],
    )
    verdict = best[0]
    confidence = round(min(0.4 + (best[1] / total) * 0.45, 0.85), 3)

    return verdict, confidence


def _clean_text(text: str) -> str:
    """Strip excess whitespace and non-printable chars."""
    text = re.sub(r"\s+", " ", text)
    return text.strip()[:MAX_RESULT_CHARS]


def _scrape_factcheck(query: str) -> dict:
    """
    Synchronous scrape – runs inside thread executor.
    Returns parsed result dict.
    """
    try:
        import requests
        from bs4 import BeautifulSoup
    except ImportError as e:
        raise RuntimeError(
            f"Missing dependency: {e}. "
            "Add 'requests' and 'beautifulsoup4' to requirements.txt and rebuild."
        )

    url = FACTCHECK_SEARCH_URL.format(query=quote_plus(query[:200]))
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}

    try:
        resp = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
    except requests.exceptions.Timeout:
        raise TimeoutError(f"FactCheck.org request timed out ({REQUEST_TIMEOUT}s)")
    except requests.exceptions.ConnectionError as e:
        raise ConnectionError(f"FactCheck.org unreachable: {e}")
    except requests.exceptions.HTTPError as e:
        raise RuntimeError(f"FactCheck.org HTTP error: {e}")

    soup = BeautifulSoup(resp.text, "html.parser")

    # ── Parse search results ───────────────────────────────
    # FactCheck.org search results are in <article> or .search-results items
    articles = soup.select("article.type-post, .search-results article, .post")

    if not articles:
        # Fallback: grab any <h2><a> + <p> pairs from the page
        articles = soup.select("h2 a")

    if not articles:
        return _no_result_response(query)

    # Take the first (most relevant) result
    first = articles[0]

    # Extract title
    title_el = first.select_one("h2 a, h3 a, .entry-title a, a")
    title = _clean_text(title_el.get_text()) if title_el else "FactCheck.org result"
    article_url = title_el.get("href", url) if title_el else url

    # Extract summary/excerpt
    summary_el = first.select_one(".entry-summary, .excerpt, p")
    summary = _clean_text(summary_el.get_text()) if summary_el else ""

    # Combined text for verdict inference
    combined = f"{title} {summary}"
    verdict, confidence = _infer_verdict_from_text(combined)

    return {
        "found": True,
        "verdict": verdict,
        "confidence": confidence,
        "title": title[:200],
        "summary": summary[:300] or "See article for details.",
        "url": article_url,
        "sources": ["FactCheck.org"],
    }


def _no_result_response(query: str) -> dict:
    return {
        "found": False,
        "verdict": "UNVERIFIED",
        "confidence": 0.0,
        "title": "",
        "summary": f"No results found on FactCheck.org for: '{query[:80]}'",
        "url": FACTCHECK_SEARCH_URL.format(query=quote_plus(query[:80])),
        "sources": [],
    }


class FactCheckScraper:
    """
    Searches FactCheck.org and extracts verdict signals.

    The scrape runs in a thread executor so it doesn't block the
    async FastAPI event loop.
    """

    def __init__(self):
        # Detect if dependencies are available at import time (soft check)
        try:
            import requests  # noqa: F401
            import bs4  # noqa: F401
            self._deps_ok = True
            logger.info("FactCheckScraper ready ✅")
        except ImportError as e:
            self._deps_ok = False
            logger.warning(
                f"FactCheckScraper: missing dependency ({e}). "
                "Add 'requests' and 'beautifulsoup4' to requirements.txt."
            )

    def is_enabled(self) -> bool:
        return self._deps_ok

    async def search(self, claim: str) -> dict:
        """
        Search FactCheck.org for the claim.

        Args:
            claim: Raw claim text (English works best)

        Returns:
            Result dict with found, verdict, confidence, title, summary, url, sources
        """
        if not self._deps_ok:
            return {
                "found": False,
                "verdict": "UNVERIFIED",
                "confidence": 0.0,
                "title": "",
                "summary": "FactCheck.org scraper unavailable (missing deps).",
                "url": "",
                "sources": [],
            }

        # Use first 120 chars of claim as search query (enough context, avoids issues)
        query = claim[:120].strip()

        try:
            result = await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(
                    None,
                    _scrape_factcheck,
                    query,
                ),
                timeout=REQUEST_TIMEOUT + 3,  # slightly longer than inner timeout
            )
            if result["found"]:
                logger.info(
                    f"FactCheck.org: '{claim[:50]}' → "
                    f"{result['verdict']} ({result['confidence']}) | {result['title'][:60]}"
                )
            else:
                logger.info(f"FactCheck.org: no results for '{claim[:50]}'")
            return result

        except asyncio.TimeoutError:
            logger.warning(f"FactCheck.org scrape timed out for: '{claim[:50]}'")
            return self._timeout_response()
        except (TimeoutError, ConnectionError) as e:
            logger.warning(f"FactCheck.org network error: {e}")
            return self._error_response(str(e))
        except Exception as e:
            logger.error(f"FactCheck.org scrape failed: {e}")
            return self._error_response(str(e)[:100])

    @staticmethod
    def _timeout_response() -> dict:
        return {
            "found": False,
            "verdict": "UNVERIFIED",
            "confidence": 0.0,
            "title": "",
            "summary": "FactCheck.org search timed out.",
            "url": "",
            "sources": [],
        }

    @staticmethod
    def _error_response(detail: str) -> dict:
        return {
            "found": False,
            "verdict": "UNVERIFIED",
            "confidence": 0.0,
            "title": "",
            "summary": f"FactCheck.org search failed: {detail}",
            "url": "",
            "sources": [],
        }
