"""Pet name matching shared by the AI agent and the staff API (one tutor never has two pets with the same name)."""
import unicodedata
from typing import Any

_SPECIES = {"cachorro": "DOG", "cao": "DOG", "cachorra": "DOG", "dog": "DOG", "gato": "CAT", "gata": "CAT", "cat": "CAT"}


def pet_key(name: object) -> str:
    """Case-, accent- and spacing-insensitive key: 'Seiya', ' seiya ' and 'Séiya' are the same pet name."""
    text = " ".join(str(name or "").split()).casefold()
    return "".join(char for char in unicodedata.normalize("NFD", text) if unicodedata.category(char) != "Mn")


def pick_pet(pets: list[dict[str, Any]], name: object) -> dict[str, Any] | None:
    """The tutor's pet with this name. If legacy duplicates exist, prefer the most complete record, then the oldest."""
    key = pet_key(name)
    if not key:
        return None
    matches = [pet for pet in pets if pet_key(pet.get("name")) == key]
    if not matches:
        return None
    return sorted(matches, key=lambda pet: (-(int(pet.get("size") is not None) + int(bool(pet.get("breed")))), str(pet.get("created_at") or "")))[0]


def normalize_species(raw: object) -> str:
    value = pet_key(raw)
    return _SPECIES.get(value, str(raw or "").strip().upper()[:80])
