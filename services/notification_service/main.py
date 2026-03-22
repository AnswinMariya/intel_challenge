"""
FaktCheckr – Notification Service (Port 8004)
Sends verified claim alerts via Telegram and Email.
"""

import uuid
import time
import logging
import os
from typing import List, Optional, Any, Dict
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from telegram_notifier import TelegramNotifier
from email_notifier import EmailNotifier

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s – %(message)s")
logger = logging.getLogger("notification-service")

app = FastAPI(
    title="FaktCheckr – Notification Service",
    description="Sends fact-check alerts via Telegram and Email",
    version="1.0.0",
)

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

telegram = TelegramNotifier()
emailer = EmailNotifier()

_metrics = {
    "total_notifications": 0,
    "telegram_sent": 0,
    "telegram_failed": 0,
    "email_sent": 0,
    "email_failed": 0,
}

# ── Verdict emoji map ──────────────────────────────────────
VERDICT_EMOJI = {
    "TRUE": "✅",
    "FALSE": "❌",
    "MISLEADING": "⚠️",
    "UNVERIFIED": "🔍",
}


# ── Schemas ────────────────────────────────────────────────
class VerdictItem(BaseModel):
    claim_id: str
    raw_claim: str
    verdict: str
    confidence: float
    explanation: str
    source: str
    matched_claim: Optional[str] = None
    similarity_score: float
    language_detected: Optional[str] = "en"
    # Fields added in v2 AI upgrade – optional so old payloads still work
    enhanced_sources: List[str] = []
    factcheck_url: Optional[str] = None
    normalized_claim: Optional[str] = None  # present in v2 payloads


class NotifyRequest(BaseModel):
    verdicts: List[VerdictItem]
    request_id: Optional[str] = None


class NotifyResponse(BaseModel):
    request_id: str
    telegram_sent: bool
    email_sent: bool
    channels_attempted: List[str]
    processing_time_ms: float


# ── Routes ─────────────────────────────────────────────────
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "notification-service",
        "telegram_enabled": telegram.is_enabled(),
        "email_enabled": emailer.is_enabled(),
    }


@app.get("/metrics")
def metrics():
    return {"service": "notification-service", **_metrics}


@app.post("/notify", response_model=NotifyResponse)
async def notify(payload: NotifyRequest):
    start = time.time()
    _metrics["total_notifications"] += 1
    request_id = payload.request_id or str(uuid.uuid4())

    logger.info(f"[{request_id}] Sending notifications for {len(payload.verdicts)} verdicts")

    telegram_sent = False
    email_sent = False
    channels = []

    # ── Format message ─────────────────────────────────────
    message = _format_message(payload.verdicts, request_id)

    # ── Telegram ───────────────────────────────────────────
    if telegram.is_enabled():
        channels.append("telegram")
        success = await telegram.send(message)
        telegram_sent = success
        if success:
            _metrics["telegram_sent"] += 1
            logger.info(f"[{request_id}] Telegram notification sent")
        else:
            _metrics["telegram_failed"] += 1
            logger.warning(f"[{request_id}] Telegram notification failed")

    # ── Email ──────────────────────────────────────────────
    if emailer.is_enabled():
        channels.append("email")
        subject = _format_email_subject(payload.verdicts)
        success = emailer.send(subject=subject, body=message)
        email_sent = success
        if success:
            _metrics["email_sent"] += 1
        else:
            _metrics["email_failed"] += 1

    elapsed = (time.time() - start) * 1000

    return NotifyResponse(
        request_id=request_id,
        telegram_sent=telegram_sent,
        email_sent=email_sent,
        channels_attempted=channels,
        processing_time_ms=round(elapsed, 2),
    )


@app.post("/test/telegram")
async def test_telegram():
    """Send a test Telegram message."""
    if not telegram.is_enabled():
        raise HTTPException(status_code=400, detail="Telegram not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in /secrets/.env")
    
    msg = (
        "🤖 *FaktCheckr – Test Message*\n\n"
        "✅ Telegram integration is working correctly!\n\n"
        "_This is an automated test from FaktCheckr._"
    )
    success = await telegram.send(msg)
    return {"success": success, "message": "Test message sent" if success else "Failed to send"}


# ── Formatters ─────────────────────────────────────────────
def _format_message(verdicts: List[VerdictItem], request_id: str) -> str:
    lines = [
        "🔎 *FaktCheckr – Fact-Check Report*",
        f"📋 Request ID: `{request_id[:8]}...`",
        f"📊 Claims analysed: {len(verdicts)}",
        "─" * 30,
    ]

    for i, v in enumerate(verdicts, 1):
        emoji = VERDICT_EMOJI.get(v.verdict, "🔍")
        conf_pct = int(v.confidence * 100)
        lines += [
            f"\n*Claim {i}:*",
            f"📝 _{v.raw_claim[:120]}_",
            f"{emoji} *Verdict: {v.verdict}* ({conf_pct}% confidence)",
            f"💡 {v.explanation[:200]}",
        ]
        if v.source:
            lines.append(f"📚 Source: {v.source[:100]}")
        if v.matched_claim and v.matched_claim != v.raw_claim:
            lines.append(f"🔗 Matched: _{v.matched_claim[:80]}_")
        # v2: show AI/FactCheck attribution
        if v.enhanced_sources:
            lines.append(f"🤖 Verified by: {', '.join(v.enhanced_sources)}")
        if v.factcheck_url:
            lines.append(f"🌐 [FactCheck.org article]({v.factcheck_url})")

    lines += [
        "\n─" * 30,
        "_Powered by FaktCheckr | Automated Fact-Checking_",
    ]
    return "\n".join(lines)


def _format_email_subject(verdicts: List[VerdictItem]) -> str:
    if not verdicts:
        return "FaktCheckr – No claims found"
    top = verdicts[0]
    emoji = VERDICT_EMOJI.get(top.verdict, "🔍")
    return f"{emoji} FaktCheckr: {top.verdict} – {top.raw_claim[:50]}..."
