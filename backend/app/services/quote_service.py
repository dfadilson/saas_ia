from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from supabase import Client


@dataclass(frozen=True)
class ServiceQuote:
    available: bool
    service_id: UUID
    price: Decimal | None = None
    duration_minutes: int | None = None
    pet_size: str | None = None
    source: str | None = None
    notes_for_ai: str | None = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "service_id": self.service_id,
            "price": self.price,
            "duration_minutes": self.duration_minutes,
            "pet_size": self.pet_size,
            "source": self.source,
            "notes_for_ai": self.notes_for_ai,
            "reason": self.reason,
        }


def resolve_quote_values(
    *,
    service: dict[str, Any],
    variant: dict[str, Any] | None,
    breed_rule: dict[str, Any] | None,
    pet_size: str | None,
) -> ServiceQuote:
    service_id = UUID(str(service["id"]))
    if service.get("is_active") is not True:
        return ServiceQuote(False, service_id, reason="Service is paused")
    if breed_rule and breed_rule.get("is_applicable") is False:
        return ServiceQuote(False, service_id, pet_size=pet_size, reason="Serviço não se aplica a esta raça")
    if variant and variant.get("is_active") is not True:
        return ServiceQuote(False, service_id, pet_size=pet_size, reason="Service is unavailable for this pet size")

    duration = variant.get("duration_minutes") if variant else service.get("duration_minutes")
    price = Decimal(str(variant["price"])) if variant else Decimal(int(service["price_cents"])) / 100
    source = "SIZE_VARIANT" if variant else "BASE_SERVICE"
    notes = None
    if breed_rule:
        notes = breed_rule.get("notes_for_ai")
        if breed_rule.get("custom_duration_minutes") is not None:
            duration = breed_rule["custom_duration_minutes"]
        if breed_rule.get("custom_price") is not None:
            price = Decimal(str(breed_rule["custom_price"]))
        if breed_rule.get("custom_duration_minutes") is not None or breed_rule.get("custom_price") is not None:
            source = "BREED_RULE"
    return ServiceQuote(True, service_id, price, int(duration), pet_size, source, notes)


def quote_service(
    client: Client,
    *,
    tenant_id: UUID,
    service_id: UUID,
    pet_id: UUID | None = None,
    breed_id: UUID | None = None,
    pet_size: str | None = None,
    expected_customer_id: UUID | None = None,
) -> ServiceQuote:
    tenant = str(tenant_id)
    services = client.table("services").select("id,duration_minutes,price_cents,is_active").eq("tenant_id", tenant).eq("id", str(service_id)).limit(1).execute().data or []
    if not services:
        raise HTTPException(status_code=404, detail="Service unavailable")
    pet = None
    if pet_id:
        pets = client.table("pets").select("id,customer_id,size,breed_id").eq("tenant_id", tenant).eq("id", str(pet_id)).limit(1).execute().data or []
        if not pets:
            raise HTTPException(status_code=404, detail="Pet not found")
        pet = pets[0]
        if expected_customer_id and str(pet.get("customer_id")) != str(expected_customer_id):
            raise HTTPException(status_code=422, detail="Pet does not belong to the selected customer")
        if breed_id and str(pet.get("breed_id") or "") != str(breed_id):
            raise HTTPException(status_code=422, detail="Breed does not match the selected pet")
        if pet.get("breed_id"):
            breed_id = UUID(str(pet["breed_id"]))
        if pet.get("size"):
            pet_size = pet["size"]

    breed = None
    if breed_id:
        breeds = client.table("tenant_breeds").select("id,default_size,is_active").eq("tenant_id", tenant).eq("id", str(breed_id)).limit(1).execute().data or []
        if not breeds:
            raise HTTPException(status_code=404, detail="Breed not found")
        breed = breeds[0]
        if not breed.get("is_active"):
            raise HTTPException(status_code=422, detail="Breed is inactive")
        if not pet_size:
            pet_size = breed["default_size"]

    size = pet_size or "ALL"
    variants = client.table("service_variants").select("pet_size,price,duration_minutes,is_active").eq("tenant_id", tenant).eq("service_id", str(service_id)).in_("pet_size", [size, "ALL"]).execute().data or []
    by_size = {item["pet_size"]: item for item in variants}
    variant = by_size.get(size) or by_size.get("ALL")
    rule = None
    if breed_id:
        rules = client.table("breed_service_rules").select("custom_duration_minutes,custom_price,notes_for_ai,is_applicable").eq("tenant_id", tenant).eq("breed_id", str(breed_id)).eq("service_id", str(service_id)).limit(1).execute().data or []
        rule = rules[0] if rules else None
    return resolve_quote_values(service=services[0], variant=variant, breed_rule=rule, pet_size=None if size == "ALL" else size)
