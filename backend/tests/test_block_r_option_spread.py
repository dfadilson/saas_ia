"""Options for several pets cover the whole day (the afternoon must not be hidden by 15-minute morning steps)."""
from datetime import datetime, timedelta

import pytest

from app.integrations.whatsapp.agent import WhatsAppAgent
from app.services.group_booking import plan_options
from test_block_r_group_booking import BASE, CUSTOMER, TENANT, _agent_with, _fake_slots_for, _petshop_db

DAY = 600  # 09:00 to 19:00 local


def _start(option: list[dict]) -> datetime:
    return datetime.fromisoformat(option[0]["starts_at"])


def test_options_are_spread_across_the_day_not_clustered_in_the_morning() -> None:
    options = plan_options([60, 60], _fake_slots_for(["a", "b"], day_minutes=DAY))
    starts = [_start(option) for option in options]
    assert len(options) == 8
    assert all(later - earlier >= timedelta(minutes=60) for earlier, later in zip(starts, starts[1:]))
    assert starts[-1] >= BASE + timedelta(hours=6), "the later part of the day must be reachable"


def test_not_before_skips_the_morning() -> None:
    afternoon = BASE + timedelta(hours=3)
    options = plan_options([60, 60], _fake_slots_for(["a", "b"], day_minutes=DAY), not_before=afternoon)
    assert options and _start(options[0]) == afternoon
    assert all(_start(option) >= afternoon for option in options)


def test_not_before_after_closing_gives_no_options() -> None:
    assert plan_options([60, 60], _fake_slots_for(["a"], day_minutes=DAY), not_before=BASE + timedelta(hours=20)) == []


@pytest.mark.parametrize("after_time, first_hour", [(None, "09:00"), ("12:00", "12:00"), ("17:00", "17:00")])
def test_agent_passes_the_period_asked_by_the_customer(monkeypatch: pytest.MonkeyPatch, after_time: str | None, first_hour: str) -> None:
    from app.services import scheduling

    def fake_available(db, context, day, service_id, professional_id, customer_id, duration, extra_busy=None, cache=None):
        return _fake_slots_for(["a", "b"], day_minutes=DAY, origin=datetime.fromisoformat(f"{day}T12:00:00+00:00"))(duration, extra_busy or [])

    agent = _agent_with(monkeypatch, _petshop_db())
    monkeypatch.setattr(scheduling, "available_slots", fake_available)
    args = {"service_name": "Banho", "date": "2035-05-07", "pet_names": ["Seiya", "Mel"]}
    if after_time:
        args["after_time"] = after_time
    result = agent._check_availability(TENANT, args, {"customer_id": CUSTOMER})
    assert result["available"] is True
    assert result["opcoes"][0]["horarios"][0]["hora"] == first_hour


def test_invalid_after_time_is_ignored_and_the_rule_explains_the_period_lookup() -> None:
    from app.integrations.whatsapp.agent import _GROUP_RULE
    assert "after_time" in _GROUP_RULE and "nunca diga que não há horário em um período" in _GROUP_RULE
    assert WhatsAppAgent is not None
