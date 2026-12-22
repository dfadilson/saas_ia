"""Bloco O: AI (Gemini) usage accounting per tenant, cost estimate and admin summary (synthetic data only)."""
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from google.genai import types
from httpx import ASGITransport, AsyncClient

import app.api.v1.endpoints.whatsapp as whatsapp_endpoint
from app.core.config import get_settings
from app.core.supabase import get_service_supabase_client
from app.integrations.whatsapp import media as media_module
from app.integrations.whatsapp.agent import HANDOFF_AFTER_FAILURE, TECHNICAL_FALLBACK, WhatsAppAgent, process_customer_message
from app.integrations.whatsapp.base import InboundWhatsAppMessage
from app.main import app
from app.services.ai_usage import UsageTally, error_code_of, errors_today, estimate_cost_brl, read_usage, record_ai_usage, summarize_usage
from app.services.site_visits import today_brazil
from test_api_security import FakeSupabase, TENANT_A, make_user, override_auth
from test_block_k2_media import HEADERS, _patch_endpoint, _payload
from test_whatsapp_ai_agent import _whatsapp_fake

TENANT_B = UUID("b1000000-0000-4000-8000-000000000001")


class SynthSettings:
    AI_PRICE_INPUT_USD_PER_MILLION = 0.30
    AI_PRICE_OUTPUT_USD_PER_MILLION = 2.50
    AI_USD_BRL_RATE = 6.0


class UsageDB:
    """Service-role fake: records record_ai_usage RPC calls and serves simple table reads."""

    def __init__(self, rows: dict[str, list[dict[str, object]]] | None = None, *, fail_rpc: bool = False) -> None:
        self.rows, self.fail_rpc, self.calls = rows or {}, fail_rpc, []

    def rpc(self, name: str, arguments: dict[str, object]):
        db = self

        class Call:
            def execute(self):
                if db.fail_rpc:
                    raise RuntimeError("database down")
                db.calls.append((name, arguments))
                return SimpleNamespace(data=None)

        return Call()

    def table(self, name: str):
        db = self

        class Query:
            def select(self, *_a, **_k): return self
            def eq(self, *_a): return self
            def gte(self, *_a): return self
            def order(self, *_a, **_k): return self
            def limit(self, *_a): return self
            def execute(self): return SimpleNamespace(data=list(db.rows.get(name, [])))

        return Query()


class FakeClientError(Exception):
    code = 402


def meta(prompt: int, candidates: int, thoughts: int = 0) -> SimpleNamespace:
    return SimpleNamespace(prompt_token_count=prompt, candidates_token_count=candidates, thoughts_token_count=thoughts, total_token_count=prompt + candidates + thoughts, tool_use_prompt_token_count=None)


@pytest_asyncio.fixture
async def client():
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


# --- Reading usage ---

def test_read_usage_counts_thinking_tokens_as_output() -> None:
    assert read_usage(SimpleNamespace(usage_metadata=meta(1000, 50, 20))) == (1000, 70)


def test_read_usage_falls_back_to_total_and_tolerates_missing_fields() -> None:
    partial = SimpleNamespace(prompt_token_count=1000, candidates_token_count=None, thoughts_token_count=None, total_token_count=1100)
    assert read_usage(SimpleNamespace(usage_metadata=partial)) == (1000, 100)
    assert read_usage(SimpleNamespace()) is None
    assert read_usage(SimpleNamespace(usage_metadata=SimpleNamespace(prompt_token_count=None, total_token_count=None))) is None


def test_tally_sums_every_call_and_ignores_responses_without_usage() -> None:
    tally = UsageTally()
    for response in (SimpleNamespace(usage_metadata=meta(100, 10)), SimpleNamespace(), SimpleNamespace(usage_metadata=meta(200, 20))):
        tally.add(response)
    assert (tally.calls, tally.input_tokens, tally.output_tokens) == (2, 300, 30)


def test_error_code_is_short_and_non_sensitive() -> None:
    assert error_code_of(FakeClientError("Your key sk-secret is bad")) == "402"
    assert error_code_of(RuntimeError("anything")) == "RuntimeError"


def test_recording_is_best_effort_and_skips_empty_usage() -> None:
    record_ai_usage(UsageDB(fail_rpc=True), TENANT_A, "chat", calls=1, input_tokens=5)  # must not raise
    db = UsageDB()
    record_ai_usage(db, TENANT_A, "chat")  # nothing to add
    record_ai_usage(db, TENANT_A, "video", calls=1)  # unknown kind
    assert db.calls == []


