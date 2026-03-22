"""
FaktCheckr – Shared Configuration
Loads environment variables from /secrets/.env
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load secrets from /secrets/.env (Docker mount) or local fallback
_secrets_path = Path("/secrets/.env")
_local_path = Path(__file__).parent.parent / "secrets" / ".env"

if _secrets_path.exists():
    load_dotenv(_secrets_path)
elif _local_path.exists():
    load_dotenv(_local_path)
else:
    load_dotenv()  # fallback to system env


class Settings:
    # Telegram
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")

    # Email
    EMAIL_USERNAME: str = os.getenv("EMAIL_USERNAME", "")
    EMAIL_PASSWORD: str = os.getenv("EMAIL_PASSWORD", "")
    EMAIL_FROM: str = os.getenv("EMAIL_FROM", "")
    EMAIL_TO: str = os.getenv("EMAIL_TO", "")
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))

    # Redis
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_PASSWORD: str = os.getenv("REDIS_PASSWORD", "")

    # API
    API_SECRET_KEY: str = os.getenv("API_SECRET_KEY", "dev-secret")
    API_RATE_LIMIT: int = int(os.getenv("API_RATE_LIMIT", "100"))

    # Service URLs
    CLAIM_SERVICE_URL: str = os.getenv("CLAIM_SERVICE_URL", "http://localhost:8001")
    RETRIEVAL_SERVICE_URL: str = os.getenv("RETRIEVAL_SERVICE_URL", "http://localhost:8002")
    VERIFICATION_SERVICE_URL: str = os.getenv("VERIFICATION_SERVICE_URL", "http://localhost:8003")
    NOTIFICATION_SERVICE_URL: str = os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8004")

    # Logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")

    # Feature Flags
    ENABLE_TELEGRAM: bool = os.getenv("ENABLE_TELEGRAM", "false").lower() == "true"
    ENABLE_EMAIL: bool = os.getenv("ENABLE_EMAIL", "false").lower() == "true"
    ENABLE_REDIS_CACHE: bool = os.getenv("ENABLE_REDIS_CACHE", "false").lower() == "true"


settings = Settings()
