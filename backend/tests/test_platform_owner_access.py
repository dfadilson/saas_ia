"""Platform owner full access, team deletion rules and client (tenant) deactivation/deletion (synthetic data only)."""
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.api.v1.endpoints.whatsapp as whatsapp_endpoint
from app.api.v1.endpoints.whatsapp_channel import get_evolution_adapter, instance_name_for
from app.core.supabase import get_service_supabase_client
from app.main import app
from test_api_security import TENANT_A, USER_A, FakeSupabase, make_user, override_auth
from test_member_deletion import EMPLOYEE, FakeAdminSupabase, add_member
from test_whatsapp_channel import FakeEvolution

TENANT_B = UUID("b1000000-0000-4000-8000-000000000001")
TENANT_C = UUID("c1000000-0000-4000-8000-000000000001")


class RpcError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class FakePlatformSupabase(FakeAdminSupabase):
    """Adds the delete-tenant RPC with the database rules (inactive only) so the endpoint flow can be tested."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.rpc_calls: list[str] = []
        self.rpc_error: str | None = None
        self.rows["whatsapp_channels"] = []

    def rpc(self, name: str, arguments: dict[str, object]) -> SimpleNamespace:
        client = self

        class Call:
            def execute(self) -> SimpleNamespace:
                client.rpc_calls.append(str(arguments["p_tenant_id"]))
                if client.rpc_error:
                    raise RpcError(client.rpc_error)
                for table, rows in client.rows.items():
                    if table == "tenants":
                        rows[:] = [row for row in rows if str(row["id"]) != str(arguments["p_tenant_id"])]
                    elif rows and "tenant_id" in rows[0]:
                        rows[:] = [row for row in rows if str(row["tenant_id"]) != str(arguments["p_tenant_id"])]
                return SimpleNamespace(data=None)

        return Call()  # type: ignore[return-value]


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def tenant_row(tenant: UUID, name: str, *, active: bool = True, slug: str | None = None) -> dict[str, object]:
    return {"id": str(tenant), "name": name, "slug": slug or name.lower().replace(" ", "-"), "vertical_type": "PETSHOP", "enabled_modules": {"pets": True}, "timezone": "America/Sao_Paulo", "is_active": active, "created_at": "2026-12-01T00:00:00Z"}


def setup(fake: FakeSupabase, monkeypatch: pytest.MonkeyPatch, *, aal: str = "aal2", adapter: FakeEvolution | None = None) -> list[dict[str, object]]:
    audits: list[dict[str, object]] = []

    async def record_audit(**kwargs: object) -> None:
        audits.append(kwargs)

    for module in ("members", "platform"):
        monkeypatch.setattr(f"app.api.v1.endpoints.{module}.record_audit_log", record_audit)
    override_auth(fake, user=make_user(aal=aal))
    app.dependency_overrides[get_service_supabase_client] = lambda: fake
    app.dependency_overrides[get_evolution_adapter] = lambda: adapter or FakeEvolution()
    return audits


# --- Platform owner reaches any tenant (no membership needed), only with MFA ---

@pytest.mark.asyncio
async def test_platform_owner_with_mfa_opens_tenant_without_membership(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"])
    setup(fake, monkeypatch)
    response = await client.get(f"/api/v1/tenants/{TENANT_A}/customers")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_platform_owner_without_mfa_gets_no_tenant_access(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"])
    setup(fake, monkeypatch, aal="aal1")
    assert (await client.get(f"/api/v1/tenants/{TENANT_A}/customers")).status_code == 403


@pytest.mark.asyncio
async def test_user_without_membership_or_platform_role_is_still_denied(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSupabase(role="MANAGER", membership_active=False)
    setup(fake, monkeypatch)
    assert (await client.get(f"/api/v1/tenants/{TENANT_A}/customers")).status_code == 403


@pytest.mark.asyncio
async def test_platform_staff_other_than_owner_gets_no_tenant_access(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSupabase(role="MANAGER", membership_active=False)
    fake.rows["platform_users"] = [{"user_id": str(USER_A), "role": "PLATFORM_SUPPORT", "is_active": True}]
    setup(fake, monkeypatch)
    assert (await client.get(f"/api/v1/tenants/{TENANT_A}/customers")).status_code == 403


# --- /me: switcher lists every active tenant for the platform owner ---

def me_fake(**kwargs: object) -> FakeSupabase:
    fake = FakeSupabase(**kwargs)  # type: ignore[arg-type]
    fake.rows["tenants"] = [tenant_row(TENANT_A, "Pet Shop A"), tenant_row(TENANT_B, "Barbearia B"), tenant_row(TENANT_C, "Inativo C", active=False)]
    return fake


@pytest.mark.asyncio
async def test_me_lists_all_active_tenants_for_platform_owner_with_mfa(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = me_fake(role="RECEPTIONIST", platform_roles=["PLATFORM_OWNER"])
    setup(fake, monkeypatch)
    body = (await client.get("/api/v1/me")).json()
    by_id = {item["tenant_id"]: item for item in body["tenant_memberships"]}
    assert set(by_id) == {str(TENANT_A), str(TENANT_B)}  # inactive tenant is not listed
    assert all(item["role"] == "TENANT_ADMIN" for item in by_id.values())  # even where the owner is only a receptionist
    assert by_id[str(TENANT_A)]["via_platform"] is False and by_id[str(TENANT_B)]["via_platform"] is True


@pytest.mark.asyncio
async def test_me_without_mfa_keeps_only_own_memberships(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = me_fake(role="RECEPTIONIST", platform_roles=["PLATFORM_OWNER"])
    setup(fake, monkeypatch, aal="aal1")
    body = (await client.get("/api/v1/me")).json()
    assert [item["tenant_id"] for item in body["tenant_memberships"]] == [str(TENANT_A)]
    assert body["tenant_memberships"][0]["role"] == "RECEPTIONIST"


@pytest.mark.asyncio
async def test_me_for_regular_user_is_unchanged(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = me_fake(role="MANAGER")
    setup(fake, monkeypatch)
    body = (await client.get("/api/v1/me")).json()
    assert [item["tenant_id"] for item in body["tenant_memberships"]] == [str(TENANT_A)]
    assert body["tenant_memberships"][0]["via_platform"] is False


# --- Team deletion ---

def member_url(user_id: UUID = EMPLOYEE) -> str:
    return f"/api/v1/tenants/{TENANT_A}/members/{user_id}"


@pytest.mark.asyncio
async def test_platform_owner_can_delete_a_tenant_admin_when_another_admin_remains(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"])
    add_member(fake, role="TENANT_ADMIN")
    fake.rows["tenant_memberships"].append({"id": str(uuid4()), "tenant_id": str(TENANT_A), "user_id": str(uuid4()), "role": "TENANT_ADMIN", "is_active": True})
    audits = setup(fake, monkeypatch)
    assert (await client.delete(member_url())).status_code == 204
    assert all(row["user_id"] != str(EMPLOYEE) for row in fake.rows["tenant_memberships"])
    assert audits[0]["action"] == "tenant_member.delete" and audits[0]["metadata"]["role"] == "TENANT_ADMIN"  # type: ignore[index]


@pytest.mark.asyncio
async def test_last_active_admin_cannot_be_deleted_even_by_platform_owner(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"])
    add_member(fake, role="TENANT_ADMIN")
    setup(fake, monkeypatch)
    response = await client.delete(member_url())
    assert response.status_code == 409 and "administrador ativo" in response.json()["detail"]
    assert any(row["user_id"] == str(EMPLOYEE) for row in fake.rows["tenant_memberships"])


@pytest.mark.asyncio
async def test_platform_accounts_stay_protected_from_member_deletion(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"])
    add_member(fake, role="MANAGER")
    fake.rows["platform_users"].append({"user_id": str(EMPLOYEE), "role": "PLATFORM_OWNER", "is_active": True})
    setup(fake, monkeypatch)
    assert (await client.delete(member_url())).status_code == 403


@pytest.mark.asyncio
async def test_tenant_admin_with_mfa_deletes_staff_and_another_admin(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="TENANT_ADMIN")
    manager = add_member(fake, role="MANAGER")
    setup(fake, monkeypatch)
    assert (await client.delete(member_url())).status_code == 204
    assert manager not in fake.rows["tenant_memberships"]

    other_admin = UUID("a0000000-0000-4000-8000-0000000000e2")
    fake.rows["tenant_memberships"].append({"id": str(uuid4()), "tenant_id": str(TENANT_A), "user_id": str(other_admin), "role": "TENANT_ADMIN", "is_active": True})
    assert (await client.delete(member_url(other_admin))).status_code == 204  # another administrator may be removed; the actor remains
    assert [row["user_id"] for row in fake.rows["tenant_memberships"]] == [str(USER_A)]


@pytest.mark.asyncio
async def test_platform_owner_cannot_delete_a_member_of_another_tenant_through_this_tenant(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAdminSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"])
    add_member(fake, role="MANAGER", tenant=str(TENANT_B))
    setup(fake, monkeypatch)
    assert (await client.delete(member_url())).status_code == 403
    assert len([row for row in fake.rows["tenant_memberships"] if row["tenant_id"] == str(TENANT_B)]) == 1


# --- Deactivate / reactivate / delete clients ---

def platform_fake(*, active: bool = True, **kwargs: object) -> FakePlatformSupabase:
    fake = FakePlatformSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"], **kwargs)  # type: ignore[arg-type]
    fake.rows["tenants"] = [tenant_row(TENANT_A, "Pet Shop A", active=active, slug="pet-a"), tenant_row(TENANT_B, "Barbearia B", slug="barb-b")]
    return fake


@pytest.mark.asyncio
async def test_owner_deactivates_and_reactivates_a_tenant_without_touching_others(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = platform_fake()
    audits = setup(fake, monkeypatch)
    response = await client.patch(f"/api/v1/platform/tenants/{TENANT_A}", json={"is_active": False})
    assert response.status_code == 200 and response.json()["is_active"] is False
    assert [row["is_active"] for row in fake.rows["tenants"]] == [False, True]
    assert (await client.patch(f"/api/v1/platform/tenants/{TENANT_A}", json={"is_active": True})).json()["is_active"] is True
    assert [audit["action"] for audit in audits] == ["tenant.deactivate", "tenant.activate"]
    assert (await client.patch(f"/api/v1/platform/tenants/{uuid4()}", json={"is_active": False})).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["patch", "delete"])
async def test_only_platform_owner_with_mfa_manages_tenant_lifecycle(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    kwargs = {"json": {"is_active": False}} if method == "patch" else {"params": {"confirm_slug": "pet-a"}}
    tenant_admin = FakePlatformSupabase(role="TENANT_ADMIN")
    tenant_admin.rows["tenants"] = [tenant_row(TENANT_A, "Pet Shop A", active=False, slug="pet-a")]
    setup(tenant_admin, monkeypatch)
    assert (await client.request(method, f"/api/v1/platform/tenants/{TENANT_A}", **kwargs)).status_code == 403
    owner = platform_fake(active=False)
    setup(owner, monkeypatch, aal="aal1")
    assert (await client.request(method, f"/api/v1/platform/tenants/{TENANT_A}", **kwargs)).status_code == 403
    assert owner.rpc_calls == [] and tenant_admin.rpc_calls == []


@pytest.mark.asyncio
async def test_active_tenant_cannot_be_deleted(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = platform_fake(active=True)
    setup(fake, monkeypatch)
    response = await client.delete(f"/api/v1/platform/tenants/{TENANT_A}", params={"confirm_slug": "pet-a"})
    assert response.status_code == 409 and fake.rpc_calls == []


@pytest.mark.asyncio
async def test_delete_requires_the_exact_slug(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = platform_fake(active=False)
    setup(fake, monkeypatch)
    assert (await client.delete(f"/api/v1/platform/tenants/{TENANT_A}", params={"confirm_slug": "barb-b"})).status_code == 422
    assert (await client.delete(f"/api/v1/platform/tenants/{TENANT_A}")).status_code == 422
    assert fake.rpc_calls == []


@pytest.mark.asyncio
async def test_delete_removes_only_that_tenant_and_cleans_exclusive_accounts(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = platform_fake(active=False)
    exclusive, shared, platform_user = uuid4(), uuid4(), uuid4()
    for user_id, tenant in ((exclusive, TENANT_A), (shared, TENANT_A), (shared, TENANT_B), (platform_user, TENANT_A)):
        fake.rows["tenant_memberships"].append({"id": str(uuid4()), "tenant_id": str(tenant), "user_id": str(user_id), "role": "MANAGER", "is_active": True})
    fake.rows["platform_users"].append({"user_id": str(platform_user), "role": "PLATFORM_OWNER", "is_active": True})
    fake.rows["whatsapp_channels"] = [
        {"id": "ch-a", "tenant_id": str(TENANT_A), "provider": "EVOLUTION_API", "instance_name": instance_name_for(TENANT_A)},
        {"id": "ch-b", "tenant_id": str(TENANT_B), "provider": "EVOLUTION_API", "instance_name": instance_name_for(TENANT_B)},
    ]
    adapter = FakeEvolution()
    audits = setup(fake, monkeypatch, adapter=adapter)

    response = await client.delete(f"/api/v1/platform/tenants/{TENANT_A}", params={"confirm_slug": "pet-a"})

    assert response.status_code == 204
    assert fake.rpc_calls == [str(TENANT_A)]
    assert [row["id"] for row in fake.rows["tenants"]] == [str(TENANT_B)]
    assert [row["tenant_id"] for row in fake.rows["whatsapp_channels"]] == [str(TENANT_B)]
    assert fake.auth.admin.deleted == [str(exclusive)]  # shared and platform accounts survive
    assert adapter.logouts == [instance_name_for(TENANT_A)] and adapter.deleted == [instance_name_for(TENANT_A)]
    assert audits[-1]["action"] == "tenant.delete" and audits[-1]["tenant_id"] == TENANT_A


@pytest.mark.asyncio
async def test_legacy_whatsapp_instance_is_not_deleted_with_the_tenant(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = platform_fake(active=False)
    fake.rows["whatsapp_channels"] = [{"id": "ch-a", "tenant_id": str(TENANT_A), "provider": "EVOLUTION_API", "instance_name": "instancia-antiga"}]
    adapter = FakeEvolution()
    setup(fake, monkeypatch, adapter=adapter)
    assert (await client.delete(f"/api/v1/platform/tenants/{TENANT_A}", params={"confirm_slug": "pet-a"})).status_code == 204
    assert adapter.logouts == [] and adapter.deleted == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "expected"), [("42501", 403), ("23514", 409), ("P0002", 404), ("XX000", 503)])
async def test_database_refusals_become_clear_http_errors_and_keep_everything(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, code: str, expected: int) -> None:
    fake = platform_fake(active=False)
    fake.rpc_error = code
    adapter = FakeEvolution()
    audits = setup(fake, monkeypatch, adapter=adapter)
    response = await client.delete(f"/api/v1/platform/tenants/{TENANT_A}", params={"confirm_slug": "pet-a"})
    assert response.status_code == expected
    assert adapter.deleted == [] and fake.auth.admin.deleted == [] and audits == []


# --- WhatsApp webhook ignores deactivated tenants ---

@pytest.mark.asyncio
async def test_webhook_ignores_messages_of_deactivated_tenant(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib
    fake = FakeSupabase()
    fake.rows["tenants"][0]["is_active"] = False
    fake.rows["whatsapp_channels"] = [{"id": "channel-a", "tenant_id": str(TENANT_A), "instance_name": "synthetic", "provider": "EVOLUTION_API", "is_active": True, "webhook_secret_hash": hashlib.sha256(b"hook").hexdigest()}]
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    payload = {"event": "messages.upsert", "instance": "synthetic", "data": {"key": {"id": "m1", "remoteJid": "5511999990001@s.whatsapp.net", "fromMe": False}, "message": {"conversation": "oi"}}}
    response = await client.post("/api/v1/webhooks/evolution", json=payload, headers={"x-webhook-secret": "hook"})
    assert response.status_code == 200 and response.json()["processed"] == 0
    assert fake.inserted == []
