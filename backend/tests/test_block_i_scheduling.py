from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.security.auth import TenantContext
from app.services import scheduling
from app.services.scheduling import compute_slot_ranges, pad_busy_ranges

TENANT = UUID("11111111-1111-1111-1111-111111111111")
SERVICE = UUID("22222222-2222-2222-2222-222222222222")
PRO_A, PRO_B = "aaaaaaaa-0000-0000-0000-000000000001", "bbbbbbbb-0000-0000-0000-000000000002"


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def __getattr__(self, _name):
        return lambda *args, **kwargs: self

    def execute(self):
        return type("Result", (), {"data": self._rows})()


class _Client:
    def __init__(self, *, professionals, appointments, buffer=10, inactive_members=()):
        # Entries marked placeholder have no linked member; every other professional is an active attendant.
        professionals = [dict(pro, user_id=None if pro.get("placeholder") else f"user-{pro['id']}", is_active=True) for pro in professionals]
        members = [{"user_id": pro["user_id"]} for pro in professionals if pro["user_id"] and pro["id"] not in inactive_members]
        self.inserted: list[dict] = []
        self._tables = {
            "tenant_memberships": members,
            "tenants": [{"timezone": "America/Sao_Paulo", "max_concurrent_appointments": 1, "appointment_buffer_minutes": buffer}],
            "services": [{"duration_minutes": 60}],
            "tenant_business_hours": [{"opens_at": "09:00:00", "closes_at": "18:00:00", "is_closed": False}],
            "professionals": professionals,
            "appointments": appointments,
        }

    def table(self, name):
        query = _Query(self._tables[name])
        if name == "professionals":
            query.insert = lambda payload: (self.inserted.append(payload), query)[1]
        return query


def _context():
    return TenantContext(tenant_id=TENANT, name="Teste", vertical_type="BARBERSHOP", enabled_modules={}, role="RECEPTIONIST")


def _future_day():
    return datetime.now(timezone.utc).date() + timedelta(days=7)


def _at(day, hour, minute=0):
    # America/Sao_Paulo is UTC-3 (no DST since 2019).
    return datetime(day.year, day.month, day.day, hour + 3, minute, tzinfo=timezone.utc)


def _booking(day, professional, start, end):
    return {"professional_id": professional, "starts_at": _at(day, *start).isoformat(), "ends_at": _at(day, *end).isoformat(), "status": "CONFIRMED"}


def _local(slot):
    return (datetime.fromisoformat(slot["starts_at"]) - timedelta(hours=3)).strftime("%H:%M")


def _local_times(slots, professional):
    return {_local(s) for s in slots if s["professional_id"] == professional}


def test_pad_busy_ranges_widens_both_sides():
    start, end = datetime(2030, 1, 1, 14), datetime(2030, 1, 1, 15)
    assert pad_busy_ranges([(start, end)], 10) == [(start - timedelta(minutes=10), end + timedelta(minutes=10))]
    assert pad_busy_ranges([(start, end)], 0) == [(start, end)]


def test_off_grid_start_is_offered_after_the_interval():
    opens, closes = datetime(2030, 1, 1, 9), datetime(2030, 1, 1, 18)
    busy = pad_busy_ranges([(datetime(2030, 1, 1, 14), datetime(2030, 1, 1, 15))], 10)
    slots = compute_slot_ranges(opens, closes, timedelta(minutes=60), busy, [end for _, end in busy])
    starts = {start.strftime("%H:%M") for start, _ in slots}
    assert "15:10" in starts
    assert "15:00" not in starts and "14:00" not in starts


def test_interval_is_applied_before_the_next_booking_too():
    opens, closes = datetime(2030, 1, 1, 9), datetime(2030, 1, 1, 18)
    busy = pad_busy_ranges([(datetime(2030, 1, 1, 14), datetime(2030, 1, 1, 15))], 10)
    starts = {start.strftime("%H:%M") for start, _ in compute_slot_ranges(opens, closes, timedelta(minutes=60), busy)}
    assert "12:45" in starts and "13:00" not in starts


