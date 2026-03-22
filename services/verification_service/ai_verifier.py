"""
FaktCheckr – Groq AI Verifier (v4)
====================================
Uses Groq's free API with Llama 3.3 70B — a full world-knowledge model
that can fact-check history, science, health, politics and more.

Unlike BART-MNLI (NLI pattern matcher), Llama 3.3 actually KNOWS facts:
  - "Japan was in the Allied forces during WW2" → FALSE (Japan was Axis)
  - "Germany won WW2" → FALSE (Germany surrendered May 8, 1945)
  - "COVID vaccines cause autism" → FALSE (no scientific evidence)
  - "us iran war is over" → UNVERIFIED (recent news, knowledge cutoff)

Free tier limits (as of 2025):
  14,400 requests/day  |  30 requests/minute  |  No credit card needed

Get a free API key: https://console.groq.com → API Keys → Create
Add to secrets/.env:  GROQ_API_KEY=gsk_...
"""

import os
import re
import time
import logging
import asyncio
from pathlib import Path
from dotenv import load_dotenv

# ── Load secrets ──────────────────────────────────────────
_secrets = Path("/secrets/.env")
if _secrets.exists():
    load_dotenv(_secrets)
else:
    load_dotenv(Path(__file__).parent.parent.parent / "secrets" / ".env")

logger = logging.getLogger("verification-service.ai_verifier")

# ── Config ────────────────────────────────────────────────
GROQ_MODEL      = "llama-3.3-70b-versatile"
GROQ_API_URL    = "https://api.groq.com/openai/v1/chat/completions"
REQUEST_TIMEOUT = 30     # seconds — Groq responds in ~1-2s normally
MAX_RETRIES     = 3      # retries on 429 rate limit
RETRY_WAIT_SECS = 62     # Groq rate limit window is 60s

SYSTEM_PROMPT = """You are a professional fact-checker with expert knowledge of world history, science, politics, health, and current events.

When given a claim, respond in this EXACT format with no other text:
VERDICT: <TRUE|FALSE|MISLEADING|UNVERIFIED>
CONFIDENCE: <decimal between 0.0 and 1.0>
EXPLANATION: <one clear sentence explaining why, citing key facts>

Rules:
- TRUE: claim is factually accurate and well-established
- FALSE: claim is factually wrong (e.g. Japan was Axis not Allied in WW2)
- MISLEADING: claim has partial truth but misleads through omission or framing
- UNVERIFIED: you genuinely cannot determine truth (e.g. very recent breaking news)
- Be confident on clear historical/scientific facts — do not say UNVERIFIED for things you know
- CONFIDENCE should reflect certainty: 0.95+ for established facts, lower for nuanced claims"""


# ── Response parser ───────────────────────────────────────

def _parse_groq_response(text: str) -> dict:
    """Parse structured Groq/Llama response into verdict dict."""
    text = text.strip()

    verdict_match = re.search(
        r"VERDICT\s*:\s*(TRUE|FALSE|MISLEADING|UNVERIFIED)", text, re.IGNORECASE
    )
    verdict = verdict_match.group(1).upper() if verdict_match else "UNVERIFIED"

    conf_match = re.search(r"CONFIDENCE\s*:\s*([0-9]*\.?[0-9]+)", text, re.IGNORECASE)
    try:
        confidence = float(conf_match.group(1)) if conf_match else 0.5
        confidence = max(0.0, min(1.0, confidence))
    except (ValueError, AttributeError):
        confidence = 0.5

    exp_match = re.search(
        r"EXPLANATION\s*:\s*(.+?)(?:\n|$)", text, re.IGNORECASE | re.DOTALL
    )
    explanation = exp_match.group(1).strip() if exp_match else text[:200]

    return {
        "verdict":     verdict,
        "confidence":  round(confidence, 3),
        "explanation": explanation[:400],
        "sources":     [f"Groq ({GROQ_MODEL})"],
        "hf_error":    None,
    }


def _error_response(detail: str) -> dict:
    return {
        "verdict":     "UNVERIFIED",
        "confidence":  0.0,
        "explanation": f"AI verification error: {detail}",
        "sources":     [],
        "hf_error":    detail,
    }


def _disabled_response() -> dict:
    return {
        "verdict":     "UNVERIFIED",
        "confidence":  0.0,
        "explanation": (
            "AI fallback is not configured. "
            "Set GROQ_API_KEY in /secrets/.env to enable Groq/Llama verification. "
            "Get a free key at https://console.groq.com (no credit card needed)."
        ),
        "sources":  [],
        "hf_error": "GROQ_API_KEY not configured",
    }


