import hmac
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from supabase import Client

from app.api.v1.schemas import (
    BreedCreate, BreedRead, BreedRuleUpsert, BreedUpdate, ServiceQuoteRead,
    ServiceQuoteRequest, ServiceStatusRead, ServiceStatusUpdate, ServiceVariantCreate,
    ServiceVariantRead, ServiceVariantStatusRead, ServiceVariantUpdate, VariantStatusUpdate,
)
from app.core.audit import record_audit_log
from app.core.config import Settings, get_settings
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import (
    AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user,
    require_module, require_roles, require_tenant_admin_mfa,
)
from app.services.quote_service import quote_service

router = APIRouter(tags=["catalog"])
service_router = APIRouter(prefix="/tenants/{tenant_id}/services")
breed_router = APIRouter(prefix="/tenants/{tenant_id}/breeds")
internal_router = APIRouter(prefix="/internal/catalog")


@service_router.patch("/{service_id}/status", response_model=ServiceStatusRead)
async def set_service_status(
    tenant_id: UUID, service_id: UUID, payload: ServiceStatusUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("services").update({"is_active": payload.is_active}).eq("tenant_id", str(context.tenant_id)).eq("id", str(service_id)).select("id,tenant_id,is_active"), operation="set_service_status")
    if not rows:
        raise HTTPException(status_code=404, detail="Service not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="service.status_change", resource_type="service", resource_id=service_id, metadata={"is_active": payload.is_active})
    return rows[0]


@service_router.get("/{service_id}/variants", response_model=list[ServiceVariantRead])
def list_service_variants(
    tenant_id: UUID, service_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(client.table("service_variants").select("id,tenant_id,service_id,pet_size,price,duration_minutes,is_active").eq("tenant_id", str(context.tenant_id)).eq("service_id", str(service_id)).order("pet_size"), operation="list_service_variants")


@service_router.post("/{service_id}/variants", status_code=status.HTTP_201_CREATED, response_model=ServiceVariantRead)
async def create_service_variant(
    tenant_id: UUID, service_id: UUID, payload: ServiceVariantCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("service_variants").insert({**payload.model_dump(mode="json"), "tenant_id": str(context.tenant_id), "service_id": str(service_id)}).select("id,tenant_id,service_id,pet_size,price,duration_minutes,is_active"), operation="create_service_variant")
    row = rows[0]
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="service_variant.create", resource_type="service_variant", resource_id=UUID(row["id"]))
    return row


@service_router.patch("/{service_id}/variants/{variant_id}/status", response_model=ServiceVariantStatusRead)
async def set_variant_status(
    tenant_id: UUID, service_id: UUID, variant_id: UUID, payload: VariantStatusUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("service_variants").update({"is_active": payload.is_active}).eq("tenant_id", str(context.tenant_id)).eq("service_id", str(service_id)).eq("id", str(variant_id)).select("id,tenant_id,service_id,is_active"), operation="set_service_variant_status")
    if not rows:
        raise HTTPException(status_code=404, detail="Service variant not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="service_variant.status_change", resource_type="service_variant", resource_id=variant_id, metadata={"is_active": payload.is_active})
    return rows[0]


@service_router.patch("/{service_id}/variants/{variant_id}", response_model=ServiceVariantRead)
async def update_service_variant(
    tenant_id: UUID, service_id: UUID, variant_id: UUID, payload: ServiceVariantUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="No variant changes provided")
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Variant price, duration and status cannot be null")
    rows = execute_query(client.table("service_variants").update(changes).eq("tenant_id", str(context.tenant_id)).eq("service_id", str(service_id)).eq("id", str(variant_id)).select("id,tenant_id,service_id,pet_size,price,duration_minutes,is_active"), operation="update_service_variant")
    if not rows:
        raise HTTPException(status_code=404, detail="Service variant not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="service_variant.update", resource_type="service_variant", resource_id=variant_id, metadata={"fields": sorted(changes)})
    return rows[0]


@breed_router.get("", response_model=list[BreedRead])
def list_breeds(
    tenant_id: UUID, context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(client.table("tenant_breeds").select("id,tenant_id,name,species,default_size,coat_type,notes,is_active").eq("tenant_id", str(context.tenant_id)).order("name"), operation="list_tenant_breeds")


@breed_router.post("", status_code=status.HTTP_201_CREATED, response_model=BreedRead)
async def create_breed(
    tenant_id: UUID, payload: BreedCreate,
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("tenant_breeds").insert({**payload.model_dump(), "tenant_id": str(context.tenant_id)}).select("id,tenant_id,name,species,default_size,coat_type,notes,is_active"), operation="create_tenant_breed")
    row = rows[0]
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="breed.create", resource_type="breed", resource_id=UUID(row["id"]))
    return row


@breed_router.patch("/{breed_id}", response_model=BreedRead)
async def update_breed(
    tenant_id: UUID, breed_id: UUID, payload: BreedUpdate,
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="No breed changes provided")
    if any(value is None for key, value in changes.items() if key != "notes"):
        raise HTTPException(status_code=422, detail="Breed size, coat type and status cannot be null")
    rows = execute_query(client.table("tenant_breeds").update(changes).eq("tenant_id", str(context.tenant_id)).eq("id", str(breed_id)).select("id,tenant_id,name,species,default_size,coat_type,notes,is_active"), operation="update_tenant_breed")
    if not rows:
        raise HTTPException(status_code=404, detail="Breed not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="breed.update", resource_type="breed", resource_id=breed_id, metadata={"fields": sorted(changes)})
    return rows[0]


@breed_router.put("/{breed_id}/service-rules", status_code=status.HTTP_200_OK)
async def put_breed_service_rule(
    tenant_id: UUID, breed_id: UUID, payload: BreedRuleUpsert,
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    row = {**payload.model_dump(mode="json"), "tenant_id": str(context.tenant_id), "breed_id": str(breed_id)}
    if not payload.is_applicable:
        row["custom_price"] = row["custom_duration_minutes"] = None  # a service that does not apply to this breed has no price or duration
    rows = execute_query(client.table("breed_service_rules").upsert(row, on_conflict="breed_id,service_id").select("id,tenant_id,breed_id,service_id,custom_duration_minutes,custom_price,notes_for_ai,is_applicable"), operation="upsert_breed_service_rule")
    result = rows[0]
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="breed_service_rule.upsert", resource_type="breed_service_rule", resource_id=UUID(result["id"]))
    return result


@breed_router.get("/service-rules")
def list_tenant_breed_service_rules(
    tenant_id: UUID, service_id: UUID | None = Query(default=None),
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    query = client.table("breed_service_rules").select(
        "id,tenant_id,breed_id,service_id,custom_duration_minutes,custom_price,notes_for_ai,is_applicable"
    ).eq("tenant_id", str(context.tenant_id))
    if service_id is not None:
        query = query.eq("service_id", str(service_id))
    return execute_query(query.order("breed_id"), operation="list_tenant_breed_service_rules")


@breed_router.get("/{breed_id}/service-rules")
def list_breed_service_rules(
    tenant_id: UUID, breed_id: UUID, context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(client.table("breed_service_rules").select("id,tenant_id,breed_id,service_id,custom_duration_minutes,custom_price,notes_for_ai,is_applicable").eq("tenant_id", str(context.tenant_id)).eq("breed_id", str(breed_id)), operation="list_breed_service_rules")


@breed_router.delete("/{breed_id}/service-rules/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_breed_service_rule(
    tenant_id: UUID, breed_id: UUID, service_id: UUID,
    context: TenantContext = Depends(require_module("pets")),
    _role: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase),
) -> None:
    existing = execute_query(
        client.table("breed_service_rules").select("id")
        .eq("tenant_id", str(context.tenant_id)).eq("breed_id", str(breed_id))
        .eq("service_id", str(service_id)).limit(1),
        operation="find_breed_service_rule",
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Breed service rule not found")
    execute_query(
        client.table("breed_service_rules").delete()
        .eq("tenant_id", str(context.tenant_id)).eq("breed_id", str(breed_id))
        .eq("service_id", str(service_id)),
        operation="delete_breed_service_rule",
    )
    await record_audit_log(
        tenant_id=context.tenant_id, actor_user_id=user.sub,
        action="breed_service_rule.delete", resource_type="breed_service_rule",
        resource_id=UUID(existing[0]["id"]),
        metadata={"breed_id": str(breed_id), "service_id": str(service_id)},
    )


def _validate_internal_token(token: str | None, settings: Settings) -> None:
    configured = settings.INTERNAL_API_TOKEN
    if configured is None or token is None or not hmac.compare_digest(token, configured.get_secret_value()):
        raise HTTPException(status_code=401, detail="Invalid internal credential")


def _require_active_internal_tenant(client: Client, tenant_id: UUID) -> None:
    tenants = execute_query(
        client.table("tenants").select("id")
        .eq("id", str(tenant_id)).eq("is_active", True).limit(1),
        operation="resolve_internal_catalog_tenant",
    )
    if not tenants:
        raise HTTPException(status_code=404, detail="Tenant not found")


@internal_router.get("")
def internal_catalog(
    tenant_id: UUID, x_internal_token: str | None = Header(default=None),
    settings: Settings = Depends(get_settings), client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    _validate_internal_token(x_internal_token, settings)
    _require_active_internal_tenant(client, tenant_id)
    # Privileged access is deliberately tenant-filtered on every query.
    services = execute_query(client.table("services").select("id,name,description,duration_minutes,price_cents,is_active").eq("tenant_id", str(tenant_id)).eq("is_active", True).order("name"), operation="internal_catalog_services")
    variants = execute_query(client.table("service_variants").select("service_id,pet_size,price,duration_minutes,is_active").eq("tenant_id", str(tenant_id)).eq("is_active", True), operation="internal_catalog_variants")
    breeds = execute_query(client.table("tenant_breeds").select("id,name,species,default_size,coat_type,notes").eq("tenant_id", str(tenant_id)).eq("is_active", True).order("name"), operation="internal_catalog_breeds")
    rules = execute_query(client.table("breed_service_rules").select("breed_id,service_id,custom_duration_minutes,custom_price,notes_for_ai,is_applicable").eq("tenant_id", str(tenant_id)), operation="internal_catalog_rules")
    service_ids = {row["id"] for row in services}
    breed_ids = {row["id"] for row in breeds}
    variants = [row for row in variants if row["service_id"] in service_ids]
    rules = [row for row in rules if row["service_id"] in service_ids and row["breed_id"] in breed_ids]
    return {"tenant_id": str(tenant_id), "services": services, "variants": variants, "breeds": breeds, "breed_service_rules": rules}


@internal_router.post("/quote", response_model=ServiceQuoteRead)
def internal_quote(
    tenant_id: UUID, payload: ServiceQuoteRequest, x_internal_token: str | None = Header(default=None),
    settings: Settings = Depends(get_settings), client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    _validate_internal_token(x_internal_token, settings)
    _require_active_internal_tenant(client, tenant_id)
    return quote_service(client, tenant_id=tenant_id, **payload.model_dump()).as_dict()


router.include_router(service_router)
router.include_router(breed_router)
router.include_router(internal_router)
