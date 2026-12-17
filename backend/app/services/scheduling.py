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
    extra_starts: list[datetime] | None = None,
) -> list[tuple[datetime, datetime]]:
    """Build 15-minute-start slots, excluding half-open overlapping bookings.

    extra_starts adds off-grid candidates (the moment a padded booking ends) so 14h-15h plus a
    10 minute interval really offers 15h10.
    """
    return [(start, start + duration) for start in _candidate_starts(starts_at, closes_at, duration, extra_starts)
            if not any(start < busy_end and start + duration > busy_start for busy_start, busy_end in busy_ranges)]


def _candidate_starts(starts_at: datetime, closes_at: datetime, duration: timedelta, extra_starts: list[datetime] | None) -> list[datetime]:
    step = timedelta(minutes=15)
    candidates: set[datetime] = set()
    cursor = starts_at
    while cursor + duration <= closes_at:
        candidates.add(cursor)
        cursor += step
    for extra in extra_starts or []:
        if starts_at <= extra and extra + duration <= closes_at:
            candidates.add(extra)
    return sorted(candidates)


def compute_capacity_slot_ranges(
    starts_at: datetime,
    closes_at: datetime,
    duration: timedelta,
    busy_ranges: list[tuple[datetime, datetime]],
    max_concurrent: int,
    extra_starts: list[datetime] | None = None,
) -> list[tuple[datetime, datetime]]:
    """Build unassigned slots while respecting tenant concurrent capacity."""
    slots: list[tuple[datetime, datetime]] = []
    for start in _candidate_starts(starts_at, closes_at, duration, extra_starts):
        slot_end = start + duration
        overlapping = sum(1 for busy_start, busy_end in busy_ranges if start < busy_end and slot_end > busy_start)
        if overlapping < max_concurrent:
            slots.append((start, slot_end))
    return slots


def pad_busy_ranges(busy_ranges: list[tuple[datetime, datetime]], buffer_minutes: int) -> list[tuple[datetime, datetime]]:
    """Widen every booking by the tenant's interval so neighbours keep a gap (14h-15h with 10 min frees 15h10)."""
    if buffer_minutes <= 0:
        return list(busy_ranges)
    gap = timedelta(minutes=buffer_minutes)
    return [(start - gap, end + gap) for start, end in busy_ranges]


def _rows(query: Any) -> list[dict[str, Any]]:
    result = query.execute()
    return result.data or []


def _member_display_name(user_id: str) -> str:
    try:
        from app.core.supabase import get_service_supabase_client
        response = get_service_supabase_client().auth.admin.get_user_by_id(user_id)
        user = getattr(response, "user", None) or getattr(getattr(response, "data", None), "user", None)
        email = getattr(user, "email", None)
        if email:
            return str(email).split("@", 1)[0][:160]
    except Exception:
        pass
    return "Atendente"


def attendant_professionals(client: Client, tenant_id: UUID, professional_id: UUID | None = None) -> list[dict[str, Any]]:
    """Agendas belong to active team members with the attendant (PROFESSIONAL) role, oldest first.

    The member list is the source of truth: a member promoted to attendant after creation gets an agenda row on
    first use, and a returning member's inactive row is reactivated. Rows without an active attendant member
    (e.g. legacy placeholders) own no agenda. Provisioning is best-effort and always scoped to this tenant.
    """
    members = _rows(client.table("tenant_memberships").select("user_id").eq("tenant_id", str(tenant_id)).eq("role", "PROFESSIONAL").eq("is_active", True))
    active_users = {str(member["user_id"]) for member in members}
    if not active_users:
        return []
    existing = _rows(client.table("professionals").select("id,user_id,display_name,is_active").eq("tenant_id", str(tenant_id)).order("created_at").order("id"))
    linked = {str(row["user_id"]): row for row in existing if row.get("user_id")}
    changed = False
    for user_id in sorted(active_users):
        row = linked.get(user_id)
        try:
            if row is None:
                client.table("professionals").insert({"tenant_id": str(tenant_id), "user_id": user_id, "display_name": _member_display_name(user_id), "is_active": True}).execute()
                changed = True
            elif not row.get("is_active"):
                client.table("professionals").update({"is_active": True}).eq("tenant_id", str(tenant_id)).eq("id", str(row["id"])).execute()
                changed = True
        except Exception:
            continue
    if changed:
        existing = _rows(client.table("professionals").select("id,user_id,display_name,is_active").eq("tenant_id", str(tenant_id)).order("created_at").order("id"))
    rows = [row for row in existing if row.get("user_id") and str(row["user_id"]) in active_users and row.get("is_active")]
    if professional_id:
        rows = [row for row in rows if str(row["id"]) == str(professional_id)]
    return rows


def _cached(cache: dict[str, Any] | None, key: str, loader: Any) -> Any:
    """Run `loader` once per key when a cache is given, so planning several pets reads the day only once."""
    if cache is None:
        return loader()
    if key not in cache:
        cache[key] = loader()
    return cache[key]


