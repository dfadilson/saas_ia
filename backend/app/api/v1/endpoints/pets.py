from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from supabase import Client

from app.api.v1.schemas import PetCreate, PetRead
from app.core.database import execute_query
from app.security.auth import (
    TenantContext,
    get_authenticated_supabase,
    require_module,
    require_roles,
    require_tenant_admin_mfa,
)

router = APIRouter(prefix="/tenants/{tenant_id}/pets", tags=["pets"])


@router.get("", response_model=list[PetRead])
def list_pets(
    tenant_id: UUID,
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(
        require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})
    ),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(
        client.table("pets")
        .select("id,tenant_id,customer_id,name,species,breed,size,medical_or_behavior_notes")
        .eq("tenant_id", str(context.tenant_id))
        .order("name"),
        operation="list_pets",
    )


@router.post("", response_model=PetRead, status_code=status.HTTP_201_CREATED)
def create_pet(
    tenant_id: UUID,
    payload: PetCreate,
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    row = payload.model_dump()
    row["tenant_id"] = str(context.tenant_id)
    result = execute_query(
        client.table("pets")
        .insert(row)
        .select("id,tenant_id,customer_id,name,species,breed,size,medical_or_behavior_notes"),
        operation="create_pet",
    )
    return result[0]
