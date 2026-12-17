"""Bloco U: protection of each tenant's WhatsApp number (pacing, caps, loop guard, circuit breaker, admin controls).

Synthetic data only. Time and sleeping are injected, so nothing here really waits.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

import app.api.v1.endpoints.platform_guard as platform_guard
from app.api.v1.endpoints.platform_guard import build_overview
from app.api.v1.endpoints.whatsapp import connection_update_fields
from app.core.supabase import get_service_supabase_client
from app.main import app
from app.services import whatsapp_guard as guard
from app.services.whatsapp_guard import GuardLimits, LIMIT_FIELDS, resolve_limits
from test_api_security import TENANT_A, FakeSupabase, make_user, override_auth

TENANT_B = UUID("b1000000-0000-4000-8000-000000000001")
CHANNEL_A = "ca000000-0000-4000-8000-000000000001"
MIGRATION = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "202612170001_whatsapp_guard.sql"


class GuardDB:
    """Service-role fake with just enough query support; records every query so tenant filters can be asserted."""

    def __init__(self, rows: dict[str, list[dict[str, object]]] | None = None) -> None:
        self.rows = rows or {}
        self.queries: list[tuple[str, dict[str, object]]] = []
        self.rpc_calls: list[tuple[str, dict[str, object]]] = []
        self.fail_tables: set[str] = set()

    def rpc(self, name: str, arguments: dict[str, object]):
        self.rpc_calls.append((name, arguments))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=False))

    def table(self, name: str):
        return _Query(self, name)


class _Query:
    def __init__(self, db: GuardDB, table: str) -> None:
        self.db, self.table_name = db, table
        self.filters: dict[str, object] = {}
        self.min_created: str | None = None
        self.null_filters: set[str] = set()
        self.max_rows: int | None = None
        self.update_values: dict[str, object] | None = None
        self.insert_values: dict[str, object] | None = None
        self.deleting = False

    def select(self, *_a: object, **_k: object): return self
    def eq(self, key: str, value: object): self.filters[key] = value; return self
    def is_(self, key: str, _value: object): self.null_filters.add(key); return self
    def in_(self, key: str, values: list[object]): self.filters[key] = values; return self
    def gte(self, key: str, value: str): self.min_created = value; return self
    def order(self, *_a: object, **_k: object): return self
    def limit(self, count: int): self.max_rows = count; return self
    def update(self, values: dict[str, object]): self.update_values = values; return self
    def insert(self, values: dict[str, object]): self.insert_values = values; return self
    def delete(self): self.deleting = True; return self

    def execute(self):
        if self.table_name in self.db.fail_tables:
            raise RuntimeError("database down")
        self.db.queries.append((self.table_name, {**self.filters, **{f"{k}__null": True for k in self.null_filters}}))
        table = self.db.rows.setdefault(self.table_name, [])
        if self.insert_values is not None:
            row = {"id": f"row-{len(table) + 1}", **self.insert_values}
            table.append(row)
            return SimpleNamespace(data=[row])
        matched = [
            row for row in table
            if all((str(row.get(key)) in {str(v) for v in value} if isinstance(value, list) else str(row.get(key)) == str(value)) for key, value in self.filters.items())
            and all(row.get(key) is None for key in self.null_filters)
            and (self.min_created is None or str(row.get("created_at", "")) >= self.min_created)
        ]
        if self.update_values is not None:
            for row in matched:
                row.update(self.update_values)
            return SimpleNamespace(data=[dict(row) for row in matched])
        if self.deleting:
            for row in matched:
                table.remove(row)
            return SimpleNamespace(data=[])
        return SimpleNamespace(data=[dict(row) for row in matched[: self.max_rows]])


class FakeAdapter:
    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.typing: list[int] = []
        self.fail = fail

    async def send_text(self, instance: str, phone: str, text: str, typing_ms: int = 0) -> None:
        if self.fail:
            raise RuntimeError("provider down")
        self.sent.append((instance, phone, text))
        self.typing.append(typing_ms)


class Clock:
    """Fake time: sleeping just advances it."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture(autouse=True)
def clean_guard(monkeypatch: pytest.MonkeyPatch):
    guard.reset_state()
    monkeypatch.setattr(guard, "guard_enabled", lambda: True)
    yield
    guard.reset_state()


