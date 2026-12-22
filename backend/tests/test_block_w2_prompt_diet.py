"""Bloco W2: smaller model inputs (context, catalog, slots, history, prompt) and no-model replies (synthetic data only)."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.integrations.whatsapp import agent as agent_module
from app.integrations.whatsapp.agent import (
    GREETING_REPLY,
    HISTORY_TEXT_LIMIT,
    MAX_SLOTS_TO_MODEL,
    THANKS_REPLY,
    WhatsAppAgent,
    _cap_policies,
    _history_text,
    _model_context,
    _pickup_question_rule,
    _sample_slots,
    _services_for_model,
    _slot_periods,
    process_customer_message,
    quick_reply,
)
from test_api_security import TENANT_A
from test_block_r_group_booking import CUSTOMER, TENANT, _agent_with, _fake_slots_for, _petshop_db

BASE = datetime(2035, 5, 7, 9, 0, tzinfo=timezone.utc)


def _times(count: int, step: int = 15) -> list[dict[str, str]]:
    return [{"hora": f"{(BASE + timedelta(minutes=step * i)):%H:%M}", "starts_at": (BASE + timedelta(minutes=step * i)).isoformat()} for i in range(count)]


# --- slots ---

def test_a_long_day_is_sampled_down_to_twelve_spread_times_with_the_first_and_last() -> None:
    times = _times(40)
    shown = _sample_slots(times)
    assert len(shown) == MAX_SLOTS_TO_MODEL
    assert shown[0] == times[0] and shown[-1] == times[-1]
    assert [item["hora"] for item in shown] == sorted(item["hora"] for item in shown)
    assert any(item["hora"] >= "15:00" for item in shown), "the afternoon must stay reachable"


def test_a_short_list_is_left_alone_and_periods_are_counted() -> None:
    assert _sample_slots(_times(5)) == _times(5)
    assert _slot_periods([{"hora": "09:00"}, {"hora": "11:45"}, {"hora": "12:00"}, {"hora": "16:59"}, {"hora": "17:00"}]) == {"manha": 2, "tarde": 2, "noite": 1}


@pytest.mark.parametrize("after_time, first_hour, sampled", [(None, "09:00", True), ("14:30", "14:30", True), ("22:00", None, False)])
def test_single_pet_availability_returns_a_sample_and_after_time_reaches_the_rest(monkeypatch: pytest.MonkeyPatch, after_time: str | None, first_hour: str | None, sampled: bool) -> None:
    from app.services import scheduling

    def fake_available(db, context, day, service_id, professional_id, customer_id, duration, extra_busy=None, cache=None):
        return _fake_slots_for(["a"], day_minutes=600, origin=datetime.fromisoformat(f"{day}T12:00:00+00:00"))(duration, extra_busy or [])

    agent = _agent_with(monkeypatch, _petshop_db())
    monkeypatch.setattr(scheduling, "available_slots", fake_available)
    args = {"service_name": "Banho", "date": "2035-05-07", "pet_name": "Seiya"}
    if after_time:
        args["after_time"] = after_time
    result = agent._check_availability(TENANT, args, {"customer_id": CUSTOMER})
    if first_hour is None:
        assert result["available"] is False and "22:00" in result["reason"]
        return
    shown = result["horarios_livres"]
    assert result["available"] is True and shown[0]["hora"] == first_hour
    assert len(shown) <= MAX_SLOTS_TO_MODEL and all("starts_at" in item for item in shown)
    assert result.get("amostra") is sampled
    if sampled:
        assert result["total_horarios_livres"] > len(shown) and set(result["horarios_por_periodo"]) == {"manha", "tarde", "noite"}
        assert "after_time" in result["instruction"]
    else:
        assert "total_horarios_livres" not in result


# --- catalog, context, history ---

def test_catalog_for_the_model_has_no_ids_and_short_descriptions() -> None:
    services = [{"id": "11111111-1111-4111-8111-111111111111", "name": "Banho", "description": "x" * 400, "price": "R$ 50,00", "duration_minutes": 60}, {"id": "2", "name": "Tosa", "description": None, "price": "R$ 70,00"}]
    shown = _services_for_model(services)
    assert all("id" not in item for item in shown)
    assert len(shown[0]["description"]) == 160 and "description" not in shown[1]
    assert shown[0]["price"] == "R$ 50,00" and services[0]["id"]  # the source list is untouched


def test_model_context_drops_ids_phone_and_internal_flags_but_keeps_what_the_answers_need() -> None:
    raw = {
        "name": "Pet Sintético", "timezone": "America/Sao_Paulo", "vertical_type": "PETSHOP", "enabled_modules": {"pets": True, "pickup_delivery": True}, "last_booking_lead_minutes": 30,
        "customer": {"id": "c-1", "full_name": "Tutor", "phone_e164": "+5511999990001", "address_line": "Rua A, 10"},
        "pets": [{"id": "p-1", "name": "Seiya", "species": "DOG", "breed": "Shih Tzu"}],
        "horario_funcionamento": {"seg": "09:00-18:00"}, "approved_policies": [{"category": "x", "question_or_topic": "q", "answer_or_rule": "a"}],
        "current_datetime_local": "2035-05-07T10:00:00-03:00", "current_date_local": "2035-05-07", "current_weekday_local": "segunda-feira", "hoje": "segunda-feira, 07/05/2035", "amanha": "terça-feira, 08/05/2035",
    }
    slim = _model_context(raw)
    text = json.dumps(slim, ensure_ascii=False)
    for forbidden in ("c-1", "p-1", "+5511999990001", "enabled_modules", "vertical_type", "current_date_local"):
        assert forbidden not in text
    assert slim["customer"] == {"full_name": "Tutor", "address_line": "Rua A, 10"}
    assert slim["pets"] == [{"name": "Seiya", "species": "DOG", "breed": "Shih Tzu"}]
    assert slim["hoje"] and slim["amanha"] and slim["horario_funcionamento"] and slim["last_booking_lead_minutes"] == 30
    assert raw["customer"]["id"] == "c-1" and raw["enabled_modules"]["pets"] is True  # code keeps deciding with the full context


def test_model_context_tolerates_a_conversation_without_a_customer() -> None:
    assert _model_context({"customer": None, "pets": [], "approved_policies": []})["customer"] is None


def test_policies_are_kept_in_order_up_to_a_budget_without_cutting_an_entry() -> None:
    policies = [{"answer_or_rule": "a" * 300, "n": index} for index in range(10)]
    kept = _cap_policies(policies, budget=1000)
    assert 0 < len(kept) < 10 and kept == policies[: len(kept)]
    assert _cap_policies(policies[:2]) == policies[:2]


def test_long_history_messages_keep_their_beginning_and_their_final_question() -> None:
    long_text = "Início da proposta. " + "detalhe " * 200 + "Posso confirmar para as 14:30?"
    shown = _history_text(long_text)
    assert len(shown) < HISTORY_TEXT_LIMIT and shown.startswith("Início") and shown.endswith("Posso confirmar para as 14:30?")
    assert _history_text("curto") == "curto"


# --- prompt ---

def test_pickup_rule_is_one_block_with_the_facts_that_used_to_be_duplicated() -> None:
    rule = _pickup_question_rule({"enabled_modules": {"pickup_delivery": True}})
    for fact in ("20 minutos antes", "add_pickup_to_appointment", "bloco", "Pergunta obrigatória", "preco_leva_e_traz"):
        assert fact in rule
    assert rule.count("endereço cadastrado") == 1
    assert _pickup_question_rule({"enabled_modules": {}}) == ""


@pytest.mark.asyncio
async def test_a_tenant_without_pickup_gets_no_pickup_text_in_the_prompt() -> None:
    seen: list[str] = []

    class Capture:
        def __init__(self) -> None:
            self.models = self

        def generate_content(self, **kwargs: object) -> object:
            seen.append(str(kwargs["config"].system_instruction))  # type: ignore[attr-defined]
            return SimpleNamespace(function_calls=[], candidates=[], text="ok", usage_metadata=None)

    agent = WhatsAppAgent(client=Capture(), service_client_factory=lambda: None)
    agent._load_context = lambda _t, _c=None: {"vertical_type": "BARBERSHOP", "enabled_modules": {}, "customer": None, "pets": [], "approved_policies": []}  # type: ignore[method-assign]
    await agent.respond(tenant_id=TENANT_A, conversation={"id": "c"}, history=[])
    assert "leva e traz" not in seen[0].casefold() and "add_pickup_to_appointment" not in seen[0]


# --- replies that need no model ---

@pytest.mark.parametrize("text", ["Oi", "oi!", "Olá", "ola, tudo bem?", "Bom dia", "boa noite 😊"])
def test_a_bare_greeting_opening_a_conversation_gets_the_fixed_reply(text: str) -> None:
    assert quick_reply(text, has_earlier_reply=False) == GREETING_REPLY


@pytest.mark.parametrize("text", ["Obrigado", "obrigada!", "valeu", "Muito obrigado 🙏", "ok vlw"])
def test_bare_thanks_after_a_reply_gets_the_fixed_reply(text: str) -> None:
    assert quick_reply(text, has_earlier_reply=True) == THANKS_REPLY


@pytest.mark.parametrize("text, earlier", [
    ("Oi", True),  # mid-conversation: let the model decide
    ("Obrigado", False),
    ("Oi, quero marcar um banho", False),
    ("Obrigado, mas queria mudar o horário", True),
    ("Quero banho amanhã", False),
    ("sim", True),
    ("", False),
    ("x" * 80, False),
])
def test_anything_else_goes_to_the_model(text: str, earlier: bool) -> None:
    assert quick_reply(text, has_earlier_reply=earlier) is None


class _NoModel(WhatsAppAgent):
    async def respond(self, **_kwargs: object) -> tuple[str, bool]:
        raise AssertionError("the model must not be called")


def _history_db(rows: list[dict[str, object]]):
    from test_whatsapp_handoff_policy import conversation_fake
    return conversation_fake(rows)


@pytest.mark.asyncio
async def test_greeting_in_a_new_conversation_is_answered_without_the_model() -> None:
    from test_whatsapp_handoff_policy import inbound
    fake = _history_db([inbound("Oi")])
    reply = await process_customer_message(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, text="Oi", agent=_NoModel(service_client_factory=lambda: fake))
    assert reply == (GREETING_REPLY, False)


@pytest.mark.asyncio
async def test_greeting_with_an_open_booking_proposal_still_reaches_the_model() -> None:
    from test_whatsapp_handoff_policy import inbound

    class Model(WhatsAppAgent):
        async def respond(self, **_kwargs: object) -> tuple[str, bool]:
            return "resposta do modelo", False

    fake = _history_db([inbound("Oi")])
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    conversation = {"id": "conversation-a", "pending_appointment": {"kind": "SINGLE"}, "pending_appointment_expires_at": future}
    reply = await process_customer_message(tenant_id=TENANT_A, conversation=conversation, text="Oi", agent=Model(service_client_factory=lambda: fake))
    assert reply == ("resposta do modelo", False)


def test_history_sent_to_the_model_is_capped_at_ten_rows() -> None:
    assert agent_module.HISTORY_ROWS_TO_MODEL == 10
