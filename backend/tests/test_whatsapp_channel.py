"""Per-tenant WhatsApp connection (QR code): permissions, tenant isolation and secret handling (synthetic data only)."""
import hashlib
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError

import app.api.v1.endpoints.whatsapp as whatsapp_endpoint
from app.api.v1.endpoints.whatsapp_channel import get_evolution_adapter, instance_name_for
from app.core.config import Settings
from app.core.supabase import get_service_supabase_client
from app.integrations.whatsapp.evolution import EvolutionAPIAdapter, EvolutionError
from app.main import app
from test_api_security import TENANT_A, FakeSupabase, make_user, override_auth

TENANT_B = UUID("b1000000-0000-4000-8000-000000000001")
HOOK_URL = "http://fastapi.invalid/api/v1/webhooks/evolution"
QR = "data:image/png;base64," + "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo="
NAME_A = instance_name_for(TENANT_A)
NAME_B = instance_name_for(TENANT_B)
BASE = f"/api/v1/tenants/{TENANT_A}/whatsapp/channel"


class FakeEvolution:
    def __init__(self, *, state: str = "close", exists: bool = False, configured: bool = True, qr: str | None = QR, down: bool = False, create_fails: bool = False) -> None:
        self.is_configured = configured
        self.settings = SimpleNamespace(EVOLUTION_WEBHOOK_URL=HOOK_URL)
        self.state, self.exists, self.qr, self.down, self.create_fails = state, exists, qr, down, create_fails
        self.created: list[tuple[str, str]] = []
        self.webhooks: list[tuple[str, str]] = []
        self.connects: list[str] = []
        self.logouts: list[str] = []
        self.deleted: list[str] = []

    async def create_instance(self, name: str, url: str) -> None:
        if self.create_fails:
            raise EvolutionError("unavailable")
        if self.exists:
            raise EvolutionError("exists", 403)
        self.created.append((name, url))

    async def set_webhook(self, name: str, url: str) -> None:
        self.webhooks.append((name, url))

    async def connect_instance(self, name: str) -> dict[str, str | None]:
        self.connects.append(name)
        return {"qr_code": self.qr, "pairing_code": None}

    async def connection_state(self, name: str) -> str:
        if self.down:
            raise EvolutionError("unavailable")
        return self.state

    async def logout_instance(self, name: str) -> None:
        self.logouts.append(name)

    async def delete_instance(self, name: str) -> None:
        self.deleted.append(name)


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def channel_row(tenant: UUID, name: str, *, status: str = "DISCONNECTED", active: bool = True, secret: str = "unused") -> dict[str, object]:
    return {
        "id": f"channel-{name}", "tenant_id": str(tenant), "provider": "EVOLUTION_API", "instance_name": name,
        "is_active": active, "connection_status": status, "connection_updated_at": None,
        "webhook_secret_hash": hashlib.sha256(secret.encode()).hexdigest(),
    }


def prepare(fake: FakeSupabase, adapter: FakeEvolution, monkeypatch: pytest.MonkeyPatch, *, aal: str = "aal1") -> list[dict[str, object]]:
    audits: list[dict[str, object]] = []

    async def record_audit(**kwargs: object) -> None:
        audits.append(kwargs)

    monkeypatch.setattr("app.api.v1.endpoints.whatsapp_channel.record_audit_log", record_audit)
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: fake)
    override_auth(fake, user=make_user(aal=aal))
    app.dependency_overrides[get_service_supabase_client] = lambda: fake
    app.dependency_overrides[get_evolution_adapter] = lambda: adapter
    return audits


def fake_with_channels(*rows: dict[str, object], role: str = "MANAGER") -> FakeSupabase:
    fake = FakeSupabase(role=role)
    fake.rows["whatsapp_channels"] = list(rows)
    return fake


def rows_of(fake: FakeSupabase, tenant: UUID) -> list[dict[str, object]]:
    return [row for row in fake.rows["whatsapp_channels"] if row["tenant_id"] == str(tenant)]