def _db(**extra: list[dict[str, object]]) -> GuardDB:
    rows: dict[str, list[dict[str, object]]] = {
        "whatsapp_channels": [{"id": CHANNEL_A, "tenant_id": str(TENANT_A), "send_paused": False, "connected_since": None}],
        "whatsapp_guard_settings": [],
        "messages": [],
    }
    rows.update(extra)
    return GuardDB(rows)


def _send(db: GuardDB, adapter: FakeAdapter, clock: Clock, **overrides: object):
    params: dict[str, object] = dict(
        tenant_id=TENANT_A, channel_id=CHANNEL_A, instance_name="inst-a", phone="+5511999990001", text="Olá!", kind="AI", conversation_id="cv1",
        sleep=clock.sleep, clock=clock, rng=lambda low, _high: low,
    )
    params.update(overrides)
    return guard.guarded_send(db, adapter, **params)  # type: ignore[arg-type]


def _outbound(count: int, *, tenant: object = TENANT_A, sender: str = "AI_AGENT", conversation: str = "cv1", minutes_ago: int = 1) -> list[dict[str, object]]:
    when = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()
    return [{"id": f"m{index}", "tenant_id": str(tenant), "conversation_id": conversation, "direction": "OUTBOUND", "sender_type": sender, "created_at": when} for index in range(count)]


# --- Limits ---------------------------------------------------------------------------------------------------

def test_built_in_defaults_match_the_documented_ranges() -> None:
    defaults = GuardLimits()
    for name, (low, high, default) in LIMIT_FIELDS.items():
        assert getattr(defaults, name) == default and low <= default <= high, name


def test_tenant_override_wins_then_platform_default_then_built_in() -> None:
    limits = resolve_limits({"per_hour": 100, "per_day": 400}, {"per_hour": 30, "per_day": None})
    assert (limits.per_hour, limits.per_day, limits.per_minute) == (30, 400, 6)


def test_limits_are_clamped_and_gaps_stay_ordered() -> None:
    limits = resolve_limits({"per_minute": 9999, "per_hour": 1, "min_gap_ms": 20000, "max_gap_ms": 1000}, None)
    assert limits.per_minute == 20 and limits.per_hour == 5
    assert limits.max_gap_ms >= limits.min_gap_ms
    assert resolve_limits({"per_hour": "garbage"}, None).per_hour == 60


@pytest.mark.asyncio
async def test_limits_lookup_is_tenant_scoped_cached_and_fails_open() -> None:
    db = _db(whatsapp_guard_settings=[{"tenant_id": None, "per_hour": 80}, {"tenant_id": str(TENANT_A), "per_hour": 20}, {"tenant_id": str(TENANT_B), "per_hour": 5}])
    assert (await guard.load_limits(db, TENANT_A)).per_hour == 20
    assert (await guard.load_limits(db, TENANT_B)).per_hour == 5
    assert (await guard.load_limits(db, UUID(int=7))).per_hour == 80  # no override: platform default
    before = len(db.queries)
    await guard.load_limits(db, TENANT_A)
    assert len(db.queries) == before  # cached
    guard.invalidate_limits_cache()
    broken = _db()
    broken.fail_tables.add("whatsapp_guard_settings")
    assert await guard.load_limits(broken, TENANT_A) == GuardLimits()


def test_new_number_starts_with_a_fraction_of_the_limits() -> None:
    limits = GuardLimits()
    now = datetime.now(UTC)
    assert guard.ramp_factor((now - timedelta(days=1)).isoformat(), limits, now=now) == 0.5
    assert guard.ramp_factor((now - timedelta(days=10)).isoformat(), limits, now=now) == 1.0
    assert guard.ramp_factor(None, limits, now=now) == 1.0
    assert guard.ramp_factor((now - timedelta(days=1)).isoformat(), GuardLimits(new_number_days=0), now=now) == 1.0


# --- Sending: pacing, typing, tests-off switch --------------------------------------------------------------------

@pytest.mark.asyncio
async def test_guard_is_off_under_unit_tests_so_the_suite_never_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    assert guard.guard_enabled() is False  # APP_ENV=test
    adapter = FakeAdapter()
    await guard.guarded_send(None, adapter, tenant_id=TENANT_A, channel_id=CHANNEL_A, instance_name="i", phone="+5511999990001", text="oi")
    assert adapter.sent == [("i", "+5511999990001", "oi")]


