from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.logging import _redact
from app.main import app
from app.security.auth import (
    AuthenticatedUser,
    decode_access_token,
    get_authenticated_supabase,
    get_current_user,
)

TENANT_A = UUID("a1000000-0000-4000-8000-000000000001")
USER_A = UUID("a0000000-0000-4000-8000-000000000001")


class FakeQuery:
    def __init__(self, client: "FakeSupabase", table: str) -> None:
        self.client = client
        self.table_name = table
        self.filters: dict[str, object] = {}
        self.insert_row: dict[str, object] | None = None
        self.update_row: dict[str, object] | None = None
        self.membership_filters: dict[str, list[object]] = {}

    def select(self, _: str) -> "FakeQuery":
        return self

    def eq(self, key: str, value: object) -> "FakeQuery":
        self.filters[key] = value
        return self

    def in_(self, key: str, values: list[object]) -> "FakeQuery":
        self.membership_filters[key] = values
        return self

    def lt(self, _: str, __: object) -> "FakeQuery":
        return self

    def gt(self, _: str, __: object) -> "FakeQuery":
        return self

    def gte(self, _: str, __: object) -> "FakeQuery":
        return self

    def limit(self, _: int) -> "FakeQuery":
        return self

    def order(self, _: str, **__: object) -> "FakeQuery":
        return self

    def insert(self, row: dict[str, object]) -> "FakeQuery":
        self.insert_row = row
        return self

    def update(self, row: dict[str, object]) -> "FakeQuery":
        self.update_row = row
        return self

    def execute(self) -> SimpleNamespace:
        if self.insert_row is not None:
            row = {"id": str(uuid4()), **self.insert_row}
            if self.table_name == "appointments":
                row.setdefault("status", "CONFIRMED")
            self.client.rows.setdefault(self.table_name, []).append(row)
            self.client.inserted.append((self.table_name, row))
            return SimpleNamespace(data=[row])

        rows = self.client.rows.get(self.table_name, [])
        filtered = [
            row for row in rows
            if all(str(row.get(key)) == str(value) for key, value in self.filters.items())
            and all(str(row.get(key)) in {str(item) for item in values} for key, values in self.membership_filters.items())
        ]
        if self.update_row is not None:
            for row in filtered:
                row.update(self.update_row)
            return SimpleNamespace(data=filtered)
        return SimpleNamespace(data=filtered)


class FakeSupabase:
    def __init__(
        self,
        *,
        role: str = "RECEPTIONIST",
        modules: dict[str, bool] | None = None,
        vertical_type: str = "PETSHOP",
        membership_active: bool = True,
        platform_roles: list[str] | None = None,
    ) -> None:
        self.inserted: list[tuple[str, dict[str, object]]] = []
        self.rows = {
            "tenant_memberships": [
                {"tenant_id": str(TENANT_A), "user_id": str(USER_A), "role": role, "is_active": membership_active}
            ] if membership_active else [],
            "tenants": [
                {
                    "id": str(TENANT_A),
                    "name": "Pet Shop Sintético",
                    "vertical_type": vertical_type,
                    "enabled_modules": modules if modules is not None else {"pets": True, "pickup_delivery": True},
                    "timezone": "America/Sao_Paulo",
                    "max_concurrent_appointments": 1,
                    "is_active": True,
                }
            ],
            "platform_users": [
                {"user_id": str(USER_A), "role": role, "is_active": True}
                for role in (platform_roles or [])
            ],
            "services": [],
            "customers": [],
            "pets": [],
            "appointments": [],
            "pickup_deliveries": [],
            "knowledge_base_entries": [],
            "tenant_business_hours": [],
        }

    def table(self, name: str) -> FakeQuery:
        return FakeQuery(self, name)

