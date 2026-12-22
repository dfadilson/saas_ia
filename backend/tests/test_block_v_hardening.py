"""Bloco V: password length, internal token strength, safe logs, real client IP, rate limits, uniform webhook 401 (synthetic data only)."""
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

import app.core.rate_limit as rate_limit
from app.api.v1.schemas import MIN_PASSWORD_LENGTH, MemberPasswordReset, PlatformTenantCreate, TenantMemberCreate
from app.core.client_ip import client_ip
from app.core.config import Settings, get_settings
from app.core.log_safe import safe_error_detail
from app.core.rate_limit import API_LIMITER, WEBHOOK_FAILURES, SlidingWindowLimiter
from app.main import app
from test_block_k2_media import HEADERS, _payload
from test_whatsapp_ai_agent import _whatsapp_fake
import app.api.v1.endpoints.whatsapp as whatsapp_endpoint


def _request(peer: str | None, **headers: str) -> SimpleNamespace:
    return SimpleNamespace(client=SimpleNamespace(host=peer) if peer else None, headers={key.replace("_", "-"): value for key, value in headers.items()})


class _Cfg(SimpleNamespace):
    TRUST_CF_CONNECTING_IP = True


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    API_LIMITER.reset()
    WEBHOOK_FAILURES.reset()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()
    API_LIMITER.reset()
    WEBHOOK_FAILURES.reset()


# --- passwords ---

def test_admin_created_passwords_need_twelve_characters() -> None:
    assert MIN_PASSWORD_LENGTH == 12
    with pytest.raises(ValidationError):
        MemberPasswordReset(password="Abcdef-1234")  # 11
    assert MemberPasswordReset(password="Abcdef-12345").password
    with pytest.raises(ValidationError):
        TenantMemberCreate(username="joao.silva", password="Short-1234", display_name="João", role="RECEPTIONIST")
    with pytest.raises(ValidationError):
        PlatformTenantCreate(name="Pet Sintético", slug="pet-sintetico", vertical_type="PETSHOP", enabled_modules={"pets": True}, owner_username="dono.pet", owner_password="Short-1234")


# --- INTERNAL_API_TOKEN ---

def _settings(env: str, token: str | None) -> Settings:
    return Settings(_env_file=None, APP_ENV=env, SUPABASE_URL="https://unit-test.supabase.invalid", SUPABASE_ANON_KEY="anon", SUPABASE_SERVICE_ROLE_KEY="service", INTERNAL_API_TOKEN=token)  # type: ignore[call-arg]


def test_internal_token_must_be_strong_in_production_only_when_it_is_set() -> None:
    assert _settings("production", None).INTERNAL_API_TOKEN is None  # feature off: nothing to validate
    assert _settings("production", "a" * 32).INTERNAL_API_TOKEN is not None
    with pytest.raises(ValueError, match="at least 32"):
        _settings("production", "a" * 31)
    with pytest.raises(ValueError, match="at least 32"):
        _settings("production", "   " + "a" * 20 + "   ")  # padding does not count
    assert _settings("development", "short").INTERNAL_API_TOKEN is not None


# --- logs ---

class _ApiError(Exception):
    def __init__(self) -> None:
        self.code, self.message = "23505", 'duplicate key value violates unique constraint "customers_tenant_phone_key"'
        self.details = "Key (phone_e164)=(+5511999990001) already exists."
        super().__init__(f"{self.message} {self.details}")


def test_safe_detail_keeps_the_database_error_but_never_the_row_values() -> None:
    text = safe_error_detail(_ApiError())
    assert text.startswith("23505: duplicate key") and "customers_tenant_phone_key" in text
    assert "+5511999990001" not in text and "details" not in text


def test_safe_detail_masks_emails_and_phones_and_drops_unknown_exception_text() -> None:
    leaky = SimpleNamespace(code=None, message="user maria@example.invalid with +55 11 99999-0001 failed")
    masked = safe_error_detail(leaky)  # type: ignore[arg-type]
    assert "maria@example.invalid" not in masked and "99999" not in masked
    assert safe_error_detail(ValueError("Tutor Maria Silva, telefone 11999990001")) == "ValueError"


