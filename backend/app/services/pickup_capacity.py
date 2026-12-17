"""Driver capacity for leva e traz.

A pickup row yields up to two stops: busca (appointment start - 20 min) and entrega
(appointment end + 20 min). The row's `leg` says which stops are really used:
BOTH (busca e entrega), PICKUP_ONLY (só busca) or DELIVERY_ONLY (só entrega).
Each used stop keeps one driver busy for STOP_LENGTH.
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

LEG_BOTH = "BOTH"
LEG_PICKUP_ONLY = "PICKUP_ONLY"
LEG_DELIVERY_ONLY = "DELIVERY_ONLY"
PICKUP_LEGS = (LEG_BOTH, LEG_PICKUP_ONLY, LEG_DELIVERY_ONLY)
_PRICE_COLUMNS = {LEG_PICKUP_ONLY: "pickup_price_cents", LEG_DELIVERY_ONLY: "delivery_price_cents", LEG_BOTH: "pickup_delivery_price_cents"}
PRICE_COLUMNS = tuple(_PRICE_COLUMNS.values())

Interval = tuple[datetime, datetime]


def normalize_leg(value: Any) -> str:
    """Unknown or missing legs mean the classic round trip."""
    return value if value in PICKUP_LEGS else LEG_BOTH


def pickup_price_cents(tenant: dict[str, Any], leg: str) -> int:
    """Configured price of the leg in cents; empty, zero or invalid means no charge."""
    value = tenant.get(_PRICE_COLUMNS[normalize_leg(leg)])
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def stops_for(starts_at: datetime, ends_at: datetime, leg: str = LEG_BOTH) -> list[Interval]:
    leg = normalize_leg(leg)
    stops: list[Interval] = []
    if leg in (LEG_BOTH, LEG_PICKUP_ONLY):
        pickup = starts_at - PICKUP_LEAD
        stops.append((pickup, pickup + STOP_LENGTH))
    if leg in (LEG_BOTH, LEG_DELIVERY_ONLY):
        delivery = ends_at + DELIVERY_LAG
        stops.append((delivery, delivery + STOP_LENGTH))
    return stops


def busy_stops(rows: list[dict[str, Any]]) -> list[Interval]:
    """Used stops of the rows. Rows of the same shared trip (same trip_group_id) are one trip and count once."""
    intervals: list[Interval] = []
    seen_trip_stops: set[tuple[str, datetime]] = set()
    for row in rows:
        if row.get("status") in _FINISHED:
            continue
        leg = normalize_leg(row.get("leg"))
        keys = []
        if leg in (LEG_BOTH, LEG_PICKUP_ONLY):
            keys.append("planned_pickup_at")
        if leg in (LEG_BOTH, LEG_DELIVERY_ONLY):
            keys.append("planned_delivery_at")
        for key in keys:
            start = _parse(str(row[key]))
            trip = row.get("trip_group_id")
            if trip:
                marker = (str(trip), start)
                if marker in seen_trip_stops:
                    continue
                seen_trip_stops.add(marker)
            intervals.append((start, start + STOP_LENGTH))
    return intervals


def has_free_driver(drivers: int, busy: list[Interval], starts_at: datetime, ends_at: datetime, leg: str = LEG_BOTH) -> bool:
    capacity = max(drivers, 1)  # tenants without a registered driver count as one unnamed driver
    for stop_start, stop_end in stops_for(starts_at, ends_at, leg):
        overlapping = sum(1 for busy_start, busy_end in busy if busy_start < stop_end and stop_start < busy_end)
        if overlapping >= capacity:
            return False
    return True


def trip_has_free_driver(drivers: int, busy: list[Interval], first_start: datetime, last_end: datetime, leg: str = LEG_BOTH) -> bool:
    """A shared trip is one pickup before the first pet and one delivery after the last pet."""
    return has_free_driver(drivers, busy, first_start, last_end, leg)


def count_drivers(db: Client, tenant_id: UUID) -> int:
    rows = execute_query(db.table("tenant_memberships").select("user_id").eq("tenant_id", str(tenant_id)).eq("role", "DRIVER").eq("is_active", True), operation="pickup_count_drivers")
    return len(rows)


def load_busy_stops(db: Client, tenant_id: UUID, around: datetime, exclude_appointment_id: str | None = None) -> list[Interval]:
    """Stops of the tenant within roughly a day of `around` (tenant-filtered query); one appointment can be left out (reschedule)."""
    low = (around - timedelta(days=1)).isoformat()
    high = (around + timedelta(days=1)).isoformat()
    rows = execute_query(
        db.table("pickup_deliveries").select("appointment_id,planned_pickup_at,planned_delivery_at,status,leg,trip_group_id").eq("tenant_id", str(tenant_id)).gte("planned_delivery_at", low).lte("planned_pickup_at", high),
        operation="pickup_load_busy_stops",
    )
    return busy_stops([row for row in rows if not exclude_appointment_id or str(row.get("appointment_id")) != str(exclude_appointment_id)])


def filter_slots_with_driver(db: Client, tenant_id: UUID, slots: list[dict[str, Any]], leg: str = LEG_BOTH) -> list[dict[str, Any]]:
    if not slots:
        return slots
    drivers = count_drivers(db, tenant_id)
    first = _parse(slots[0]["starts_at"])
    busy = load_busy_stops(db, tenant_id, first)
    return [slot for slot in slots if has_free_driver(drivers, busy, _parse(slot["starts_at"]), _parse(slot["ends_at"]), leg)]