class FakeRPC:
    def __init__(self, client: FakeSupabase, name: str, arguments: dict[str, object]) -> None:
        self.client, self.name, self.arguments = client, name, arguments

    def execute(self) -> SimpleNamespace:
        assert self.name == "create_appointment_if_available"
        appointment = {
            "id": str(uuid4()),
            "tenant_id": self.arguments["p_tenant_id"],
            "customer_id": self.arguments["p_customer_id"],
            "pet_id": self.arguments["p_pet_id"],
            "service_id": self.arguments["p_service_id"],
            "professional_id": self.arguments["p_professional_id"],
            "starts_at": self.arguments["p_starts_at"],
            "ends_at": self.arguments["p_ends_at"],
            "status": "CONFIRMED",
            "requires_pickup": self.arguments["p_requires_pickup"],
        }
        self.client.rows["appointments"].append(appointment)
        self.client.inserted.append(("appointments", appointment))
        if self.arguments["p_requires_pickup"]:
            delivery = {
                "id": str(uuid4()),
                "tenant_id": self.arguments["p_tenant_id"],
                "appointment_id": appointment["id"],
                "driver_user_id": None,
                "address_line": self.arguments["p_pickup_address"],
                "notes": self.arguments["p_pickup_notes"],
                "status": "SCHEDULED",
            }
            self.client.rows["pickup_deliveries"].append(delivery)
            self.client.inserted.append(("pickup_deliveries", delivery))
        return SimpleNamespace(data=[appointment])


def make_user(*, role: str = "RECEPTIONIST", aal: str = "aal1") -> AuthenticatedUser:
    del role  # Tenant roles are resolved from the database, not JWT claims.
    return AuthenticatedUser(
        sub=USER_A,
        exp=int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        iss="https://unit-test.supabase.invalid/auth/v1",
        aud="authenticated",
        role="authenticated",
        aal=aal,
        amr=[{"method": "password", "timestamp": int(datetime.now(UTC).timestamp())}],
        access_token="synthetic-test-token",
    )


def override_auth(fake: FakeSupabase, *, user: AuthenticatedUser | None = None) -> None:
    app.dependency_overrides[get_current_user] = lambda: user or make_user()
    app.dependency_overrides[get_authenticated_supabase] = lambda: fake


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_supabase_hs256_token_claims_are_validated() -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(USER_A),
            "iss": settings.supabase_issuer,
            "aud": "authenticated",
            "role": "authenticated",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "iat": int(now.timestamp()),
            "aal": "aal2",
            "amr": [{"method": "totp", "timestamp": int(now.timestamp())}],
        },
        settings.SUPABASE_JWT_SECRET.get_secret_value(),
        algorithm="HS256",
    )
    claims = decode_access_token(token, settings)
    assert claims["sub"] == str(USER_A)
    assert claims["aal"] == "aal2"
    assert claims["amr"][0]["method"] == "totp"

    service_role_token = jwt.encode(
        {
            "sub": str(USER_A),
            "iss": settings.supabase_issuer,
            "aud": "authenticated",
            "role": "service_role",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        settings.SUPABASE_JWT_SECRET.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(ValueError):
        decode_access_token(service_role_token, settings)


def test_log_redaction_masks_credentials_jwts_and_phone_numbers() -> None:
    message = (
        "Authorization=Bearer eyJhbGci.eyJzdWI.abc "
        "SUPABASE_SERVICE_ROLE_KEY=service-secret +5511999990001"
    )
    redacted = _redact(message)
    assert "eyJhbGci" not in redacted
    assert "service-secret" not in redacted
    assert "+5511999990001" not in redacted
    assert "***0001" in redacted


@pytest.mark.asyncio
async def test_missing_or_invalid_bearer_token_returns_401(client: AsyncClient) -> None:
    missing = await client.get("/api/v1/me")
    invalid = await client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert "stack" not in invalid.text.lower()


@pytest.mark.asyncio
async def test_unlinked_or_inactive_tenant_returns_403(client: AsyncClient) -> None:
    fake = FakeSupabase(membership_active=False)
    override_auth(fake)
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/services")
    assert response.status_code == 403
    assert fake.inserted == []


@pytest.mark.asyncio
async def test_me_returns_database_roles_and_enabled_modules(client: AsyncClient) -> None:
    fake = FakeSupabase(role="MANAGER", modules={"pets": True, "pickup_delivery": False})
    override_auth(fake)
    response = await client.get("/api/v1/me")
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(USER_A)
    assert body["tenant_memberships"][0]["role"] == "MANAGER"
    assert body["tenant_memberships"][0]["enabled_modules"]["pickup_delivery"] is False


@pytest.mark.asyncio
async def test_tenant_admin_without_aal2_cannot_create_service(client: AsyncClient) -> None:
    fake = FakeSupabase(role="TENANT_ADMIN")
    override_auth(fake, user=make_user(aal="aal1"))
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/services",
        json={"name": "Banho sintético", "duration_minutes": 60, "price_cents": 5000},
    )
    assert response.status_code == 403
    assert fake.inserted == []


@pytest.mark.asyncio
async def test_tenant_admin_with_aal2_can_create_service(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def record_audit(**_: object) -> None:
        return None

    monkeypatch.setattr("app.api.v1.endpoints.services.record_audit_log", record_audit)
    fake = FakeSupabase(role="TENANT_ADMIN")
    override_auth(fake, user=make_user(aal="aal2"))
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/services",
        json={"name": "Banho sintético", "duration_minutes": 60, "price_cents": 5000},
    )
    assert response.status_code == 201
    assert fake.inserted[0][1]["tenant_id"] == str(TENANT_A)


@pytest.mark.asyncio
async def test_platform_owner_without_aal2_cannot_mutate_tenant(client: AsyncClient) -> None:
    fake = FakeSupabase(role="MANAGER", platform_roles=["PLATFORM_OWNER"])
    override_auth(fake, user=make_user(aal="aal1"))
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/services",
        json={"name": "Banho sintético", "duration_minutes": 60, "price_cents": 5000},
    )
    assert response.status_code == 403
    assert fake.inserted == []


