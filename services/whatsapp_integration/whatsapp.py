"""
FaktCheckr – WhatsApp Integration Module (Tier 3 Placeholder)

TODO: Receive claims via WhatsApp and send verdicts back.

Planned approach:
  - Use Twilio WhatsApp Business API or Meta Cloud API
  - Webhook endpoint receives incoming messages
  - Forward to verification pipeline
  - Reply with verdict + confidence

Setup requirements (future):
  - Twilio account + WhatsApp-enabled number OR
  - Meta Developer account + WhatsApp Business App
  - Webhook URL (public, e.g., via ngrok in dev)

Dependencies (not yet installed):
  - twilio==8.x  OR  requests (for Meta API)
  - fastapi (already installed)

Example flow (future):
  User sends: "COVID vaccine causes autism"
  → WhatsApp webhook receives message
  → Forward to /verify endpoint
  → Reply: "❌ FALSE (99% confidence)\nCOVID vaccines do not cause autism..."
"""

from typing import Any, Dict


class WhatsAppNotifier:
    """
    TODO: Send fact-check results via WhatsApp.

    Channels:
    - Twilio WhatsApp API
    - Meta WhatsApp Cloud API
    """

    def __init__(self):
        raise NotImplementedError("WhatsAppNotifier is a Tier 3 feature.")

    def send(self, to: str, message: str) -> bool:
        """TODO: Send message to WhatsApp number."""
        raise NotImplementedError


class WhatsAppWebhook:
    """
    TODO: FastAPI webhook handler for incoming WhatsApp messages.

    Registers at: POST /webhook/whatsapp
    Verifies webhook token, parses message, forwards to pipeline.
    """

    def __init__(self):
        raise NotImplementedError("WhatsAppWebhook is a Tier 3 feature.")

    def verify_token(self, token: str) -> bool:
        """TODO: Verify Meta/Twilio webhook challenge."""
        raise NotImplementedError

    def parse_message(self, payload: Dict) -> Dict:
        """TODO: Extract sender + text from webhook payload."""
        raise NotImplementedError
