from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from supabase import Client

from app.api.v1.schemas import ServiceCreate, ServiceRead
from app.core.database import execute_query
from app.security.auth import (
    TenantContext,
    get_authenticated_supabase,
    require_roles,
    require_tenant_admin_mfa,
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
    return execute_query(
        client.table("services")
        .select("id,tenant_id,name,description,duration_minutes,price_cents,is_active")
        .eq("tenant_id", str(context.tenant_id))
        .order("name"),
        operation="list_services",
    )


@router.post("", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
def create_service(
    tenant_id: UUID,
    payload: ServiceCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    row = payload.model_dump()
    row["tenant_id"] = str(context.tenant_id)
    result = execute_query(
        client.table("services")
        .insert(row)
        .select("id,tenant_id,name,description,duration_minutes,price_cents,is_active"),
        operation="create_service",
    )
    return result[0]
