from httpx import AsyncClient
import pytest
import pytest_asyncio
from httpx import ASGITransport
from app.main import app

import hashlib
from types import SimpleNamespace

from test_api_security import FakeSupabase, TENANT_A, override_auth
from app.integrations.whatsapp.evolution import EvolutionAPIAdapter, normalize_brazilian_phone
from app.integrations.whatsapp.agent import _TOOLS, _tools_for_tenant
from app.services.ai_agent import PetShopAIAgent
from app.integrations.whatsapp import agent as agent_module
import app.api.v1.endpoints.whatsapp as whatsapp_endpoint
from google.genai import types


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_evolution_adapter_normalizes_phone_and_ignores_group_messages() -> None:
    assert normalize_brazilian_phone("5511999990001@s.whatsapp.net") == "+5511999990001"
    assert normalize_brazilian_phone("120363000000000000@g.us") is None
    messages = EvolutionAPIAdapter().parse_webhook({
        "event": "messages.upsert", "instance": "synthetic",
        "data": {"key": {"id": "external-1", "remoteJid": "5511999990001@s.whatsapp.net", "fromMe": False}, "message": {"conversation": "Olá"}},
    }, {})
    assert len(messages) == 1
    assert messages[0].text_content == "Olá"


def test_gemini_function_tools_are_valid_sdk_declarations() -> None:
    declarations = [types.FunctionDeclaration.model_validate(item) for item in _TOOLS]
    assert {item.name for item in declarations} == {"list_services", "quote_service", "check_availability", "upsert_customer_and_pet", "create_appointment", "add_appointment_note", "add_pickup_to_appointment", "request_human_handoff"}


def test_petless_vertical_does_not_expose_pet_fields_to_gemini() -> None:
    tools = _tools_for_tenant({"vertical_type": "BARBEARIA", "enabled_modules": {}})
    for tool in tools:
        assert not ({"pet_name", "species", "breed"} & set(tool["parameters"]["properties"]))
        assert not ({"pet_name", "species", "breed"} & set(tool["parameters"].get("required", [])))


def test_customer_update_never_infers_lgpd_consent() -> None:
    fake = FakeSupabase()
    fake.rows["customers"] = [{"id": "customer-a", "tenant_id": str(TENANT_A), "full_name": "Cliente WhatsApp", "phone_e164": "+5511999990001", "lgpd_consent_at": None}]
    agent = PetShopAIAgent(service_client_factory=lambda: fake)
    result = agent._upsert_customer_and_pet(TENANT_A, {"customer_id": "customer-a"}, {"full_name": "Tutor Sintético"})
    assert result["saved"] is True
    assert fake.rows["customers"][0]["lgpd_consent_at"] is None
    assert all("lgpd_consent_at" not in row for table, row in fake.inserted if table == "customers")


