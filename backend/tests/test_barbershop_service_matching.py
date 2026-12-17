"""The agent must understand how customers name barbershop services (synthetic catalog only)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.integrations.whatsapp.agent import _SERVICE_NOT_FOUND, _WEEKDAYS, WhatsAppAgent, match_service
from test_api_security import TENANT_A, FakeSupabase

BARBER = [
    {"id": "s1", "name": "Corte masculino"},
    {"id": "s2", "name": "Barba"},
    {"id": "s3", "name": "Corte e barba"},
]
SIMPLE = [{"id": "s1", "name": "Corte masculino"}, {"id": "s2", "name": "Barba"}]


def test_corte_de_cabelo_finds_the_only_haircut_service() -> None:
    service, options = match_service(SIMPLE, "corte de cabelo")
    assert service is not None and service["name"] == "Corte masculino" and options == []


def test_exact_name_wins_even_with_a_similar_combo_and_ignores_case_and_accents() -> None:
    assert match_service(BARBER, "barba")[0]["id"] == "s2"
    assert match_service(BARBER, "  CORTE MASCULINO ")[0]["id"] == "s1"
    assert match_service([{"id": "x", "name": "Hidratação"}], "hidratacao")[0]["id"] == "x"


def test_verb_forms_and_filler_words_still_match() -> None:
    assert match_service(SIMPLE, "cortar o cabelo")[0]["id"] == "s1"
    assert match_service(SIMPLE, "fazer a barba")[0]["id"] == "s2"


def test_an_ambiguous_request_is_never_guessed_the_options_are_returned() -> None:
    service, options = match_service(BARBER, "corte de cabelo")
    assert service is None and options == ["Corte masculino", "Corte e barba"]


def test_combo_request_picks_the_combo() -> None:
    assert match_service(BARBER, "corte e barba")[0]["id"] == "s3"
    assert match_service(BARBER, "cabelo e barba")[0]["id"] == "s3"


def test_unknown_service_returns_the_whole_catalog_and_never_matches_by_chance() -> None:
    service, options = match_service(SIMPLE, "pintar o cabelo")
    assert service is None and options == ["Corte masculino", "Barba"]
    assert match_service(SIMPLE, "")[0] is None
    assert match_service(SIMPLE, None)[0] is None
    assert match_service([], "corte")[0] is None


def test_context_gives_today_and_tomorrow_with_the_right_portuguese_weekday() -> None:
    fake = FakeSupabase()
    fake.rows["tenants"] = [{"id": str(TENANT_A), "name": "Barbearia Sintética", "timezone": "America/Sao_Paulo", "vertical_type": "BARBERSHOP", "enabled_modules": {}, "last_booking_lead_minutes": 0, "is_active": True}]
    context = WhatsAppAgent(service_client_factory=lambda: fake)._load_context(TENANT_A, None)
    today = datetime.now(ZoneInfo("America/Sao_Paulo"))
    tomorrow = today + timedelta(days=1)
    assert context["hoje"].startswith(f"{_WEEKDAYS[today.weekday()]}, {today:%d/%m/%Y}")
    assert context["amanha"].startswith(f"{_WEEKDAYS[tomorrow.weekday()]}, {tomorrow:%d/%m/%Y}")
    assert f"YYYY-MM-DD: {tomorrow.date().isoformat()}" in context["amanha"]
    assert context["current_weekday_local"] == _WEEKDAYS[today.weekday()]  # Portuguese, not "Thursday"


def test_not_found_message_tells_the_model_to_offer_options() -> None:
    assert "servicos_do_catalogo" in _SERVICE_NOT_FOUND and "nunca diga" in _SERVICE_NOT_FOUND