@pytest.mark.asyncio
async def test_connect_provisions_isolated_instance_with_hashed_per_channel_secret(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    other = channel_row(TENANT_B, NAME_B, status="CONNECTED")
    fake = fake_with_channels(other)
    adapter = FakeEvolution()
    audits = prepare(fake, adapter, monkeypatch)

    response = await client.post(f"{BASE}/connect")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "CONNECTING" and body["qr_code"] == QR
    (mine,) = rows_of(fake, TENANT_A)
    assert mine["instance_name"] == NAME_A and mine["is_active"] is True
    (name, url), = adapter.created
    assert name == NAME_A and url.startswith(f"{HOOK_URL}?secret=")
    secret = url.split("secret=", 1)[1]
    assert len(secret) >= 32
    assert mine["webhook_secret_hash"] == hashlib.sha256(secret.encode()).hexdigest()
    assert secret not in response.text and "webhook_secret_hash" not in response.text
    assert rows_of(fake, TENANT_B) == [other] and other["connection_status"] == "CONNECTED"
    assert [audit["action"] for audit in audits] == ["whatsapp.channel.provision"]
    assert audits[0]["tenant_id"] == TENANT_A


@pytest.mark.asyncio
async def test_two_tenants_never_share_an_instance_or_secret(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(channel_row(TENANT_B, NAME_B, secret="tenant-b-secret"))
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch)
    await client.post(f"{BASE}/connect")
    (mine,) = rows_of(fake, TENANT_A)
    assert NAME_A != NAME_B
    assert mine["webhook_secret_hash"] != hashlib.sha256(b"tenant-b-secret").hexdigest()
    assert adapter.created[0][0] == NAME_A and all(NAME_B not in call[0] for call in adapter.created)


@pytest.mark.asyncio
async def test_url_secret_authenticates_only_its_own_channel_and_updates_status(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    other = channel_row(TENANT_B, NAME_B, status="DISCONNECTED", secret="tenant-b-secret")
    fake = fake_with_channels(other)
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch)
    await client.post(f"{BASE}/connect")
    secret = adapter.created[0][1].split("secret=", 1)[1]
    payload = {"event": "connection.update", "instance": NAME_A, "data": {"state": "open", "tenant_id": str(TENANT_B)}}

    assert (await client.post("/api/v1/webhooks/evolution?secret=wrong", json=payload)).status_code == 401
    assert (await client.post("/api/v1/webhooks/evolution?secret=tenant-b-secret", json=payload)).status_code == 401
    assert (await client.post("/api/v1/webhooks/evolution", json=payload)).status_code == 401

    ok = await client.post(f"/api/v1/webhooks/evolution?secret={secret}", json=payload, headers={"apikey": "provider-own-instance-key"})
    assert ok.status_code == 200 and ok.json() == {"accepted": True, "processed": 0}
    (mine,) = rows_of(fake, TENANT_A)
    assert mine["connection_status"] == "CONNECTED"
    assert other["connection_status"] == "DISCONNECTED"  # payload tenant_id is ignored


@pytest.mark.asyncio
async def test_connection_update_for_unknown_state_changes_nothing(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    row = channel_row(TENANT_A, NAME_A, status="CONNECTED", secret="s3cret")
    fake = fake_with_channels(row)
    prepare(fake, FakeEvolution(), monkeypatch)
    response = await client.post("/api/v1/webhooks/evolution?secret=s3cret", json={"event": "CONNECTION_UPDATE", "instance": NAME_A, "data": {"state": "weird"}})
    assert response.status_code == 200 and row["connection_status"] == "CONNECTED"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["RECEPTIONIST", "PROFESSIONAL", "DRIVER"])
async def test_non_managers_cannot_use_channel_endpoints(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, role: str) -> None:
    fake = fake_with_channels(channel_row(TENANT_A, NAME_A), role=role)
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch)
    assert (await client.get(BASE)).status_code == 403
    assert (await client.post(f"{BASE}/connect")).status_code == 403
    assert (await client.post(f"{BASE}/disconnect")).status_code == 403
    assert not adapter.created and not adapter.connects and not adapter.logouts


@pytest.mark.asyncio
async def test_tenant_admin_needs_mfa(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(role="TENANT_ADMIN")
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch, aal="aal1")
    assert (await client.post(f"{BASE}/connect")).status_code == 403
    assert not adapter.created
    prepare(fake, adapter, monkeypatch, aal="aal2")
    assert (await client.post(f"{BASE}/connect")).status_code == 200