def test_gemini_mock_executes_availability_then_confirmation_gated_booking(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSupabase()
    fake.rows["services"] = [
        {"id": "service-a", "tenant_id": str(TENANT_A), "name": "Banho", "description": "Banho sintético", "duration_minutes": 60, "price_cents": 5000, "is_active": True},
        {"id": "service-b", "tenant_id": "b1000000-0000-4000-8000-000000000001", "name": "Banho B", "description": "Outro tenant", "duration_minutes": 60, "price_cents": 9000, "is_active": True},
    ]
    tool_tenants: list[object] = []
    calls = [
        SimpleNamespace(name="list_services", args={}),
        SimpleNamespace(name="check_availability", args={"service_name": "Banho", "date": "2030-01-01"}),
        SimpleNamespace(name="create_appointment", args={"service_name": "Banho", "starts_at": "2030-01-01T10:00:00-03:00"}),
    ]

    class FakeGemini:
        def __init__(self) -> None:
            self.models = self
            self.remaining = list(calls)
            self.requests: list[dict[str, object]] = []

        def generate_content(self, **kwargs: object) -> object:
            self.requests.append(kwargs)
            if self.remaining:
                call = self.remaining.pop(0)
                content = types.Content(role="model", parts=[types.Part.from_function_call(name=call.name, args=call.args)])
                return SimpleNamespace(function_calls=[call], candidates=[SimpleNamespace(content=content)], text=None)
            return SimpleNamespace(function_calls=[], candidates=[], text="Proposta de horário")

    agent = PetShopAIAgent(client=FakeGemini(), service_client_factory=lambda: fake)

    async def inline_to_thread(function: object, *args: object, **kwargs: object) -> object:
        return function(*args, **kwargs)  # type: ignore[operator]

    monkeypatch.setattr(agent_module.asyncio, "to_thread", inline_to_thread)
    monkeypatch.setattr(agent, "_check_availability", lambda tenant, _args, _conversation: (tool_tenants.append(tenant) or {"available": True, "slots": []}))
    monkeypatch.setattr(agent, "_propose_appointment", lambda tenant, _conversation, _args: (tool_tenants.append(tenant) or {"available": True}))
    operation = agent.respond(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, history=[])
    try:
        operation.send(None)
    except StopIteration as completed:
        answer, handoff = completed.value
    else:
        pytest.fail("Mocked Gemini flow unexpectedly yielded to an external async operation")
    assert len(agent._client.requests) == 4
    assert tool_tenants == [TENANT_A, TENANT_A]
    assert "Para confirmar" in answer
    assert handoff is False
    assert "Banho B" not in str(agent._client.requests[1]["contents"])


@pytest.mark.asyncio
async def test_staff_conversation_list_is_scoped_to_active_tenant(client: AsyncClient) -> None:
    fake = FakeSupabase(role="MANAGER")
    fake.rows["conversations"] = [
        {"id": "conv-a", "tenant_id": str(TENANT_A), "mode": "AI_ACTIVE", "remote_phone_e164": "+5511999990001"},
        {"id": "conv-b", "tenant_id": "b1000000-0000-4000-8000-000000000001", "mode": "AI_ACTIVE", "remote_phone_e164": "+5511999990002"},
    ]
    override_auth(fake)
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/conversations")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == ["conv-a"]


@pytest.mark.asyncio
async def test_staff_cannot_read_messages_for_another_tenant_conversation(client: AsyncClient) -> None:
    fake = FakeSupabase(role="RECEPTIONIST")
    conversation_id = "c1000000-0000-4000-8000-000000000099"
    fake.rows["conversations"] = [{"id": conversation_id, "tenant_id": "b1000000-0000-4000-8000-000000000001"}]
    override_auth(fake)
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/conversations/{conversation_id}/messages")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_invalid_webhook_payload_is_rejected_before_database_access(client: AsyncClient) -> None:
    response = await client.post("/api/v1/webhooks/evolution", content=b"{")
    assert response.status_code == 400


def _whatsapp_fake(*, mode: str = "AI_ACTIVE", duplicate: bool = False) -> FakeSupabase:
    fake = FakeSupabase()
    fake.rows["whatsapp_channels"] = [{
        "id": "channel-a", "tenant_id": str(TENANT_A), "instance_name": "synthetic",
        "provider": "EVOLUTION_API", "is_active": True,
        "webhook_secret_hash": hashlib.sha256(b"synthetic-hook-secret").hexdigest(),
    }]
    fake.rows["customers"] = [{"id": "customer-a", "tenant_id": str(TENANT_A), "phone_e164": "+5511999990001", "full_name": "Tutor Sintético", "lgpd_consent_at": None}]
    fake.rows["conversations"] = [{"id": "conversation-a", "tenant_id": str(TENANT_A), "channel_id": "channel-a", "customer_id": "customer-a", "remote_phone_e164": "+5511999990001", "mode": mode}]
    fake.rows["messages"] = ([{"id": "message-existing", "tenant_id": str(TENANT_A), "conversation_id": "conversation-a", "external_message_id": "msg-1"}] if duplicate else [])
    return fake


def _incoming_payload(*, from_me: bool = False) -> dict[str, object]:
    return {"event": "messages.upsert", "instance": "synthetic", "data": {"key": {"id": "msg-1", "remoteJid": "5511999990001@s.whatsapp.net", "fromMe": from_me}, "message": {"conversation": "Olá"}}}


@pytest.mark.asyncio
async def test_webhook_rejects_invalid_channel_secret(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(), headers={"x-webhook-secret": "wrong"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_duplicate_external_message_is_not_reprocessed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake(duplicate=True)
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.status_code == 200
    assert response.json()["processed"] == 0
    assert not any(table == "audit_logs" for table, _ in fake.inserted)


@pytest.mark.asyncio
async def test_phone_typed_message_is_stored_as_staff_without_calling_the_ai(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    monkeypatch.setattr(whatsapp_endpoint.PetShopAIAgent, "respond", lambda *_args, **_kwargs: pytest.fail("The AI must not answer the team's own message"))
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(from_me=True), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.status_code == 200
    assert response.json()["processed"] == 1
    saved = [row for table, row in fake.inserted if table == "messages"]
    assert len(saved) == 1
    assert saved[0]["direction"] == "OUTBOUND" and saved[0]["sender_type"] == "HUMAN_AGENT"
    assert saved[0]["conversation_id"] == "conversation-a"
    assert not any(table == "customers" for table, _ in fake.inserted)


@pytest.mark.asyncio
async def test_echo_of_a_message_sent_by_the_system_is_not_duplicated(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    from datetime import UTC, datetime
    fake.rows["messages"] = [{"id": "sent-by-ai", "tenant_id": str(TENANT_A), "conversation_id": "conversation-a", "direction": "OUTBOUND", "content": "Olá", "created_at": datetime.now(UTC).isoformat()}]
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(from_me=True), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.json()["processed"] == 0
    assert not any(table == "messages" for table, _ in fake.inserted)


@pytest.mark.asyncio
async def test_phone_typed_message_without_a_conversation_is_ignored(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    fake.rows["conversations"] = []
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(from_me=True), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.json()["processed"] == 0
    assert not fake.inserted


@pytest.mark.asyncio
async def test_inbound_message_refreshes_the_profile_photo_once_a_day(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake(mode="HUMAN_HANDOFF")
    calls: list[str] = []

    async def fetch(self: object, instance: str, phone: str) -> str:
        calls.append(phone)
        return "https://pps.whatsapp.net/synthetic.jpg"

    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    monkeypatch.setattr(whatsapp_endpoint.EvolutionAPIAdapter, "fetch_profile_picture_url", fetch)
    headers = {"x-webhook-secret": "synthetic-hook-secret"}
    payload = _incoming_payload()
    await client.post("/api/v1/webhooks/whatsapp/evolution", json=payload, headers=headers)
    assert calls == ["+5511999990001"]
    assert fake.rows["customers"][0]["profile_picture_url"] == "https://pps.whatsapp.net/synthetic.jpg"
    payload["data"]["key"]["id"] = "msg-2"
    await client.post("/api/v1/webhooks/whatsapp/evolution", json=payload, headers=headers)
    assert calls == ["+5511999990001"]  # checked less than 24 h ago


@pytest.mark.asyncio
async def test_new_contact_gets_the_profile_photo_on_the_first_message(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake(mode="HUMAN_HANDOFF")
    fake.rows["customers"] = []
    calls: list[str] = []

    async def fetch(self: object, instance: str, phone: str) -> str:
        calls.append(phone)
        return "https://pps.whatsapp.net/new.jpg"

    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    monkeypatch.setattr(whatsapp_endpoint.EvolutionAPIAdapter, "fetch_profile_picture_url", fetch)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.json()["processed"] == 1
    assert calls == ["+5511999990001"]
    assert fake.rows["customers"][0]["profile_picture_url"] == "https://pps.whatsapp.net/new.jpg"


@pytest.mark.asyncio
async def test_profile_photo_provider_failure_does_not_block_the_message(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake(mode="HUMAN_HANDOFF")

    async def boom(self: object, instance: str, phone: str) -> str:
        raise RuntimeError("provider down")

    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    monkeypatch.setattr(whatsapp_endpoint.EvolutionAPIAdapter, "fetch_profile_picture_url", boom)
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.json()["processed"] == 1
    assert "profile_picture_checked_at" not in fake.rows["customers"][0]


@pytest.mark.asyncio
async def test_handoff_conversation_persists_inbound_without_calling_gemini(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake(mode="HUMAN_HANDOFF")
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    monkeypatch.setattr(whatsapp_endpoint.PetShopAIAgent, "respond", lambda *_args, **_kwargs: pytest.fail("Gemini must not run during handoff"))
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_incoming_payload(), headers={"x-webhook-secret": "synthetic-hook-secret"})
    assert response.status_code == 200
    assert response.json()["processed"] == 1
    saved = [row for table, row in fake.inserted if table == "messages"]
    assert saved[0]["direction"] == "INBOUND"
    assert saved[0]["sender_type"] == "CUSTOMER"
