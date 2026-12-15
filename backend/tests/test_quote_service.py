from decimal import Decimal
from uuid import UUID

from app.services.quote_service import resolve_quote_values

SERVICE = {"id": "a5000000-0000-4000-8000-000000000001", "is_active": True, "duration_minutes": 60, "price_cents": 5000}


def test_breed_rule_overrides_each_value_independently_and_falls_back_to_size_variant() -> None:
    quote = resolve_quote_values(
        service=SERVICE,
        variant={"pet_size": "LARGE", "price": "85.50", "duration_minutes": 90, "is_active": True},
        breed_rule={"custom_duration_minutes": 150, "custom_price": None, "notes_for_ai": "Pelagem dupla"},
        pet_size="LARGE",
    )
    assert quote.available is True
    assert quote.price == Decimal("85.50")
    assert quote.duration_minutes == 150
    assert quote.source == "BREED_RULE"
    assert quote.notes_for_ai == "Pelagem dupla"


def test_size_variant_precedes_legacy_service_values() -> None:
    quote = resolve_quote_values(
        service=SERVICE,
        variant={"pet_size": "SMALL", "price": "70.00", "duration_minutes": 45, "is_active": True},
        breed_rule=None,
        pet_size="SMALL",
    )
    assert (quote.price, quote.duration_minutes, quote.source) == (Decimal("70.00"), 45, "SIZE_VARIANT")


def test_base_service_is_the_final_compatibility_fallback() -> None:
    quote = resolve_quote_values(service=SERVICE, variant=None, breed_rule=None, pet_size="GIANT")
    assert (quote.price, quote.duration_minutes, quote.source) == (Decimal("50"), 60, "BASE_SERVICE")
    assert quote.service_id == UUID(SERVICE["id"])


def test_paused_service_or_selected_variant_is_unavailable() -> None:
    service = resolve_quote_values(service={**SERVICE, "is_active": False}, variant=None, breed_rule=None, pet_size=None)
    variant = resolve_quote_values(service=SERVICE, variant={"is_active": False}, breed_rule=None, pet_size="LARGE")
    assert service.available is False and service.reason == "Service is paused"
    assert variant.available is False and "pet size" in (variant.reason or "")
