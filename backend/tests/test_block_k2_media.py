import base64
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.api.v1.endpoints.whatsapp as whatsapp_endpoint
from app.integrations.whatsapp import media as media_module
from app.integrations.whatsapp.base import InboundWhatsAppMessage
from app.integrations.whatsapp.evolution import EvolutionAPIAdapter
from app.main import app
from test_whatsapp_ai_agent import _whatsapp_fake

HEADERS = {"x-webhook-secret": "synthetic-hook-secret"}


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _payload(message: dict[str, object], *, from_me: bool = False, instance: str = "synthetic") -> dict[str, object]:
    return {"event": "messages.upsert", "instance": instance, "data": {"key": {"id": "media-1", "remoteJid": "5511999990001@s.whatsapp.net", "fromMe": from_me}, "message": message}}


def _inbound(kind: str, caption: str = "") -> InboundWhatsAppMessage:
    return InboundWhatsAppMessage(instance_name="synthetic", external_message_id="media-1", remote_phone_e164="+5511999990001", sender_name=None, text_content=caption, from_me=False, media_type=kind)


# --- parsing -------------------------------------------------------------------------------------

def test_audio_and_image_without_text_are_parsed_as_media() -> None:
    adapter = EvolutionAPIAdapter()
    audio = adapter.parse_webhook(_payload({"audioMessage": {"mimetype": "audio/ogg; codecs=opus"}}), {})
    image = adapter.parse_webhook(_payload({"imageMessage": {"mimetype": "image/jpeg"}}), {})
    captioned = adapter.parse_webhook(_payload({"imageMessage": {"caption": "Olha o nó"}}), {})
    assert [(m.media_type, m.text_content) for m in audio] == [("audio", "")]
    assert [(m.media_type, m.text_content) for m in image] == [("image", "")]
    assert [(m.media_type, m.text_content) for m in captioned] == [("image", "Olha o nó")]


def test_media_sent_from_the_phone_itself_is_not_processed() -> None:
    adapter = EvolutionAPIAdapter()
    assert adapter.parse_webhook(_payload({"audioMessage": {}}, from_me=True), {}) == []
    assert adapter.parse_webhook(_payload({"stickerMessage": {}}), {}) == []


# --- media -> text -------------------------------------------------------------------------------

class _Adapter:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    async def fetch_media(self, instance: str, message_id: str) -> object:
        self.calls.append((instance, message_id))
        return self.result


def _gemini(text: str | None) -> SimpleNamespace:
    return SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_kwargs: SimpleNamespace(text=text)))


@pytest.mark.asyncio
async def test_voice_note_is_transcribed_and_the_file_is_not_kept() -> None:
    adapter = _Adapter((b"voice", "audio/ogg"))
    text = await media_module.media_to_text(adapter, "tenant-instance", _inbound("audio"), client=_gemini("  Quero banho\n amanhã  "))
    assert text == "Quero banho amanhã"
    assert adapter.calls == [("tenant-instance", "media-1")]


@pytest.mark.asyncio
@pytest.mark.parametrize("fetched,reply", [
    (None, "texto"),
    ((b"", "audio/ogg"), "texto"),
    ((b"x" * (media_module.MAX_MEDIA_BYTES + 1), "audio/ogg"), "texto"),
    ((b"voice", "application/pdf"), "texto"),
    ((b"voice", "audio/ogg"), None),
    ((b"voice", "audio/ogg"), "[inaudível]"),
])
async def test_unreadable_media_returns_none(fetched: object, reply: str | None) -> None:
    assert await media_module.media_to_text(_Adapter(fetched), "i", _inbound("audio"), client=_gemini(reply)) is None


@pytest.mark.asyncio
async def test_provider_or_gemini_errors_never_raise() -> None:
    class Boom:
        async def fetch_media(self, *_args: object) -> object:
            raise RuntimeError("provider down")

    assert await media_module.media_to_text(Boom(), "i", _inbound("image")) is None

    def explode(**_kwargs: object) -> object:
        raise RuntimeError("gemini down")

    broken = SimpleNamespace(models=SimpleNamespace(generate_content=explode))
    assert await media_module.media_to_text(_Adapter((b"img", "image/jpeg")), "i", _inbound("image"), client=broken) is None