@pytest.mark.asyncio
async def test_replies_get_typing_time_and_a_gap_between_them() -> None:
    db, adapter, clock = _db(), FakeAdapter(), Clock()
    await _send(db, adapter, clock, text="x" * 100)  # 100 chars * 25 ms = 2.5 s of "typing", shown by the provider
    assert adapter.typing == [2500] and clock.slept == []  # the first message does not wait
    await _send(db, adapter, clock, text="Oi")  # second send right away: waits the minimum gap (2 s) and types 50 ms
    assert clock.slept == [pytest.approx(2.0, abs=0.01)] and adapter.typing == [2500, 50]
    assert len(adapter.sent) == 2


@pytest.mark.asyncio
async def test_typing_time_is_capped_and_can_be_switched_off() -> None:
    db, adapter, clock = _db(), FakeAdapter(), Clock()
    await _send(db, adapter, clock, text="x" * 2000)
    assert adapter.typing == [8000]  # max_typing_ms
    db.rows["whatsapp_guard_settings"] = [{"tenant_id": None, "typing_ms_per_char": 0}]
    guard.invalidate_limits_cache()
    await _send(db, adapter, clock, text="Oi")
    assert adapter.typing[-1] == 0


@pytest.mark.asyncio
async def test_provider_receives_the_typing_delay_in_the_same_send_request() -> None:
    import httpx
    from pydantic import SecretStr

    from app.integrations.whatsapp.evolution import EvolutionAPIAdapter

    seen: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(201, json={})

    settings = SimpleNamespace(EVOLUTION_API_BASE_URL="http://evolution.test", EVOLUTION_API_GLOBAL_KEY=SecretStr("synthetic"))
    adapter = EvolutionAPIAdapter(settings, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))  # type: ignore[arg-type]
    await adapter.send_text("inst-a", "+5511999990001", "Olá", typing_ms=1800)
    await adapter.send_text("inst-a", "+5511999990001", "Sem digitando")
    await adapter.send_text("inst-a", "+5511999990001", "Limitado", typing_ms=999999)
    assert seen[0] == ("/message/sendText/inst-a", {"number": "5511999990001", "text": "Olá", "delay": 1800})
    assert "delay" not in seen[1][1]
    assert seen[2][1]["delay"] == 15000


@pytest.mark.asyncio
async def test_gap_between_messages_is_random_not_fixed() -> None:
    db, adapter, clock = _db(), FakeAdapter(), Clock()
    draws = iter([2000, 5000])
    for text in ("a", "b", "c"):  # the first message does not wait, so only the 2nd and 3rd draw a gap
        await guard.guarded_send(db, adapter, tenant_id=TENANT_A, channel_id=CHANNEL_A, instance_name="inst-r", phone="+5511999990001", text=text, kind="HUMAN", sleep=clock.sleep, clock=clock, rng=lambda *_: next(draws))
    gaps = sorted(wait for wait in clock.slept if wait > 1.0)
    assert len(gaps) == 2 and gaps[0] == pytest.approx(2.0, abs=0.05) and gaps[1] == pytest.approx(5.0, abs=0.05)


# --- Sending: caps, loop, pause ---------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_hourly_cap_blocks_ai_and_notices_but_not_the_team() -> None:
    db = _db(messages=_outbound(60, sender="HUMAN_AGENT"))
    adapter, clock = FakeAdapter(), Clock()
    with pytest.raises(guard.RateExceeded):
        await _send(db, adapter, clock, kind="AI")
    with pytest.raises(guard.RateExceeded):
        await _send(db, adapter, clock, kind="SYSTEM")
    assert adapter.sent == []
    await _send(db, adapter, clock, kind="HUMAN")  # staff replying by hand is never cut off by the volume caps
    assert len(adapter.sent) == 1


@pytest.mark.asyncio
async def test_counts_only_the_tenants_own_messages() -> None:
    db = _db(messages=_outbound(300, tenant=TENANT_B))
    adapter = FakeAdapter()
    await _send(db, adapter, Clock())  # tenant A has sent nothing, tenant B's volume is irrelevant
    assert len(adapter.sent) == 1
    counted = [filters for table, filters in db.queries if table == "messages"]
    assert counted and all(filters["tenant_id"] == str(TENANT_A) for filters in counted)