# --- Agent wiring ---

class ScriptedGemini:
    def __init__(self, responses: list[object]) -> None:
        self.models = self
        self.responses = list(responses)

    def generate_content(self, **_kwargs: object) -> object:
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _agent(gemini: ScriptedGemini, db: UsageDB) -> WhatsAppAgent:
    agent = WhatsAppAgent(client=gemini, service_client_factory=lambda: db)
    agent._load_context = lambda _tenant, _conversation=None: {"vertical_type": "PETSHOP", "enabled_modules": {}}  # type: ignore[method-assign]
    agent._list_services = lambda _tenant: {"services": []}  # type: ignore[method-assign]
    return agent


def _tool_call_response(usage: SimpleNamespace) -> SimpleNamespace:
    call = SimpleNamespace(name="list_services", args={})
    content = types.Content(role="model", parts=[types.Part.from_function_call(name="list_services", args={})])
    return SimpleNamespace(function_calls=[call], candidates=[SimpleNamespace(content=content)], text=None, usage_metadata=usage)


@pytest.mark.asyncio
async def test_agent_records_the_tokens_of_every_call_for_its_own_tenant() -> None:
    db = UsageDB()
    gemini = ScriptedGemini([_tool_call_response(meta(5000, 30)), SimpleNamespace(function_calls=[], candidates=[], text="Olá!", usage_metadata=meta(6000, 40, 10))])
    reply, handoff = await _agent(gemini, db).respond(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, history=[])
    assert (reply, handoff) == ("Olá!", False)
    assert db.calls == [("record_ai_usage", {"p_tenant_id": str(TENANT_A), "p_kind": "chat", "p_calls": 2, "p_input_tokens": 11000, "p_output_tokens": 80, "p_errors": 0, "p_error_code": None, "p_cached_tokens": 0, "p_thinking_tokens": 10})]


@pytest.mark.asyncio
async def test_tokens_already_spent_are_kept_when_a_later_call_fails() -> None:
    db = UsageDB()
    gemini = ScriptedGemini([_tool_call_response(meta(5000, 30)), FakeClientError("payment required")])
    with pytest.raises(FakeClientError):
        await _agent(gemini, db).respond(tenant_id=TENANT_B, conversation={"id": "conversation-b"}, history=[])
    assert len(db.calls) == 1
    assert db.calls[0][1]["p_tenant_id"] == str(TENANT_B)
    assert (db.calls[0][1]["p_calls"], db.calls[0][1]["p_input_tokens"]) == (1, 5000)


@pytest.mark.asyncio
async def test_usage_failure_never_changes_the_customer_reply() -> None:
    gemini = ScriptedGemini([SimpleNamespace(function_calls=[], candidates=[], text="Tudo certo", usage_metadata=meta(100, 10))])
    reply, _ = await _agent(gemini, UsageDB(fail_rpc=True)).respond(tenant_id=TENANT_A, conversation={"id": "c"}, history=[])
    assert reply == "Tudo certo"


@pytest.mark.asyncio
async def test_failed_ai_call_is_recorded_as_an_error_and_the_customer_still_gets_the_fallback() -> None:
    db = UsageDB(rows={"messages": []})

    class Failing(WhatsAppAgent):
        def _db(self):
            return db

        async def respond(self, **_kwargs):
            raise FakeClientError("Your prepayment credits are depleted")

    reply, handoff = await process_customer_message(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, text="Quero saber o preço do banho", agent=Failing())
    assert (reply, handoff) == (TECHNICAL_FALLBACK, False)
    assert db.calls == [("record_ai_usage", {"p_tenant_id": str(TENANT_A), "p_kind": "chat", "p_calls": 0, "p_input_tokens": 0, "p_output_tokens": 0, "p_errors": 1, "p_error_code": "402"})]
    assert HANDOFF_AFTER_FAILURE  # the second consecutive failure still hands off (unchanged behaviour)


# --- Media wiring ---

def _inbound(kind: str) -> InboundWhatsAppMessage:
    return InboundWhatsAppMessage(instance_name="synthetic", external_message_id="media-1", remote_phone_e164="+5511999990001", sender_name=None, text_content="", from_me=False, media_type=kind)


class _Adapter:
    def __init__(self, result: object) -> None: self.result = result
    async def fetch_media(self, *_args: object) -> object: return self.result