@pytest.mark.asyncio
async def test_fetch_media_decodes_base64_and_normalizes_the_mime(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = EvolutionAPIAdapter()
    seen: dict[str, object] = {}

    async def call(self: object, method: str, path: str, *, json: dict[str, object] | None = None) -> dict[str, str]:
        seen.update(method=method, path=path, json=json)
        return {"base64": base64.b64encode(b"abc").decode(), "mimetype": "Audio/OGG; codecs=opus"}

    monkeypatch.setattr(EvolutionAPIAdapter, "_call", call)
    assert await adapter.fetch_media("bicho-feliz", "msg-9") == (b"abc", "audio/ogg")
    assert seen["path"] == "/chat/getBase64FromMediaMessage/bicho-feliz"
    assert seen["json"] == {"message": {"key": {"id": "msg-9"}}, "convertToMp4": False}


# --- webhook -------------------------------------------------------------------------------------

def _patch_endpoint(monkeypatch: pytest.MonkeyPatch, fake: object, described: str | None) -> dict[str, list[object]]:
    seen: dict[str, list[object]] = {"fetch": [], "ai_text": [], "sent": []}

    async def fake_media(adapter: object, instance: str, message: InboundWhatsAppMessage, **_kw: object) -> str | None:
        seen["fetch"].append(instance)
        return described

    async def fake_ai(*, tenant_id: object, conversation: object, text: str, agent: object) -> tuple[str, bool]:
        seen["ai_text"].append(text)
        return "resposta da IA", False

    async def fake_send(self: object, instance: str, phone: str, text: str) -> None:
        seen["sent"].append(text)

    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    monkeypatch.setattr(whatsapp_endpoint, "media_to_text", fake_media)
    monkeypatch.setattr(whatsapp_endpoint, "process_customer_message", fake_ai)
    monkeypatch.setattr(whatsapp_endpoint.EvolutionAPIAdapter, "send_text", fake_send)
    return seen


@pytest.mark.asyncio
async def test_voice_note_is_stored_as_text_and_answered_by_the_ai(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    seen = _patch_endpoint(monkeypatch, fake, "quero banho amanhã")
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"audioMessage": {}}), headers=HEADERS)
    assert response.json()["processed"] == 1
    stored = [row for table, row in fake.inserted if table == "messages" and row["direction"] == "INBOUND"]
    assert stored[0]["content"] == "🎤 Áudio do cliente (transcrição): quero banho amanhã"
    assert seen["ai_text"] == [stored[0]["content"]]
    assert seen["fetch"] == ["synthetic"]  # instance of the authenticated channel
    assert seen["sent"] == ["resposta da IA"]


@pytest.mark.asyncio
async def test_unreadable_voice_note_asks_the_customer_to_write_without_calling_the_ai(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    seen = _patch_endpoint(monkeypatch, fake, None)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"audioMessage": {}}), headers=HEADERS)
    assert response.json()["processed"] == 1
    assert seen["ai_text"] == []
    assert seen["sent"] == ["Não consegui ouvir seu áudio 😕 Pode me mandar por escrito, por favor?"]
    stored = [row for table, row in fake.inserted if table == "messages" and row["direction"] == "INBOUND"]
    assert "não foi possível transcrever" in stored[0]["content"]


@pytest.mark.asyncio
async def test_photo_with_caption_is_described_and_keeps_the_caption(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    seen = _patch_endpoint(monkeypatch, fake, "Cachorro de pelo longo com nós")
    await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"imageMessage": {"caption": "Ele está assim"}}), headers=HEADERS)
    assert seen["ai_text"] == ["📷 Imagem do cliente (descrição automática): Cachorro de pelo longo com nós\nLegenda: Ele está assim"]


@pytest.mark.asyncio
async def test_unreadable_photo_with_caption_still_reaches_the_ai_with_the_caption(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    seen = _patch_endpoint(monkeypatch, fake, None)
    await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"imageMessage": {"caption": "Ele está assim"}}), headers=HEADERS)
    assert seen["ai_text"] == ["📷 Imagem do cliente (não foi possível abrir)\nLegenda: Ele está assim"]


@pytest.mark.asyncio
async def test_media_is_transcribed_but_not_answered_during_human_handoff(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake(mode="HUMAN_HANDOFF")
    seen = _patch_endpoint(monkeypatch, fake, "preciso falar com alguém")
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"audioMessage": {}}), headers=HEADERS)
    assert response.json()["processed"] == 1
    assert seen["ai_text"] == [] and seen["sent"] == []
    stored = [row for table, row in fake.inserted if table == "messages"]
    assert stored[0]["content"].endswith("preciso falar com alguém")


@pytest.mark.asyncio
async def test_media_download_uses_the_channel_instance_not_a_payload_field(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    seen = _patch_endpoint(monkeypatch, fake, "oi")
    payload = _payload({"audioMessage": {}})
    payload["data"]["instance"] = "other-tenant-instance"  # type: ignore[index]
    await client.post("/api/v1/webhooks/whatsapp/evolution", json=payload, headers=HEADERS)
    assert seen["fetch"] == ["synthetic"]
