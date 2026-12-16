"""Driver capacity for leva e traz.

A pickup row yields two stops: busca (appointment start - 20 min) and entrega
(appointment end + 20 min). Each stop keeps one driver busy for STOP_LENGTH.
The database trigger is authoritative; this module lets the AI offer only
times that still have a free driver.
"""
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from supabase import Client

from app.core.database import execute_query

PICKUP_LEAD = timedelta(minutes=20)
DELIVERY_LAG = timedelta(minutes=20)
STOP_LENGTH = timedelta(minutes=20)
_FINISHED = {"CANCELED", "DELIVERED"}

Interval = tuple[datetime, datetime]


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def stops_for(starts_at: datetime, ends_at: datetime) -> list[Interval]:
    pickup = starts_at - PICKUP_LEAD
    delivery = ends_at + DELIVERY_LAG
    return [(pickup, pickup + STOP_LENGTH), (delivery, delivery + STOP_LENGTH)]


def busy_stops(rows: list[dict[str, Any]]) -> list[Interval]:
    intervals: list[Interval] = []
    for row in rows:
        if row.get("status") in _FINISHED:
            continue
        for key in ("planned_pickup_at", "planned_delivery_at"):
            start = _parse(str(row[key]))
            intervals.append((start, start + STOP_LENGTH))
    return intervals


def has_free_driver(drivers: int, busy: list[Interval], starts_at: datetime, ends_at: datetime) -> bool:
    capacity = max(drivers, 1)  # tenants without a registered driver count as one unnamed driver
    for stop_start, stop_end in stops_for(starts_at, ends_at):
        overlapping = sum(1 for busy_start, busy_end in busy if busy_start < stop_end and stop_start < busy_end)
        if overlapping >= capacity:
            return False
    return True


def count_drivers(db: Client, tenant_id: UUID) -> int:
    rows = execute_query(db.table("tenant_memberships").select("user_id").eq("tenant_id", str(tenant_id)).eq("role", "DRIVER").eq("is_active", True), operation="pickup_count_drivers")
    return len(rows)


def load_busy_stops(db: Client, tenant_id: UUID, around: datetime, exclude_appointment_id: str | None = None) -> list[Interval]:
    """Stops of the tenant within roughly a day of `around` (tenant-filtered query); one appointment can be left out (reschedule)."""
    low = (around - timedelta(days=1)).isoformat()
    high = (around + timedelta(days=1)).isoformat()
    rows = execute_query(
        db.table("pickup_deliveries").select("appointment_id,planned_pickup_at,planned_delivery_at,status").eq("tenant_id", str(tenant_id)).gte("planned_delivery_at", low).lte("planned_pickup_at", high),
        operation="pickup_load_busy_stops",
    )
    return busy_stops([row for row in rows if not exclude_appointment_id or str(row.get("appointment_id")) != str(exclude_appointment_id)])


def filter_slots_with_driver(db: Client, tenant_id: UUID, slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not slots:
        return slots
    drivers = count_drivers(db, tenant_id)
    first = _parse(slots[0]["starts_at"])
    busy = load_busy_stops(db, tenant_id, first)
    return [slot for slot in slots if has_free_driver(drivers, busy, _parse(slot["starts_at"]), _parse(slot["ends_at"]))]
