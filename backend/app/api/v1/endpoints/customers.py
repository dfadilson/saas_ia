from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from supabase import Client

from app.api.v1.schemas import CustomerCreate, CustomerRead
from app.core.database import execute_query
from app.security.auth import (
    TenantContext,
    get_authenticated_supabase,
    require_roles,
    require_tenant_admin_mfa,
)

router = APIRouter(prefix="/tenants/{tenant_id}/customers", tags=["customers"])


@router.get("", response_model=list[CustomerRead])
def list_customers(
    tenant_id: UUID,
    context: TenantContext = Depends(
        require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})
    ),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(
        client.table("customers")
        .select("id,tenant_id,full_name,phone_e164,lgpd_consent_at,notes")
        .eq("tenant_id", str(context.tenant_id))
        .order("full_name"),
        operation="list_customers",
    )


@router.post("", response_model=CustomerRead, status_code=status.HTTP_201_CREATED)
def create_customer(
    tenant_id: UUID,
    payload: CustomerCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    row = payload.model_dump(mode="json")
    row["tenant_id"] = str(context.tenant_id)
    result = execute_query(
        client.table("customers")
        .insert(row)
        .select("id,tenant_id,full_name,phone_e164,lgpd_consent_at,notes"),
        operation="create_customer",
    )
    return result[0]