@pytest.mark.asyncio
async def test_media_reports_the_tokens_it_used() -> None:
    seen: list[tuple[str, int, int, str | None]] = []
    gemini = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_k: SimpleNamespace(text="quero banho", usage_metadata=meta(800, 12))))
    text = await media_module.media_to_text(_Adapter((b"voice", "audio/ogg")), "i", _inbound("audio"), client=gemini, usage_sink=lambda *args: seen.append(args))
    assert text == "quero banho"
    assert seen == [("audio", 800, 12, None)]


@pytest.mark.asyncio
async def test_gemini_failure_on_media_is_reported_but_download_failure_is_not() -> None:
    seen: list[tuple[str, int, int, str | None]] = []

    def explode(**_kwargs: object) -> object:
        raise FakeClientError("credits depleted")

    broken = SimpleNamespace(models=SimpleNamespace(generate_content=explode))
    assert await media_module.media_to_text(_Adapter((b"img", "image/jpeg")), "i", _inbound("image"), client=broken, usage_sink=lambda *a: seen.append(a)) is None
    assert seen == [("image", 0, 0, "402")]

    seen.clear()
    assert await media_module.media_to_text(_Adapter(None), "i", _inbound("image"), client=broken, usage_sink=lambda *a: seen.append(a)) is None
    assert seen == []  # nothing reached Gemini: not an AI problem


@pytest.mark.asyncio
async def test_a_broken_usage_sink_never_breaks_media_reading() -> None:
    def bad_sink(*_args: object) -> None:
        raise RuntimeError("sink down")

    gemini = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_k: SimpleNamespace(text="ok", usage_metadata=meta(10, 2))))
    assert await media_module.media_to_text(_Adapter((b"voice", "audio/ogg")), "i", _inbound("audio"), client=gemini, usage_sink=bad_sink) == "ok"


@pytest.mark.asyncio
async def test_webhook_books_media_usage_on_the_authenticated_channel_tenant(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    _patch_endpoint(monkeypatch, fake, "oi")
    recorded: list[tuple[object, ...]] = []

    async def media_with_usage(adapter: object, instance: str, message: InboundWhatsAppMessage, *, usage_sink: object = None, **_kw: object) -> str:
        usage_sink("audio", 900, 15, None)  # type: ignore[operator]
        usage_sink("audio", 0, 0, "402")  # type: ignore[operator]
        return "oi"

    monkeypatch.setattr(whatsapp_endpoint, "media_to_text", media_with_usage)
    monkeypatch.setattr(whatsapp_endpoint, "record_ai_usage", lambda db, tenant, kind, **kw: recorded.append((tenant, kind, kw)))
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"audioMessage": {}}), headers=HEADERS)
    assert response.json()["processed"] == 1
    assert recorded == [
        (str(TENANT_A), "audio", {"calls": 1, "input_tokens": 900, "output_tokens": 15, "errors": 0, "error_code": None}),
        (str(TENANT_A), "audio", {"calls": 0, "input_tokens": 0, "output_tokens": 0, "errors": 1, "error_code": "402"}),
    ]


# --- Cost and summaries ---

def test_cost_estimate_for_the_average_message_is_about_two_and_a_half_centavos() -> None:
    cost = estimate_cost_brl(11_000, 250, SynthSettings())  # type: ignore[arg-type]
    assert cost == pytest.approx((11_000 * 0.30 + 250 * 2.50) / 1_000_000 * 6.0)
    assert 0.023 < cost < 0.024


def test_default_prices_match_the_documented_model_pricing() -> None:
    settings = get_settings()
    assert (settings.AI_PRICE_INPUT_USD_PER_MILLION, settings.AI_PRICE_OUTPUT_USD_PER_MILLION, settings.AI_USD_BRL_RATE) == (0.30, 2.50, 6.0)


