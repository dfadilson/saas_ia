from datetime import date as date_type, datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from supabase import Client

from app.api.v1.schemas import AppointmentOperationalCreate, AppointmentRead, AppointmentStatusUpdate, AppointmentUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.services.customer_notices import APPOINTMENT_EVENTS, notify_status_event
from app.security.auth import (
    TenantContext,
    AuthenticatedUser,
    get_authenticated_supabase,
    require_roles,
    require_tenant_admin_mfa,
    get_current_user,
)

router = APIRouter(prefix="/tenants/{tenant_id}/appointments", tags=["appointments"])


def _scope_professional_query(query: Any, role: str, professional_ids: list[str]) -> Any:
    return query.in_("professional_id", professional_ids) if role == "PROFESSIONAL" else query


@router.post("", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
async def create_appointment(
    tenant_id: UUID,
    payload: AppointmentOperationalCreate,
    context: TenantContext = Depends(
        require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})
    ),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
    user: AuthenticatedUser = Depends(get_current_user),
) -> dict[str, Any]:
    requires_pet = context.vertical_type == "PETSHOP" and context.enabled_modules.get("pets") is True
    if requires_pet and payload.pet_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="pet_id is required for Pet Shop appointments",
        )
    if not requires_pet and payload.pet_id is not None:
        raise HTTPException(status_code=422, detail="Pet data is not enabled for this tenant")
    if payload.requires_pickup and context.enabled_modules.get("pickup_delivery") is not True:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Pickup module is not enabled")
    if payload.requires_pickup and context.role not in {"TENANT_ADMIN", "MANAGER"}:
        raise HTTPException(status_code=403, detail="Role cannot create pickup deliveries")
    if payload.requires_pickup and payload.pickup is None:
        raise HTTPException(status_code=422, detail="Pickup address is required")
    if not payload.requires_pickup and payload.pickup is not None:
        raise HTTPException(status_code=422, detail="Pickup details require requires_pickup=true")

    from datetime import timedelta
    from app.services.quote_service import quote_service
    quote = quote_service(client, tenant_id=context.tenant_id, service_id=payload.service_id, pet_id=payload.pet_id, expected_customer_id=payload.customer_id)
    if not quote.available:
        raise HTTPException(status_code=409, detail=quote.reason or "Service unavailable")
    effective_ends_at = payload.ends_at or (payload.starts_at + timedelta(minutes=quote.duration_minutes or 0))
    if effective_ends_at <= payload.starts_at:
        raise HTTPException(status_code=422, detail="ends_at must be later than starts_at")

    if hasattr(client, "rpc"):
        from app.services.scheduling import available_slots

        from zoneinfo import ZoneInfo
        tenant = execute_query(client.table("tenants").select("timezone").eq("id", str(context.tenant_id)).limit(1), operation="get_tenant_timezone")[0]
        local_day = payload.starts_at.astimezone(ZoneInfo(tenant["timezone"])).date().isoformat()
        from app.core.supabase import get_service_supabase_client
        candidates = available_slots(client, context, local_day, payload.service_id, payload.professional_id, user.sub, quote.duration_minutes, roster_client=get_service_supabase_client())
        start_utc = payload.starts_at.astimezone(timezone.utc)
        end_utc = effective_ends_at.astimezone(timezone.utc)
        exact = [
            item for item in candidates
            if datetime.fromisoformat(item["starts_at"]) == start_utc
            and datetime.fromisoformat(item["ends_at"]) == end_utc
            # Without a chosen professional the first free agenda (oldest professional) takes the client.
            and (payload.professional_id is None or item["professional_id"] == str(payload.professional_id))
        ]
        if not exact:
            raise HTTPException(status_code=409, detail="Requested time is unavailable")
        selected_professional = UUID(exact[0]["professional_id"]) if exact[0]["professional_id"] else None
        rpc_args = {
            "p_tenant_id": str(context.tenant_id),
            "p_customer_id": str(payload.customer_id),
            "p_pet_id": str(payload.pet_id) if payload.pet_id else None,
            "p_service_id": str(payload.service_id),
            "p_professional_id": str(selected_professional) if selected_professional is not None else None,
            "p_starts_at": payload.starts_at.isoformat(),
            "p_ends_at": effective_ends_at.isoformat(),
            "p_requires_pickup": payload.requires_pickup,
            "p_notes": payload.notes,
            "p_pickup_address": payload.pickup.address_line if payload.pickup else None,
            "p_pickup_notes": payload.pickup.notes if payload.pickup else None,
        }
        rpc_name = "create_appointment_if_available"
        if payload.requires_pickup and payload.pickup is not None:
            # The leg (busca, entrega ou ambos) is applied by the wrapper; the booking validations are the same function.
            rpc_name = "create_appointment_with_pickup_leg"
            rpc_args["p_pickup_leg"] = payload.pickup.leg
        result = execute_query(client.rpc(rpc_name, rpc_args), operation="create_appointment")
        created = result[0]
        await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="appointment.create", resource_type="appointment", resource_id=UUID(created["id"]), metadata={"requires_pickup": payload.requires_pickup})
        return created

    row = payload.model_dump(mode="json", exclude={"pickup"})
    row["ends_at"] = effective_ends_at.isoformat()
    row["tenant_id"] = str(context.tenant_id)
    result = execute_query(
        client.table("appointments")
        .insert(row)
        .select(
            "id,tenant_id,customer_id,pet_id,service_id,professional_id,"
            "starts_at,ends_at,status,requires_pickup"
        ),
        operation="create_appointment",
    )
    return result[0]