def available_slots(client: Client, context: TenantContext, day_text: str, service_id: UUID, professional_id: UUID | None, user_id: UUID, duration_minutes: int | None = None, roster_client: Client | None = None, exclude_appointment_id: str | None = None, extra_busy: list[tuple[str | None, str, str]] | None = None, cache: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Free slots of one day. `extra_busy` adds tentative bookings (professional id or None, start ISO, end ISO) that are
    not in the database yet; `cache` (a dict owned by the caller, one day and one tenant) reuses the day's reads."""
    try:
        day = date_type.fromisoformat(day_text)
        tenant = _cached(cache, "tenant", lambda: client.table("tenants").select("timezone,max_concurrent_appointments,appointment_buffer_minutes,last_booking_lead_minutes").eq("id", str(context.tenant_id)).limit(1).execute().data[0])
        timezone = ZoneInfo(tenant["timezone"])
    except (ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid tenant timezone or date") from None
    services = _cached(cache, f"service:{service_id}", lambda: _rows(client.table("services").select("duration_minutes").eq("tenant_id", str(context.tenant_id)).eq("id", str(service_id)).eq("is_active", True).limit(1)))
    if not services:
        raise HTTPException(status_code=404, detail="Service unavailable")
    hours = _cached(cache, "hours", lambda: _rows(client.table("tenant_business_hours").select("opens_at,closes_at,is_closed").eq("tenant_id", str(context.tenant_id)).eq("weekday", postgres_weekday(day)).limit(1)))
    if not hours or hours[0]["is_closed"]:
        return []
    try:
        buffer_minutes = max(0, int(tenant.get("appointment_buffer_minutes") if tenant.get("appointment_buffer_minutes") is not None else 10))
    except (TypeError, ValueError):
        buffer_minutes = 10
    # Stable order (oldest first) so the first free attendant is the one who receives the next client.
    # The roster (team members) is read with the service client when given; staff JWTs may not see every membership.
    professionals = _cached(cache, f"roster:{professional_id}", lambda: attendant_professionals(roster_client or client, context.tenant_id, professional_id))
    if context.role == "PROFESSIONAL":
        linked = _rows(client.table("professionals").select("id").eq("tenant_id", str(context.tenant_id)).eq("user_id", str(user_id)).eq("is_active", True))
        own_ids = {row["id"] for row in linked}
        professionals = [row for row in professionals if row["id"] in own_ids]
    if not professionals and (professional_id is not None or context.role == "PROFESSIONAL"):
        return []
    start_text = datetime.combine(day, time.fromisoformat(str(hours[0]["opens_at"])), tzinfo=timezone)
    end_text = datetime.combine(day, time.fromisoformat(str(hours[0]["closes_at"])), tzinfo=timezone)
    try:
        lead_minutes = max(0, int(tenant.get("last_booking_lead_minutes") or 0))
    except (TypeError, ValueError):
        lead_minutes = 0
    # The last appointment of the day must start at least `lead_minutes` before closing (besides ending by closing).
    latest_start = end_text - timedelta(minutes=lead_minutes)
    def _load_appointments() -> list[dict[str, Any]]:
        return _rows(client.table("appointments").select("id,professional_id,starts_at,ends_at,status").eq("tenant_id", str(context.tenant_id)).lt("starts_at", end_text.astimezone(ZoneInfo("UTC")).isoformat()).gt("ends_at", start_text.astimezone(ZoneInfo("UTC")).isoformat()))
    appointments = list(_cached(cache, "appointments", _load_appointments))
    for index, (busy_professional, busy_start, busy_end) in enumerate(extra_busy or []):
        # Tentative bookings of the same request (several pets) block their attendant like real ones, buffer included.
        appointments.append({"id": f"tentative-{index}", "professional_id": busy_professional, "starts_at": busy_start, "ends_at": busy_end, "status": "CONFIRMED"})
    if exclude_appointment_id:
        # Rescheduling: the appointment being moved must not block its own new time.
        appointments = [row for row in appointments if str(row.get("id")) != str(exclude_appointment_id)]
    duration = timedelta(minutes=duration_minutes or int(services[0]["duration_minutes"]))
    slots: list[dict[str, Any]] = []
    for professional in professionals:
        busy = [
            (datetime.fromisoformat(row["starts_at"].replace("Z", "+00:00")), datetime.fromisoformat(row["ends_at"].replace("Z", "+00:00")))
            for row in appointments
            if row["professional_id"] == professional["id"] and row["status"] in BLOCKING_STATUSES
        ]
        for start_local, end_local in compute_slot_ranges(start_text, end_text, duration, pad_busy_ranges(busy, buffer_minutes), [end for _, end in pad_busy_ranges(busy, buffer_minutes)] if buffer_minutes else None):
            start_utc, end_utc = start_local.astimezone(ZoneInfo("UTC")), end_local.astimezone(ZoneInfo("UTC"))
            if start_utc > datetime.now(ZoneInfo("UTC")) and start_local <= latest_start:
                slots.append({"professional_id": professional["id"], "starts_at": start_utc.isoformat(), "ends_at": end_utc.isoformat()})
    max_concurrent = max(1, int(tenant.get("max_concurrent_appointments") or 1))
    unassigned_busy = [
        (datetime.fromisoformat(row["starts_at"].replace("Z", "+00:00")).astimezone(timezone), datetime.fromisoformat(row["ends_at"].replace("Z", "+00:00")).astimezone(timezone))
        for row in appointments
        if row["professional_id"] is None and row["status"] in BLOCKING_STATUSES
    ]
    # With active professionals every booking lands on one agenda; shared capacity is only for tenants without any.
    if professional_id is None and context.role != "PROFESSIONAL" and not professionals:
        for start_local, end_local in compute_capacity_slot_ranges(start_text, end_text, duration, pad_busy_ranges(unassigned_busy, buffer_minutes), max_concurrent, [end for _, end in pad_busy_ranges(unassigned_busy, buffer_minutes)] if buffer_minutes else None):
            start_utc, end_utc = start_local.astimezone(ZoneInfo("UTC")), end_local.astimezone(ZoneInfo("UTC"))
            if start_utc > datetime.now(ZoneInfo("UTC")) and start_local <= latest_start:
                slots.append({"professional_id": None, "starts_at": start_utc.isoformat(), "ends_at": end_utc.isoformat()})
    return slots
