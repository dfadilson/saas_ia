from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.core.audit import _normalize_audit_metadata
from app.api.v1.schemas import BreedRead, ServiceRead, ServiceVariantRead


def test_catalog_response_schemas_accept_nullable_fields_and_postgrest_numeric_values() -> None:
    tenant_id = UUID("a1000000-0000-4000-8000-000000000001")
    service_id = UUID("a2000000-0000-4000-8000-000000000001")
    variant_id = UUID("a3000000-0000-4000-8000-000000000001")
    breed_id = UUID("a4000000-0000-4000-8000-000000000001")

    service = ServiceRead.model_validate({
        "id": str(service_id), "tenant_id": str(tenant_id), "name": "Banho",
        "description": None, "duration_minutes": 60, "price_cents": 5000,
        "is_active": True,
    })
    variant = ServiceVariantRead.model_validate({
        "id": str(variant_id), "tenant_id": str(tenant_id), "service_id": str(service_id),
        "pet_size": "SMALL", "price": "75.50", "duration_minutes": 45,
        "is_active": True,
    })
    breed = BreedRead.model_validate({
        "id": str(breed_id), "tenant_id": str(tenant_id), "name": "SRD",
        "species": "DOG", "default_size": "MEDIUM", "coat_type": "SHORT",
        "notes": None, "is_active": False,
    })

    assert service.variants == []
    assert variant.price == Decimal("75.50")
    assert breed.notes is None


def test_audit_metadata_normalizes_nested_values_to_json() -> None:
    event_time = datetime(2026, 12, 12, 12, 30, tzinfo=UTC)
    assert _normalize_audit_metadata({
        "fields": ["notes", "default_size"],
        "price": Decimal("1234.50"),
        "occurred_at": event_time,
        "optional": None,
    }) == {
        "fields": ["notes", "default_size"],
        "price": "1234.50",
        "occurred_at": "2026-12-12T12:30:00+00:00",
        "optional": None,
    }