def test_summary_is_split_per_tenant_and_ignores_old_rows() -> None:
    today = today_brazil()
    day = lambda back: (today - timedelta(days=back)).isoformat()  # noqa: E731
    rows = [
        {"day": day(0), "tenant_id": str(TENANT_A), "kind": "chat", "calls": 10, "input_tokens": 100_000, "output_tokens": 2_000, "errors": 0},
        {"day": day(0), "tenant_id": str(TENANT_A), "kind": "audio", "calls": 2, "input_tokens": 4_000, "output_tokens": 100, "errors": 1, "last_error_at": "2026-12-16T20:00:00Z", "last_error_code": "402"},
        {"day": day(3), "tenant_id": str(TENANT_B), "kind": "chat", "calls": 4, "input_tokens": 40_000, "output_tokens": 800, "errors": 0},
        {"day": day(40), "tenant_id": str(TENANT_B), "kind": "chat", "calls": 99, "input_tokens": 9_999_999, "output_tokens": 9_999, "errors": 9},
    ]
    summary = summarize_usage(rows, {str(TENANT_A): "Pet A", str(TENANT_B): "Barbearia B"}, today, SynthSettings())  # type: ignore[arg-type]
    assert summary["totals"]["today"]["calls"] == 12
    assert summary["totals"]["today"]["total_tokens"] == 106_100
    assert summary["totals"]["last_7_days"]["calls"] == 16
    assert summary["totals"]["last_30_days"]["errors"] == 1  # the 40-day-old row is out
    assert [item["name"] for item in summary["tenants"]] == ["Pet A", "Barbearia B"]  # ranked by cost
    pet_a, barber_b = summary["tenants"]
    assert (pet_a["calls"], pet_a["input_tokens"], pet_a["errors"]) == (12, 104_000, 1)
    assert pet_a["calls_by_kind"] == {"chat": 10, "audio": 2, "image": 0}
    assert (barber_b["calls"], barber_b["input_tokens"]) == (4, 40_000)  # never mixed with tenant A
    assert pet_a["cost_brl"] == round((104_000 * 0.30 + 2_100 * 2.50) / 1_000_000 * 6.0, 2)
    assert len(summary["daily"]) == 30 and summary["daily"][-1]["calls"] == 12
    assert summary["last_error"] == {"at": "2026-12-16T20:00:00Z", "code": "402"}
    assert summary["pricing"] == {"input_usd_per_million": 0.30, "output_usd_per_million": 2.50, "usd_brl_rate": 6.0}


def test_removed_tenant_keeps_its_usage_under_a_neutral_name() -> None:
    rows = [{"day": today_brazil().isoformat(), "tenant_id": str(TENANT_A), "kind": "chat", "calls": 1, "input_tokens": 10, "output_tokens": 1, "errors": 0}]
    assert summarize_usage(rows, {}, today_brazil(), SynthSettings())["tenants"][0]["name"] == "Estabelecimento removido"  # type: ignore[arg-type]


def test_errors_today_counts_only_today() -> None:
    today = today_brazil()
    rows = [{"day": today.isoformat(), "errors": 2}, {"day": today.isoformat(), "errors": 1}, {"day": (today - timedelta(days=1)).isoformat(), "errors": 5}]
    assert errors_today(rows) == 3


# --- Admin endpoint access ---

@pytest.mark.asyncio
async def test_platform_owner_with_mfa_reads_ai_usage(client: AsyncClient) -> None:
    rows = {
        "ai_usage_daily": [{"day": today_brazil().isoformat(), "tenant_id": str(TENANT_A), "kind": "chat", "calls": 3, "input_tokens": 30_000, "output_tokens": 600, "errors": 0}],
        "tenants": [{"id": str(TENANT_A), "name": "Pet Shop Sintético"}],
    }
    override_auth(FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"]), user=make_user(aal="aal2"))
    app.dependency_overrides[get_service_supabase_client] = lambda: UsageDB(rows)
    response = await client.get("/api/v1/platform/ai-usage")
    assert response.status_code == 200
    body = response.json()
    assert body["totals"]["today"]["calls"] == 3
    assert body["tenants"][0]["name"] == "Pet Shop Sintético"


@pytest.mark.asyncio
async def test_platform_owner_without_mfa_cannot_read_ai_usage(client: AsyncClient) -> None:
    override_auth(FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"]), user=make_user(aal="aal1"))
    app.dependency_overrides[get_service_supabase_client] = lambda: UsageDB()
    assert (await client.get("/api/v1/platform/ai-usage")).status_code == 403


@pytest.mark.asyncio
async def test_tenant_admin_cannot_read_ai_usage_of_the_platform(client: AsyncClient) -> None:
    override_auth(FakeSupabase(role="TENANT_ADMIN"), user=make_user(aal="aal2"))
    app.dependency_overrides[get_service_supabase_client] = lambda: UsageDB()
    assert (await client.get("/api/v1/platform/ai-usage")).status_code == 403
