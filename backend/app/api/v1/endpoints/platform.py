"""Platform owner operations: create, deactivate/reactivate and delete tenants.

Platform owners (with MFA) also reach tenant data through has_tenant_role()/get_tenant_context()."""
import asyncio
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from supabase import Client

from app.api.v1.endpoints.whatsapp_channel import get_evolution_adapter, instance_name_for
from app.api.v1.schemas import PlatformTenantCreate, PlatformTenantStatusUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.log_safe import safe_error_detail
from app.core.supabase import get_service_supabase_client
from app.integrations.whatsapp.evolution import EvolutionAPIAdapter, EvolutionError
from app.security.auth import (
    AuthenticatedUser,
    get_authenticated_supabase,
    get_current_user,
    require_mfa_aal2,
    require_platform_roles,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/platform/tenants", tags=["platform-admin"])
_TENANT_COLUMNS = "id,name,slug,vertical_type,enabled_modules,is_active,created_at"
_MODULES = {"pets", "pickup_delivery", "instagram", "services"}


def _validate_modules(vertical: str, modules: dict[str, bool]) -> dict[str, bool]:
    if set(modules) - _MODULES:
        raise HTTPException(status_code=422, detail="Unsupported tenant module")
    if vertical != "PETSHOP" and (modules.get("pets") is True or modules.get("pickup_delivery") is True):
        raise HTTPException(status_code=422, detail="Pet modules are only available to Pet Shops")
    # The service catalog menu is on by default for non pet-shop verticals; pet shops use the Guia de Pets unless enabled.
    return {name: modules.get(name, name == "services" and vertical != "PETSHOP") for name in sorted(_MODULES)}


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
    stage = "auth_user"
    try:
        owner_email = f"{payload.owner_username}@iadeveloper.cloud"
        invite = await asyncio.to_thread(service_client.auth.admin.create_user, {
            "email": owner_email,
            "password": payload.owner_password,
            "email_confirm": True,
        })
        invited_id = _user_id_from_response(invite)
        stage = "create_tenant_rpc"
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
        # Operator diagnostics only: the response below stays generic and the password never reaches the log.
        logger.warning("platform_tenant_create_failed stage=%s error_type=%s code=%s detail=%s", stage, type(exc).__name__, getattr(exc, "code", None), safe_error_detail(exc).replace(payload.owner_password, "***"))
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


@router.patch("/{tenant_id}")
async def set_platform_tenant_status(
    tenant_id: UUID,
    payload: PlatformTenantStatusUpdate,
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    """Deactivate or reactivate a client. Inactive tenants lose access (portal, RLS, webhook) but keep all data."""
    rows = execute_query(
        client.table("tenants").update({"is_active": payload.is_active}).eq("id", str(tenant_id)).select(_TENANT_COLUMNS),
        operation="platform_set_tenant_status",
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Tenant not found")
    await record_audit_log(
        tenant_id=tenant_id, actor_user_id=user.sub,
        action="tenant.activate" if payload.is_active else "tenant.deactivate",
        resource_type="tenant", resource_id=tenant_id, metadata={"slug": rows[0]["slug"]},
    )
    return rows[0]


@router.delete("/{tenant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_platform_tenant(
    tenant_id: UUID,
    confirm_slug: str = Query(min_length=2, max_length=80),
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
    service_client: Client = Depends(get_service_supabase_client),
    adapter: EvolutionAPIAdapter = Depends(get_evolution_adapter),
) -> None:
    """Permanently delete a client. Only inactive tenants, only after typing the slug; irreversible."""
    rows = execute_query(client.table("tenants").select("id,name,slug,is_active").eq("id", str(tenant_id)).limit(1), operation="platform_resolve_tenant_to_delete")
    if not rows:
        raise HTTPException(status_code=404, detail="Tenant not found")
    tenant = rows[0]
    if tenant["is_active"]:
        raise HTTPException(status_code=409, detail="Desative o estabelecimento antes de excluí-lo.")
    if confirm_slug != tenant["slug"]:
        raise HTTPException(status_code=422, detail="A confirmação não confere com o identificador do estabelecimento.")

    tenant_key = str(tenant_id)
    members = execute_query(service_client.table("tenant_memberships").select("user_id").eq("tenant_id", tenant_key), operation="platform_list_tenant_members_to_delete")
    member_ids = sorted({str(row["user_id"]) for row in members})

    channels = execute_query(service_client.table("whatsapp_channels").select("instance_name").eq("tenant_id", tenant_key).eq("provider", "EVOLUTION_API"), operation="platform_list_tenant_channels_to_delete")

    try:
        await asyncio.to_thread(lambda: client.rpc("delete_tenant_for_platform_owner", {"p_tenant_id": tenant_key}).execute())
    except Exception as exc:
        code = getattr(exc, "code", None)
        logger.warning("tenant_delete_failed error_type=%s code=%s", type(exc).__name__, code)
        if code == "42501":
            raise HTTPException(status_code=403, detail="Insufficient role") from None
        if code == "23514":
            raise HTTPException(status_code=409, detail="Desative o estabelecimento antes de excluí-lo.") from None
        if code == "P0002":
            raise HTTPException(status_code=404, detail="Tenant not found") from None
        raise HTTPException(status_code=503, detail="Não foi possível excluir o estabelecimento.") from None

    await record_audit_log(
        tenant_id=tenant_id, actor_user_id=user.sub, action="tenant.delete", resource_type="tenant", resource_id=tenant_id,
        metadata={"name": tenant["name"], "slug": tenant["slug"], "members_removed": len(member_ids)},
    )
    # Release the WhatsApp session of platform-provisioned instances; failures never undo the deletion.
    if adapter.is_configured:
        for channel in channels:
            if channel["instance_name"] != instance_name_for(tenant_id):
                continue  # legacy/manual instances are not owned by the platform
            for cleanup in (adapter.logout_instance, adapter.delete_instance):
                try:
                    await cleanup(channel["instance_name"])
                except EvolutionError:
                    logger.warning("tenant_delete_instance_cleanup_failed")
    # Remove login accounts that belonged only to this tenant (never platform users or shared accounts).
    for member_id in member_ids:
        try:
            others = execute_query(service_client.table("tenant_memberships").select("tenant_id").eq("user_id", member_id).limit(1), operation="platform_check_member_other_tenants")
            platform = execute_query(service_client.table("platform_users").select("user_id").eq("user_id", member_id).limit(1), operation="platform_check_member_platform_user")
            if not others and not platform:
                await asyncio.to_thread(service_client.auth.admin.delete_user, member_id)
        except Exception:
            logger.warning("tenant_delete_auth_cleanup_failed")
