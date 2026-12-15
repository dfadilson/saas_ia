"""Platform owner operations. Tenant data still uses tenant-scoped policies."""
import asyncio
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import PlatformTenantCreate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import (
    AuthenticatedUser,
    get_authenticated_supabase,
    get_current_user,
    require_mfa_aal2,
    require_platform_roles,
)

router = APIRouter(prefix="/platform/tenants", tags=["platform-admin"])
_MODULES = {"pets", "pickup_delivery", "instagram"}


def _validate_modules(vertical: str, modules: dict[str, bool]) -> dict[str, bool]:
    if set(modules) - _MODULES:
        raise HTTPException(status_code=422, detail="Unsupported tenant module")
    if vertical != "PETSHOP" and (modules.get("pets") is True or modules.get("pickup_delivery") is True):
        raise HTTPException(status_code=422, detail="Pet modules are only available to Pet Shops")
    return {name: modules.get(name, False) for name in sorted(_MODULES)}


def _user_id_from_response(response: Any) -> UUID:
    user = getattr(response, "user", None)
    if user is None:
        data = getattr(response, "data", None)
        user = getattr(data, "user", None) or data
    raw_id = getattr(user, "id", None)
    if raw_id is None and isinstance(user, dict):
        raw_id = user.get("id")
    if raw_id is None:
        raise ValueError("Invitation response did not include a user")
    return UUID(str(raw_id))


def _tenant_rpc_id(response: Any) -> UUID:
    raw = getattr(response, "data", None)
    if isinstance(raw, list) and raw:
        raw = raw[0]
    if isinstance(raw, dict):
        raw = next(iter(raw.values()), None)
    return UUID(str(raw))


@router.get("")
def list_platform_tenants(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(
        client.table("tenants")
        .select("id,name,slug,vertical_type,enabled_modules,is_active,created_at")
        .order("created_at", desc=True),
        operation="platform_list_tenants",
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_platform_tenant(
    payload: PlatformTenantCreate,
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
    service_client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    modules = _validate_modules(payload.vertical_type, payload.enabled_modules)
    invited_id: UUID | None = None
    try:
        owner_email = f"{payload.owner_username}@iadeveloper.cloud"
        invite = await asyncio.to_thread(service_client.auth.admin.create_user, {
            "email": owner_email,
            "password": payload.owner_password,
            "email_confirm": True,
        })
        invited_id = _user_id_from_response(invite)
        result = await asyncio.to_thread(
            lambda: client.rpc(
                "create_tenant_for_platform_owner",
                {
                    "p_name": payload.name.strip(),
                    "p_slug": payload.slug,
                    "p_vertical_type": payload.vertical_type,
                    "p_enabled_modules": modules,
                    "p_owner_user_id": str(invited_id),
                },
            ).execute()
        )
        tenant_id = _tenant_rpc_id(result)
    except HTTPException:
        raise
    except Exception as exc:
        if invited_id is not None:
            try:
                await asyncio.to_thread(service_client.auth.admin.delete_user, str(invited_id))
            except Exception:
                # Keep the response generic; never expose provider errors or credentials.
                pass
        code = getattr(exc, "code", None)
        if code == "23505":
            raise HTTPException(status_code=409, detail="Tenant slug is already in use") from None
        if "already been registered" in str(exc).lower() or getattr(exc, "code", None) == "email_exists":
            raise HTTPException(status_code=409, detail=f"Esse usuário já existe. Use outro identificador, como {payload.owner_username}.{payload.slug}@iadeveloper.cloud.") from None
        raise HTTPException(status_code=503, detail="Tenant could not be created") from None

    await record_audit_log(
        tenant_id=tenant_id,
        actor_user_id=user.sub,
        action="tenant.create",
        resource_type="tenant",
        resource_id=tenant_id,
        metadata={"vertical_type": payload.vertical_type, "modules": modules},
    )
    member_rows = execute_query(
        client.table("tenant_memberships").select("id")
        .eq("tenant_id", str(tenant_id)).eq("user_id", str(invited_id)).limit(1),
        operation="read_created_tenant_owner_membership",
    )
    if member_rows:
        await record_audit_log(
            tenant_id=tenant_id, actor_user_id=user.sub, action="tenant_member.create",
            resource_type="tenant_membership", resource_id=UUID(str(member_rows[0]["id"])),
            metadata={"role": "TENANT_ADMIN", "created_by_platform_owner": True},
        )
    return {
        "id": str(tenant_id),
        "name": payload.name.strip(),
        "slug": payload.slug,
        "vertical_type": payload.vertical_type,
        "enabled_modules": modules,
        "owner_user_id": str(invited_id),
        "owner_email": owner_email,
    }
