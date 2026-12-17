"""Bloco Q: leva e traz por trecho (busca, entrega, ambos) e preço configurável. Synthetic data only."""
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.api.v1.schemas import PickupDeliveryCreate, TenantSettingsUpdate
from app.integrations.whatsapp.agent import _TOOLS, address_problem, _confirmation_text, _pickup_added_text, _pickup_pricing, _pickup_question_rule, _tools_for_tenant
from app.main import app
from app.services.pickup_capacity import busy_stops, has_free_driver, normalize_leg, pickup_price_cents, stops_for
from test_api_security import FakeRPC, FakeSupabase, TENANT_A, make_user, override_auth

START = datetime(2035, 5, 7, 13, 0, tzinfo=UTC)
END = START + timedelta(hours=1)


def _row(leg: str, start: datetime = START, end: datetime = END, status: str = "SCHEDULED") -> dict:
    stops = stops_for(start, end)
    return {"planned_pickup_at": stops[0][0].isoformat(), "planned_delivery_at": stops[1][0].isoformat(), "status": status, "leg": leg}


def test_stops_follow_the_leg() -> None:
    assert len(stops_for(START, END, "BOTH")) == 2
    assert stops_for(START, END, "PICKUP_ONLY") == [(START - timedelta(minutes=20), START)]
    assert stops_for(START, END, "DELIVERY_ONLY") == [(END + timedelta(minutes=20), END + timedelta(minutes=40))]
    assert stops_for(START, END, "invalid") == stops_for(START, END, "BOTH")


def test_existing_one_way_pickup_only_blocks_its_own_stop() -> None:
    busy = busy_stops([_row("DELIVERY_ONLY")])
    assert len(busy) == 1
    # Same pickup time is free because the existing booking only uses the delivery stop...
    assert has_free_driver(1, busy, START, END, "PICKUP_ONLY") is True
    # ...but a new delivery at the same moment collides with it.
    assert has_free_driver(1, busy, START, END, "DELIVERY_ONLY") is False
    assert has_free_driver(1, busy, START, END, "BOTH") is False


def test_new_one_way_pickup_ignores_the_unused_stop() -> None:
    busy = busy_stops([_row("PICKUP_ONLY")])
    assert has_free_driver(1, busy, START, END, "DELIVERY_ONLY") is True
    assert has_free_driver(1, busy, START, END, "PICKUP_ONLY") is False


def test_rows_without_leg_keep_the_old_round_trip_behavior() -> None:
    legacy = _row("BOTH")
    legacy.pop("leg")
    assert len(busy_stops([legacy])) == 2


def test_canceled_one_way_does_not_block() -> None:
    assert busy_stops([_row("PICKUP_ONLY", status="CANCELED")]) == []


def test_normalize_leg_and_price_lookup() -> None:
    assert normalize_leg(None) == "BOTH" and normalize_leg("x") == "BOTH" and normalize_leg("PICKUP_ONLY") == "PICKUP_ONLY"
    tenant = {"pickup_price_cents": 1000, "delivery_price_cents": 1200, "pickup_delivery_price_cents": 2000}
    assert pickup_price_cents(tenant, "PICKUP_ONLY") == 1000
    assert pickup_price_cents(tenant, "DELIVERY_ONLY") == 1200
    assert pickup_price_cents(tenant, "BOTH") == 2000
    assert pickup_price_cents(tenant, "invalid") == 2000


def test_empty_zero_or_invalid_price_means_no_charge() -> None:
    assert pickup_price_cents({}, "BOTH") == 0
    assert pickup_price_cents({"pickup_delivery_price_cents": None}, "BOTH") == 0
    assert pickup_price_cents({"pickup_delivery_price_cents": 0}, "BOTH") == 0
    assert pickup_price_cents({"pickup_delivery_price_cents": -5}, "BOTH") == 0
    assert pickup_price_cents({"pickup_delivery_price_cents": True}, "BOTH") == 0
    assert pickup_price_cents({"pickup_delivery_price_cents": "20"}, "BOTH") == 0


def test_total_adds_the_transport_price_of_the_chosen_leg_to_the_service() -> None:
    from decimal import Decimal

    tenant = {"pickup_price_cents": 1000, "delivery_price_cents": 1200, "pickup_delivery_price_cents": 2000}
    assert _pickup_pricing(tenant, "PICKUP_ONLY", Decimal("80.00")) == {"preco_leva_e_traz": "10.00", "total": "90.00"}
    assert _pickup_pricing(tenant, "DELIVERY_ONLY", Decimal("80.00")) == {"preco_leva_e_traz": "12.00", "total": "92.00"}
    assert _pickup_pricing(tenant, "BOTH", Decimal("80.00")) == {"preco_leva_e_traz": "20.00", "total": "100.00"}