@pytest.mark.asyncio
async def test_user_of_another_tenant_cannot_touch_this_tenants_channel(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(channel_row(TENANT_B, NAME_B))
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch)
    response = await client.post(f"/api/v1/tenants/{TENANT_B}/whatsapp/channel/disconnect")
    assert response.status_code == 403
    assert not adapter.logouts


@pytest.mark.asyncio
async def test_already_connected_instance_returns_status_without_qr(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(channel_row(TENANT_A, NAME_A, status="CONNECTING"))
    adapter = FakeEvolution(state="open")
    prepare(fake, adapter, monkeypatch)
    body = (await client.post(f"{BASE}/connect")).json()
    assert body["status"] == "CONNECTED" and body["qr_code"] is None
    assert adapter.connects == [] and adapter.created == []


@pytest.mark.asyncio
async def test_status_reads_live_state_and_survives_provider_downtime(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    row = channel_row(TENANT_A, NAME_A, status="CONNECTING")
    fake = fake_with_channels(row)
    prepare(fake, FakeEvolution(state="open"), monkeypatch)
    assert (await client.get(BASE)).json()["status"] == "CONNECTED" and row["connection_status"] == "CONNECTED"
    prepare(fake, FakeEvolution(down=True), monkeypatch)
    body = (await client.get(BASE)).json()
    assert body["status"] == "CONNECTED" and body["provider_reachable"] is False


@pytest.mark.asyncio
async def test_status_for_tenant_without_channel(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(channel_row(TENANT_B, NAME_B, status="CONNECTED"))
    prepare(fake, FakeEvolution(), monkeypatch)
    body = (await client.get(BASE)).json()
    assert body["configured"] is False and body["status"] == "DISCONNECTED"


@pytest.mark.asyncio
async def test_disconnect_logs_out_only_this_tenants_instance(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    mine = channel_row(TENANT_A, NAME_A, status="CONNECTED")
    other = channel_row(TENANT_B, NAME_B, status="CONNECTED")
    fake = fake_with_channels(mine, other)
    adapter = FakeEvolution()
    audits = prepare(fake, adapter, monkeypatch)
    response = await client.post(f"{BASE}/disconnect")
    assert response.status_code == 200 and response.json()["status"] == "DISCONNECTED"
    assert adapter.logouts == [NAME_A]
    assert mine["connection_status"] == "DISCONNECTED" and other["connection_status"] == "CONNECTED"
    assert [audit["action"] for audit in audits] == ["whatsapp.channel.disconnect"]


@pytest.mark.asyncio
async def test_disconnect_without_channel_is_404(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(channel_row(TENANT_B, NAME_B))
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch)
    assert (await client.post(f"{BASE}/disconnect")).status_code == 404
    assert adapter.logouts == []


@pytest.mark.asyncio
async def test_existing_instance_gets_its_webhook_rearmed_with_the_new_secret(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels()
    adapter = FakeEvolution(exists=True)
    prepare(fake, adapter, monkeypatch)
    assert (await client.post(f"{BASE}/connect")).status_code == 200
    (name, url), = adapter.webhooks
    assert name == NAME_A
    (mine,) = rows_of(fake, TENANT_A)
    assert mine["is_active"] is True
    assert mine["webhook_secret_hash"] == hashlib.sha256(url.split("secret=", 1)[1].encode()).hexdigest()


@pytest.mark.asyncio
async def test_provider_failure_keeps_channel_inactive_and_retry_recovers(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels()
    failing = FakeEvolution(create_fails=True)
    prepare(fake, failing, monkeypatch)
    response = await client.post(f"{BASE}/connect")
    assert response.status_code == 502
    (mine,) = rows_of(fake, TENANT_A)
    assert mine["is_active"] is False  # never receives webhooks until provisioning succeeded
    first_hash = mine["webhook_secret_hash"]

    healthy = FakeEvolution()
    prepare(fake, healthy, monkeypatch)
    assert (await client.post(f"{BASE}/connect")).status_code == 200
    (mine,) = rows_of(fake, TENANT_A)
    assert mine["is_active"] is True and mine["webhook_secret_hash"] != first_hash
    assert len(rows_of(fake, TENANT_A)) == 1


@pytest.mark.asyncio
async def test_unconfigured_environment_returns_503_without_touching_the_database(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels()
    prepare(fake, FakeEvolution(configured=False), monkeypatch)
    response = await client.post(f"{BASE}/connect")
    assert response.status_code == 503
    assert fake.rows["whatsapp_channels"] == []


@pytest.mark.asyncio
async def test_legacy_channel_is_never_reprovisioned(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    legacy = channel_row(TENANT_A, "instancia-antiga", secret="legacy-secret")
    fake = fake_with_channels(legacy)
    adapter = FakeEvolution()
    prepare(fake, adapter, monkeypatch)
    assert (await client.post(f"{BASE}/connect")).status_code == 200
    assert adapter.created == [] and adapter.webhooks == []
    assert legacy["webhook_secret_hash"] == hashlib.sha256(b"legacy-secret").hexdigest()

    legacy["is_active"] = False
    assert (await client.post(f"{BASE}/connect")).status_code == 409
    assert adapter.created == []


@pytest.mark.asyncio
async def test_non_png_qr_payload_is_not_forwarded_to_the_browser(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_with_channels(channel_row(TENANT_A, NAME_A))
    prepare(fake, FakeEvolution(qr="<script>alert(1)</script>"), monkeypatch)
    assert (await client.post(f"{BASE}/connect")).json()["qr_code"] is None


# --- Adapter (HTTP contract, no real network) ---

def adapter_with(handler: httpx.MockTransport) -> EvolutionAPIAdapter:
    settings = SimpleNamespace(EVOLUTION_API_BASE_URL="https://evolution.invalid", EVOLUTION_API_GLOBAL_KEY=SecretStr("synthetic-global-key"))
    return EvolutionAPIAdapter(settings, http_client=httpx.AsyncClient(transport=handler))  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_adapter_sends_global_key_instance_name_and_webhook() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"instance": {"instanceName": "x"}})

    adapter = adapter_with(httpx.MockTransport(handler))
    await adapter.create_instance("zx-abc", "http://hook.invalid/x?secret=s")
    request = seen[0]
    assert request.method == "POST" and request.url.path == "/instance/create"
    assert request.headers["apikey"] == "synthetic-global-key"
    import json
    body = json.loads(request.content)
    assert body["instanceName"] == "zx-abc" and body["qrcode"] is True and body["integration"] == "WHATSAPP-BAILEYS"
    assert body["webhookUrl"] == body["webhook"]["url"] == "http://hook.invalid/x?secret=s"
    assert "MESSAGES_UPSERT" in body["webhookEvents"] and "CONNECTION_UPDATE" in body["webhookEvents"]


@pytest.mark.asyncio
async def test_adapter_parses_qr_state_and_hides_provider_error_bodies() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/instance/connect/"):
            return httpx.Response(200, json={"base64": QR, "code": "raw", "pairingCode": "ABCD-1234"})
        if request.url.path.startswith("/instance/connectionState/"):
            return httpx.Response(200, json={"instance": {"instanceName": "x", "state": "open"}})
        return httpx.Response(403, json={"error": True, "message": "internal detail with secret-token-123"})

    adapter = adapter_with(httpx.MockTransport(handler))
    assert await adapter.connect_instance("zx-abc") == {"qr_code": QR, "pairing_code": "ABCD-1234"}
    assert await adapter.connection_state("zx-abc") == "open"
    with pytest.raises(EvolutionError) as error:
        await adapter.logout_instance("zx-abc")
    assert error.value.status_code == 403
    assert "secret-token-123" not in str(error.value)


def test_webhook_url_setting_rejects_query_strings_and_blank_values() -> None:
    with pytest.raises(ValidationError):
        Settings(EVOLUTION_WEBHOOK_URL="http://hook.invalid/x?secret=1")  # type: ignore[call-arg]
    assert Settings(EVOLUTION_WEBHOOK_URL="http://hook.invalid/x/").EVOLUTION_WEBHOOK_URL == "http://hook.invalid/x"  # type: ignore[call-arg]
    assert Settings(EVOLUTION_WEBHOOK_URL="  ").EVOLUTION_WEBHOOK_URL is None  # type: ignore[call-arg]