@pytest.mark.asyncio
async def test_a_new_number_hits_the_caps_sooner() -> None:
    recent = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    db = _db(messages=_outbound(30, sender="AI_AGENT", conversation="other"))
    db.rows["whatsapp_channels"][0]["connected_since"] = recent
    with pytest.raises(guard.RateExceeded):  # 50% of 60 per hour = 30
        await _send(db, FakeAdapter(), Clock())


@pytest.mark.asyncio
async def test_too_many_ai_replies_to_one_contact_is_treated_as_a_loop() -> None:
    db = _db(messages=_outbound(12, sender="AI_AGENT", conversation="cv1"))
    adapter, clock = FakeAdapter(), Clock()
    with pytest.raises(guard.LoopSuspected):
        await _send(db, adapter, clock, kind="AI", conversation_id="cv1")
    await _send(db, adapter, clock, kind="AI", conversation_id="cv2")  # another contact is fine
    await _send(db, adapter, clock, kind="SYSTEM", conversation_id="cv1")  # only AI replies are loop-limited
    assert len(adapter.sent) == 2


@pytest.mark.asyncio
async def test_paused_channel_blocks_every_kind_of_send() -> None:
    db = _db()
    db.rows["whatsapp_channels"][0]["send_paused"] = True
    adapter = FakeAdapter()
    for kind in ("AI", "SYSTEM", "HUMAN"):
        with pytest.raises(guard.SendPaused):
            await _send(db, adapter, Clock(), kind=kind)
    assert adapter.sent == []
    state_queries = [filters for table, filters in db.queries if table == "whatsapp_channels"]
    assert all(filters == {"tenant_id": str(TENANT_A), "id": CHANNEL_A} for filters in state_queries)


@pytest.mark.asyncio
async def test_a_channel_of_another_tenant_is_never_read_as_ours() -> None:
    db = _db()
    db.rows["whatsapp_channels"] = [{"id": CHANNEL_A, "tenant_id": str(TENANT_B), "send_paused": True}]
    adapter = FakeAdapter()
    await _send(db, adapter, Clock())  # the paused row belongs to tenant B: no match for tenant A, so A is not paused
    assert len(adapter.sent) == 1


@pytest.mark.asyncio
async def test_a_per_minute_burst_beyond_the_queue_limit_is_refused() -> None:
    db, adapter, clock = _db(), FakeAdapter(), Clock()
    for _ in range(6):
        await _send(db, adapter, clock, kind="HUMAN", rng=lambda *_: 500)
    clock.now = 1000.0 + 10  # still inside the minute window: the 7th would wait ~50 s
    with pytest.raises(guard.RateExceeded):
        await _send(db, adapter, clock, kind="HUMAN", rng=lambda *_: 500)


# --- Sending: circuit breaker and fail-open ------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_success_and_failure_are_reported_to_the_breaker_with_tenant_and_channel() -> None:
    db, clock = _db(), Clock()
    await _send(db, FakeAdapter(), clock)
    with pytest.raises(RuntimeError):
        await _send(db, FakeAdapter(fail=True), clock)
    assert [(name, args["p_ok"]) for name, args in db.rpc_calls] == [("record_whatsapp_send_result", True), ("record_whatsapp_send_result", False)]
    assert all(args["p_tenant_id"] == str(TENANT_A) and args["p_channel_id"] == CHANNEL_A and args["p_threshold"] == 5 for _, args in db.rpc_calls)


@pytest.mark.asyncio
async def test_guard_infrastructure_errors_never_silence_a_customer() -> None:
    db = _db()
    db.fail_tables.update({"whatsapp_channels", "messages", "whatsapp_guard_settings"})
    adapter = FakeAdapter()
    await _send(db, adapter, Clock())
    assert len(adapter.sent) == 1


