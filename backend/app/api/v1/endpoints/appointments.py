from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import AppointmentCreate, AppointmentRead
from app.core.database import execute_query
from app.security.auth import (
    TenantContext,
    get_authenticated_supabase,
    require_roles,
    require_tenant_admin_mfa,
)

router = APIRouter(prefix="/tenants/{tenant_id}/appointments", tags=["appointments"])


@router.post("", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
def create_appointment(
    tenant_id: UUID,
    payload: AppointmentCreate,
    context: TenantContext = Depends(
        require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})
    ),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    if context.vertical_type == "PETSHOP" and payload.pet_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="pet_id is required for Pet Shop appointments",
        )
    if payload.requires_pickup and context.enabled_modules.get("pickup_delivery") is not True:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Pickup module is not enabled")

    row = payload.model_dump(mode="json")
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
