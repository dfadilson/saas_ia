"""AI handoff policy: greetings never hand off, one polite attempt first, technical failures keep the AI on (synthetic data only)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import types

from app.integrations.whatsapp import agent as agent_module
from app.integrations.whatsapp.agent import HANDOFF_AFTER_FAILURE, TECHNICAL_FALLBACK, _human_request_count, _recent_history, process_customer_message
from app.services.ai_agent import PetShopAIAgent
from test_api_security import TENANT_A, FakeSupabase

TENANT_B = "b1000000-0000-4000-8000-000000000001"


def inbound(text: str, *, minutes_ago: int = 1) -> dict[str, Any]:
    return {"direction": "INBOUND", "content": text, "created_at": (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()}


class HandoffGemini:
    """First call asks for a handoff, the second one answers with text; keeps every request for inspection."""

    def __init__(self) -> None:
        self.models = self
        self.requests: list[dict[str, object]] = []

    def generate_content(self, **kwargs: object) -> object:
        self.requests.append(kwargs)
        if len(self.requests) == 1:
            call = SimpleNamespace(name="request_human_handoff", args={"reason": "cliente"})
            content = types.Content(role="model", parts=[types.Part.from_function_call(name=call.name, args=call.args)])
            return SimpleNamespace(function_calls=[call], candidates=[SimpleNamespace(content=content)], text=None)
        return SimpleNamespace(function_calls=[], candidates=[], text="Olá! Como posso ajudar?")


async def run_agent(history: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> tuple[str, bool, HandoffGemini]:
    gemini = HandoffGemini()
    agent = PetShopAIAgent(client=gemini, service_client_factory=lambda: FakeSupabase())

    async def inline_to_thread(function: Any, *args: Any, **kwargs: Any) -> Any:
        return function(*args, **kwargs)

    monkeypatch.setattr(agent_module.asyncio, "to_thread", inline_to_thread)
    answer, handoff = await agent.respond(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, history=history)
    return answer, handoff, gemini


@pytest.mark.asyncio
async def test_greeting_never_hands_off_even_if_the_model_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    answer, handoff, gemini = await run_agent([inbound("Olá")], monkeypatch)
    assert handoff is False
    assert answer == "Olá! Como posso ajudar?"
    assert "não pediu atendente" in str(gemini.requests[1]["contents"])


@pytest.mark.asyncio
async def test_first_explicit_request_gets_one_polite_attempt_before_handoff(monkeypatch: pytest.MonkeyPatch) -> None:
    answer, handoff, gemini = await run_agent([inbound("Quero falar com um atendente")], monkeypatch)
    assert handoff is False
    assert "pela primeira vez" in str(gemini.requests[1]["contents"])


@pytest.mark.asyncio
async def test_insisting_customer_is_handed_off(monkeypatch: pytest.MonkeyPatch) -> None:
    history = [inbound("Quero falar com um atendente", minutes_ago=3), {"direction": "OUTBOUND", "content": "Posso ajudar com serviços e horários.", "created_at": datetime.now(timezone.utc).isoformat()}, inbound("Prefiro falar com atendimento humano")]
    _, handoff, _ = await run_agent(history, monkeypatch)
    assert handoff is True


@pytest.mark.asyncio
async def test_old_requests_do_not_carry_over_to_a_new_greeting(monkeypatch: pytest.MonkeyPatch) -> None:
    old = [inbound("Quero falar com um atendente", minutes_ago=60 * 48), inbound("atendente por favor", minutes_ago=60 * 48 - 1)]
    _, handoff, gemini = await run_agent(old + [inbound("Olá")], monkeypatch)
    assert handoff is False
    assert "atendente por favor" not in str(gemini.requests[0]["contents"])


def test_human_request_detection_ignores_unrelated_words() -> None:
    assert _human_request_count([inbound("Sou o dono do cachorro e quero um banho")]) == 0
    assert _human_request_count([inbound("Olá, tudo bem?")]) == 0
    assert _human_request_count([inbound("quero falar com uma PESSOA"), inbound("Reclamação")]) == 2
    assert _recent_history([inbound("antiga", minutes_ago=60 * 24), inbound("nova")])[0]["content"] == "nova"


def conversation_fake(rows: list[dict[str, Any]]) -> FakeSupabase:
    fake = FakeSupabase()
    fake.rows["messages"] = [{"tenant_id": str(TENANT_A), "conversation_id": "conversation-a", **row} for row in rows]
    return fake


class BrokenAgent(PetShopAIAgent):
    async def respond(self, **_kwargs: Any) -> tuple[str, bool]:
        raise RuntimeError("gemini unavailable")


@pytest.mark.asyncio
async def test_first_technical_failure_keeps_the_ai_active_and_second_hands_off() -> None:
    first = conversation_fake([inbound("Olá")])
    reply, handoff = await process_customer_message(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, text="Quero saber o preço do banho", agent=BrokenAgent(service_client_factory=lambda: first))
    assert (reply, handoff) == (TECHNICAL_FALLBACK, False)

    second = conversation_fake([inbound("Olá", minutes_ago=5), {"direction": "OUTBOUND", "content": TECHNICAL_FALLBACK, "created_at": (datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat()}, inbound("Oi de novo", minutes_ago=1)])
    reply, handoff = await process_customer_message(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, text="Quero saber o preço do banho de novo", agent=BrokenAgent(service_client_factory=lambda: second))
    assert (reply, handoff) == (HANDOFF_AFTER_FAILURE, True)


@pytest.mark.asyncio
async def test_failure_history_is_tenant_scoped() -> None:
    fake = conversation_fake([inbound("Olá")])
    fake.rows["messages"].append({"tenant_id": TENANT_B, "conversation_id": "conversation-a", "direction": "OUTBOUND", "content": TECHNICAL_FALLBACK, "created_at": datetime.now(timezone.utc).isoformat()})
    reply, handoff = await process_customer_message(tenant_id=TENANT_A, conversation={"id": "conversation-a"}, text="Quero saber o preço do banho", agent=BrokenAgent(service_client_factory=lambda: fake))
    assert handoff is False  # another tenant's fallback message must not count
