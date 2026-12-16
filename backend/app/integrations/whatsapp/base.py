from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Mapping, Any


@dataclass(frozen=True, slots=True)
class InboundWhatsAppMessage:
    instance_name: str
    external_message_id: str
    remote_phone_e164: str
    sender_name: str | None
    text_content: str
    from_me: bool
    media_type: str | None = None  # "audio" or "image" when the customer sent a voice note or a photo


class WhatsAppProviderAdapter(ABC):
    @abstractmethod
    def parse_webhook(
        self,
        payload: Mapping[str, Any],
        headers: Mapping[str, str],
    ) -> list[InboundWhatsAppMessage]:
        """Parse inbound text messages; authentication remains provider-specific."""

    @abstractmethod
    async def send_text(self, instance_name: str, phone_e164: str, text: str) -> None:
        """Send a plain text reply through the configured provider."""