@pytest.mark.asyncio
async def test_disabled_pets_module_returns_403(client: AsyncClient) -> None:
    fake = FakeSupabase(modules={"pets": False, "pickup_delivery": False})
    override_auth(fake)
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/pets")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_request_body_cannot_override_tenant_id(client: AsyncClient) -> None:
    fake = FakeSupabase(role="RECEPTIONIST")
    override_auth(fake)
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/customers",
        json={
            "tenant_id": "b1000000-0000-4000-8000-000000000001",
            "full_name": "Tutor sintético",
            "phone_e164": "+5511999990001",
        },
    )
    assert response.status_code == 422
    assert fake.inserted == []


def _appointment_payload(*, include_pet: bool) -> dict[str, object]:
    payload: dict[str, object] = {
        "customer_id": "a3000000-0000-4000-8000-000000000001",
        "service_id": "a5000000-0000-4000-8000-000000000001",
        "starts_at": "2030-01-01T10:00:00-03:00",
        "ends_at": "2030-01-01T11:00:00-03:00",
    }
    if include_pet:
        payload["pet_id"] = "a4000000-0000-4000-8000-000000000001"
    return payload


@pytest.mark.asyncio
async def test_petshop_appointment_requires_pet_id(client: AsyncClient) -> None:
    fake = FakeSupabase(vertical_type="PETSHOP")
    override_auth(fake)
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/appointments",
        json=_appointment_payload(include_pet=False),
    )
    assert response.status_code == 422
    assert fake.inserted == []


@pytest.mark.asyncio
async def test_barbershop_can_create_appointment_without_pet(client: AsyncClient) -> None:
    fake = FakeSupabase(vertical_type="BARBEARIA", modules={"pets": False, "pickup_delivery": False})
    override_auth(fake)
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/appointments",
        json=_appointment_payload(include_pet=False),
    )
    assert response.status_code == 201
    assert response.json()["pet_id"] is None
    assert fake.inserted[0][1]["tenant_id"] == str(TENANT_A)


@pytest.mark.asyncio
async def test_receptionist_cannot_manage_tenant_members(client: AsyncClient) -> None:
    fake = FakeSupabase(role="RECEPTIONIST")
    override_auth(fake)
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/members")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_tenant_admin_member_management_requires_aal2(client: AsyncClient) -> None:
    fake = FakeSupabase(role="TENANT_ADMIN")
    override_auth(fake, user=make_user(aal="aal1"))
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/members")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_pickup_flag_requires_enabled_module(client: AsyncClient) -> None:
    fake = FakeSupabase(modules={"pets": True, "pickup_delivery": False})
    override_auth(fake)
    payload = _appointment_payload(include_pet=True)
    payload["requires_pickup"] = True
    response = await client.post(
        f"/api/v1/tenants/{TENANT_A}/appointments",
        json=payload,
    )
    assert response.status_code == 403
    assert fake.inserted == []
