"""Block J: appointment edit/notes, status notices to the customer and AI observations (synthetic data only)."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.integrations.whatsapp.agent import clean_note, merge_notes
from app.main import app
from app.services import customer_notices
from test_api_security import FakeSupabase, TENANT_A, make_user, override_auth

MINE = "a7000000-0000-4000-8000-0000000000a1"
OTHER = "a7000000-0000-4000-8000-0000000000b2"
SERVICE = "a5000000-0000-4000-8000-000000000001"


@pytest_asyncio.fixture
async def http() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def _start() -> datetime:
    return (datetime.now(UTC) + timedelta(days=3)).replace(hour=13, minute=0, second=0, microsecond=0)


def _fake(role: str = "MANAGER", status: str = "CONFIRMED") -> FakeSupabase:
    start = _start()
    fake = FakeSupabase(role=role)
    fake.rows["appointments"] = [
        {"id": MINE, "tenant_id": str(TENANT_A), "service_id": SERVICE, "professional_id": None, "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat(), "status": status, "requires_pickup": False, "notes": None},
        {"id": OTHER, "tenant_id": str(uuid4()), "service_id": SERVICE, "professional_id": None, "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat(), "status": "CONFIRMED", "requires_pickup": False, "notes": None},
    ]
    fake.rows.setdefault("tenants", []).append({"id": str(TENANT_A), "timezone": "America/Sao_Paulo"})
    return fake


@pytest.fixture(autouse=True)
def _audit(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    calls: list[dict[str, object]] = []

    async def record(**kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.setattr("app.api.v1.endpoints.appointments.record_audit_log", record)
    return calls


@pytest.mark.asyncio
async def test_notes_can_be_edited_and_audited(http: AsyncClient, _audit: list[dict[str, object]]) -> None:
    fake = _fake()
    override_auth(fake, user=make_user(aal="aal1"))
    response = await http.patch(f"/api/v1/tenants/{TENANT_A}/appointments/{MINE}", json={"notes": "  Pet bravo, usar focinheira  "})
    assert response.status_code == 200
    assert fake.rows["appointments"][0]["notes"] == "Pet bravo, usar focinheira"
    assert _audit[0]["action"] == "appointment.update"


@pytest.mark.asyncio
async def test_other_tenant_appointment_is_not_editable(http: AsyncClient) -> None:
    override_auth(_fake(), user=make_user(aal="aal1"))
    assert (await http.patch(f"/api/v1/tenants/{TENANT_A}/appointments/{OTHER}", json={"notes": "x"})).status_code == 404


@pytest.mark.asyncio
async def test_closed_appointment_cannot_be_edited(http: AsyncClient) -> None:
    override_auth(_fake(status="COMPLETED"), user=make_user(aal="aal1"))
    assert (await http.patch(f"/api/v1/tenants/{TENANT_A}/appointments/{MINE}", json={"notes": "x"})).status_code == 409


@pytest.mark.asyncio
async def test_driver_and_professional_cannot_edit(http: AsyncClient) -> None:
    for role in ("DRIVER", "PROFESSIONAL"):
        override_auth(_fake(role=role), user=make_user(aal="aal1"))
        assert (await http.patch(f"/api/v1/tenants/{TENANT_A}/appointments/{MINE}", json={"notes": "x"})).status_code == 403


@pytest.mark.asyncio
async def test_reschedule_requires_an_available_slot_and_future_time(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import scheduling

    new_start = _start() + timedelta(days=1)
    offered = [{"professional_id": None, "starts_at": new_start.isoformat(), "ends_at": (new_start + timedelta(hours=1)).isoformat()}]
    monkeypatch.setattr(scheduling, "available_slots", lambda *_a, **_k: offered)
    monkeypatch.setattr("app.core.supabase.get_service_supabase_client", lambda: object())
    fake = _fake()
    override_auth(fake, user=make_user(aal="aal1"))
    url = f"/api/v1/tenants/{TENANT_A}/appointments/{MINE}"
    assert (await http.patch(url, json={"starts_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()})).status_code == 422
    assert (await http.patch(url, json={"starts_at": (new_start + timedelta(hours=3)).isoformat()})).status_code == 409
    ok = await http.patch(url, json={"starts_at": new_start.isoformat()})
    assert ok.status_code == 200
    assert datetime.fromisoformat(fake.rows["appointments"][0]["starts_at"]) == new_start
    assert datetime.fromisoformat(fake.rows["appointments"][0]["ends_at"]) - new_start == timedelta(hours=1)


def test_notice_texts_follow_vertical() -> None:
    text = customer_notices.notice_text
    assert "buscar Seiya" in (text(customer_notices.PICKUP_STARTED, pet_name="Seiya", pet_business=True) or "")
    assert "Seiya" in (text(customer_notices.SERVICE_STARTED, pet_name="Seiya", pet_business=True) or "")
    barber = text(customer_notices.SERVICE_STARTED, pet_name=None, pet_business=False) or ""
    assert "pet" not in barber.lower() and "atendimento" in barber
    assert "UHUUL" in (text(customer_notices.RETURNING, pet_name="Seiya", pet_business=True) or "")
    assert text("UNKNOWN", pet_name=None, pet_business=True) is None


@pytest.mark.asyncio
async def test_status_notice_fires_only_when_status_changes(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    async def fake_notify(tenant_id: object, appointment_id: str, event: str) -> None:
        sent.append(event)

    monkeypatch.setattr("app.api.v1.endpoints.appointments.notify_status_event", fake_notify)
    fake = _fake()
    override_auth(fake, user=make_user(aal="aal1"))
    url = f"/api/v1/tenants/{TENANT_A}/appointments/{MINE}/status"
    assert (await http.patch(url, json={"status": "IN_PROGRESS"})).status_code == 200
    assert (await http.patch(url, json={"status": "IN_PROGRESS"})).status_code == 200
    assert sent == [customer_notices.SERVICE_STARTED]
    assert (await http.patch(url, json={"status": "COMPLETED"})).status_code == 200
    assert sent == [customer_notices.SERVICE_STARTED]


def test_ai_notes_are_cleaned_and_merged_without_duplicates() -> None:
    assert clean_note("  Pet   bravo \n focinheira ") == "Pet bravo focinheira"
    assert clean_note("   ") is None and clean_note(None) is None
    assert len(clean_note("a" * 900) or "") == 500
    assert merge_notes(None, "Pet bravo") == "Pet bravo"
    assert merge_notes("Pet bravo", "pet BRAVO") == "Pet bravo"
    assert merge_notes("Pet bravo", "Chora muito") == "Pet bravo\nChora muito"