def test_total_without_transport_or_without_configured_price() -> None:
    from decimal import Decimal

    tenant = {"pickup_delivery_price_cents": 2000}
    assert _pickup_pricing(tenant, None, Decimal("80.00")) == {"preco_leva_e_traz": None, "total": "80.00"}
    # Unset price for the chosen leg is free: included at no cost.
    assert _pickup_pricing(tenant, "PICKUP_ONLY", Decimal("80.00")) == {"preco_leva_e_traz": "0.00", "total": "80.00"}


def test_settings_accept_prices_and_clearing_them() -> None:
    payload = TenantSettingsUpdate(pickup_price_cents=1500, delivery_price_cents=None, pickup_delivery_price_cents=2500)
    assert payload.model_dump(exclude_unset=True) == {"pickup_price_cents": 1500, "delivery_price_cents": None, "pickup_delivery_price_cents": 2500}


def test_settings_reject_negative_or_absurd_prices() -> None:
    for bad in (-1, 100000001):
        with pytest.raises(ValidationError):
            TenantSettingsUpdate(pickup_price_cents=bad)


def test_pickup_payload_leg_defaults_to_both_and_rejects_unknown() -> None:
    assert PickupDeliveryCreate(address_line="Rua Sintética, 123").leg == "BOTH"
    assert PickupDeliveryCreate(address_line="Rua Sintética, 123", leg="DELIVERY_ONLY").leg == "DELIVERY_ONLY"
    with pytest.raises(ValidationError):
        PickupDeliveryCreate(address_line="Rua Sintética, 123", leg="SOMETIMES")


def test_pickup_leg_tool_parameter_exists_only_with_pickup_module() -> None:
    with_module = {tool["name"]: tool for tool in _tools_for_tenant({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}})}
    for name in ("check_availability", "create_appointment", "add_pickup_to_appointment"):
        assert with_module[name]["parameters"]["properties"]["pickup_leg"]["enum"] == ["BOTH", "PICKUP_ONLY", "DELIVERY_ONLY"]
    without = _tools_for_tenant({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True}})
    assert all("pickup_leg" not in tool["parameters"]["properties"] for tool in without)
    # The template itself is never mutated by per-tenant filtering.
    assert "pickup_leg" in next(tool for tool in _TOOLS if tool["name"] == "create_appointment")["parameters"]["properties"]


def test_gemini_accepts_the_leg_declarations() -> None:
    from google.genai import types

    for tool in _tools_for_tenant({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}}):
        types.FunctionDeclaration.model_validate(tool)


def test_question_rule_covers_all_four_options_and_prices() -> None:
    rule = _pickup_question_rule({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}})
    for expected in ("DELIVERY_ONLY", "PICKUP_ONLY", "BOTH", "preco_leva_e_traz", "'total'", "incluído sem custo"):
        assert expected in rule
    assert "eu levo o pet e vocês trazem de volta" in rule


def test_placeholder_addresses_are_rejected_even_when_long_enough() -> None:
    for bad in ("endereço do cliente", "Endereco do Cliente", "mesmo endereço", "o mesmo de sempre", "endereço cadastrado", "Rua das Flores", "centro"):
        assert address_problem(bad) is not None, bad


def test_real_addresses_are_accepted() -> None:
    for good in ("Rua Sintética, 123", "Av. Brasil 45 apto 12, Centro", "Rua das Flores s/n, Jardim", "Rua A sem número, Vila B"):
        assert address_problem(good) is None, good


def test_registered_address_is_always_accepted_when_repeated_exactly() -> None:
    assert address_problem("Rua Sintética, 123", "rua sintetica,   123") is None
    # A different, invalid text is still rejected even when the customer has a registered address.
    assert address_problem("endereço do cliente", "Rua Sintética, 123") is not None


def test_question_rule_tells_the_ai_to_ask_or_show_the_address() -> None:
    rule = _pickup_question_rule({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}})
    assert "estiver vazio, peça o endereço completo" in rule
    assert "Nunca escreva 'endereço do cliente'" in rule


TENANT = UUID("a1000000-0000-4000-8000-000000000001")


class _Query:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.filters: dict[str, object] = {}

    def select(self, *_a: object) -> "_Query":
        return self

    def eq(self, column: str, value: object) -> "_Query":
        self.filters[column] = value
        return self

    def limit(self, *_a: object) -> "_Query":
        return self

    def execute(self) -> object:
        return type("Result", (), {"data": [row for row in self.rows if all(row.get(k) == v for k, v in self.filters.items())]})()


class _Db:
    def __init__(self, vertical: str = "PETSHOP") -> None:
        self.tables = {
            "tenants": [{"id": str(TENANT), "timezone": "America/Sao_Paulo", "vertical_type": vertical}],
            "services": [{"id": "svc-1", "tenant_id": str(TENANT), "name": "Banho"}],
            "pets": [{"id": "pet-1", "tenant_id": str(TENANT), "name": "Seiya"}],
            "professionals": [],
        }

    def table(self, name: str) -> _Query:
        return _Query(self.tables.get(name, []))


