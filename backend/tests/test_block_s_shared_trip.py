"""Bloco S: pets do mesmo pedido buscados e entregues juntos (viagem compartilhada). Synthetic data only."""
import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.api.v1.endpoints import pickup_knowledge
from app.api.v1.schemas import PickupUpdate, TenantSettingsUpdate
from app.integrations.whatsapp import agent as agent_module
from app.integrations.whatsapp.agent import WhatsAppAgent, _group_confirmation_text
from app.services import pickup_capacity, scheduling
from app.services.group_booking import plan_group, plan_options
from app.services.pickup_capacity import busy_stops, has_free_driver, trip_has_free_driver
from app.services.quote_service import ServiceQuote
from test_block_r_group_booking import (
    CUSTOMER, PENDING, PET_1, PET_2, TENANT, _Db, _agent_with, _fake_slots_for, _petshop_db,
)

BASE = datetime(2035, 5, 7, 12, 0, tzinfo=UTC)  # 09:00 local


def _row(trip: str | None, pickup_min: int, delivery_min: int, status: str = "SCHEDULED", leg: str = "BOTH") -> dict:
    return {"status": status, "leg": leg, "trip_group_id": trip, "planned_pickup_at": (BASE + timedelta(minutes=pickup_min)).isoformat(), "planned_delivery_at": (BASE + timedelta(minutes=delivery_min)).isoformat()}


# ---- capacity: one stop per trip ----

def test_rows_of_one_shared_trip_count_as_one_stop_each_way() -> None:
    shared = busy_stops([_row("trip-1", -20, 140), _row("trip-1", -20, 140)])
    separate = busy_stops([_row(None, -20, 140), _row(None, -20, 140)])
    assert len(shared) == 2 and len(separate) == 4


def test_different_trips_with_the_same_times_still_count_separately() -> None:
    assert len(busy_stops([_row("trip-1", -20, 140), _row("trip-2", -20, 140)])) == 4


def test_canceled_rows_of_a_trip_do_not_block() -> None:
    assert busy_stops([_row("trip-1", -20, 140, status="CANCELED")]) == []


def test_shared_trip_fits_one_driver_when_pets_would_collide_separately() -> None:
    first_start, last_end = BASE, BASE + timedelta(hours=2)
    own_pet_stops = busy_stops([_row("other", 0, 60)])  # no relation to this trip's times
    assert trip_has_free_driver(1, own_pet_stops, first_start, last_end)
    one_pet = busy_stops([_row(None, -20, 80)])  # pet 1 as a separate trip holds the 08:40 pickup
    assert not has_free_driver(1, one_pet, BASE, BASE + timedelta(hours=1))  # pet 2 alone would collide
    assert busy_stops([_row("trip-x", -20, 140)]) and trip_has_free_driver(1, [], first_start, last_end)


def test_another_trip_at_the_pickup_time_blocks_the_whole_shared_trip() -> None:
    other = busy_stops([_row(None, -20, 400)])
    assert not trip_has_free_driver(1, other, BASE, BASE + timedelta(hours=2))
    assert trip_has_free_driver(2, other, BASE, BASE + timedelta(hours=2))


def test_pickup_only_shared_trip_ignores_the_delivery_side() -> None:
    other = busy_stops([_row(None, -300, 140, leg="DELIVERY_ONLY")])  # holds only the 11:20 delivery
    assert trip_has_free_driver(1, other, BASE, BASE + timedelta(hours=2), "PICKUP_ONLY")
    assert not trip_has_free_driver(1, other, BASE, BASE + timedelta(hours=2), "BOTH")


# ---- planner: whole-plan check ----

def test_plan_ok_can_reject_the_whole_plan() -> None:
    assert plan_group([60, 60], BASE, _fake_slots_for(["a", "b"]), plan_ok=lambda plan: False) is None
    seen: list[int] = []
    plan = plan_group([60, 60], BASE, _fake_slots_for(["a", "b"]), plan_ok=lambda plan: (seen.append(len(plan)), True)[1])
    assert plan is not None and seen == [2]


def test_plan_options_keep_only_plans_accepted_as_a_whole() -> None:
    everything = plan_options([60, 60], _fake_slots_for(["a"]))
    only_late = plan_options([60, 60], _fake_slots_for(["a"]), plan_ok=lambda plan: datetime.fromisoformat(plan[0]["starts_at"]) >= BASE + timedelta(minutes=60))
    assert everything[0][0]["starts_at"] == BASE.isoformat()
    assert only_late and only_late[0][0]["starts_at"] == (BASE + timedelta(minutes=60)).isoformat()
    assert all(datetime.fromisoformat(option[0]["starts_at"]) >= BASE + timedelta(minutes=60) for option in only_late)


