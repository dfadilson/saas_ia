from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.api.v1.schemas import TenantSettingsUpdate
from app.integrations.whatsapp.agent import _local_text, address_needs_complement
from app.services.ai_resume import should_auto_resume
from app.services.breed_match import match_breed

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
BREEDS = [
    {"id": "b1", "name": "Husky Siberiano", "is_active": True},
    {"id": "b2", "name": "SRD / Vira-lata", "is_active": True},
    {"id": "b3", "name": "Shih Tzu", "is_active": True},
    {"id": "b4", "name": "Pug", "is_active": False},
]


@pytest.mark.parametrize("minutes,idle,expected", [(10, 11, True), (10, 9, False), (30, 31, True), (1440, 1439, False), (1440, 1441, True), (None, 99999, False), (0, 99999, False)])
def test_auto_resume_respects_the_configured_idle_time(minutes: int | None, idle: int, expected: bool) -> None:
    assert should_auto_resume(minutes, NOW - timedelta(minutes=idle), NOW) is expected


def test_auto_resume_needs_a_previous_activity() -> None:
    assert should_auto_resume(10, None, NOW) is False


def test_settings_only_accept_supported_values() -> None:
    assert TenantSettingsUpdate(ai_auto_resume_minutes=30).ai_auto_resume_minutes == 30
    assert TenantSettingsUpdate(ai_auto_resume_minutes=None).model_fields_set == {"ai_auto_resume_minutes"}
    for bad in ({"ai_auto_resume_minutes": 15}, {"appointment_buffer_minutes": 121}, {"appointment_buffer_minutes": None}, {}):
        with pytest.raises(ValidationError):
            TenantSettingsUpdate(**bad)


def test_breed_matching_is_accent_case_and_partial_tolerant_but_ignores_inactive() -> None:
    assert match_breed(BREEDS, "husky")["id"] == "b1"
    assert match_breed(BREEDS, "SHIH-TZU") is None  # hyphen differs; unknown breeds go to the team
    assert match_breed(BREEDS, "shih tzu")["id"] == "b3"
    assert match_breed(BREEDS, "srd")["id"] == "b2"
    assert match_breed(BREEDS, "pug") is None
    assert match_breed(BREEDS, "") is None
    assert match_breed(BREEDS, "ab") is None


@pytest.mark.parametrize("address,needs", [
    ("Rua das Flores, 100", False),
    ("Rua das Flores, 100, apto 52", False),
    ("Av. Brasil 200 bloco B apartamento 31", False),
    ("Condomínio Jardim, Rua X 10", True),
    ("Edifício Solar, Av. Paulista 1000", True),
    ("Rua X, 10 apartamento", True),
])
def test_apartment_addresses_must_include_the_unit(address: str, needs: bool) -> None:
    assert address_needs_complement(address) is needs


def test_local_text_uses_the_establishment_timezone_and_weekday() -> None:
    zone = ZoneInfo("America/Sao_Paulo")
    assert _local_text(datetime(2026, 12, 16, 17, 0, tzinfo=timezone.utc), zone) == "quarta-feira, 16/12 às 14:00"
