"""Bloco R: several pets of the same customer in one WhatsApp request."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.integrations.whatsapp import agent as agent_module
from app.integrations.whatsapp.agent import (
    _GROUP_RULE,
    WhatsAppAgent,
    _confirm_group,
    _group_confirmation_text,
    _group_pet_names,
    _tools_for_tenant,
)
from app.services import scheduling
from app.services.group_booking import MAX_PETS_PER_BOOKING, plan_group, plan_options
from app.services.quote_service import ServiceQuote
from test_block_i_scheduling import _booking, _Client, _context, _future_day, _local, PRO_A, PRO_B

TENANT = UUID("a1000000-0000-4000-8000-000000000001")
OTHER_TENANT = UUID("b2000000-0000-4000-8000-000000000002")
SERVICE_ID = "c1000000-0000-4000-8000-000000000001"
PET_1 = "d1000000-0000-4000-8000-000000000001"
PET_2 = "d1000000-0000-4000-8000-000000000002"
PET_OTHER = "d1000000-0000-4000-8000-000000000009"
CUSTOMER = "e1000000-0000-4000-8000-000000000001"
OTHER_CUSTOMER = "e1000000-0000-4000-8000-0000000000ff"
BASE = datetime(2035, 5, 7, 12, 0, tzinfo=UTC)


def _iso(minutes: int) -> str:
    return (BASE + timedelta(minutes=minutes)).isoformat()


def _fake_slots_for(attendants: list[str], grid_minutes: int = 15, day_minutes: int = 360, origin: datetime = BASE):
    """Slots on a 15-minute grid per attendant; tentative bookings block their own attendant only."""

    def slots_for(duration: int, tentative: list[tuple]) -> list[dict]:
        found = []
        for pro in attendants:
            busy = [(datetime.fromisoformat(s), datetime.fromisoformat(e)) for who, s, e in tentative if who == pro]
            for offset in range(0, day_minutes - duration + 1, grid_minutes):
                start, end = origin + timedelta(minutes=offset), origin + timedelta(minutes=offset + duration)
                if all(end <= b_start or start >= b_end for b_start, b_end in busy):
                    found.append({"professional_id": pro, "starts_at": start.isoformat(), "ends_at": end.isoformat()})
        return found

    return slots_for


# ---- planner ----

def test_two_attendants_book_both_pets_at_the_same_time() -> None:
    plan = plan_group([60, 60], BASE, _fake_slots_for(["a", "b"]))
    assert plan is not None
    assert plan[0]["starts_at"] == plan[1]["starts_at"] == BASE.isoformat()
    assert {plan[0]["professional_id"], plan[1]["professional_id"]} == {"a", "b"}


def test_one_attendant_books_pets_one_after_the_other() -> None:
    plan = plan_group([60, 60], BASE, _fake_slots_for(["a"]))
    assert plan is not None
    assert plan[0]["starts_at"] == _iso(0)
    assert plan[1]["starts_at"] == _iso(60)


def test_one_attendant_three_pets_are_chained() -> None:
    plan = plan_group([60, 30, 60], BASE, _fake_slots_for(["a"]))
    assert plan is not None
    assert [slot["starts_at"] for slot in plan] == [_iso(0), _iso(60), _iso(90)]


def test_buffer_between_pets_is_respected_through_the_slot_source() -> None:
    def slots_for(duration: int, tentative: list[tuple]) -> list[dict]:
        busy_until = max((datetime.fromisoformat(e) + timedelta(minutes=10) for _p, _s, e in tentative), default=BASE)
        return [
            {"professional_id": "a", "starts_at": (BASE + timedelta(minutes=m)).isoformat(), "ends_at": (BASE + timedelta(minutes=m + duration)).isoformat()}
            for m in range(0, 240, 5)
            if BASE + timedelta(minutes=m) >= busy_until
        ]

    plan = plan_group([60, 60], BASE, slots_for)
    assert plan is not None
    assert plan[1]["starts_at"] == _iso(70)


def test_no_solution_when_the_second_pet_does_not_fit() -> None:
    plan = plan_group([60, 60], BASE + timedelta(minutes=300), _fake_slots_for(["a"], day_minutes=360))
    assert plan is None


def test_first_pet_must_start_exactly_at_the_requested_time() -> None:
    assert plan_group([60, 60], BASE + timedelta(minutes=7), _fake_slots_for(["a", "b"])) is None


def test_accepts_hook_can_reject_a_slot() -> None:
    plan = plan_group([60, 60], BASE, _fake_slots_for(["a", "b"]), accepts=lambda slot, placed: slot["professional_id"] != "b")
    assert plan is not None
    assert plan[1]["starts_at"] == _iso(60)
    assert plan_group([60, 60], BASE, _fake_slots_for(["a", "b"]), accepts=lambda *_a: False) is None


def test_options_are_earliest_first_and_limited() -> None:
    options = plan_options([60, 60], _fake_slots_for(["a"]))
    assert 1 <= len(options) <= 8
    starts = [option[0]["starts_at"] for option in options]
    assert starts == sorted(starts)
    assert all(len(option) == 2 for option in options)
    assert len(plan_options([60, 60], _fake_slots_for(["a"]), limit=2)) == 2


# ---- scheduling: tentative bookings and cache ----

def test_extra_busy_blocks_that_attendant_and_default_is_unchanged() -> None:
    day = _future_day()
    client = _Client(professionals=[{"id": PRO_A, "name": "A"}], appointments=[])
    free = scheduling.available_slots(client, _context(), day.isoformat(), UUID(int=1), None, UUID(int=0), 60)
    assert "09:00" in {_local(s) for s in free}
    start = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)  # 09:00 local
    tentative = [(PRO_A, start.isoformat(), (start + timedelta(minutes=60)).isoformat())]
    blocked = scheduling.available_slots(client, _context(), day.isoformat(), UUID(int=1), None, UUID(int=0), 60, extra_busy=tentative)
    assert "09:00" not in {_local(s) for s in blocked}
    assert "11:00" in {_local(s) for s in blocked}


def test_cache_reuses_the_day_reads() -> None:
    day = _future_day()
    client = _Client(professionals=[{"id": PRO_A, "name": "A"}, {"id": PRO_B, "name": "B"}], appointments=[_booking(day, PRO_A, (9, 0), (10, 0))])
    calls: list[str] = []
    original = client.table

    def counting(name: str):
        calls.append(name)
        return original(name)

    client.table = counting  # type: ignore[method-assign]
    cache: dict = {}
    first = scheduling.available_slots(client, _context(), day.isoformat(), UUID(int=1), None, UUID(int=0), 60, cache=cache)
    reads_after_first = len(calls)
    second = scheduling.available_slots(client, _context(), day.isoformat(), UUID(int=1), None, UUID(int=0), 60, cache=cache)
    assert first == second
    assert len(calls) == reads_after_first


# ---- tool declarations and request parsing ----

def test_group_pet_names_requires_two_distinct_names() -> None:
    assert _group_pet_names({"pet_names": ["Seiya", "Mel"]}) == ["Seiya", "Mel"]
    assert _group_pet_names({"pet_names": ["Seiya", " seiya "]}) == []
    assert _group_pet_names({"pet_names": ["Seiya"]}) == []
    assert _group_pet_names({"pet_names": "Seiya, Mel"}) == []
    assert _group_pet_names({}) == []


def test_pet_names_exists_only_for_pet_shops() -> None:
    pet = {"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}}
    barber = {"vertical_type": "BARBERSHOP", "enabled_modules": {}}
    for name in ("check_availability", "create_appointment"):
        assert "pet_names" in next(t for t in _tools_for_tenant(pet) if t["name"] == name)["parameters"]["properties"]
        assert "pet_names" not in next(t for t in _tools_for_tenant(barber) if t["name"] == name)["parameters"]["properties"]


def test_rule_tells_the_ai_to_send_all_pets_in_one_call() -> None:
    assert "pet_names" in _GROUP_RULE and "nunca chame create_appointment uma vez por pet" in _GROUP_RULE
    assert MAX_PETS_PER_BOOKING == 4


# ---- pricing ----

def test_group_pricing_sums_services_and_charges_transport_per_pet() -> None:
    entries = [{"quote": ServiceQuote(True, UUID(int=1), price=Decimal("50.00"), duration_minutes=60)}, {"quote": ServiceQuote(True, UUID(int=1), price=Decimal("70.00"), duration_minutes=60)}]
    tenant = {"pickup_price_cents": 1000, "delivery_price_cents": 1500, "pickup_delivery_price_cents": 2500}
    assert WhatsAppAgent._group_pricing(tenant, entries, "BOTH")["total"] == "170.00"
    assert WhatsAppAgent._group_pricing(tenant, entries, "PICKUP_ONLY")["total"] == "140.00"
    assert WhatsAppAgent._group_pricing(tenant, entries, None)["total"] == "120.00"
    assert WhatsAppAgent._group_pricing({}, entries, "BOTH")["total"] == "120.00"


# ---- confirmation ----

class _Result:
    def __init__(self, data: list[dict]) -> None:
        self.data = data


class _Q:
    def __init__(self, db: "_Db", name: str) -> None:
        self.db, self.name, self.filters, self.op, self.payload = db, name, {}, "select", None

    def select(self, *_a: object) -> "_Q":
        return self

    def eq(self, column: str, value: object) -> "_Q":
        self.filters[column] = value
        return self

    def limit(self, *_a: object) -> "_Q":
        return self

    def in_(self, *_a: object) -> "_Q":
        return self

    def insert(self, payload: dict) -> "_Q":
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload: dict) -> "_Q":
        self.op, self.payload = "update", payload
        return self

    def execute(self) -> _Result:
        self.db.calls.append((self.name, self.op, dict(self.filters), self.payload))
        rows = self.db.tables.get(self.name, [])
        if self.op == "select":
            return _Result([row for row in rows if all(row.get(k) == v for k, v in self.filters.items())])
        return _Result([])


class _Rpc:
    def __init__(self, db: "_Db", name: str, params: dict) -> None:
        self.db, self.name, self.params = db, name, params

    def execute(self) -> _Result:
        self.db.rpcs.append((self.name, self.params))
        if self.db.rpc_error:
            raise RuntimeError("slot taken")
        return _Result([{"id": f"appt-{i}"} for i, _ in enumerate(self.params["p_items"])])


class _Db:
    def __init__(self, rpc_error: bool = False) -> None:
        self.calls: list[tuple] = []
        self.rpcs: list[tuple] = []
        self.rpc_error = rpc_error
        self.tables = {
            "tenants": [{"id": str(TENANT), "timezone": "America/Sao_Paulo"}],
            "services": [{"id": SERVICE_ID, "tenant_id": str(TENANT), "name": "Banho"}],
            "pets": [{"id": PET_1, "tenant_id": str(TENANT), "name": "Seiya"}, {"id": PET_2, "tenant_id": str(TENANT), "name": "Mel"}],
            "appointments": [],
        }

    def table(self, name: str) -> _Q:
        return _Q(self, name)

    def rpc(self, name: str, params: dict) -> _Rpc:
        return _Rpc(self, name, params)


PENDING = {
    "kind": "GROUP",
    "customer_id": CUSTOMER,
    "service_id": SERVICE_ID,
    "items": [
        {"pet_id": PET_1, "professional_id": "pro-1", "starts_at": "2035-05-07T18:00:00+00:00", "ends_at": "2035-05-07T19:00:00+00:00", "notes": None},
        {"pet_id": PET_2, "professional_id": "pro-2", "starts_at": "2035-05-07T18:00:00+00:00", "ends_at": "2035-05-07T19:00:00+00:00", "notes": "bravo"},
    ],
    "requires_pickup": True,
    "pickup_leg": "DELIVERY_ONLY",
    "pickup_address": "Rua das Flores 10",
}
CONVERSATION = {"id": "conv-1"}


def test_confirmation_creates_all_pets_in_one_atomic_rpc_scoped_to_the_tenant() -> None:
    db = _Db()
    text, handoff = _confirm_group(db, TENANT, CONVERSATION, PENDING)
    assert handoff is False
    assert len(db.rpcs) == 1
    name, params = db.rpcs[0]
    assert name == "create_appointment_group"
    assert params["p_tenant_id"] == str(TENANT) and params["p_tenant_id"] != str(OTHER_TENANT)
    assert params["p_customer_id"] == CUSTOMER
    assert [item["pet_id"] for item in params["p_items"]] == [PET_1, PET_2]
    assert all(item["service_id"] == SERVICE_ID for item in params["p_items"])
    assert params["p_requires_pickup"] is True and params["p_pickup_leg"] == "DELIVERY_ONLY"
    assert params["p_pickup_address"] == "Rua das Flores 10" and params["p_source"] == "WHATSAPP_AI"
    assert "Seiya" in text and "Mel" in text and "Entrega incluída" in text and "bravo" in text
    audits = [call for call in db.calls if call[0] == "audit_logs"]
    assert len(audits) == 2 and all(call[3]["tenant_id"] == str(TENANT) for call in audits)
    cleared = [call for call in db.calls if call[0] == "conversations" and call[1] == "update"]
    assert cleared and cleared[0][2]["tenant_id"] == str(TENANT) and cleared[0][3]["pending_appointment"] is None


def test_confirmation_failure_hands_over_and_keeps_nothing_half_done() -> None:
    db = _Db(rpc_error=True)
    text, handoff = _confirm_group(db, TENANT, CONVERSATION, PENDING)
    assert handoff is True and "equipe" in text
    assert not [call for call in db.calls if call[0] == "audit_logs"]


def test_duplicate_group_is_not_created_twice() -> None:
    db = _Db()
    db.tables["appointments"] = [{"id": "x", "tenant_id": str(TENANT), "customer_id": CUSTOMER, "service_id": SERVICE_ID, "starts_at": "2035-05-07T18:00:00+00:00", "pet_id": PET_1, "requires_pickup": False}]
    text, handoff = _confirm_group(db, TENANT, CONVERSATION, PENDING)
    assert handoff is False and "já estão confirmados" in text
    assert db.rpcs == []


def test_group_confirmation_text_lists_each_pet_with_its_time() -> None:
    text = _group_confirmation_text(_Db(), TENANT, {**PENDING, "requires_pickup": False})
    assert text.count("•") == 2
    assert "Banho para Seiya" in text and "Banho para Mel" in text and "15:00" in text


def test_process_step_routes_group_pending_to_the_group_confirmation() -> None:
    assert "_confirm_group(db, tenant_id, conversation, pending)" in open(agent_module.__file__, encoding="utf-8").read()


# ---- proposal / availability through the agent ----

def _agent_with(monkeypatch: pytest.MonkeyPatch, db: _Db) -> WhatsAppAgent:
    instance = WhatsAppAgent.__new__(WhatsAppAgent)
    monkeypatch.setattr(WhatsAppAgent, "_db", lambda self: db)
    monkeypatch.setattr(WhatsAppAgent, "_list_services", lambda self, tenant_id: [{"id": SERVICE_ID, "name": "Banho"}])
    monkeypatch.setattr(WhatsAppAgent, "_breed_gate", lambda self, *_a: None)
    monkeypatch.setattr("app.services.quote_service.quote_service", lambda *_a, **k: ServiceQuote(True, UUID(int=1), price=Decimal("50.00"), duration_minutes=60, pet_size="MEDIUM", source="BASE_SERVICE"))
    return instance


def _petshop_db() -> _Db:
    db = _Db()
    db.tables["tenants"] = [{"id": str(TENANT), "name": "Pet", "timezone": "America/Sao_Paulo", "vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}, "is_active": True, "pickup_price_cents": 1000}]
    db.tables["pets"] = [
        {"id": PET_1, "tenant_id": str(TENANT), "customer_id": CUSTOMER, "name": "Seiya"},
        {"id": PET_2, "tenant_id": str(TENANT), "customer_id": CUSTOMER, "name": "Mel"},
        {"id": PET_OTHER, "tenant_id": str(TENANT), "customer_id": OTHER_CUSTOMER, "name": "Rex"},
    ]
    return db


def test_group_availability_returns_one_time_per_pet(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _petshop_db()
    agent = _agent_with(monkeypatch, db)
    monkeypatch.setattr(WhatsAppAgent, "_group_planner", staticmethod(lambda *_a: (_fake_slots_for(["a", "b"]), None, None)))
    result = agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Mel"]}, {"customer_id": CUSTOMER})
    assert result["available"] is True and result["grupo"] is True
    assert result["opcoes"][0]["horarios"][0]["pet"] == "Seiya" and len(result["opcoes"][0]["horarios"]) == 2
    assert result["total"] == "100.00"


def test_group_rejects_a_pet_that_belongs_to_another_customer(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = _agent_with(monkeypatch, _petshop_db())
    result = agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Rex"]}, {"customer_id": CUSTOMER})
    assert result["available"] is False and "Rex" in result["reason"]


def test_group_rejects_more_than_four_pets_and_non_pet_shops(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = _agent_with(monkeypatch, _petshop_db())
    many = ["A", "B", "C", "D", "E"]
    assert agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": many}, {"customer_id": CUSTOMER})["available"] is False
    barber = _petshop_db()
    barber.tables["tenants"][0].update(vertical_type="BARBERSHOP", enabled_modules={})
    agent = _agent_with(monkeypatch, barber)
    assert agent._check_availability(TENANT, {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Mel"]}, {"customer_id": CUSTOMER})["available"] is False


def test_group_proposal_is_stored_with_every_pet_and_requires_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _petshop_db()
    agent = _agent_with(monkeypatch, db)
    start = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=3)
    monkeypatch.setattr(agent_module, "_existing_appointment", lambda *_a: None)

    def planner(resolved, day_text, leg, wants_pickup):
        return _fake_slots_for(["a", "b"], origin=datetime.fromisoformat(f"{day_text}T12:00:00+00:00")), None, None

    monkeypatch.setattr(WhatsAppAgent, "_group_planner", staticmethod(planner))
    conversation = {"id": "conv-1", "customer_id": CUSTOMER}
    result = agent._propose_appointment(TENANT, conversation, {"service_name": "Banho", "starts_at": start.isoformat(), "pet_names": ["Seiya", "Mel"], "notes": "bravo"})
    assert result["available"] is True and len(result["itens"]) == 2 and result["total"] == "100.00"
    update = next(call for call in db.calls if call[0] == "conversations" and call[1] == "update")
    pending = update[3]["pending_appointment"]
    assert update[2]["tenant_id"] == str(TENANT)
    assert pending["kind"] == "GROUP" and [i["pet_id"] for i in pending["items"]] == [PET_1, PET_2]
    assert not db.rpcs, "nothing is booked before the customer's written yes"