# ---- pricing ----

def _entries() -> list[dict]:
    return [{"quote": ServiceQuote(True, UUID(int=1), price=Decimal("85.00"), duration_minutes=60)} for _ in range(2)]


def test_shared_trip_charges_the_transport_once() -> None:
    tenant = {"pickup_delivery_price_cents": 2000, "pickup_group_together": True}
    result = WhatsAppAgent._group_pricing(tenant, _entries(), "BOTH")
    assert result["total"] == "190.00" and result["viagem_compartilhada"] is True and result["preco_leva_e_traz"] == "20.00"
    assert "preco_leva_e_traz_por_pet" not in result


def test_separate_trips_charge_the_transport_per_pet() -> None:
    tenant = {"pickup_delivery_price_cents": 2000, "pickup_group_together": False}
    result = WhatsAppAgent._group_pricing(tenant, _entries(), "BOTH")
    assert result["total"] == "210.00" and result["viagem_compartilhada"] is False and result["preco_leva_e_traz_por_pet"] == "20.00"


def test_no_transport_means_no_shared_trip_and_no_charge() -> None:
    result = WhatsAppAgent._group_pricing({"pickup_group_together": True}, _entries(), None)
    assert result["total"] == "170.00" and result["viagem_compartilhada"] is False


def test_shared_trip_only_applies_with_pickup_and_the_setting() -> None:
    assert WhatsAppAgent._shared_trip({"pickup_group_together": True}, True) is True
    assert WhatsAppAgent._shared_trip({"pickup_group_together": True}, False) is False
    assert WhatsAppAgent._shared_trip({"pickup_group_together": False}, True) is False
    assert WhatsAppAgent._shared_trip({}, True) is False


# ---- agent: availability and proposal with the setting on and off ----

def _patch_pickup_world(monkeypatch: pytest.MonkeyPatch, busy: list | None = None) -> None:
    def fake_available(db, context, day, service_id, professional_id, customer_id, duration, extra_busy=None, cache=None):
        return _fake_slots_for(["a", "b"], origin=datetime.fromisoformat(f"{day}T12:00:00+00:00"))(duration, extra_busy or [])

    monkeypatch.setattr(scheduling, "available_slots", fake_available)
    monkeypatch.setattr(pickup_capacity, "count_drivers", lambda *_a: 1)
    monkeypatch.setattr(pickup_capacity, "load_busy_stops", lambda *_a, **_k: busy or [])


def _times(option: dict) -> list[str]:
    return [item["hora"] for item in option["horarios"]]


