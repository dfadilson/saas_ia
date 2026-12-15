from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import PetCreate, PetRead
from app.core.database import execute_query
from app.services.pet_names import pick_pet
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
        .select("id,tenant_id,customer_id,name,species,breed,size,breed_id,medical_or_behavior_notes")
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
    if payload.breed_id:
        breeds = execute_query(
            client.table("tenant_breeds")
            .select("default_size,is_active")
            .eq("tenant_id", str(context.tenant_id))
            .eq("id", str(payload.breed_id))
            .limit(1),
            operation="resolve_pet_breed",
        )
        if not breeds or not breeds[0]["is_active"]:
            raise HTTPException(status_code=422, detail="Breed is unavailable for this tenant")
        if payload.size is None:
            row["size"] = breeds[0]["default_size"]
    owned = execute_query(client.table("pets").select("id,name").eq("tenant_id", str(context.tenant_id)).eq("customer_id", str(payload.customer_id)), operation="check_duplicate_pet")
    if pick_pet(owned, payload.name) is not None:
        raise HTTPException(status_code=409, detail="Este cliente já tem um pet com esse nome.")
    result = execute_query(
        client.table("pets")
        .insert(row)
        .select("id,tenant_id,customer_id,name,species,breed,size,breed_id,medical_or_behavior_notes"),
        operation="create_pet",
    )
    return result[0]