def test_each_professional_has_an_individual_agenda():
    day = _future_day()
    client = _Client(
        professionals=[{"id": PRO_A, "user_id": None}, {"id": PRO_B, "user_id": None}],
        appointments=[_booking(day, PRO_A, (14, 0), (15, 0))],
    )
    slots = scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert "14:00" not in _local_times(slots, PRO_A)
    assert "15:00" not in _local_times(slots, PRO_A)
    assert "15:10" in _local_times(slots, PRO_A)
    assert "14:00" in _local_times(slots, PRO_B)


def test_time_disappears_only_when_every_professional_is_busy():
    day = _future_day()
    client = _Client(
        professionals=[{"id": PRO_A, "user_id": None}, {"id": PRO_B, "user_id": None}],
        appointments=[_booking(day, PRO_A, (14, 0), (15, 0)), _booking(day, PRO_B, (14, 0), (15, 0))],
    )
    slots = scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert not any(_local(s) == "14:00" for s in slots)


def test_next_client_goes_to_the_next_professional():
    day = _future_day()
    professionals = [{"id": PRO_A, "user_id": None}, {"id": PRO_B, "user_id": None}]
    free = scheduling.available_slots(_Client(professionals=professionals, appointments=[]), _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert next(s for s in free if _local(s) == "14:00")["professional_id"] == PRO_A
    taken = _Client(professionals=professionals, appointments=[_booking(day, PRO_A, (14, 0), (15, 0))])
    slots = scheduling.available_slots(taken, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert next(s for s in slots if _local(s) == "14:00")["professional_id"] == PRO_B


def test_single_professional_never_gets_two_clients_at_once():
    day = _future_day()
    client = _Client(professionals=[{"id": PRO_A, "user_id": None}], appointments=[_booking(day, PRO_A, (14, 0), (15, 0))])
    slots = scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert not any(s["professional_id"] is None for s in slots)
    assert "14:30" not in _local_times(slots, PRO_A)


def test_only_attendant_members_own_an_agenda():
    day = _future_day()
    client = _Client(
        professionals=[{"id": PRO_A, "user_id": None, "placeholder": True}, {"id": PRO_B, "user_id": None}],
        appointments=[],
    )
    slots = scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert {s["professional_id"] for s in slots} == {PRO_B}
    removed = _Client(professionals=[{"id": PRO_B, "user_id": None}], appointments=[], inactive_members=(PRO_B,))
    slots = scheduling.available_slots(removed, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert {s["professional_id"] for s in slots} == {None}


def test_member_promoted_to_attendant_gets_an_agenda_row(monkeypatch):
    monkeypatch.setattr(scheduling, "_member_display_name", lambda user_id: "admin.fodido")
    client = _Client(professionals=[], appointments=[])
    client._tables["tenant_memberships"] = [{"user_id": "user-new"}]
    scheduling.attendant_professionals(client, TENANT)
    assert client.inserted == [{"tenant_id": str(TENANT), "user_id": "user-new", "display_name": "admin.fodido", "is_active": True}]


def test_attendant_list_excludes_placeholders():
    client = _Client(professionals=[{"id": PRO_A, "user_id": None, "placeholder": True, "display_name": "Tosador Principal"}, {"id": PRO_B, "user_id": None, "display_name": "Ana"}], appointments=[])
    assert [row["id"] for row in scheduling.attendant_professionals(client, TENANT)] == [PRO_B]


def test_zero_interval_keeps_back_to_back_bookings():
    day = _future_day()
    client = _Client(professionals=[{"id": PRO_A, "user_id": None}], appointments=[_booking(day, PRO_A, (14, 0), (15, 0))], buffer=0)
    slots = scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    assert "15:00" in _local_times(slots, PRO_A)


def test_tenant_without_professionals_uses_shared_capacity_with_interval():
    day = _future_day()
    client = _Client(professionals=[], appointments=[_booking(day, None, (14, 0), (15, 0))])
    slots = scheduling.available_slots(client, _context(), day.isoformat(), SERVICE, None, UUID(int=0), 60)
    times = _local_times(slots, None)
    assert "15:10" in times and "15:00" not in times and "14:00" not in times