def test_with_the_setting_on_two_pets_with_one_driver_are_offered_at_the_same_time(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _petshop_db()
    db.tables["tenants"][0]["pickup_group_together"] = True
    agent = _agent_with(monkeypatch, db)
    _patch_pickup_world(monkeypatch)
    result = agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Mel"], "requires_pickup": True, "pickup_leg": "BOTH"}, {"customer_id": CUSTOMER})
    assert result["available"] is True and result["viagem_compartilhada"] is True and "viagem" in result
    first = _times(result["opcoes"][0])
    assert first[0] == first[1]
    assert result["total"] == "100.00" and result["preco_leva_e_traz"] == "0.00"


def test_with_the_setting_off_one_driver_forces_the_second_pet_later(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _petshop_db()
    agent = _agent_with(monkeypatch, db)
    _patch_pickup_world(monkeypatch)
    result = agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Mel"], "requires_pickup": True, "pickup_leg": "BOTH"}, {"customer_id": CUSTOMER})
    assert result["available"] is True and result["viagem_compartilhada"] is False
    first = _times(result["opcoes"][0])
    assert first[0] != first[1]


def test_shared_trip_is_refused_when_another_trip_blocks_the_only_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _petshop_db()
    db.tables["tenants"][0]["pickup_group_together"] = True
    agent = _agent_with(monkeypatch, db)
    _patch_pickup_world(monkeypatch, busy=[(datetime(2035, 5, 7, 0, 0, tzinfo=UTC), datetime(2035, 5, 8, 0, 0, tzinfo=UTC))])
    result = agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Mel"], "requires_pickup": True}, {"customer_id": CUSTOMER})
    assert result["available"] is False


def test_proposal_remembers_that_the_trip_is_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _petshop_db()
    db.tables["tenants"][0]["pickup_group_together"] = True
    db.tables["customers"] = [{"id": CUSTOMER, "tenant_id": str(TENANT), "address_line": "Rua das Flores 10, Centro"}]
    agent = _agent_with(monkeypatch, db)
    _patch_pickup_world(monkeypatch)
    monkeypatch.setattr(agent_module, "_existing_appointment", lambda *_a: None)
    start = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=3)
    result = agent._propose_appointment(
        TENANT, {"id": "conv-1", "customer_id": CUSTOMER},
        {"service_name": "Banho", "starts_at": start.isoformat(), "pet_names": ["Seiya", "Mel"], "requires_pickup": True, "pickup_leg": "BOTH", "pickup_address": "Rua das Flores 10, Centro"},
    )
    assert result["available"] is True and result["viagem_compartilhada"] is True
    update = next(call for call in db.calls if call[0] == "conversations" and call[1] == "update")
    pending = update[3]["pending_appointment"]
    assert pending["shared_trip"] is True and update[2]["tenant_id"] == str(TENANT)
    starts = {item["starts_at"] for item in pending["items"]}
    assert len(starts) == 1


def test_confirmation_text_says_pets_travel_together_only_when_shared() -> None:
    shared = _group_confirmation_text(_Db(), TENANT, {**PENDING, "shared_trip": True})
    separate = _group_confirmation_text(_Db(), TENANT, {**PENDING, "shared_trip": False})
    assert "juntos, em uma só viagem" in shared and "Cada pet tem a sua busca" not in shared
    assert "Cada pet tem a sua busca e entrega" in separate and "juntos" not in separate


def test_group_rpc_arguments_do_not_change_the_database_decides_with_the_tenant_setting() -> None:
    # The shared trip is decided by the database from the tenant row, so the RPC payload stays tenant-scoped and unchanged.
    db = _Db()
    agent_module._confirm_group(db, TENANT, {"id": "conv-1"}, {**PENDING, "shared_trip": True})
    name, params = db.rpcs[0]
    assert name == "create_appointment_group" and params["p_tenant_id"] == str(TENANT)
    assert "p_shared_trip" not in params and [item["pet_id"] for item in params["p_items"]] == [PET_1, PET_2]


# ---- settings ----

def test_settings_accept_the_toggle_and_reject_null() -> None:
    assert TenantSettingsUpdate(pickup_group_together=True).pickup_group_together is True
    assert TenantSettingsUpdate(pickup_group_together=False).pickup_group_together is False
    with pytest.raises(ValidationError):
        TenantSettingsUpdate(pickup_group_together=None)
    with pytest.raises(ValidationError):
        TenantSettingsUpdate(pickup_group_together="talvez")


# ---- driver / status applies to the whole trip ----

class _Chain:
    def __init__(self, client: "_Client", table: str) -> None:
        self.client, self.table, self.op, self.payload, self.filters = client, table, "select", None, []

    def select(self, *_a: object) -> "_Chain":
        return self

    def update(self, payload: dict) -> "_Chain":
        self.op, self.payload = "update", payload
        return self

    def _filter(self, kind: str, column: str, value: object) -> "_Chain":
        self.filters.append((kind, column, value))
        return self

    def eq(self, column: str, value: object) -> "_Chain":
        return self._filter("eq", column, value)

    def neq(self, column: str, value: object) -> "_Chain":
        return self._filter("neq", column, value)

    def limit(self, *_a: object) -> "_Chain":
        return self

    def execute(self) -> SimpleNamespace:
        self.client.calls.append((self.table, self.op, self.payload, list(self.filters)))
        if self.op == "select":
            return SimpleNamespace(data=[{"status": "EN_ROUTE_PICKUP"}])
        is_primary = any(kind == "eq" and column == "id" for kind, column, _ in self.filters)
        if is_primary:
            return SimpleNamespace(data=[{"id": "p1", "tenant_id": str(TENANT), "appointment_id": "a1", "status": (self.payload or {}).get("status", "EN_ROUTE_PICKUP"), "trip_group_id": self.client.trip}])
        return SimpleNamespace(data=[])


class _Client:
    def __init__(self, trip: str | None) -> None:
        self.trip, self.calls = trip, []

    def table(self, name: str) -> _Chain:
        return _Chain(self, name)


def _run_update(monkeypatch: pytest.MonkeyPatch, trip: str | None, payload: dict) -> _Client:
    async def no_audit(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(pickup_knowledge, "record_audit_log", no_audit)
    monkeypatch.setattr(pickup_knowledge, "notify_status_event", no_audit)
    client = _Client(trip)
    context = SimpleNamespace(tenant_id=TENANT, role="MANAGER")
    asyncio.run(pickup_knowledge.update_pickup(TENANT, UUID(int=7), PickupUpdate(**payload), context, context, SimpleNamespace(sub=UUID(int=9)), client))
    return client


def _peer_updates(client: _Client) -> list[tuple]:
    return [call for call in client.calls if call[1] == "update" and not any(kind == "eq" and column == "id" for kind, column, _ in call[3])]


def test_status_step_applies_to_the_other_pets_of_the_trip_scoped_to_the_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _run_update(monkeypatch, "trip-1", {"status": "PICKED_UP"})
    peers = _peer_updates(client)
    assert len(peers) == 1
    _table, _op, payload, filters = peers[0]
    assert payload == {"status": "PICKED_UP"}
    assert ("eq", "tenant_id", str(TENANT)) in filters and ("eq", "trip_group_id", "trip-1") in filters
    assert ("neq", "id", str(UUID(int=7))) in filters and ("eq", "status", "EN_ROUTE_PICKUP") in filters


def test_driver_assignment_applies_to_the_whole_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    members = SimpleNamespace()
    original = _Chain.execute

    def with_member(self: _Chain) -> SimpleNamespace:
        if self.table == "tenant_memberships":
            self.client.calls.append((self.table, self.op, self.payload, list(self.filters)))
            return SimpleNamespace(data=[{"user_id": str(UUID(int=5))}])
        return original(self)

    monkeypatch.setattr(_Chain, "execute", with_member)
    del members
    client = _run_update(monkeypatch, "trip-1", {"driver_user_id": str(UUID(int=5))})
    peers = _peer_updates(client)
    assert len(peers) == 1 and peers[0][2] == {"driver_user_id": str(UUID(int=5))}


def test_cancel_stays_with_its_own_pet(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _peer_updates(_run_update(monkeypatch, "trip-1", {"status": "CANCELED"})) == []


def test_single_pet_pickup_does_not_touch_other_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _peer_updates(_run_update(monkeypatch, None, {"status": "PICKED_UP"})) == []


# ---- migration guard rails (the database cannot be exercised here) ----

def _migration() -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "202612160005_shared_pickup_trip.sql").read_text(encoding="utf-8")


def test_migration_defines_the_setting_the_trip_column_and_one_stop_per_trip() -> None:
    sql = _migration()
    assert "pickup_group_together BOOLEAN NOT NULL DEFAULT FALSE" in sql
    assert "trip_group_id UUID" in sql
    assert "count(DISTINCT stops.trip_key)" in sql
    assert "DROP FUNCTION IF EXISTS public.pickup_stop_overlap_count(UUID, TIMESTAMPTZ, UUID);" in sql
    assert "app.pickup_trip_group" in sql and "assert_pickup_trip_capacity" in sql


def test_permissions_fix_lets_the_ai_call_the_helpers_and_keeps_users_out() -> None:
    from pathlib import Path
    sql = (Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "202612160006_fix_shared_trip_permissions.sql").read_text(encoding="utf-8")
    first = _migration()
    # The helpers are revoked from everybody in 0005, so every caller needs a grant or must run as definer.
    assert "REVOKE ALL ON FUNCTION public.refresh_pickup_trip(UUID, UUID) FROM PUBLIC, anon, authenticated;" in first
    assert "GRANT EXECUTE ON FUNCTION public.refresh_pickup_trip(UUID, UUID) TO service_role;" in sql
    assert "GRANT EXECUTE ON FUNCTION public.assert_pickup_trip_capacity(UUID, UUID) TO service_role;" in sql
    assert "TO authenticated" not in sql.replace("FROM authenticated", "").replace("FROM PUBLIC, anon, authenticated", "")
    for trigger_function in ("sync_pickup_delivery_times", "refresh_trip_after_change"):
        body = sql.split(f"FUNCTION public.{trigger_function}()", 1)[1].split("$$;", 1)[0]
        assert "SECURITY DEFINER" in body and "SET search_path = pg_catalog, public" in body


def test_migration_keeps_every_query_tenant_scoped() -> None:
    sql = _migration()
    for fragment in ("WHERE pd.tenant_id = p_tenant_id AND pd.trip_group_id = p_trip_group_id", "WHERE tenant_id = p_tenant_id AND trip_group_id = p_trip_group_id", "WHERE tenant_id = NEW.tenant_id AND appointment_id = NEW.id"):
        assert fragment in sql
    assert "FROM PUBLIC, anon, authenticated" in sql
