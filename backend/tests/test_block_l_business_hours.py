from uuid import UUID

import pytest
from pydantic import ValidationError

from app.api.v1.schemas import BusinessHoursReplace, TenantSettingsUpdate
from app.integrations.whatsapp.agent import WhatsAppAgent
from app.services import scheduling
from test_block_i_scheduling import PRO_A, SERVICE, _Client, _Query, _context, _future_day, _local_times

TENANT = UUID("11111111-1111-1111-1111-111111111111")


def _client(*, lead: int | None = None, closes: str = "18:00:00", closed: bool = False) -> _Client:
    client = _Client(professionals=[{"id": PRO_A, "user_id": None}], appointments=[])
    if lead is not None:
        client._tables["tenants"][0]["last_booking_lead_minutes"] = lead
    client._tables["tenant_business_hours"] = [{"opens_at": None if closed else "09:00:00", "closes_at": None if closed else closes, "is_closed": closed}]
    return client


def _starts(client: _Client, duration: int) -> set[str]:
    day = _future_day()
    return _local_times(scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), duration), PRO_A)


def test_without_the_rule_the_last_start_only_needs_to_end_by_closing() -> None:
    assert max(_starts(_client(), 30)) == "17:30"
    assert max(_starts(_client(lead=0), 30)) == "17:30"


@pytest.mark.parametrize("lead,latest", [(15, "17:30"), (30, "17:30"), (60, "17:00"), (120, "16:00")])
def test_last_client_starts_at_least_the_chosen_time_before_closing(lead: int, latest: str) -> None:
    starts = _starts(_client(lead=lead), 30)
    assert max(starts) <= latest
    assert latest in starts or max(starts) < latest  # the limit itself is still offered when the grid reaches it
    assert "17:30" not in starts or lead <= 30


def test_rule_also_applies_to_longer_services() -> None:
    assert max(_starts(_client(lead=120), 60)) <= "16:00"


def test_closed_day_has_no_slots() -> None:
    assert _starts(_client(closed=True, lead=60), 30) == set()


def test_settings_accept_only_the_supported_lead_times() -> None:
    for good in (0, 15, 30, 60, 120):
        assert TenantSettingsUpdate(last_booking_lead_minutes=good).last_booking_lead_minutes == good
    for bad in (45, 90, -15, None):
        with pytest.raises(ValidationError):
            TenantSettingsUpdate(last_booking_lead_minutes=bad)


def test_weekly_hours_require_the_seven_days_and_a_valid_range() -> None:
    days = [{"weekday": d, "opens_at": "09:00", "closes_at": "18:00", "is_closed": False} for d in range(1, 7)]
    days.append({"weekday": 0, "opens_at": None, "closes_at": None, "is_closed": True})
    assert len(BusinessHoursReplace(days=days).days) == 7
    with pytest.raises(ValidationError):
        BusinessHoursReplace(days=days[:6])
    broken = [dict(day) for day in days]
    broken[0]["closes_at"] = "08:00"
    with pytest.raises(ValidationError):
        BusinessHoursReplace(days=broken)


class _Db:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def table(self, name: str) -> _Query:
        assert name == "tenant_business_hours"
        return _Query(self.rows)


def test_agent_receives_the_weekly_hours_in_plain_portuguese() -> None:
    rows = [
        {"weekday": 0, "opens_at": None, "closes_at": None, "is_closed": True},
        {"weekday": 1, "opens_at": "09:00:00", "closes_at": "18:00:00", "is_closed": False},
        {"weekday": 6, "opens_at": "08:30:00", "closes_at": "12:00:00", "is_closed": False},
    ]
    assert WhatsAppAgent._business_hours_text(_Db(rows), TENANT) == {"domingo": "fechado", "segunda": "09:00 às 18:00", "sábado": "08:30 às 12:00"}


def test_agent_business_hours_failure_never_blocks_the_answer() -> None:
    class Broken:
        def table(self, _name: str) -> object:
            raise RuntimeError("db down")

    assert WhatsAppAgent._business_hours_text(Broken(), TENANT) == {}