# --- client IP ---

def test_cloudflare_header_is_used_only_from_our_own_private_proxy_chain() -> None:
    cfg = _Cfg()
    assert client_ip(_request("10.0.5.7", cf_connecting_ip="203.0.113.9"), cfg) == "203.0.113.9"  # type: ignore[arg-type]
    assert client_ip(_request("127.0.0.1", cf_connecting_ip="203.0.113.9"), cfg) == "203.0.113.9"  # type: ignore[arg-type]
    # A peer from the public internet cannot pick its own identity:
    assert client_ip(_request("8.8.8.8", cf_connecting_ip="203.0.113.9"), cfg) == "8.8.8.8"  # type: ignore[arg-type]


def test_header_is_ignored_when_the_flag_is_off_or_the_value_is_invalid() -> None:
    off = SimpleNamespace(TRUST_CF_CONNECTING_IP=False)
    assert client_ip(_request("10.0.5.7", cf_connecting_ip="203.0.113.9"), off) == "10.0.5.7"  # type: ignore[arg-type]
    assert client_ip(_request("10.0.5.7", cf_connecting_ip="not-an-ip"), _Cfg()) == "10.0.5.7"  # type: ignore[arg-type]
    assert client_ip(_request("10.0.5.7", cf_connecting_ip="1.2.3.4, 5.6.7.8"), _Cfg()) == "10.0.5.7"  # type: ignore[arg-type]
    assert client_ip(_request(None), _Cfg()) == "unknown"  # type: ignore[arg-type]


def test_ipv6_visitors_are_grouped_by_their_64_bit_prefix() -> None:
    first = client_ip(_request("10.0.5.7", cf_connecting_ip="2001:db8:1:2:aaaa:bbbb:cccc:dddd"), _Cfg())  # type: ignore[arg-type]
    second = client_ip(_request("10.0.5.7", cf_connecting_ip="2001:db8:1:2:1111:2222:3333:4444"), _Cfg())  # type: ignore[arg-type]
    other = client_ip(_request("10.0.5.7", cf_connecting_ip="2001:db8:1:3::1"), _Cfg())  # type: ignore[arg-type]
    assert first == second == "2001:db8:1:2::/64" and other != first


# --- limiter ---

def test_sliding_window_allows_the_budget_then_blocks_until_the_oldest_event_expires() -> None:
    limiter = SlidingWindowLimiter()
    assert [limiter.hit("ip", 3, 60, now=float(second)) for second in (0, 1, 2)] == [0.0, 0.0, 0.0]
    assert limiter.hit("ip", 3, 60, now=3.0) == pytest.approx(57.0)
    assert limiter.hit("other", 3, 60, now=3.0) == 0.0  # another IP has its own budget
    assert limiter.hit("ip", 3, 60, now=61.0) == 0.0  # the first event left the window


def test_blocked_for_does_not_consume_budget() -> None:
    limiter = SlidingWindowLimiter()
    for second in range(2):
        limiter.record("ip", 600, now=float(second))
    assert limiter.blocked_for("ip", 3, 600, now=5.0) == 0.0
    limiter.record("ip", 600, now=6.0)
    assert limiter.blocked_for("ip", 3, 600, now=7.0) == pytest.approx(593.0)


# --- API ---

