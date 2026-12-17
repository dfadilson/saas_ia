from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from supabase import Client

from app.api.v1.schemas import BusinessHoursReplace, ProfessionalCreate, TenantSettingsUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, require_roles, require_tenant_admin_mfa

router = APIRouter(prefix="/tenants/{tenant_id}", tags=["operations"])


_SETTINGS_COLUMNS = "ai_auto_resume_minutes,appointment_buffer_minutes,last_booking_lead_minutes,pickup_price_cents,delivery_price_cents,pickup_delivery_price_cents,pickup_group_together"


@router.get("/settings")
def get_tenant_settings(
    tenant_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})),
    service: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    # The tenants table is not writable/readable by staff roles directly; access is gated by role and filtered by the validated tenant.
    rows = execute_query(service.table("tenants").select(_SETTINGS_COLUMNS).eq("id", str(context.tenant_id)).limit(1), operation="get_tenant_settings")
    if not rows:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return rows[0]


@router.patch("/settings")
async def update_tenant_settings(
    tenant_id: UUID,
    payload: TenantSettingsUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    service: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True)
    rows = execute_query(service.table("tenants").update(changes).eq("id", str(context.tenant_id)).select(_SETTINGS_COLUMNS), operation="update_tenant_settings")
    if not rows:
        raise HTTPException(status_code=404, detail="Tenant not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="tenant.settings.update", resource_type="tenant", resource_id=context.tenant_id, metadata={"fields": sorted(changes)})
    return rows[0]


@router.get("/professionals")
def list_professionals(
    tenant_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    # Only team members with the attendant role own an agenda; the service client reads memberships, always scoped to this tenant.
    from app.services.scheduling import attendant_professionals
    rows = attendant_professionals(get_service_supabase_client(), context.tenant_id)
    return [{"id": row["id"], "tenant_id": str(context.tenant_id), "user_id": row["user_id"], "display_name": row["display_name"], "is_active": True} for row in sorted(rows, key=lambda item: str(item["display_name"]).casefold())]


@router.post("/professionals", status_code=status.HTTP_201_CREATED)
async def create_professional(
    tenant_id: UUID,
    payload: ProfessionalCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    if payload.user_id is not None:
        member = execute_query(client.table("tenant_memberships").select("user_id").eq("tenant_id", str(context.tenant_id)).eq("user_id", str(payload.user_id)).eq("role", "PROFESSIONAL").eq("is_active", True).limit(1), operation="validate_professional_membership")
        if not member:
            raise HTTPException(status_code=422, detail="User is not an active professional member of this tenant")
    rows = execute_query(client.table("professionals").insert({**payload.model_dump(mode="json"), "tenant_id": str(context.tenant_id)}).select("id,tenant_id,user_id,display_name,is_active"), operation="create_professional")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="professional.create", resource_type="professional", resource_id=UUID(rows[0]["id"]))
    return rows[0]


@router.get("/business-hours")
def get_business_hours(
    tenant_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(client.table("tenant_business_hours").select("weekday,opens_at,closes_at,is_closed").eq("tenant_id", str(context.tenant_id)).order("weekday"), operation="get_business_hours")


@router.put("/business-hours", status_code=status.HTTP_204_NO_CONTENT)
async def replace_business_hours(
    tenant_id: UUID,
    payload: BusinessHoursReplace,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> None:
    execute_query(client.table("tenant_business_hours").upsert([{"tenant_id": str(context.tenant_id), **day.model_dump(mode="json")} for day in payload.days], on_conflict="tenant_id,weekday").select("weekday"), operation="replace_business_hours")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="business_hours.replace", resource_type="tenant", resource_id=context.tenant_id, metadata={"weekdays": 7})


@router.get("/availability")
def get_availability(
    tenant_id: UUID,
    date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    service_id: UUID = Query(),
    professional_id: UUID | None = Query(default=None),
    pet_id: UUID | None = Query(default=None),
    exclude_appointment_id: UUID | None = Query(default=None),
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    # Slot calculation and conflict-safe reservation are handled in the scheduling service.
    from app.services.scheduling import available_slots
    from app.services.quote_service import quote_service
    requires_pet = context.vertical_type == "PETSHOP" and context.enabled_modules.get("pets") is True
    if requires_pet and pet_id is None:
        raise HTTPException(status_code=422, detail="pet_id is required to calculate Pet Shop availability")
    if not requires_pet and pet_id is not None:
        raise HTTPException(status_code=422, detail="Pet data is not enabled for this tenant")
    quote = quote_service(client, tenant_id=context.tenant_id, service_id=service_id, pet_id=pet_id)
    if not quote.available:
        raise HTTPException(status_code=409, detail=quote.reason or "Service unavailable")
    return available_slots(client, context, date, service_id, professional_id, user.sub, quote.duration_minutes, roster_client=get_service_supabase_client(), exclude_appointment_id=exclude_appointment_id)
