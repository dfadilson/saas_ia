from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import ServiceCreate, ServiceRead, ServiceUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.security.auth import (
    TenantContext,
    get_authenticated_supabase,
    require_roles,
    require_tenant_admin_mfa,
    AuthenticatedUser,
    get_current_user,
)

router = APIRouter(prefix="/tenants/{tenant_id}/services", tags=["services"])


@router.get("", response_model=list[ServiceRead])
def list_services(
    tenant_id: UUID,
    context: TenantContext = Depends(
        require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})
    ),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    services = execute_query(
        client.table("services")
        .select("id,tenant_id,name,description,duration_minutes,price_cents,is_active")
        .eq("tenant_id", str(context.tenant_id))
        .order("name"),
        operation="list_services",
    )
    if not services:
        return []
    variants = execute_query(
        client.table("service_variants")
        .select("id,tenant_id,service_id,pet_size,price,duration_minutes,is_active")
        .eq("tenant_id", str(context.tenant_id))
        .in_("service_id", [row["id"] for row in services])
        .order("pet_size"),
        operation="list_service_variants",
    )
    by_service: dict[str, list[dict[str, Any]]] = {}
    for variant in variants:
        by_service.setdefault(variant["service_id"], []).append(variant)
    for service in services:
        service["variants"] = by_service.get(service["id"], [])
    return services


@router.post("", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
async def create_service(
    tenant_id: UUID,
    payload: ServiceCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
    user: AuthenticatedUser = Depends(get_current_user),
) -> dict[str, Any]:
    row = payload.model_dump()
    row["tenant_id"] = str(context.tenant_id)
    result = execute_query(
        client.table("services")
        .insert(row)
        .select("id,tenant_id,name,description,duration_minutes,price_cents,is_active"),
        operation="create_service",
    )
    created = result[0]
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="service.create", resource_type="service", resource_id=UUID(created["id"]))
    return created


@router.patch("/{service_id}", response_model=ServiceRead)
async def update_service(
    tenant_id: UUID,
    service_id: UUID,
    payload: ServiceUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True)
    if any(value is None for key, value in changes.items() if key != "description"):
        raise HTTPException(status_code=422, detail="Service name, duration and price cannot be null")
    rows = execute_query(
        client.table("services").update(changes)
        .eq("tenant_id", str(context.tenant_id)).eq("id", str(service_id))
        .select("id,tenant_id,name,description,duration_minutes,price_cents,is_active"),
        operation="update_service",
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Service not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="service.update", resource_type="service", resource_id=service_id, metadata={"fields": sorted(changes)})
    return rows[0]
