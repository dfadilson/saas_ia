from datetime import datetime, timedelta, timezone

from app.services.pickup_capacity import busy_stops, has_free_driver, stops_for

START = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)
END = START + timedelta(hours=1)


def _row(start: datetime, end: datetime, status: str = "SCHEDULED") -> dict:
    pickup, delivery = stops_for(start, end)
    return {"planned_pickup_at": pickup[0].isoformat(), "planned_delivery_at": delivery[0].isoformat(), "status": status}


def test_stops_are_twenty_minutes_before_and_after_the_service() -> None:
    pickup, delivery = stops_for(START, END)
    assert pickup[0] == START - timedelta(minutes=20)
    assert delivery[0] == END + timedelta(minutes=20)


def test_single_driver_is_busy_when_another_pickup_has_same_stop() -> None:
    busy = busy_stops([_row(START, END)])
    assert has_free_driver(1, busy, START, END) is False


def test_second_driver_makes_the_same_time_available() -> None:
    busy = busy_stops([_row(START, END)])
    assert has_free_driver(2, busy, START, END) is True
    assert has_free_driver(2, busy_stops([_row(START, END), _row(START, END)]), START, END) is False


def test_non_overlapping_stops_do_not_block() -> None:
    busy = busy_stops([_row(START + timedelta(hours=3), END + timedelta(hours=3))])
    assert has_free_driver(1, busy, START, END) is True


def test_finished_or_canceled_pickups_do_not_block() -> None:
    busy = busy_stops([_row(START, END, "CANCELED"), _row(START, END, "DELIVERED")])
    assert has_free_driver(1, busy, START, END) is True


def test_zero_registered_drivers_count_as_one() -> None:
    assert has_free_driver(0, [], START, END) is True
    assert has_free_driver(0, busy_stops([_row(START, END)]), START, END) is False


def test_delivery_stop_collision_alone_blocks() -> None:
    other = _row(START - timedelta(hours=2), END - timedelta(minutes=0))  # its delivery lands on our delivery time
    assert has_free_driver(1, busy_stops([other]), START, END) is False
