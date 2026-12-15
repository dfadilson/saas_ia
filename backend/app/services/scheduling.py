from datetime import date as date_type, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from supabase import Client

from app.security.auth import TenantContext

BLOCKING_STATUSES = ("PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS")


def postgres_weekday(value: date_type) -> int:
    """Map Python's Monday=0 weekday to PostgreSQL DOW's Sunday=0 convention."""
    return (value.weekday() + 1) % 7


def compute_slot_ranges(
    starts_at: datetime,
    closes_at: datetime,
    duration: timedelta,
    busy_ranges: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Build 15-minute-start slots, excluding half-open overlapping bookings."""
    slots: list[tuple[datetime, datetime]] = []
    cursor = starts_at
    step = timedelta(minutes=15)
    while cursor + duration <= closes_at:
        slot_end = cursor + duration
        if not any(cursor < busy_end and slot_end > busy_start for busy_start, busy_end in busy_ranges):
            slots.append((cursor, slot_end))
        cursor += step
    return slots


def compute_capacity_slot_ranges(
    starts_at: datetime,
    closes_at: datetime,
    duration: timedelta,
    busy_ranges: list[tuple[datetime, datetime]],
    max_concurrent: int,
) -> list[tuple[datetime, datetime]]:
    """Build unassigned slots while respecting tenant concurrent capacity."""
    slots: list[tuple[datetime, datetime]] = []
    cursor = starts_at
    step = timedelta(minutes=15)
    while cursor + duration <= closes_at:
        slot_end = cursor + duration
        overlapping = sum(1 for busy_start, busy_end in busy_ranges if cursor < busy_end and slot_end > busy_start)
        if overlapping < max_concurrent:
            slots.append((cursor, slot_end))
        cursor += step
    return slots


def _rows(query: Any) -> list[dict[str, Any]]:
    result = query.execute()
    return result.data or []


def available_slots(client: Client, context: TenantContext, day_text: str, service_id: UUID, professional_id: UUID | None, user_id: UUID, duration_minutes: int | None = None) -> list[dict[str, Any]]:
    try:
        day = date_type.fromisoformat(day_text)
        tenant = client.table("tenants").select("timezone,max_concurrent_appointments").eq("id", str(context.tenant_id)).limit(1).execute().data[0]
        timezone = ZoneInfo(tenant["timezone"])
    except (ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid tenant timezone or date") from None
    services = _rows(client.table("services").select("duration_minutes").eq("tenant_id", str(context.tenant_id)).eq("id", str(service_id)).eq("is_active", True).limit(1))
    if not services:
        raise HTTPException(status_code=404, detail="Service unavailable")
    hours = _rows(client.table("tenant_business_hours").select("opens_at,closes_at,is_closed").eq("tenant_id", str(context.tenant_id)).eq("weekday", postgres_weekday(day)).limit(1))
    if not hours or hours[0]["is_closed"]:
        return []
    query = client.table("professionals").select("id,user_id").eq("tenant_id", str(context.tenant_id)).eq("is_active", True)
    if professional_id:
        query = query.eq("id", str(professional_id))
    professionals = _rows(query)
    if context.role == "PROFESSIONAL":
        linked = _rows(client.table("professionals").select("id").eq("tenant_id", str(context.tenant_id)).eq("user_id", str(user_id)).eq("is_active", True))
        own_ids = {row["id"] for row in linked}
        professionals = [row for row in professionals if row["id"] in own_ids]
    if not professionals and (professional_id is not None or context.role == "PROFESSIONAL"):
        return []
    start_text = datetime.combine(day, time.fromisoformat(str(hours[0]["opens_at"])), tzinfo=timezone)
    end_text = datetime.combine(day, time.fromisoformat(str(hours[0]["closes_at"])), tzinfo=timezone)
    appointments = _rows(client.table("appointments").select("professional_id,starts_at,ends_at,status").eq("tenant_id", str(context.tenant_id)).lt("starts_at", end_text.astimezone(ZoneInfo("UTC")).isoformat()).gt("ends_at", start_text.astimezone(ZoneInfo("UTC")).isoformat()))
    duration = timedelta(minutes=duration_minutes or int(services[0]["duration_minutes"]))
    slots: list[dict[str, Any]] = []
    for professional in professionals:
        busy = [
            (datetime.fromisoformat(row["starts_at"].replace("Z", "+00:00")), datetime.fromisoformat(row["ends_at"].replace("Z", "+00:00")))
            for row in appointments
            if row["professional_id"] == professional["id"] and row["status"] in BLOCKING_STATUSES
        ]
        for start_local, end_local in compute_slot_ranges(start_text, end_text, duration, busy):
            start_utc, end_utc = start_local.astimezone(ZoneInfo("UTC")), end_local.astimezone(ZoneInfo("UTC"))
            if start_utc > datetime.now(ZoneInfo("UTC")):
                slots.append({"professional_id": professional["id"], "starts_at": start_utc.isoformat(), "ends_at": end_utc.isoformat()})
    max_concurrent = max(1, int(tenant.get("max_concurrent_appointments") or 1))
    unassigned_busy = [
        (datetime.fromisoformat(row["starts_at"].replace("Z", "+00:00")).astimezone(timezone), datetime.fromisoformat(row["ends_at"].replace("Z", "+00:00")).astimezone(timezone))
        for row in appointments
        if row["professional_id"] is None and row["status"] in BLOCKING_STATUSES
    ]
    if professional_id is None and context.role != "PROFESSIONAL":
        for start_local, end_local in compute_capacity_slot_ranges(start_text, end_text, duration, unassigned_busy, max_concurrent):
            start_utc, end_utc = start_local.astimezone(ZoneInfo("UTC")), end_local.astimezone(ZoneInfo("UTC"))
            if start_utc > datetime.now(ZoneInfo("UTC")):
                slots.append({"professional_id": None, "starts_at": start_utc.isoformat(), "ends_at": end_utc.isoformat()})
    return slots