@router.get("")
def list_appointments(
    tenant_id: UUID,
    date: date_type | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    query = client.table("appointments").select("id,tenant_id,customer_id,pet_id,service_id,professional_id,starts_at,ends_at,status,requires_pickup,notes").eq("tenant_id", str(context.tenant_id))
    if date:
        from datetime import datetime, time, timedelta
        from zoneinfo import ZoneInfo
        tenant = execute_query(client.table("tenants").select("timezone").eq("id", str(context.tenant_id)).limit(1), operation="get_tenant_timezone")[0]
        start = datetime.combine(date, time.min, tzinfo=ZoneInfo(tenant["timezone"]))
        end = start + timedelta(days=1)
        query = query.gte("starts_at", start.isoformat()).lt("starts_at", end.isoformat())
    if status_filter:
        if status_filter not in {"PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS", "COMPLETED", "CANCELED", "NO_SHOW"}:
            raise HTTPException(status_code=422, detail="Invalid appointment status")
        query = query.eq("status", status_filter)
    if context.role == "PROFESSIONAL":
        own = execute_query(client.table("professionals").select("id").eq("tenant_id", str(context.tenant_id)).eq("user_id", str(user.sub)).eq("is_active", True), operation="resolve_professional")
        ids = [row["id"] for row in own]
        if not ids:
            return []
        query = _scope_professional_query(query, context.role, ids)
    return execute_query(query.order("starts_at"), operation="list_appointments")


@router.delete("/{appointment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_appointment(
    tenant_id: UUID,
    appointment_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> None:
    """Remove an appointment of this tenant; its leva e traz stops are removed with it. RLS stays a second barrier."""
    rows = execute_query(client.table("appointments").delete().eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id)), operation="delete_appointment")
    if not rows:
        raise HTTPException(status_code=404, detail="Appointment not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="appointment.delete", resource_type="appointment", resource_id=appointment_id, metadata={"requires_pickup": bool(rows[0].get("requires_pickup"))})


@router.patch("/{appointment_id}")
async def update_appointment(
    tenant_id: UUID,
    appointment_id: UUID,
    payload: AppointmentUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    """Change the day/time (same duration, same availability rules) and/or the observations of an appointment."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    current = execute_query(client.table("appointments").select("id,service_id,professional_id,starts_at,ends_at,status,requires_pickup").eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id)).limit(1), operation="get_appointment_for_update")
    if not current:
        raise HTTPException(status_code=404, detail="Appointment not found")
    row = current[0]
    if row["status"] in {"COMPLETED", "CANCELED", "NO_SHOW"}:
        raise HTTPException(status_code=409, detail="Appointment is already closed")
    changes: dict[str, Any] = {}
    if "notes" in payload.model_fields_set:
        changes["notes"] = (payload.notes or "").strip() or None
    if payload.starts_at is not None:
        old_start = datetime.fromisoformat(str(row["starts_at"]).replace("Z", "+00:00"))
        old_end = datetime.fromisoformat(str(row["ends_at"]).replace("Z", "+00:00"))
        new_start = payload.starts_at.astimezone(timezone.utc)
        if new_start <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="Choose a future day and time")
        duration = old_end - old_start
        new_end = new_start + duration
        if new_start != old_start:
            from app.core.supabase import get_service_supabase_client
            from app.services.scheduling import available_slots
            tenant = execute_query(client.table("tenants").select("timezone").eq("id", str(context.tenant_id)).limit(1), operation="get_tenant_timezone")[0]
            local_day = new_start.astimezone(ZoneInfo(tenant["timezone"])).date().isoformat()
            wanted = payload.professional_id or (UUID(str(row["professional_id"])) if row.get("professional_id") else None)
            candidates = available_slots(client, context, local_day, UUID(str(row["service_id"])), wanted, user.sub, int(duration.total_seconds() // 60), roster_client=get_service_supabase_client(), exclude_appointment_id=str(appointment_id))
            matching = [item for item in candidates if datetime.fromisoformat(item["starts_at"]) == new_start and datetime.fromisoformat(item["ends_at"]) == new_end]
            if not matching:
                raise HTTPException(status_code=409, detail="Requested time is unavailable")
            if row.get("requires_pickup"):
                from app.services.pickup_capacity import count_drivers, has_free_driver, load_busy_stops
                service_db = get_service_supabase_client()
                from app.services.pickup_capacity import normalize_leg
                leg_rows = execute_query(service_db.table("pickup_deliveries").select("leg").eq("tenant_id", str(context.tenant_id)).eq("appointment_id", str(appointment_id)).limit(1), operation="get_pickup_leg_for_reschedule")
                leg = normalize_leg(leg_rows[0].get("leg") if leg_rows else None)
                if not has_free_driver(count_drivers(service_db, context.tenant_id), load_busy_stops(service_db, context.tenant_id, new_start, str(appointment_id)), new_start, new_end, leg):
                    raise HTTPException(status_code=409, detail="No driver is free for pickup at this time")
            changes.update({"starts_at": new_start.isoformat(), "ends_at": new_end.isoformat(), "professional_id": matching[0]["professional_id"]})
    elif payload.professional_id is not None:
        raise HTTPException(status_code=422, detail="Choose a new time to change the attendant")
    if not changes:
        raise HTTPException(status_code=422, detail="No change supplied")
    rows = execute_query(client.table("appointments").update(changes).eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id)).select("id,tenant_id,customer_id,pet_id,service_id,professional_id,starts_at,ends_at,status,requires_pickup,notes"), operation="update_appointment")
    if not rows:
        raise HTTPException(status_code=404, detail="Appointment not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="appointment.update", resource_type="appointment", resource_id=appointment_id, metadata={"changed_fields": sorted(changes)})
    return rows[0]


@router.patch("/{appointment_id}/status")
async def update_appointment_status(
    tenant_id: UUID,
    appointment_id: UUID,
    payload: AppointmentStatusUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    allowed = {"PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS", "COMPLETED", "CANCELED", "NO_SHOW"}
    if payload.status not in allowed:
        raise HTTPException(status_code=422, detail="Invalid appointment status")
    previous_rows = execute_query(client.table("appointments").select("status").eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id)).limit(1), operation="get_appointment_previous_status")
    previous_status = previous_rows[0]["status"] if previous_rows else None
    query = client.table("appointments").update({"status": payload.status}).eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id))
    if context.role == "PROFESSIONAL":
        if payload.status not in {"IN_PROGRESS", "COMPLETED", "NO_SHOW"}:
            raise HTTPException(status_code=403, detail="Professionals may only update their own appointment progress")
        own = execute_query(client.table("professionals").select("id").eq("tenant_id", str(context.tenant_id)).eq("user_id", str(user.sub)).eq("is_active", True), operation="resolve_professional_for_status_update")
        professional_ids = [row["id"] for row in own]
        if not professional_ids:
            raise HTTPException(status_code=404, detail="Appointment not found")
        current = execute_query(client.table("appointments").select("id,status").eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id)).in_("professional_id", professional_ids).limit(1), operation="resolve_owned_appointment_status")
        if not current:
            raise HTTPException(status_code=404, detail="Appointment not found")
        transitions = {"CONFIRMED": {"IN_PROGRESS", "NO_SHOW"}, "IN_PROGRESS": {"COMPLETED", "NO_SHOW"}}
        if payload.status not in transitions.get(current[0]["status"], set()):
            raise HTTPException(status_code=409, detail="Invalid appointment status transition")
        query = query.in_("professional_id", professional_ids)
    rows = execute_query(query.select("id,tenant_id,status,professional_id").limit(1), operation="update_appointment_status")
    if not rows:
        raise HTTPException(status_code=404, detail="Appointment not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="appointment.status_change", resource_type="appointment", resource_id=appointment_id, metadata={"status": payload.status})
    event = APPOINTMENT_EVENTS.get(payload.status)
    if event and previous_status is not None and previous_status != payload.status:
        await notify_status_event(context.tenant_id, str(appointment_id), event)
    return rows[0]
