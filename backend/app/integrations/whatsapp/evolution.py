import base64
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
WEBHOOK_EVENTS = ["MESSAGES_UPSERT", "CONNECTION_UPDATE", "QRCODE_UPDATED"]
CONNECTION_STATE_TO_STATUS = {"open": "CONNECTED", "connecting": "CONNECTING", "close": "DISCONNECTED"}


class EvolutionError(RuntimeError):
    """Provider failure; carries only the HTTP status, never the provider's response body."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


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
            # Messages typed on the phone itself (fromMe) are kept: the endpoint stores them as staff messages.
            from_me = key.get("fromMe") is True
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
            media_type = "audio" if isinstance(message.get("audioMessage"), Mapping) else ("image" if isinstance(message.get("imageMessage"), Mapping) else None)
            if not text and (media_type is None or from_me):
                continue
            push_name = item.get("pushName") or item.get("verifiedBizName")
            messages.append(
                InboundWhatsAppMessage(
                    instance_name=instance_name.strip(),
                    external_message_id=external_id.strip(),
                    remote_phone_e164=phone,
                    sender_name=push_name.strip()[:160] if isinstance(push_name, str) and push_name.strip() else None,
                    text_content=(text or "")[:10000],
                    from_me=from_me,
                    media_type=None if from_me else media_type,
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

    async def send_presence(self, instance_name: str, phone_e164: str, duration_ms: int) -> None:
        """Best-effort "typing..." indicator before a reply (Bloco U); the caller ignores failures."""
        if not phone_e164.startswith("+55") or duration_ms <= 0:
            return
        await self._call(
            "POST",
            f"/chat/sendPresence/{quote(instance_name, safe='')}",
            json={"number": phone_e164[1:], "presence": "composing", "delay": int(duration_ms)},
        )

    # --- Instance management (one instance per tenant; always called with the global key) ---

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.EVOLUTION_API_BASE_URL and self.settings.EVOLUTION_API_GLOBAL_KEY)

    async def _call(self, method: str, path: str, *, json: dict[str, Any] | None = None) -> Any:
        base_url = self.settings.EVOLUTION_API_BASE_URL
        api_key = self.settings.EVOLUTION_API_GLOBAL_KEY
        if not base_url or api_key is None:
            raise EvolutionError("Evolution API is not configured")
        client = self._http_client or httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=3.0))
        owns_client = self._http_client is None
        try:
            response = await client.request(method, f"{base_url}{path}", headers={"apikey": api_key.get_secret_value()}, json=json)
            response.raise_for_status()
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                return {}
        except httpx.HTTPStatusError as exc:
            logger.warning("evolution_call_failed operation=%s status=%s", path.split("/")[1] if "/" in path else path, exc.response.status_code)
            raise EvolutionError("WhatsApp provider rejected the request", exc.response.status_code) from None
        except httpx.HTTPError as exc:
            logger.warning("evolution_call_failed error_type=%s", type(exc).__name__)
            raise EvolutionError("WhatsApp provider is unavailable") from None
        finally:
            if owns_client:
                await client.aclose()

    @staticmethod
    def _webhook_settings(webhook_url: str) -> dict[str, Any]:
        # Evolution v2 releases differ (flat vs nested webhook fields); both shapes are sent.
        return {
            "enabled": True,
            "url": webhook_url,
            "events": WEBHOOK_EVENTS,
            "byEvents": False,
            "base64": False,
            "webhookByEvents": False,
            "webhookBase64": False,
        }

    async def create_instance(self, instance_name: str, webhook_url: str) -> None:
        body: dict[str, Any] = {
            "instanceName": instance_name,
            "integration": "WHATSAPP-BAILEYS",
            "qrcode": True,
            "groupsIgnore": True,
            "webhookUrl": webhook_url,
            "webhookByEvents": False,
            "webhookBase64": False,
            "webhookEvents": WEBHOOK_EVENTS,
            "webhook": self._webhook_settings(webhook_url),
        }
        await self._call("POST", "/instance/create", json=body)

    async def set_webhook(self, instance_name: str, webhook_url: str) -> None:
        body = {**self._webhook_settings(webhook_url), "webhook": self._webhook_settings(webhook_url)}
        await self._call("POST", f"/webhook/set/{quote(instance_name, safe='')}", json=body)

    async def connect_instance(self, instance_name: str) -> dict[str, str | None]:
        """Return the current pairing QR (PNG data URI) when the instance is not connected yet."""
        data = await self._call("GET", f"/instance/connect/{quote(instance_name, safe='')}")
        qr = data.get("base64") if isinstance(data, Mapping) else None
        pairing = data.get("pairingCode") if isinstance(data, Mapping) else None
        return {"qr_code": qr if isinstance(qr, str) else None, "pairing_code": pairing if isinstance(pairing, str) else None}

    async def connection_state(self, instance_name: str) -> str:
        data = await self._call("GET", f"/instance/connectionState/{quote(instance_name, safe='')}")
        instance = data.get("instance") if isinstance(data, Mapping) else None
        state = instance.get("state") if isinstance(instance, Mapping) else (data.get("state") if isinstance(data, Mapping) else None)
        return state if isinstance(state, str) else "close"

    async def logout_instance(self, instance_name: str) -> None:
        await self._call("DELETE", f"/instance/logout/{quote(instance_name, safe='')}")

    async def fetch_profile_picture_url(self, instance_name: str, phone_e164: str) -> str | None:
        """The contact's WhatsApp photo URL (temporary CDN link), or None when the contact has no public photo."""
        data = await self._call("POST", f"/chat/fetchProfilePictureUrl/{quote(instance_name, safe='')}", json={"number": phone_e164.lstrip("+")})
        url = data.get("profilePictureUrl") if isinstance(data, Mapping) else None
        return url if isinstance(url, str) and url.startswith("https://") and len(url) <= 2000 else None

    async def fetch_media(self, instance_name: str, message_id: str) -> tuple[bytes, str] | None:
        """Download a received voice note or photo as (bytes, mime type); the file is never persisted."""
        data = await self._call("POST", f"/chat/getBase64FromMediaMessage/{quote(instance_name, safe='')}", json={"message": {"key": {"id": message_id}}, "convertToMp4": False})
        raw = data.get("base64") if isinstance(data, Mapping) else None
        mime = data.get("mimetype") if isinstance(data, Mapping) else None
        if not isinstance(raw, str) or not isinstance(mime, str) or not raw:
            return None
        if raw.startswith("data:") and "," in raw:
            raw = raw.split(",", 1)[1]
        if len(raw) > 9_000_000:  # ~6.7 MB decoded: refuse before decoding
            return None
        try:
            decoded = base64.b64decode(raw, validate=False)
        except ValueError:
            return None
        return decoded, mime.split(";", 1)[0].strip().lower()

    async def delete_instance(self, instance_name: str) -> None:
        await self._call("DELETE", f"/instance/delete/{quote(instance_name, safe='')}")
