"""Bloco P: pet shop confirmations never name the attendant; the AI always asks 'bring the pet or pickup?'. Synthetic data only."""
from uuid import UUID

from app.integrations.whatsapp.agent import _confirmation_text, _pickup_question_rule

TENANT = UUID("a1000000-0000-4000-8000-000000000001")
OTHER_TENANT = UUID("b1000000-0000-4000-8000-000000000001")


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
        data = [row for row in self.rows if all(row.get(key) == value for key, value in self.filters.items())]
        return type("Result", (), {"data": data})()


class _Db:
    def __init__(self, tables: dict[str, list[dict]]) -> None:
        self.tables = tables

    def table(self, name: str) -> _Query:
        return _Query(self.tables.get(name, []))


def _db(vertical: str) -> _Db:
    return _Db({
        "tenants": [{"id": str(TENANT), "timezone": "America/Sao_Paulo", "vertical_type": vertical}],
        "services": [{"id": "svc-1", "tenant_id": str(TENANT), "name": "Banho"}],
        "pets": [{"id": "pet-1", "tenant_id": str(TENANT), "name": "Seiya"}],
        "professionals": [
            {"id": "pro-1", "tenant_id": str(TENANT), "display_name": "Atendente Sintético"},
            {"id": "pro-x", "tenant_id": str(OTHER_TENANT), "display_name": "Outro Tenant"},
        ],
    })


PENDING = {"service_id": "svc-1", "pet_id": "pet-1", "professional_id": "pro-1", "starts_at": "2030-01-03T18:00:00+00:00", "requires_pickup": False}


def test_petshop_confirmation_does_not_name_the_attendant() -> None:
    text = _confirmation_text(_db("PETSHOP"), TENANT, PENDING)
    assert text.startswith("Agendamento confirmado: Banho para Seiya,")
    assert "Atendente Sintético" not in text
    assert " com " not in text


def test_barbershop_confirmation_still_names_the_barber() -> None:
    text = _confirmation_text(_db("BARBERSHOP"), TENANT, {**PENDING, "pet_id": None})
    assert "com Atendente Sintético" in text


def test_professional_of_another_tenant_is_never_named() -> None:
    text = _confirmation_text(_db("BARBERSHOP"), TENANT, {**PENDING, "pet_id": None, "professional_id": "pro-x"})
    assert "Outro Tenant" not in text


def test_petshop_confirmation_keeps_pickup_and_notes() -> None:
    text = _confirmation_text(_db("PETSHOP"), TENANT, {**PENDING, "requires_pickup": True, "notes": "pet bravo"})
    assert "Leva e traz incluído" in text
    assert "Anotei para a equipe: pet bravo" in text


def test_pickup_question_rule_only_when_module_is_enabled() -> None:
    rule = _pickup_question_rule({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}})
    assert "ANTES de consultar horários" in rule
    assert "requires_pickup=false" in rule and "requires_pickup=true" in rule
    assert _pickup_question_rule({"vertical_type": "PETSHOP", "enabled_modules": {"pets": True}}) == ""
    assert _pickup_question_rule({"vertical_type": "BARBERSHOP", "enabled_modules": {}}) == ""
    assert _pickup_question_rule({}) == ""
