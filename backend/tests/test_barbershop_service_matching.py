"""The agent must understand how customers name barbershop services (synthetic catalog only)."""
from app.integrations.whatsapp.agent import _SERVICE_NOT_FOUND, match_service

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


def test_not_found_message_tells_the_model_to_offer_options() -> None:
    assert "servicos_do_catalogo" in _SERVICE_NOT_FOUND and "nunca diga" in _SERVICE_NOT_FOUND
