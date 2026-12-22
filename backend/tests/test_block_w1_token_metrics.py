"""Bloco W1: token measurement (cache/thinking), per-turn log line, pinned model, chat timeout, media dedup. Synthetic data only."""
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.api.v1.endpoints.whatsapp as whatsapp_endpoint
from app.core.config import Settings, get_settings
from app.integrations.whatsapp.agent import WhatsAppAgent
from app.main import app
from app.services.ai_usage import UsageTally, estimate_cost_brl, read_usage, read_usage_detail, record_ai_usage, summarize_usage
from app.services.site_visits import today_brazil
from test_block_k2_media import HEADERS, _patch_endpoint, _payload
from test_api_security import FakeSupabase
from test_block_o_ai_usage import ScriptedGemini, SynthSettings, UsageDB, _agent, _tool_call_response
from test_whatsapp_ai_agent import _whatsapp_fake

TENANT = UUID("a1000000-0000-4000-8000-000000000001")


def _meta(prompt: int, candidates: int, thoughts: int = 0, cached: int = 0) -> SimpleNamespace:
    return SimpleNamespace(prompt_token_count=prompt, candidates_token_count=candidates, thoughts_token_count=thoughts, cached_content_token_count=cached, total_token_count=prompt + candidates + thoughts, tool_use_prompt_token_count=None)


def _response(prompt: int, candidates: int, thoughts: int = 0, cached: int = 0, *, calls: list[str] | None = None, model: str | None = "gemini-3.5-flash-lite") -> SimpleNamespace:
    return SimpleNamespace(usage_metadata=_meta(prompt, candidates, thoughts, cached), function_calls=[SimpleNamespace(name=name, args={}) for name in (calls or [])], model_version=model)


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


# --- reading usage ---

def test_usage_detail_separates_cache_and_thinking_without_changing_the_totals() -> None:
    detail = read_usage_detail(_response(10_000, 200, 300, 6_000))
    assert detail == {"input": 10_000, "output": 500, "cached": 6_000, "thinking": 300}
    assert read_usage(_response(10_000, 200, 300, 6_000)) == (10_000, 500)  # legacy view is unchanged


def test_usage_detail_is_defensive() -> None:
    assert read_usage_detail(SimpleNamespace(usage_metadata=None)) is None
    assert read_usage_detail(_response(100, 10, 0, 9_999))["cached"] == 100  # cached can never exceed the input


def test_tally_accumulates_tools_model_and_a_log_line_without_content() -> None:
    tally = UsageTally()
    tally.add(_response(5_000, 40, 10, 2_000, calls=["list_services", "check_availability"]))
    tally.add(_response(5_500, 80, 0, 4_000))
    line = tally.log_line(1234)
    assert (tally.calls, tally.input_tokens, tally.output_tokens, tally.cached_tokens, tally.thinking_tokens) == (2, 10_500, 130, 6_000, 10)
    assert line == "ai_turn model_calls=2 tools=list_services,check_availability input=10500 cached=6000 output=130 thinking=10 elapsed_ms=1234 model=gemini-3.5-flash-lite"


# --- cost ---

def test_cached_input_is_cheaper_and_zero_cache_keeps_the_old_estimate() -> None:
    settings = SynthSettings()  # type: ignore[arg-type]
    assert estimate_cost_brl(11_000, 250, settings) == pytest.approx((11_000 * 0.30 + 250 * 2.50) / 1_000_000 * 6.0)  # type: ignore[arg-type]
    with_cache = estimate_cost_brl(11_000, 250, settings, cached_tokens=8_000)  # type: ignore[arg-type]
    assert with_cache == pytest.approx(((3_000 * 0.30 + 8_000 * 0.03) + 250 * 2.50) / 1_000_000 * 6.0)
    assert with_cache < estimate_cost_brl(11_000, 250, settings)  # type: ignore[arg-type]


def test_summary_applies_the_cache_price_and_reports_the_new_counters() -> None:
    rows = [{"day": today_brazil().isoformat(), "tenant_id": str(TENANT), "kind": "chat", "calls": 2, "input_tokens": 20_000, "output_tokens": 400, "cached_tokens": 10_000, "thinking_tokens": 100, "errors": 0}]
    totals = summarize_usage(rows, {str(TENANT): "Pet A"}, today_brazil(), SynthSettings())["totals"]["today"]  # type: ignore[arg-type]
    assert (totals["cached_tokens"], totals["thinking_tokens"]) == (10_000, 100)
    assert totals["cost_brl"] == round(estimate_cost_brl(20_000, 400, SynthSettings(), 10_000), 2)  # type: ignore[arg-type]
    # Rows from before the migration have no such columns and still work.
    legacy = [{k: v for k, v in rows[0].items() if k not in {"cached_tokens", "thinking_tokens"}}]
    assert summarize_usage(legacy, {}, today_brazil(), SynthSettings())["totals"]["today"]["cached_tokens"] == 0  # type: ignore[arg-type]


