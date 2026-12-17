from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.config import Settings
from app.core.logging import _redact
from app.main import app, create_app
from app.api.v1.endpoints.members import _guard_protected_target
from app.api.v1.schemas import TenantMemberCreate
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
        self.delete_requested = False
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

    def delete(self) -> "FakeQuery":
        self.delete_requested = True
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
        if self.delete_requested:
            for row in filtered:
                rows.remove(row)
            return SimpleNamespace(data=filtered)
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
            "services": [{"id": "a5000000-0000-4000-8000-000000000001", "tenant_id": str(TENANT_A), "duration_minutes": 60, "price_cents": 5000, "is_active": True}],
            "service_variants": [],
            "breed_service_rules": [],
            "tenant_breeds": [],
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
        assert self.name in {"create_appointment_if_available", "create_appointment_with_pickup_leg"}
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
                "leg": self.arguments.get("p_pickup_leg", "BOTH"),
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


@pytest.mark.parametrize("role", ["RECEPTIONIST", "PROFESSIONAL", "DRIVER"])
@pytest.mark.asyncio
async def test_non_managers_are_blocked_from_all_member_mutations(client: AsyncClient, role: str) -> None:
    fake = FakeSupabase(role=role)
    override_auth(fake)
    base = f"/api/v1/tenants/{TENANT_A}/members"
    responses = [
        await client.get(base),
        await client.post(base, json={"username": "sam.staff", "password": "Synthetic-123!", "display_name": "Staff", "role": "RECEPTIONIST"}),
        await client.patch(f"{base}/{USER_A}", json={"is_active": False}),
        await client.post(f"{base}/{USER_A}/reset-password", json={"password": "Synthetic-456!"}),
    ]
    assert [response.status_code for response in responses] == [403, 403, 403, 403]


def test_production_api_docs_are_disabled_by_default() -> None:
    settings = get_settings().model_copy(update={"APP_ENV": "production", "ENABLE_API_DOCS": False})
    production_app = create_app(settings)
    assert production_app.openapi_url is None
    assert all(getattr(route, "path", None) not in {"/docs", "/redoc", "/openapi.json"} for route in production_app.routes)


def test_production_api_docs_require_explicit_opt_in() -> None:
    settings = get_settings().model_copy(update={"APP_ENV": "production", "ENABLE_API_DOCS": True})
    assert create_app(settings).openapi_url == "/openapi.json"


def test_production_cors_defaults_to_the_three_official_hosts() -> None:
    settings = get_settings().model_copy(update={"APP_ENV": "production", "CORS_ORIGINS": ""})
    assert set(settings.cors_origins) == {
        "https://zuxoia.iadeveloper.cloud",
        "https://cliente.iadeveloper.cloud",
        "https://app.iadeveloper.cloud",
    }


def test_safe_runtime_defaults_to_production_without_api_docs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    settings = Settings(_env_file=None, SUPABASE_URL="https://unit-test.supabase.invalid", SUPABASE_ANON_KEY="anon", SUPABASE_SERVICE_ROLE_KEY="service")
    assert settings.APP_ENV == "production"
    assert settings.ENABLE_API_DOCS is False


@pytest.mark.asyncio
async def test_production_docs_endpoints_return_not_found() -> None:
    settings = get_settings().model_copy(update={"APP_ENV": "production", "ENABLE_API_DOCS": False})
    production_app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=production_app), base_url="http://testserver") as production_client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            response = await production_client.get(path)
            assert response.status_code == 404


def test_tenant_member_creation_requires_safe_local_username_and_password() -> None:
    payload = TenantMemberCreate(username="joao.silva", password="Synthetic-123!", display_name="João Silva", role="RECEPTIONIST")
    assert payload.username == "joao.silva"
    with pytest.raises(ValueError):
        TenantMemberCreate(username="joao@example.com", password="Synthetic-123!", display_name="João Silva", role="RECEPTIONIST")
    with pytest.raises(ValueError):
        TenantMemberCreate(username="joao", password="short", display_name="João Silva", role="RECEPTIONIST")


def test_manager_cannot_manage_tenant_admin_membership() -> None:
    admin = FakeSupabase(role="MANAGER")
    target = UUID("a0000000-0000-4000-8000-000000000099")
    admin.rows["tenant_memberships"].append({"id": str(uuid4()), "tenant_id": str(TENANT_A), "user_id": str(target), "role": "TENANT_ADMIN", "is_active": True})
    with pytest.raises(Exception) as error:
        _guard_protected_target(admin, TENANT_A, target)
    assert getattr(error.value, "status_code", None) == 403


def test_member_from_another_tenant_is_forbidden_not_resolved() -> None:
    admin = FakeSupabase(role="MANAGER")
    foreign = UUID("b0000000-0000-4000-8000-000000000055")
    admin.rows["tenant_memberships"].append({"id": str(uuid4()), "tenant_id": "b1000000-0000-4000-8000-000000000001", "user_id": str(foreign), "role": "RECEPTIONIST", "is_active": True})
    with pytest.raises(Exception) as error:
        _guard_protected_target(admin, TENANT_A, foreign, reset=True)
    assert getattr(error.value, "status_code", None) == 403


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