# --- Joining quick messages ---------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_quick_messages_from_one_customer_get_one_joined_reply() -> None:
    coalescer = guard.MessageCoalescer()
    gate = asyncio.Event()

    async def sleep(_seconds: float) -> None:
        await gate.wait()

    key = guard.coalescing_key(TENANT_A, "cv1")
    tasks = [asyncio.create_task(coalescer.collect(key, text, 4000, sleep=sleep)) for text in ("oi", "tem horário", "amanhã?")]
    await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(*tasks)
    assert results.count(None) == 2
    assert [item for item in results if item] == ["oi\ntem horário\namanhã?"]


@pytest.mark.asyncio
async def test_batches_are_kept_apart_by_tenant_and_conversation() -> None:
    coalescer = guard.MessageCoalescer()

    async def instant(_seconds: float) -> None:
        return None

    a = await coalescer.collect(guard.coalescing_key(TENANT_A, "cv1"), "A", 1000, sleep=instant)
    b = await coalescer.collect(guard.coalescing_key(TENANT_B, "cv1"), "B", 1000, sleep=instant)
    assert (a, b) == ("A", "B")
    assert await coalescer.collect(guard.coalescing_key(TENANT_A, "cv1"), "again", 0) == "again"


# --- Win-back limits ------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_reengagement_is_capped_per_day_and_spaced() -> None:
    action = "whatsapp.reengagement_send"
    now = datetime.now(UTC)
    limits = GuardLimits(reengagement_per_day=3, reengagement_min_gap_s=60)

    def logs(ages_s: list[int], tenant: object = TENANT_A) -> GuardDB:
        return GuardDB({"audit_logs": [{"tenant_id": str(tenant), "action": action, "created_at": (now - timedelta(seconds=age)).isoformat()} for age in ages_s]})

    await guard.reengagement_gate(logs([]), TENANT_A, limits, action=action)
    await guard.reengagement_gate(logs([600, 700]), TENANT_A, limits, action=action)
    with pytest.raises(guard.ReengagementLimit) as daily:
        await guard.reengagement_gate(logs([600, 700, 800]), TENANT_A, limits, action=action)
    assert "Limite diário" in daily.value.message
    with pytest.raises(guard.ReengagementLimit) as spaced:
        await guard.reengagement_gate(logs([10]), TENANT_A, limits, action=action)
    assert "Aguarde" in spaced.value.message
    await guard.reengagement_gate(logs([600, 700, 800], tenant=TENANT_B), TENANT_A, limits, action=action)  # B's sends do not count for A
    with pytest.raises(guard.ReengagementLimit) as off:
        await guard.reengagement_gate(logs([]), TENANT_A, GuardLimits(reengagement_per_day=0), action=action)
    assert "desativado" in off.value.message


# --- Connection events ---------------------------------------------------------------------------------------------------

NOW = "2026-12-17T15:00:00+00:00"


def test_logged_out_or_forbidden_disconnects_pause_sending() -> None:
    for code in (401, 403):
        fields = connection_update_fields({"connection_status": "CONNECTED"}, "DISCONNECTED", {"state": "close", "statusReason": code}, NOW)
        assert fields["send_paused"] is True and fields["send_paused_reason"] == f"disconnect_{code}"
        assert fields["last_disconnect_reason"] == str(code) and fields["last_disconnect_at"] == NOW


def test_ordinary_disconnects_are_recorded_but_do_not_pause() -> None:
    for data in ({"state": "close", "statusReason": 408}, {"state": "close"}, {"state": "close", "statusReason": "abc"}, None):
        fields = connection_update_fields({"connection_status": "CONNECTED"}, "DISCONNECTED", data, NOW)
        assert "send_paused" not in fields and fields["last_disconnect_at"] == NOW


def test_reconnecting_restarts_the_ramp_up_and_only_clears_a_logout_pause() -> None:
    first = connection_update_fields({"connection_status": "DISCONNECTED"}, "CONNECTED", {"state": "open"}, NOW)
    assert first["connected_since"] == NOW and "send_paused" not in first
    repeat = connection_update_fields({"connection_status": "CONNECTED"}, "CONNECTED", {"state": "open"}, NOW)
    assert "connected_since" not in repeat  # a repeated "open" does not reset the clock
    after_logout = connection_update_fields({"connection_status": "DISCONNECTED", "send_paused_reason": "disconnect_401"}, "CONNECTED", {"state": "open"}, NOW)
    assert after_logout["send_paused"] is False and after_logout["consecutive_send_failures"] == 0
    for reason in ("disconnect_403", "send_failures"):
        kept = connection_update_fields({"connection_status": "DISCONNECTED", "send_paused_reason": reason}, "CONNECTED", {"state": "open"}, NOW)
        assert "send_paused" not in kept  # only the platform owner lifts these