@pytest.fixture
def limits_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit, "rate_limiting_enabled", lambda: True)
    settings = get_settings()
    monkeypatch.setattr(settings, "RATE_LIMIT_READ_PER_MINUTE", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_WRITE_PER_MINUTE", 2)
    monkeypatch.setattr(settings, "WEBHOOK_AUTH_FAILURES_PER_10_MIN", 3)
    monkeypatch.setattr(settings, "TRUST_CF_CONNECTING_IP", True)


@pytest.mark.asyncio
async def test_api_returns_429_with_retry_after_after_the_read_budget(client: AsyncClient, limits_on: None) -> None:
    statuses = [(await client.get("/api/v1/me", headers={"cf-connecting-ip": "203.0.113.50"})).status_code for _ in range(4)]
    assert statuses[:3] == [401, 401, 401] and statuses[3] == 429
    blocked = await client.get("/api/v1/me", headers={"cf-connecting-ip": "203.0.113.50"})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
    assert (await client.get("/api/v1/me", headers={"cf-connecting-ip": "203.0.113.51"})).status_code == 401  # another visitor is unaffected


@pytest.mark.asyncio
async def test_writes_have_their_own_smaller_budget(client: AsyncClient, limits_on: None) -> None:
    headers = {"cf-connecting-ip": "203.0.113.60"}
    codes = [(await client.post("/api/v1/public/leads", json={}, headers=headers)).status_code for _ in range(3)]
    assert codes[2] == 429 and codes[0] != 429 and codes[1] != 429
    assert (await client.get("/api/v1/me", headers=headers)).status_code == 401  # reads are a separate bucket


@pytest.mark.asyncio
async def test_health_and_limits_are_off_in_the_test_environment_by_default(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/health")).status_code == 200
    for _ in range(10):
        assert (await client.get("/api/v1/me")).status_code == 401


# --- webhook ---

@pytest.mark.asyncio
async def test_unknown_instance_and_wrong_secret_get_the_same_401(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: _whatsapp_fake())
    unknown = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"conversation": "oi"}, instance="does-not-exist"), headers=HEADERS)
    wrong = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"conversation": "oi"}), headers={"x-webhook-secret": "wrong"})
    assert (unknown.status_code, wrong.status_code) == (401, 401)
    assert unknown.json() == wrong.json() == {"detail": "Invalid webhook credentials"}


@pytest.mark.asyncio
async def test_an_ip_that_keeps_failing_webhook_authentication_is_blocked_but_valid_traffic_is_not(client: AsyncClient, limits_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: _whatsapp_fake())
    scanner = {"x-webhook-secret": "guess", "cf-connecting-ip": "203.0.113.70"}
    codes = [(await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"conversation": "oi"}), headers=scanner)).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    # Another IP (the Evolution server) with the right secret still gets through, and the API limiter does not touch webhooks.
    for _ in range(6):
        ok = await client.post("/api/v1/webhooks/whatsapp/evolution", json={"event": "connection.update", "instance": "synthetic", "data": {}}, headers={**HEADERS, "cf-connecting-ip": "203.0.113.71"})
        assert ok.status_code == 200


@pytest.mark.asyncio
async def test_one_misconfigured_channel_blocks_only_itself_not_the_other_tenants_sharing_the_ip(client: AsyncClient, limits_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every tenant's webhook reaches the API from the same n8n/Evolution container, so the failure budget is per (IP, instance)."""
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: _whatsapp_fake())
    same_source = {"cf-connecting-ip": "203.0.113.80"}
    broken = [(await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"conversation": "oi"}, instance="broken-channel"), headers={**same_source, "x-webhook-secret": "wrong"})).status_code for _ in range(5)]
    assert broken == [401, 401, 401, 429, 429]
    # The healthy channel behind the very same IP keeps working with its correct secret.
    for _ in range(4):
        ok = await client.post("/api/v1/webhooks/whatsapp/evolution", json={"event": "connection.update", "instance": "synthetic", "data": {}}, headers={**HEADERS, **same_source})
        assert ok.status_code == 200


@pytest.mark.asyncio
async def test_spraying_random_instance_names_is_still_stopped_by_the_per_ip_budget(client: AsyncClient, limits_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(whatsapp_endpoint, "get_service_supabase_client", lambda: _whatsapp_fake())
    monkeypatch.setattr(get_settings(), "WEBHOOK_IP_FAILURES_PER_10_MIN", 4)
    scanner = {"cf-connecting-ip": "203.0.113.90", "x-webhook-secret": "guess"}
    codes = [(await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"conversation": "oi"}, instance=f"guess-{index}"), headers=scanner)).status_code for index in range(6)]
    assert codes == [401, 401, 401, 401, 429, 429]
