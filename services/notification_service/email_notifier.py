"""
FaktCheckr – Email Notifier
Sends fact-check alerts via SMTP (Gmail, etc.)

TODO (Tier 2): Implement async email sending with aiosmtplib
"""

import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path
from dotenv import load_dotenv

_secrets = Path("/secrets/.env")
if _secrets.exists():
    load_dotenv(_secrets)
else:
    load_dotenv(Path(__file__).parent.parent.parent / "secrets" / ".env")

logger = logging.getLogger("notification-service.email")


class EmailNotifier:
    """
    Sends email alerts using SMTP.

    Configuration (in /secrets/.env):
        EMAIL_USERNAME=your@gmail.com
        EMAIL_PASSWORD=your_app_password
        EMAIL_FROM=your@gmail.com
        EMAIL_TO=recipient@example.com
        SMTP_HOST=smtp.gmail.com
        SMTP_PORT=587

    For Gmail: use App Passwords (not your main password)
    https://support.google.com/accounts/answer/185833
    """

    def __init__(self):
        self.username = os.getenv("EMAIL_USERNAME", "")
        self.password = os.getenv("EMAIL_PASSWORD", "")
        self.from_addr = os.getenv("EMAIL_FROM", self.username)
        self.to_addr = os.getenv("EMAIL_TO", "")
        self.smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))

        self._enabled = bool(
            self.username and self.password and self.to_addr
            and os.getenv("ENABLE_EMAIL", "false").lower() == "true"
        )

        if self._enabled:
            logger.info("EmailNotifier ready ✅")
        else:
            logger.info("EmailNotifier disabled – set EMAIL_* vars and ENABLE_EMAIL=true")

    def is_enabled(self) -> bool:
        return self._enabled

    def send(self, subject: str, body: str) -> bool:
        """
        Send an email.

        Args:
            subject: Email subject line
            body: Plain text body

        Returns:
            True on success
        """
        if not self._enabled:
            logger.debug("Email disabled, skipping")
            return False

        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = self.from_addr
            msg["To"] = self.to_addr

            # Plain text part
            msg.attach(MIMEText(body, "plain"))

            # HTML part (simple formatting)
            html_body = self._to_html(body)
            msg.attach(MIMEText(html_body, "html"))

            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                server.ehlo()
                server.starttls()
                server.login(self.username, self.password)
                server.sendmail(self.from_addr, self.to_addr, msg.as_string())

            logger.info(f"Email sent to {self.to_addr}")
            return True

        except smtplib.SMTPAuthenticationError:
            logger.error("Email authentication failed – check EMAIL_USERNAME / EMAIL_PASSWORD")
            return False
        except Exception as e:
            logger.error(f"Email send failed: {e}")
            return False

    def _to_html(self, text: str) -> str:
        """Convert plain text to simple HTML."""
        lines = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = lines.replace("\n", "<br>")
        return f"""
        <html><body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">🔎 FaktCheckr Report</h2>
        <div style="background: #f8f9fa; padding: 15px; border-radius: 8px; border-left: 4px solid #3498db;">
        {lines}
        </div>
        <p style="color: #7f8c8d; font-size: 12px; margin-top: 20px;">
        Powered by FaktCheckr – Automated Fact-Checking
        </p>
        </body></html>
        """
