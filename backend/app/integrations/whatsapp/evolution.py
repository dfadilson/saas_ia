import hashlib
import hmac
import logging
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import Settings, get_settings
from app.integrations.whatsapp.base import InboundWhatsAppMessage, WhatsAppProviderAdapter

logger = logging.getLogger(__name__)
_BRAZIL_PHONE_RE = re.compile(r"^55[1-9]\d{9,10}$")


def normalize_brazilian_phone(remote_jid: str) -> str | None:
    """Normalize a WhatsApp remote JID or phone to Brazil's +55 E.164 format."""
    jid = remote_jid.strip()
    if "@g.us" in jid or "@broadcast" in jid:
        return None
    if "@lid" in jid:
        return None
    number = jid.split("@", 1)[0].split(":", 1)[0]
    digits = re.sub(r"\D", "", number)
    if digits.startswith("55"):
        candidate = digits
    elif len(digits) in {10, 11}:
        candidate = f"55{digits}"
    else:
        return None
    return f"+{candidate}" if _BRAZIL_PHONE_RE.fullmatch(candidate) else None


class EvolutionAPIAdapter(WhatsAppProviderAdapter):
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._http_client = http_client

    @staticmethod
    def webhook_token_matches(token: str | None, expected_sha256_hash: str) -> bool:
        if not token:
            return False
        candidate = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return hmac.compare_digest(candidate, expected_sha256_hash.lower())

    @staticmethod
    def webhook_token(headers: Mapping[str, str]) -> str | None:
        normalized = {key.lower(): value for key, value in headers.items()}
        return normalized.get("x-webhook-secret") or normalized.get("apikey")

    def parse_webhook(
        self,
        payload: Mapping[str, Any],
        headers: Mapping[str, str],
    ) -> list[InboundWhatsAppMessage]:
        del headers  # The endpoint validates the token against the resolved channel hash.
        event = str(payload.get("event") or "").replace("_", ".").lower()
        if event != "messages.upsert":
            return []
        instance_name = payload.get("instance")
        if not isinstance(instance_name, str) or not instance_name.strip():
            return []
        raw_data = payload.get("data")
        items = raw_data if isinstance(raw_data, list) else [raw_data]
        messages: list[InboundWhatsAppMessage] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            key = item.get("key")
            message = item.get("message")
            if not isinstance(key, Mapping) or not isinstance(message, Mapping):
                continue
            from_me = key.get("fromMe") is True
            if from_me:
                continue
            external_id = key.get("id")
            if not isinstance(external_id, str) or not external_id.strip():
                continue
            remote_jid = key.get("remoteJid")
            phone = normalize_brazilian_phone(remote_jid) if isinstance(remote_jid, str) else None
            if phone is None:
                remote_jid_alt = key.get("remoteJidAlt")
                phone = normalize_brazilian_phone(remote_jid_alt) if isinstance(remote_jid_alt, str) else None
            if phone is None:
                continue
            text = self._extract_text(message)
            if not text:
                continue
            push_name = item.get("pushName") or item.get("verifiedBizName")
            messages.append(
                InboundWhatsAppMessage(
                    instance_name=instance_name.strip(),
                    external_message_id=external_id.strip(),
                    remote_phone_e164=phone,
                    sender_name=push_name.strip()[:160] if isinstance(push_name, str) and push_name.strip() else None,
                    text_content=text[:10000],
                    from_me=False,
                )
            )
        return messages

    @staticmethod
    def _extract_text(message: Mapping[str, Any]) -> str | None:
        for key in ("conversation", "extendedTextMessage", "imageMessage", "videoMessage", "documentMessage"):
            value = message.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, Mapping):
                for text_key in ("text", "caption"):
                    text = value.get(text_key)
                    if isinstance(text, str) and text.strip():
                        return text.strip()
        interactive = message.get("buttonsResponseMessage") or message.get("listResponseMessage")
        if isinstance(interactive, Mapping):
            text = interactive.get("selectedDisplayText") or interactive.get("title")
            if isinstance(text, str) and text.strip():
                return text.strip()
        return None

    async def send_text(self, instance_name: str, phone_e164: str, text: str) -> None:
        base_url = self.settings.EVOLUTION_API_BASE_URL
        api_key = self.settings.EVOLUTION_API_GLOBAL_KEY
        if not base_url or api_key is None:
            raise RuntimeError("Evolution API sending is not configured")
        if not phone_e164.startswith("+55") or not text.strip():
            raise ValueError("A Brazilian E.164 phone and non-empty message are required")
        client = self._http_client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0))
        owns_client = self._http_client is None
        try:
            response = await client.post(
                f"{base_url}/message/sendText/{quote(instance_name, safe='')}",
                headers={"apikey": api_key.get_secret_value()},
                json={"number": phone_e164[1:], "text": text[:10000]},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            logger.warning("evolution_send_failed status=%s", exc.response.status_code)
            raise RuntimeError("WhatsApp provider rejected the message") from None
        except httpx.HTTPError as exc:
            logger.warning("evolution_send_failed error_type=%s", type(exc).__name__)
            raise RuntimeError("WhatsApp provider is unavailable") from None
        finally:
            if owns_client:
                await client.aclose()