PENDING = {"service_id": "svc-1", "pet_id": "pet-1", "professional_id": None, "starts_at": "2030-01-03T18:00:00+00:00", "requires_pickup": True}


def test_confirmation_text_describes_each_leg() -> None:
    both = _confirmation_text(_Db(), TENANT, {**PENDING, "pickup_leg": "BOTH"})
    pickup = _confirmation_text(_Db(), TENANT, {**PENDING, "pickup_leg": "PICKUP_ONLY"})
    delivery = _confirmation_text(_Db(), TENANT, {**PENDING, "pickup_leg": "DELIVERY_ONLY"})
    assert "Leva e traz incluído" in both
    assert "Busca incluída" in pickup and "retira no estabelecimento" in pickup
    assert "Entrega incluída" in delivery and "você traz o pet" in delivery


def test_proposals_saved_before_this_block_still_confirm_as_round_trip() -> None:
    assert "Leva e traz incluído" in _confirmation_text(_Db(), TENANT, PENDING)
    assert "A busca e a entrega" in _pickup_added_text(normalize_leg(None))


@pytest_asyncio.fixture
async def api_client() -> AsyncClient:
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("leg", ["PICKUP_ONLY", "DELIVERY_ONLY", "BOTH"])
async def test_staff_booking_passes_the_leg_to_the_database(api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, leg: str) -> None:
    from app.services import scheduling
    from app.services.quote_service import ServiceQuote

    async def record_audit(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(scheduling, "available_slots", lambda *_a, **_k: [{"professional_id": None, "starts_at": "2035-05-07T13:00:00+00:00", "ends_at": "2035-05-07T14:00:00+00:00"}])
    monkeypatch.setattr("app.services.quote_service.quote_service", lambda *_a, **_k: ServiceQuote(True, UUID("a5000000-0000-4000-8000-000000000001"), duration_minutes=60, pet_size="MEDIUM", source="BASE_SERVICE"))
    monkeypatch.setattr("app.api.v1.endpoints.appointments.record_audit_log", record_audit)
    fake = FakeSupabase(role="MANAGER")
    seen: list[tuple[str, dict]] = []

    def rpc(name: str, arguments: dict) -> FakeRPC:
        seen.append((name, arguments))
        return FakeRPC(fake, name, arguments)

    monkeypatch.setattr(fake, "rpc", rpc, raising=False)
    override_auth(fake, user=make_user(aal="aal1"))
    response = await api_client.post(
        f"/api/v1/tenants/{TENANT_A}/appointments",
        json={
            "customer_id": "a3000000-0000-4000-8000-000000000001",
            "pet_id": "a4000000-0000-4000-8000-000000000001",
            "service_id": "a5000000-0000-4000-8000-000000000001",
            "starts_at": "2035-05-07T10:00:00-03:00",
            "requires_pickup": True,
            "pickup": {"address_line": "Rua Sintética, 123", "leg": leg},
        },
    )
    assert response.status_code == 201
    assert seen[0][0] == "create_appointment_with_pickup_leg"
    assert seen[0][1]["p_pickup_leg"] == leg
    assert seen[0][1]["p_tenant_id"] == str(TENANT_A)
    assert fake.rows["pickup_deliveries"][0]["leg"] == leg


@pytest.mark.asyncio
async def test_booking_without_pickup_keeps_the_plain_function(api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import scheduling
    from app.services.quote_service import ServiceQuote

    async def record_audit(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(scheduling, "available_slots", lambda *_a, **_k: [{"professional_id": None, "starts_at": "2035-05-07T13:00:00+00:00", "ends_at": "2035-05-07T14:00:00+00:00"}])
    monkeypatch.setattr("app.services.quote_service.quote_service", lambda *_a, **_k: ServiceQuote(True, UUID("a5000000-0000-4000-8000-000000000001"), duration_minutes=60, pet_size="MEDIUM", source="BASE_SERVICE"))
    monkeypatch.setattr("app.api.v1.endpoints.appointments.record_audit_log", record_audit)
    fake = FakeSupabase(role="MANAGER")
    seen: list[str] = []
    monkeypatch.setattr(fake, "rpc", lambda name, arguments: (seen.append(name) or FakeRPC(fake, name, arguments)), raising=False)
    override_auth(fake, user=make_user(aal="aal1"))
    response = await api_client.post(
        f"/api/v1/tenants/{TENANT_A}/appointments",
        json={"customer_id": "a3000000-0000-4000-8000-000000000001", "pet_id": "a4000000-0000-4000-8000-000000000001", "service_id": "a5000000-0000-4000-8000-000000000001", "starts_at": "2035-05-07T10:00:00-03:00"},
    )
    assert response.status_code == 201
    assert seen == ["create_appointment_if_available"]
