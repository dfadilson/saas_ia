"""Win-back suggestions (synthetic data only)."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.v1.endpoints.reengagement import build_candidates, suggested_message
from app.main import app
from test_api_security import FakeSupabase, TENANT_A, make_user, override_auth

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
CUSTOMERS = [{"id": "c1", "full_name": "Maria Silva", "phone_e164": "+5511999990001"}, {"id": "c2", "full_name": "João", "phone_e164": None}]
PETS = [{"id": "p1", "name": "Seiya"}, {"id": "p2", "name": "Rex"}]


def _done(customer: str, pet: str | None, days_ago: int) -> dict[str, object]:
    return {"customer_id": customer, "pet_id": pet, "starts_at": (NOW - timedelta(days=days_ago)).isoformat()}


def _run(pet_business: bool, completed, upcoming=(), contacted=frozenset()):
    return build_candidates(pet_business=pet_business, days=30, now=NOW, completed=list(completed), upcoming=list(upcoming), customers=CUSTOMERS, pets=PETS, contacted_customer_ids=set(contacted))


def test_petshop_uses_the_last_completed_service_per_pet() -> None:
    items = _run(True, [_done("c1", "p1", 90), _done("c1", "p1", 45), _done("c1", "p2", 5)])
    assert [item["pet_name"] for item in items] == ["Seiya"]
    assert items[0]["days_since"] == 45
    assert "Seiya" in items[0]["suggested_message"] and "30 dias" in items[0]["suggested_message"]


def test_recent_service_or_upcoming_booking_or_recent_contact_is_not_suggested() -> None:
    assert _run(True, [_done("c1", "p1", 10)]) == []
    assert _run(True, [_done("c1", "p1", 60)], upcoming=[{"customer_id": "c1", "pet_id": "p1"}]) == []
    assert _run(True, [_done("c1", "p1", 60)], contacted={"c1"}) == []
    assert _run(True, [_done("c2", "p1", 60)]) == []  # no phone number


def test_barbershop_is_per_customer_and_never_mentions_pets() -> None:
    items = _run(False, [_done("c1", None, 40), _done("c1", None, 70)])
    assert len(items) == 1
    text = items[0]["suggested_message"]
    assert "pet" not in text.lower() and "barba" in text and text.startswith("Olá, Maria!")
    assert _run(False, [_done("c1", None, 40)], upcoming=[{"customer_id": "c1", "pet_id": None}]) == []


def test_message_uses_first_name_and_days() -> None:
    assert suggested_message(pet_business=True, customer_name="Ana Souza", pet_name=None, days=45).startswith("Olá, Ana!")


@pytest_asyncio.fixture
async def http() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_send_is_tenant_scoped_stores_message_and_audits(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, str]] = []

    class Adapter:
        async def send_text(self, instance: str, phone: str, text: str) -> None:
            sent.append((phone, text))

    audit: list[dict[str, object]] = []

    async def record(**kwargs: object) -> None:
        audit.append(kwargs)

    own, foreign = "c1000000-0000-4000-8000-000000000001", "c1000000-0000-4000-8000-000000000002"
    fake = FakeSupabase(role="RECEPTIONIST")
    fake.rows["customers"] = [
        {"id": own, "tenant_id": str(TENANT_A), "phone_e164": "+5511999990001"},
        {"id": foreign, "tenant_id": str(uuid4()), "phone_e164": "+5511999990002"},
    ]
    fake.rows["whatsapp_channels"] = [{"id": "ch1", "tenant_id": str(TENANT_A), "instance_name": "inst", "is_active": True}]
    fake.rows["conversations"] = [{"id": "cv1", "tenant_id": str(TENANT_A), "channel_id": "ch1", "remote_phone_e164": "+5511999990001"}]
    # Bloco U: win-back only reaches customers who already wrote to the shop.
    fake.rows["messages"] = [{"id": "m1", "tenant_id": str(TENANT_A), "conversation_id": "cv1", "direction": "INBOUND"}]
    monkeypatch.setattr("app.api.v1.endpoints.reengagement.EvolutionAPIAdapter", Adapter)
    monkeypatch.setattr("app.api.v1.endpoints.reengagement.get_service_supabase_client", lambda: fake)
    monkeypatch.setattr("app.api.v1.endpoints.reengagement.record_audit_log", record)
    override_auth(fake, user=make_user(aal="aal1"))
    url = f"/api/v1/tenants/{TENANT_A}/reengagement/send"
    assert (await http.post(url, json={"customer_id": foreign, "text": "oi"})).status_code == 404
    assert not sent
    ok = await http.post(url, json={"customer_id": own, "text": "  Olá! Vamos agendar?  "})
    assert ok.status_code == 201
    assert sent == [("+5511999990001", "Olá! Vamos agendar?")]
    assert fake.inserted[-1][0] == "messages" and fake.inserted[-1][1]["conversation_id"] == "cv1"
    assert audit[0]["action"] == "whatsapp.reengagement_send"


def _cold_setup(monkeypatch: pytest.MonkeyPatch, *, conversations: list[dict[str, object]], messages: list[dict[str, object]]) -> tuple[FakeSupabase, list[str]]:
    sent: list[str] = []

    class Adapter:
        async def send_text(self, instance: str, phone: str, text: str) -> None:
            sent.append(text)

    async def record(**_: object) -> None:
        return None

    customer = "c1000000-0000-4000-8000-000000000001"
    fake = FakeSupabase(role="RECEPTIONIST")
    fake.rows["customers"] = [{"id": customer, "tenant_id": str(TENANT_A), "phone_e164": "+5511999990001"}]
    fake.rows["whatsapp_channels"] = [{"id": "ch1", "tenant_id": str(TENANT_A), "instance_name": "inst", "is_active": True}]
    fake.rows["conversations"] = conversations
    fake.rows["messages"] = messages
    monkeypatch.setattr("app.api.v1.endpoints.reengagement.EvolutionAPIAdapter", Adapter)
    monkeypatch.setattr("app.api.v1.endpoints.reengagement.get_service_supabase_client", lambda: fake)
    monkeypatch.setattr("app.api.v1.endpoints.reengagement.record_audit_log", record)
    override_auth(fake, user=make_user(aal="aal1"))
    return fake, sent


@pytest.mark.asyncio
async def test_cold_contact_is_refused_without_creating_a_conversation(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake, sent = _cold_setup(monkeypatch, conversations=[], messages=[])
    response = await http.post(f"/api/v1/tenants/{TENANT_A}/reengagement/send", json={"customer_id": "c1000000-0000-4000-8000-000000000001", "text": "oi"})
    assert response.status_code == 409 and "não conversou" in response.json()["detail"]
    assert not sent and not fake.inserted


@pytest.mark.asyncio
async def test_conversation_without_any_customer_message_is_still_cold(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    conversation = {"id": "cv1", "tenant_id": str(TENANT_A), "channel_id": "ch1", "remote_phone_e164": "+5511999990001"}
    only_ours = [{"id": "m1", "tenant_id": str(TENANT_A), "conversation_id": "cv1", "direction": "OUTBOUND"}]
    _fake, sent = _cold_setup(monkeypatch, conversations=[conversation], messages=only_ours)
    response = await http.post(f"/api/v1/tenants/{TENANT_A}/reengagement/send", json={"customer_id": "c1000000-0000-4000-8000-000000000001", "text": "oi"})
    assert response.status_code == 409 and not sent


@pytest.mark.asyncio
async def test_inbound_message_of_another_tenant_does_not_open_the_door(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    conversation = {"id": "cv1", "tenant_id": str(TENANT_A), "channel_id": "ch1", "remote_phone_e164": "+5511999990001"}
    foreign = [{"id": "m1", "tenant_id": str(uuid4()), "conversation_id": "cv1", "direction": "INBOUND"}]
    _fake, sent = _cold_setup(monkeypatch, conversations=[conversation], messages=foreign)
    response = await http.post(f"/api/v1/tenants/{TENANT_A}/reengagement/send", json={"customer_id": "c1000000-0000-4000-8000-000000000001", "text": "oi"})
    assert response.status_code == 409 and not sent
