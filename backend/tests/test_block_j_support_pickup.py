"""Block J: support tickets and leva e traz edit/delete (synthetic data only)."""
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app
from test_api_security import FakeSupabase, TENANT_A, make_user, override_auth

MINE = "d1000000-0000-4000-8000-000000000001"
OTHER = "d1000000-0000-4000-8000-000000000002"
APPT = "d2000000-0000-4000-8000-000000000001"


@pytest_asyncio.fixture
async def http() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _audit(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    calls: list[dict[str, object]] = []

    async def record(**kwargs: object) -> None:
        calls.append(kwargs)

    for module in ("pickup_knowledge", "support"):
        monkeypatch.setattr(f"app.api.v1.endpoints.{module}.record_audit_log", record)
    return calls


def _pickup_fake(role: str) -> FakeSupabase:
    fake = FakeSupabase(role=role, modules={"pickup_delivery": True})
    fake.rows["pickup_deliveries"] = [
        {"id": MINE, "tenant_id": str(TENANT_A), "appointment_id": APPT, "driver_user_id": None, "address_line": "Rua A, 1", "notes": None, "status": "SCHEDULED"},
        {"id": OTHER, "tenant_id": str(uuid4()), "appointment_id": str(uuid4()), "driver_user_id": None, "address_line": "Rua B, 2", "notes": None, "status": "SCHEDULED"},
    ]
    fake.rows["appointments"] = [{"id": APPT, "tenant_id": str(TENANT_A), "requires_pickup": True}]
    return fake


@pytest.mark.asyncio
async def test_manager_edits_address_and_notes_of_own_tenant_only(http: AsyncClient) -> None:
    fake = _pickup_fake("MANAGER")
    override_auth(fake, user=make_user(aal="aal1"))
    root = f"/api/v1/tenants/{TENANT_A}/pickup-deliveries"
    ok = await http.patch(f"{root}/{MINE}", json={"address_line": "Rua Nova, 99", "notes": "Portão azul"})
    assert ok.status_code == 200
    assert fake.rows["pickup_deliveries"][0]["address_line"] == "Rua Nova, 99"
    assert (await http.patch(f"{root}/{OTHER}", json={"notes": "x"})).status_code == 404
    assert (await http.patch(f"{root}/{MINE}", json={"address_line": "abc"})).status_code == 422


@pytest.mark.asyncio
async def test_driver_cannot_edit_address_or_notes(http: AsyncClient) -> None:
    fake = _pickup_fake("DRIVER")
    override_auth(fake, user=make_user(aal="aal1"))
    response = await http.patch(f"/api/v1/tenants/{TENANT_A}/pickup-deliveries/{MINE}", json={"notes": "x"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_delete_pickup_clears_flag_audits_and_is_role_limited(http: AsyncClient, _audit: list[dict[str, object]]) -> None:
    fake = _pickup_fake("MANAGER")
    override_auth(fake, user=make_user(aal="aal1"))
    root = f"/api/v1/tenants/{TENANT_A}/pickup-deliveries"
    assert (await http.delete(f"{root}/{OTHER}")).status_code == 404
    assert (await http.delete(f"{root}/{MINE}")).status_code == 204
    assert [row["id"] for row in fake.rows["pickup_deliveries"]] == [OTHER]
    assert fake.rows["appointments"][0]["requires_pickup"] is False
    assert _audit[0]["action"] == "pickup.delete"
    for role in ("RECEPTIONIST", "DRIVER"):
        other = _pickup_fake(role)
        override_auth(other, user=make_user(aal="aal1"))
        assert (await http.delete(f"{root}/{MINE}")).status_code == 403
        assert len(other.rows["pickup_deliveries"]) == 2


@pytest.mark.asyncio
async def test_staff_opens_a_ticket_and_sees_only_the_tenant_scope(http: AsyncClient, _audit: list[dict[str, object]]) -> None:
    fake = FakeSupabase(role="RECEPTIONIST")
    override_auth(fake, user=make_user(aal="aal1"))
    root = f"/api/v1/tenants/{TENANT_A}/support-tickets"
    created = await http.post(root, json={"title": "  A IA parou  ", "description": "Não respondeu o cliente"})
    assert created.status_code == 201
    row = fake.inserted[-1][1]
    assert fake.inserted[-1][0] == "support_tickets"
    assert row["tenant_id"] == str(TENANT_A) and row["title"] == "A IA parou"
    assert _audit[0]["action"] == "support_ticket.create"
    assert (await http.post(root, json={"title": "ab", "description": "x"})).status_code == 422
    assert (await http.post(root, json={"title": "Título", "description": "texto", "tenant_id": str(uuid4())})).status_code == 422
    assert (await http.get(root)).status_code == 200


@pytest.mark.asyncio
async def test_platform_ticket_views_require_platform_owner(http: AsyncClient) -> None:
    override_auth(FakeSupabase(role="TENANT_ADMIN"), user=make_user(aal="aal2"))
    assert (await http.get("/api/v1/platform/support-tickets")).status_code == 403
    assert (await http.patch(f"/api/v1/platform/support-tickets/{uuid4()}", json={"status": "RESOLVED"})).status_code == 403