# --- recording ---

def test_record_sends_the_new_counters_only_when_there_are_some() -> None:
    db = UsageDB()
    record_ai_usage(db, TENANT, "chat", calls=1, input_tokens=100, output_tokens=10, cached_tokens=40, thinking_tokens=5)
    record_ai_usage(db, TENANT, "audio", calls=1, input_tokens=100, output_tokens=10)
    assert db.calls[0][1]["p_cached_tokens"] == 40 and db.calls[0][1]["p_thinking_tokens"] == 5
    assert "p_cached_tokens" not in db.calls[1][1]


def test_record_falls_back_to_the_legacy_call_when_the_migration_is_missing() -> None:
    attempts: list[dict[str, object]] = []

    class OldSchema:
        def rpc(self, name: str, arguments: dict[str, object]):
            attempts.append(arguments)

            class Call:
                def execute(self_inner):
                    if "p_cached_tokens" in arguments:
                        raise RuntimeError("function not found")
                    return SimpleNamespace(data=None)

            return Call()

    record_ai_usage(OldSchema(), TENANT, "chat", calls=1, input_tokens=100, output_tokens=10, cached_tokens=40)
    assert len(attempts) == 2 and "p_cached_tokens" not in attempts[1] and attempts[1]["p_input_tokens"] == 100


# --- model and timeout ---

def test_default_model_is_pinned_to_the_model_that_actually_serves_the_traffic() -> None:
    assert Settings.model_fields["GEMINI_MODEL"].default == "gemini-3.5-flash-lite"
    assert get_settings().GEMINI_CHAT_TIMEOUT_SECONDS == 45.0


@pytest.mark.asyncio
async def test_every_chat_call_carries_the_http_timeout_and_cache_counters_are_booked() -> None:
    db = UsageDB()
    configs: list[object] = []

    class Recording(ScriptedGemini):
        def generate_content(self, **kwargs: object) -> object:
            configs.append(kwargs["config"])
            return super().generate_content(**kwargs)

    gemini = Recording([_tool_call_response(_meta(5000, 30, 0, 2000)), SimpleNamespace(function_calls=[], candidates=[], text="Olá!", usage_metadata=_meta(6000, 40, 10, 5000))])
    await _agent(gemini, db).respond(tenant_id=TENANT, conversation={"id": "c"}, history=[])
    assert [c.http_options.timeout for c in configs] == [45_000, 45_000]  # type: ignore[attr-defined]
    assert db.calls[0][1]["p_cached_tokens"] == 7000 and db.calls[0][1]["p_thinking_tokens"] == 10


def test_context_keeps_the_stable_part_first_and_the_clock_last_without_seconds() -> None:
    fake = FakeSupabase()
    fake.rows["tenants"] = [{"id": str(TENANT), "name": "Pet Sintético", "timezone": "America/Sao_Paulo", "vertical_type": "PETSHOP", "enabled_modules": {}, "last_booking_lead_minutes": 0, "is_active": True}]
    context = WhatsAppAgent(service_client_factory=lambda: fake)._load_context(TENANT, None)
    keys = list(context)
    assert keys.index("approved_policies") < keys.index("current_datetime_local") < keys.index("hoje")
    assert keys[-1] == "amanha"
    assert context["current_datetime_local"][17:19] == "00"  # seconds truncated: repeated calls share the same prompt prefix


# --- webhook: a redelivered media message costs nothing ---

@pytest.mark.asyncio
async def test_redelivered_media_message_is_not_transcribed_again(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    fake.rows["messages"] = [{"id": "m-0", "tenant_id": str(TENANT), "conversation_id": "conversation-a", "external_message_id": "media-1"}]
    seen = _patch_endpoint(monkeypatch, fake, "quero banho")
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"audioMessage": {}}), headers=HEADERS)
    assert response.json()["processed"] == 0
    assert seen["fetch"] == [] and seen["ai_text"] == [] and seen["sent"] == []


@pytest.mark.asyncio
async def test_first_delivery_of_media_is_still_transcribed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _whatsapp_fake()
    seen = _patch_endpoint(monkeypatch, fake, "quero banho")
    response = await client.post("/api/v1/webhooks/whatsapp/evolution", json=_payload({"audioMessage": {}}), headers=HEADERS)
    assert response.json()["processed"] == 1 and seen["fetch"] == ["synthetic"]
