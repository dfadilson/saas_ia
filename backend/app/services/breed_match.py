"""Match the breed a customer typed against the establishment's Guia de Pets (tenant_breeds rows already tenant-filtered)."""
from typing import Any

from app.services.pet_names import pet_key


def match_breed(breeds: list[dict[str, Any]], text: object) -> dict[str, Any] | None:
    key = pet_key(text)
    if not key:
        return None
    active = [breed for breed in breeds if breed.get("is_active", True)]
    exact = [breed for breed in active if pet_key(breed.get("name")) == key]
    if exact:
        return exact[0]
    if len(key) < 3:
        return None
    partial = [breed for breed in active if key in pet_key(breed.get("name")) or pet_key(breed.get("name")) in key]
    return partial[0] if len(partial) == 1 else None