# --- Migration text -----------------------------------------------------------------------------------------------------

def test_migration_keeps_settings_private_and_the_breaker_function_callable_by_the_backend() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ALTER TABLE public.whatsapp_guard_settings ENABLE ROW LEVEL SECURITY" in sql and "FORCE ROW LEVEL SECURITY" in sql
    assert "REVOKE ALL ON public.whatsapp_guard_settings FROM PUBLIC, anon, authenticated" in sql
    assert "GRANT EXECUTE ON FUNCTION public.record_whatsapp_send_result(UUID, UUID, BOOLEAN, INTEGER) TO service_role" in sql
    assert "SECURITY DEFINER" in sql and "SET search_path = pg_catalog, public" in sql
    assert "WHERE tenant_id = p_tenant_id AND id = p_channel_id" in sql
    for column in ("send_paused", "consecutive_send_failures", "connected_since", "last_disconnect_reason"):
        assert column in sql
    # Tenants may read only the pause/disconnect flags, never the settings table.
    assert "GRANT SELECT (send_paused, send_paused_reason, last_disconnect_at, last_disconnect_reason) ON public.whatsapp_channels TO authenticated" in sql
    for name, (low, high, _default) in LIMIT_FIELDS.items():
        assert f"BETWEEN {low} AND {high}" in sql, name


# --- Admin ----------------------------------------------------------------------------------------------------------------

def test_overview_lists_paused_tenants_first_with_their_overrides_and_volume() -> None:
    tenants = [{"id": str(TENANT_A), "name": "Alfa"}, {"id": str(TENANT_B), "name": "Beta"}]
    settings = [{"tenant_id": None, "per_hour": 80}, {"tenant_id": str(TENANT_B), "per_hour": 10, "per_day": None}]
    channels = [
        {"tenant_id": str(TENANT_A), "is_active": True, "connection_status": "CONNECTED", "send_paused": False},
        {"tenant_id": str(TENANT_B), "is_active": True, "connection_status": "DISCONNECTED", "send_paused": True, "send_paused_reason": "disconnect_401", "consecutive_send_failures": 2},
    ]
    body = build_overview(tenants, settings, channels, [{"tenant_id": str(TENANT_A)}] * 3 + [{"tenant_id": str(TENANT_B)}])
    assert [item["name"] for item in body["tenants"]] == ["Beta", "Alfa"]
    beta, alfa = body["tenants"]
    assert beta["overrides"] == {"per_hour": 10} and beta["channel"]["send_paused"] is True and beta["sent_24h"] == 1
    assert alfa["sent_24h"] == 3 and alfa["overrides"] == {}
    assert body["defaults"]["per_hour"] == 80 and body["defaults"]["per_minute"] == 6
    assert body["ranges"]["per_minute"] == {"min": 1, "max": 20, "default": 6}