# ── Synchronous API call (runs in thread executor) ────────

def _call_groq_sync(claim: str, api_key: str) -> dict:
    """
    POST to Groq API with automatic retry on rate limits.
    Runs inside asyncio.run_in_executor() — never blocks the event loop.
    """
    import requests

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
    }
    payload = {
        "model":    GROQ_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": f"Fact-check this claim: {claim[:500]}"},
        ],
        "temperature": 0.1,
        "max_tokens":  200,
    }

    for attempt in range(1, MAX_RETRIES + 2):
        try:
            resp = requests.post(
                GROQ_API_URL,
                headers=headers,
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.exceptions.Timeout:
            return _error_response(
                f"Groq request timed out after {REQUEST_TIMEOUT}s"
            )
        except requests.exceptions.ConnectionError as exc:
            return _error_response(f"Groq unreachable: {exc}")

        # ── 200 OK ────────────────────────────────────────
        if resp.status_code == 200:
            try:
                text = resp.json()["choices"][0]["message"]["content"]
                return _parse_groq_response(text)
            except (KeyError, IndexError) as exc:
                return _error_response(f"Groq response parse error: {exc}")

        # ── 429 Rate limited ──────────────────────────────
        if resp.status_code == 429:
            if attempt > MAX_RETRIES:
                return _error_response(
                    f"Groq rate limit hit after {MAX_RETRIES} retries. "
                    "Wait a minute and retry."
                )
            retry_after = int(resp.headers.get("retry-after", RETRY_WAIT_SECS))
            wait = min(retry_after, RETRY_WAIT_SECS)
            logger.warning(
                f"Groq 429 rate limited. "
                f"Waiting {wait}s (attempt {attempt}/{MAX_RETRIES + 1})…"
            )
            time.sleep(wait)
            continue

        # ── 401 / 403 Auth ────────────────────────────────
        if resp.status_code in (401, 403):
            return _error_response(
                f"Groq auth failed (HTTP {resp.status_code}). "
                "Check GROQ_API_KEY in /secrets/.env. "
                "Get a free key at https://console.groq.com"
            )

        # ── Any other HTTP error ──────────────────────────
        return _error_response(
            f"Groq API HTTP {resp.status_code}: {resp.text[:200]}"
        )

    return _error_response("Groq: exhausted all retries")


# ── Public class (same interface — main.py unchanged) ─────

class GeminiVerifier:
    """
    Groq/Llama-backed verifier.
    Class name kept as GeminiVerifier so main.py needs zero changes.
    """

    def __init__(self):
        self._api_key = os.getenv("GROQ_API_KEY", "").strip()
        self._enabled = False

        _placeholder = (
            not self._api_key
            or self._api_key.upper().startswith("REPLACE_")
            or self._api_key in ("your_groq_api_key_here",)
        )

        if _placeholder:
            logger.warning(
                "Groq verifier disabled – GROQ_API_KEY not set in /secrets/.env. "
                "Get a free key at https://console.groq.com"
            )
            return

        self._enabled = True
        logger.info(
            f"Groq verifier ready ✅  model={GROQ_MODEL}  "
            f"timeout={REQUEST_TIMEOUT}s  max_retries={MAX_RETRIES}"
        )

    def is_enabled(self) -> bool:
        return self._enabled

    async def verify(self, claim: str) -> dict:
        """Verify claim via Groq Llama 3.3. Runs sync HTTP call in thread executor."""
        if not self._enabled:
            return _disabled_response()

        try:
            loop   = asyncio.get_event_loop()
            result = await asyncio.wait_for(
                loop.run_in_executor(
                    None, _call_groq_sync, claim, self._api_key
                ),
                timeout=REQUEST_TIMEOUT * (MAX_RETRIES + 1) + RETRY_WAIT_SECS * MAX_RETRIES,
            )
            if result.get("hf_error"):
                logger.error(
                    f"Groq failed for '{claim[:50]}': {result['hf_error']}"
                )
            else:
                logger.info(
                    f"Groq verdict for '{claim[:50]}': "
                    f"{result['verdict']} (conf={result['confidence']})"
                )
            return result

        except asyncio.TimeoutError:
            msg = f"Groq outer timeout for: '{claim[:50]}'"
            logger.error(msg)
            return _error_response(msg)
        except Exception as exc:
            logger.error(f"Groq unexpected error: {exc}")
            return _error_response(str(exc)[:300])
