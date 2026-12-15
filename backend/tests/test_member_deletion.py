"""Tenant staff deletion: permissions, tenant isolation and blocking rules (synthetic data only)."""
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.supabase import get_service_supabase_client
from app.main import app
from test_api_security import TENANT_A, USER_A, FakeSupabase, make_user, override_auth

TENANT_B = "b1000000-0000-4000-8000-000000000001"
EMPLOYEE = UUID("a0000000-0000-4000-8000-0000000000e1")


class FakeAuthAdmin:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def get_user_by_id(self, user_id: str) -> SimpleNamespace:
        return SimpleNamespace(user=SimpleNamespace(email="sam.staff@iadeveloper.cloud"))

    def delete_user(self, user_id: str) -> None:
        self.deleted.append(user_id)


class FakeAdminSupabase(FakeSupabase):
    """One fake serves as the user client and the service client, with an auth admin API."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.auth = SimpleNamespace(admin=FakeAuthAdmin())
        self.rows["professionals"] = []


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def add_member(fake: FakeAdminSupabase, *, role: str = "RECEPTIONIST", tenant: str = str(TENANT_A), active: bool = True) -> dict[str, object]:
    row = {"id": str(uuid4()), "tenant_id": tenant, "user_id": str(EMPLOYEE), "role": role, "is_active": active}
    fake.rows["tenant_memberships"].append(row)
    return row


def prepare(fake: FakeAdminSupabase, monkeypatch: pytest.MonkeyPatch, *, aal: str = "aal1") -> list[dict[str, object]]:
    audits: list[dict[str, object]] = []

    async def record_audit(**kwargs: object) -> None:
        audits.append(kwargs)

    monkeypatch.setattr("app.api.v1.endpoints.members.record_audit_log", record_audit)
    override_auth(fake, user=make_user(aal=aal))
    app.dependency_overrides[get_service_supabase_client] = lambda: fake
    return audits


def members_of(fake: FakeAdminSupabase, tenant: str) -> list[dict[str, object]]:
    return [row for row in fake.rows["tenant_memberships"] if row["tenant_id"] == tenant and row["user_id"] == str(EMPLOYEE)]


def url(user_id: UUID = EMPLOYEE) -> str:
    return f"/api/v1/tenants/{TENANT_A}/members/{user_id}"


@pytest.mark.asyncio
async def test_manager_deletes_staff_member_and_removes_login_account(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake, active=False)
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 204
    assert members_of(fake, str(TENANT_A)) == []
    assert fake.auth.admin.deleted == [str(EMPLOYEE)]
    assert len(audits) == 1
    assert audits[0]["action"] == "tenant_member.delete"
    assert audits[0]["tenant_id"] == TENANT_A
    assert audits[0]["metadata"] == {"member_user_id": str(EMPLOYEE), "email": "sam.staff@iadeveloper.cloud", "role": "RECEPTIONIST", "auth_account_removed": True}
    assert "password" not in str(audits[0]).lower()


@pytest.mark.asyncio
async def test_login_account_is_kept_when_member_belongs_to_another_tenant(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake)
    add_member(fake, tenant=TENANT_B, active=False)
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 204
    assert members_of(fake, str(TENANT_A)) == []
    assert len(members_of(fake, TENANT_B)) == 1
    assert fake.auth.admin.deleted == []
    assert audits[0]["metadata"]["auth_account_removed"] is False  # type: ignore[index]


@pytest.mark.asyncio
async def test_nobody_can_delete_their_own_account(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url(USER_A))
    assert response.status_code == 403
    assert [row["user_id"] for row in fake.rows["tenant_memberships"]] == [str(USER_A)]
    assert fake.auth.admin.deleted == []
    assert audits == []


@pytest.mark.asyncio
async def test_tenant_admin_cannot_be_deleted_through_staff_management(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake, role="TENANT_ADMIN")
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 403
    assert len(members_of(fake, str(TENANT_A))) == 1
    assert fake.auth.admin.deleted == []
    assert audits == []


@pytest.mark.asyncio
async def test_member_of_another_tenant_cannot_be_deleted(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake, tenant=TENANT_B)
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 403
    assert len(members_of(fake, TENANT_B)) == 1
    assert fake.auth.admin.deleted == []
    assert audits == []


@pytest.mark.parametrize("role", ["RECEPTIONIST", "PROFESSIONAL", "DRIVER"])
@pytest.mark.asyncio
async def test_non_managers_cannot_delete_members(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, role: str) -> None:
    fake = FakeAdminSupabase(role=role)
    add_member(fake)
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 403
    assert len(members_of(fake, str(TENANT_A))) == 1
    assert audits == []


@pytest.mark.asyncio
async def test_tenant_admin_without_aal2_cannot_delete_members(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="TENANT_ADMIN")
    add_member(fake)
    audits = prepare(fake, monkeypatch, aal="aal1")
    response = await client.delete(url())
    assert response.status_code == 403
    assert len(members_of(fake, str(TENANT_A))) == 1
    assert audits == []


def add_professional(fake: FakeAdminSupabase) -> None:
    fake.rows["professionals"].append({"id": "prof-1", "tenant_id": str(TENANT_A), "user_id": str(EMPLOYEE), "display_name": "Barbeiro Sintético", "is_active": True})


def add_appointment(fake: FakeAdminSupabase, *, status: str) -> None:
    fake.rows["appointments"].append({"id": str(uuid4()), "tenant_id": str(TENANT_A), "professional_id": "prof-1", "status": status, "starts_at": "2030-01-01T10:00:00+00:00", "ends_at": "2030-01-01T11:00:00+00:00"})


@pytest.mark.asyncio
async def test_professional_with_upcoming_appointments_cannot_be_deleted(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER", vertical_type="BARBEARIA", modules={"pets": False, "pickup_delivery": False})
    add_member(fake, role="PROFESSIONAL")
    add_professional(fake)
    add_appointment(fake, status="CONFIRMED")
    audits = prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 409
    assert len(members_of(fake, str(TENANT_A))) == 1
    assert fake.rows["professionals"][0]["is_active"] is True
    assert fake.auth.admin.deleted == []
    assert audits == []


@pytest.mark.asyncio
async def test_deleted_professional_is_retired_but_history_is_kept(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER", vertical_type="BARBEARIA", modules={"pets": False, "pickup_delivery": False})
    add_member(fake, role="PROFESSIONAL")
    add_professional(fake)
    add_appointment(fake, status="CANCELED")  # canceled bookings release the professional
    prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 204
    professional = fake.rows["professionals"][0]
    assert professional["is_active"] is False
    assert professional["user_id"] is None
    assert professional["display_name"] == "Barbeiro Sintético"
    assert len(fake.rows["appointments"]) == 1


@pytest.mark.parametrize(("pickup_status", "expected"), [("SCHEDULED", 409), ("EN_ROUTE_PICKUP", 409), ("DELIVERED", 204), ("CANCELED", 204)])
@pytest.mark.asyncio
async def test_driver_with_open_pickups_cannot_be_deleted(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, pickup_status: str, expected: int) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake, role="DRIVER")
    fake.rows["pickup_deliveries"].append({"id": str(uuid4()), "tenant_id": str(TENANT_A), "driver_user_id": str(EMPLOYEE), "status": pickup_status})
    prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == expected
    assert (len(members_of(fake, str(TENANT_A))) == 1) is (expected == 409)


@pytest.mark.asyncio
async def test_open_pickup_of_another_tenant_does_not_block_deletion(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER")
    add_member(fake, role="DRIVER")
    add_member(fake, role="DRIVER", tenant=TENANT_B)
    fake.rows["pickup_deliveries"].append({"id": str(uuid4()), "tenant_id": TENANT_B, "driver_user_id": str(EMPLOYEE), "status": "EN_ROUTE_PICKUP"})
    prepare(fake, monkeypatch)
    response = await client.delete(url())
    assert response.status_code == 204
    assert members_of(fake, str(TENANT_A)) == []
    assert len(members_of(fake, TENANT_B)) == 1
    assert fake.auth.admin.deleted == []
