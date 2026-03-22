"""
FaktCheckr – Telegram Notifier
Sends fact-check verdicts to a configured Telegram chat.
"""

import os
import logging
from pathlib import Path
from dotenv import load_dotenv

# Load secrets
_secrets = Path("/secrets/.env")
if _secrets.exists():
    load_dotenv(_secrets)
else:
    load_dotenv(Path(__file__).parent.parent.parent / "secrets" / ".env")

import httpx

logger = logging.getLogger("notification-service.telegram")

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


class TelegramNotifier:
    """
    Sends messages to a Telegram chat via Bot API.

    Setup:
    1. Create a bot via @BotFather on Telegram
    2. Get the bot token
    3. Start a chat with the bot / add to group
    4. Get the chat ID
    5. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in /secrets/.env
    """

    def __init__(self):
        self.token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
        self._enabled = bool(self.token and self.chat_id and
                             not self.token.startswith("REPLACE_"))

        if self._enabled:
            logger.info("TelegramNotifier ready ✅")
        else:
            logger.info("TelegramNotifier disabled – set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID")

    def is_enabled(self) -> bool:
        return self._enabled

    async def send(self, message: str) -> bool:
        """
        Send a message to the configured Telegram chat.

        Args:
            message: Markdown-formatted message string

        Returns:
            True on success, False on failure
        """
        if not self._enabled:
            logger.debug("Telegram disabled, skipping send")
            return False

        url = TELEGRAM_API.format(token=self.token)
        payload = {
            "chat_id": self.chat_id,
            "text": message,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True,
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    logger.info("Telegram message sent successfully")
                    return True
                else:
                    logger.error(f"Telegram API error {resp.status_code}: {resp.text[:200]}")
                    return False
        except httpx.TimeoutException:
            logger.error("Telegram request timed out")
            return False
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")
            return False

    async def send_simple(self, text: str) -> bool:
        """Send plain text without Markdown."""
        if not self._enabled:
            return False
        url = TELEGRAM_API.format(token=self.token)
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json={
                    "chat_id": self.chat_id,
                    "text": text,
                })
                return resp.status_code == 200
        except Exception as e:
            logger.error(f"Telegram simple send failed: {e}")
            return False