@pytest_asyncio.fixture
async def http() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _as_owner(db: GuardDB, monkeypatch: pytest.MonkeyPatch, *, aal: str = "aal2") -> list[dict[str, object]]:
    audits: list[dict[str, object]] = []

    async def record(**kwargs: object) -> None:
        audits.append(kwargs)

    monkeypatch.setattr(platform_guard, "record_audit_log", record)
    override_auth(FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"]), user=make_user(aal=aal))
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    return audits


@pytest.mark.asyncio
async def test_only_the_platform_owner_with_mfa_reaches_the_guard_controls(http: AsyncClient) -> None:
    db = _db()
    app.dependency_overrides[get_service_supabase_client] = lambda: db
    override_auth(FakeSupabase(role="TENANT_ADMIN"), user=make_user(aal="aal2"))  # a tenant admin is not the platform owner
    assert (await http.get("/api/v1/platform/whatsapp-guard")).status_code == 403
    assert (await http.put("/api/v1/platform/whatsapp-guard/defaults", json={"per_hour": 50})).status_code == 403
    assert (await http.post(f"/api/v1/platform/whatsapp-guard/tenants/{TENANT_A}/resume")).status_code == 403
    override_auth(FakeSupabase(role="MANAGER", membership_active=False, platform_roles=["PLATFORM_OWNER"]), user=make_user(aal="aal1"))
    assert (await http.get("/api/v1/platform/whatsapp-guard")).status_code == 403


@pytest.mark.asyncio
async def test_owner_changes_defaults_within_the_safe_ranges(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _db(whatsapp_guard_settings=[{"id": "g1", "tenant_id": None, "per_hour": 60, "per_minute": 6}])
    audits = _as_owner(db, monkeypatch)
    assert (await http.put("/api/v1/platform/whatsapp-guard/defaults", json={"per_minute": 500})).status_code == 422  # beyond the safe range
    assert (await http.put("/api/v1/platform/whatsapp-guard/defaults", json={"min_gap_ms": 9000, "max_gap_ms": 3000})).status_code == 422
    assert (await http.put("/api/v1/platform/whatsapp-guard/defaults", json={"unknown": 1})).status_code == 422
    assert (await http.put("/api/v1/platform/whatsapp-guard/defaults", json={})).status_code == 422
    ok = await http.put("/api/v1/platform/whatsapp-guard/defaults", json={"per_hour": 45})
    assert ok.status_code == 200 and ok.json()["changed"] == ["per_hour"]
    row = db.rows["whatsapp_guard_settings"][0]
    assert row["per_hour"] == 45 and row["per_minute"] == 6 and row["updated_by"]
    assert audits[-1]["action"] == "platform_whatsapp_guard.defaults_update"


@pytest.mark.asyncio
async def test_tenant_override_replaces_the_whole_override_and_clears_when_empty(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _db(tenants=[{"id": str(TENANT_A), "name": "Alfa"}])
    audits = _as_owner(db, monkeypatch)
    url = f"/api/v1/platform/whatsapp-guard/tenants/{TENANT_A}"
    assert (await http.put(f"/api/v1/platform/whatsapp-guard/tenants/{TENANT_B}", json={"per_hour": 20})).status_code == 404  # unknown tenant
    assert (await http.put(url, json={"per_hour": 20, "per_day": 100})).status_code == 200
    stored = [row for row in db.rows["whatsapp_guard_settings"] if row["tenant_id"] == str(TENANT_A)]
    assert len(stored) == 1 and stored[0]["per_hour"] == 20 and stored[0]["per_day"] == 100 and stored[0]["per_minute"] is None
    assert (await http.put(url, json={"per_hour": 30})).status_code == 200
    stored = [row for row in db.rows["whatsapp_guard_settings"] if row["tenant_id"] == str(TENANT_A)]
    assert len(stored) == 1 and stored[0]["per_hour"] == 30 and stored[0]["per_day"] is None  # replaced, not merged
    assert (await http.put(url, json={})).status_code == 200
    assert not [row for row in db.rows["whatsapp_guard_settings"] if row["tenant_id"] == str(TENANT_A)]  # back to the platform default
    assert all(audit["tenant_id"] == TENANT_A for audit in audits)


@pytest.mark.asyncio
async def test_resume_lifts_the_pause_only_for_that_tenants_channel(http: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _db()
    db.rows["whatsapp_channels"] = [
        {"id": CHANNEL_A, "tenant_id": str(TENANT_A), "provider": "EVOLUTION_API", "send_paused": True, "send_paused_reason": "send_failures", "consecutive_send_failures": 5},
        {"id": "cb", "tenant_id": str(TENANT_B), "provider": "EVOLUTION_API", "send_paused": True, "send_paused_reason": "disconnect_403", "consecutive_send_failures": 0},
    ]
    audits = _as_owner(db, monkeypatch)
    assert (await http.post(f"/api/v1/platform/whatsapp-guard/tenants/{TENANT_A}/resume")).status_code == 200
    first, second = db.rows["whatsapp_channels"]
    assert first["send_paused"] is False and first["send_paused_reason"] is None and first["consecutive_send_failures"] == 0
    assert second["send_paused"] is True  # another tenant's pause is untouched
    assert audits[-1]["action"] == "platform_whatsapp_guard.resume"
    unknown = UUID(int=99)
    assert (await http.post(f"/api/v1/platform/whatsapp-guard/tenants/{unknown}/resume")).status_code == 404
