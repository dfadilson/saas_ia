from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.api.v1.schemas import BreedRuleUpsert
from app.services.quote_service import resolve_quote_values

SERVICE = {"id": "a5000000-0000-4000-8000-000000000001", "is_active": True, "duration_minutes": 60, "price_cents": 5000}
SERVICE_ID = "a5000000-0000-4000-8000-000000000002"


def test_not_applicable_breed_rule_makes_service_unavailable_with_reason() -> None:
    quote = resolve_quote_values(
        service=SERVICE,
        variant={"pet_size": "LARGE", "price": "85.50", "duration_minutes": 90, "is_active": True},
        breed_rule={"custom_duration_minutes": None, "custom_price": None, "notes_for_ai": None, "is_applicable": False},
        pet_size="LARGE",
    )
    assert quote.available is False
    assert "não se aplica" in (quote.reason or "")


def test_applicable_rule_without_flag_keeps_previous_behavior() -> None:
    quote = resolve_quote_values(service=SERVICE, variant=None, breed_rule={"custom_price": "99.00", "custom_duration_minutes": None, "notes_for_ai": None}, pet_size=None)
    assert quote.available is True
    assert quote.price == Decimal("99.00")


def test_not_applicable_does_not_require_any_override_value() -> None:
    payload = BreedRuleUpsert(service_id=SERVICE_ID, is_applicable=False)
    assert payload.is_applicable is False


def test_applicable_rule_still_requires_at_least_one_value() -> None:
    with pytest.raises(ValidationError):
        BreedRuleUpsert(service_id=SERVICE_ID)
