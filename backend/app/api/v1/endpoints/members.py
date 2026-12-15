"""Tenant staff provisioning and password administration."""
import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import MemberPasswordReset, TenantMemberCreate, TenantMemberUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, get_platform_roles
from app.services.scheduling import BLOCKING_STATUSES

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tenants/{tenant_id}/members", tags=["tenant-members"])

@dataclass(frozen=True)
class MemberActor:
    context: TenantContext
    is_platform_owner: bool


def get_member_actor(
    tenant_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
    admin: Client = Depends(get_service_supabase_client),
) -> MemberActor:
    if "PLATFORM_OWNER" in get_platform_roles(current_user=user, client=client):
        if user.aal != "aal2":
            raise HTTPException(status_code=403, detail="MFA required")
        tenants = execute_query(admin.table("tenants").select("id,name,vertical_type,enabled_modules,is_active").eq("id", str(tenant_id)).eq("is_active", True).limit(1), operation="resolve_platform_member_tenant")
        if not tenants:
            raise HTTPException(status_code=404, detail="Tenant not found")
        tenant = tenants[0]
        return MemberActor(TenantContext(tenant_id=tenant_id, name=tenant["name"], vertical_type=tenant["vertical_type"], enabled_modules=tenant.get("enabled_modules") or {}, role="PLATFORM_OWNER"), True)
    memberships = execute_query(client.table("tenant_memberships").select("role,is_active").eq("tenant_id", str(tenant_id)).eq("user_id", str(user.sub)).eq("is_active", True).limit(1), operation="resolve_member_actor")
    if not memberships or memberships[0]["role"] not in {"TENANT_ADMIN", "MANAGER"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    role = memberships[0]["role"]
    if role == "TENANT_ADMIN" and user.aal != "aal2":
        raise HTTPException(status_code=403, detail="MFA required")
    tenants = execute_query(client.table("tenants").select("id,name,vertical_type,enabled_modules,is_active").eq("id", str(tenant_id)).eq("is_active", True).limit(1), operation="resolve_member_tenant")
    if not tenants:
        raise HTTPException(status_code=403, detail="Tenant access denied")
    tenant = tenants[0]
    return MemberActor(TenantContext(tenant_id=tenant_id, name=tenant["name"], vertical_type=tenant["vertical_type"], enabled_modules=tenant.get("enabled_modules") or {}, role=role), False)


def _can_manage_admins(member_actor: MemberActor) -> bool:
    """Only another tenant administrator (with MFA, enforced by get_member_actor) or a platform owner may act on an administrator."""
    return member_actor.is_platform_owner or member_actor.context.role == "TENANT_ADMIN"


def _ensure_another_active_admin(admin: Client, tenant_key: str, user_key: str) -> None:
    active_admins = execute_query(admin.table("tenant_memberships").select("user_id").eq("tenant_id", tenant_key).eq("role", "TENANT_ADMIN").eq("is_active", True), operation="count_active_tenant_admins")
    if not any(str(row["user_id"]) != user_key for row in active_admins):
        raise HTTPException(status_code=409, detail="O estabelecimento precisa manter ao menos um administrador ativo. Crie ou ative outro administrador antes de alterar este.")


def _auth_user_id(response: Any) -> UUID:
    user = getattr(response, "user", None)
    if user is None:
        data = getattr(response, "data", None)
        user = getattr(data, "user", None) or data
    raw = getattr(user, "id", None) or (user.get("id") if isinstance(user, dict) else None)
    if raw is None:
        raise ValueError("Authentication provider returned no user id")
    return UUID(str(raw))


def _is_platform_user(admin: Client, user_id: UUID) -> bool:
    return bool(execute_query(admin.table("platform_users").select("user_id").eq("user_id", str(user_id)).eq("is_active", True).limit(1), operation="check_platform_member"))


def _guard_protected_target(admin: Client, tenant_id: UUID, target_id: UUID, *, reset: bool = False, allow_tenant_admin: bool = False) -> dict[str, Any]:
    rows = execute_query(admin.table("tenant_memberships").select("id,tenant_id,user_id,role,is_active").eq("tenant_id", str(tenant_id)).eq("user_id", str(target_id)).limit(1), operation="resolve_member_security")
    if not rows:
        elsewhere = execute_query(admin.table("tenant_memberships").select("tenant_id").eq("user_id", str(target_id)).eq("is_active", True), operation="check_foreign_member_scope")
        if elsewhere:
            raise HTTPException(status_code=403, detail="Member belongs to a different tenant")
        raise HTTPException(status_code=404, detail="Member not found")
    if (rows[0]["role"] == "TENANT_ADMIN" and not allow_tenant_admin) or _is_platform_user(admin, target_id):
        raise HTTPException(status_code=403, detail="This account is protected from tenant staff management")
    if reset:
        other = execute_query(admin.table("tenant_memberships").select("tenant_id").eq("user_id", str(target_id)).eq("is_active", True), operation="check_member_tenant_scope")
        if any(str(row["tenant_id"]) != str(tenant_id) for row in other):
            raise HTTPException(status_code=403, detail="Password reset is limited to accounts belonging only to this tenant")
    return rows[0]


@router.get("")
def list_members(
    tenant_id: UUID,
    member_actor: MemberActor = Depends(get_member_actor),
    client: Client = Depends(get_authenticated_supabase),
    admin: Client = Depends(get_service_supabase_client),
) -> list[dict[str, Any]]:
    context = member_actor.context
    sees_admins = _can_manage_admins(member_actor)
    # RLS hides administrator rows from tenant staff; the explicit tenant_id filter keeps this tenant-scoped.
    database = admin if sees_admins else client
    rows = execute_query(database.table("tenant_memberships").select("tenant_id,user_id,role,is_active,created_at").eq("tenant_id", str(context.tenant_id)).order("created_at"), operation="list_tenant_members")
    result = []
    for member in rows:
        if not member_actor.is_platform_owner and ((member["role"] == "TENANT_ADMIN" and not sees_admins) or _is_platform_user(admin, UUID(str(member["user_id"])))):
            continue
        try:
            response = admin.auth.admin.get_user_by_id(str(member["user_id"]))
            auth_user = getattr(response, "user", None) or getattr(getattr(response, "data", None), "user", None)
            email = getattr(auth_user, "email", None)
        except Exception:
            email = None
        result.append({**member, "email": email})
    return result


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_member(
    tenant_id: UUID,
    payload: TenantMemberCreate,
    member_actor: MemberActor = Depends(get_member_actor),
    actor: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
    admin: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    context = member_actor.context
    if payload.role == "DRIVER" and context.enabled_modules.get("pickup_delivery") is not True:
        raise HTTPException(status_code=422, detail="Pickup module is not enabled for this tenant")
    if payload.role == "TENANT_ADMIN" and not member_actor.is_platform_owner:
        raise HTTPException(status_code=403, detail="Only a platform owner may assign tenant administrator role")
    email = f"{payload.username}@iadeveloper.cloud"
    created_id: UUID | None = None
    membership_id: UUID | None = None
    try:
        response = await asyncio.to_thread(admin.auth.admin.create_user, {"email": email, "password": payload.password, "email_confirm": True})
        created_id = _auth_user_id(response)
        database = admin if member_actor.is_platform_owner else client
        membership = execute_query(database.table("tenant_memberships").insert({"tenant_id": str(tenant_id), "user_id": str(created_id), "role": payload.role, "is_active": True}).select("id,tenant_id,user_id,role,is_active,created_at"), operation="create_tenant_member")
        if not membership:
            raise RuntimeError("Membership insert returned no record")
        membership_id = UUID(str(membership[0]["id"]))
        if payload.role == "PROFESSIONAL":
            client.table("professionals").insert({"tenant_id": str(tenant_id), "user_id": str(created_id), "display_name": payload.display_name, "is_active": True}).execute()
    except Exception as exc:
        if created_id:
            try:
                await asyncio.to_thread(admin.auth.admin.delete_user, str(created_id))
            except Exception:
                pass
        code = getattr(exc, "code", None)
        if code == "23505" or "already been registered" in str(exc).lower() or code == "email_exists":
            raise HTTPException(status_code=409, detail=f"Esse usuário já existe. Tente {payload.username}.{context.tenant_id.hex[:6]}@iadeveloper.cloud.") from None
        raise HTTPException(status_code=503, detail="Não foi possível criar o usuário da equipe") from None
    await record_audit_log(tenant_id=tenant_id, actor_user_id=actor.sub, action="tenant_member.create", resource_type="tenant_membership", resource_id=membership_id, metadata={"role": payload.role})
    return {**membership[0], "email": email}


@router.patch("/{member_user_id}")
async def update_member(
    tenant_id: UUID,
    member_user_id: UUID,
    payload: TenantMemberUpdate,
    member_actor: MemberActor = Depends(get_member_actor),
    actor: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
    admin: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    context = member_actor.context
    if member_user_id == actor.sub:
        raise HTTPException(status_code=403, detail="Você não pode alterar a própria conta.")
    current = _guard_protected_target(admin, tenant_id, member_user_id, allow_tenant_admin=_can_manage_admins(member_actor))
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("role") == "TENANT_ADMIN" and not member_actor.is_platform_owner:
        raise HTTPException(status_code=403, detail="Tenant administrators cannot be assigned through tenant staff management")
    target_is_admin = current["role"] == "TENANT_ADMIN"
    if target_is_admin and not member_actor.is_platform_owner and "role" in changes:
        raise HTTPException(status_code=403, detail="O papel de um administrador só pode ser alterado pelo dono da plataforma.")
    if target_is_admin and current["is_active"] and (changes.get("is_active") is False or ("role" in changes and changes["role"] != "TENANT_ADMIN")):
        _ensure_another_active_admin(admin, str(tenant_id), str(member_user_id))
    if changes.get("role") == "DRIVER" and context.enabled_modules.get("pickup_delivery") is not True:
        raise HTTPException(status_code=422, detail="Pickup module is not enabled for this tenant")
    database = admin if (member_actor.is_platform_owner or target_is_admin) else client
    rows = execute_query(database.table("tenant_memberships").update(changes).eq("tenant_id", str(tenant_id)).eq("user_id", str(member_user_id)).select("id,tenant_id,user_id,role,is_active,created_at"), operation="update_tenant_member")
    if not rows:
        raise HTTPException(status_code=404, detail="Member not found")
    await record_audit_log(tenant_id=tenant_id, actor_user_id=actor.sub, action="tenant_member.update", resource_type="tenant_membership", resource_id=UUID(str(rows[0]["id"])), metadata={"changed_fields": sorted(changes), "previous_role": current["role"], "role": rows[0]["role"], "is_active": rows[0]["is_active"]})
    return rows[0]


@router.post("/{member_user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_member_password(
    tenant_id: UUID,
    member_user_id: UUID,
    payload: MemberPasswordReset,
    member_actor: MemberActor = Depends(get_member_actor),
    actor: AuthenticatedUser = Depends(get_current_user),
    admin: Client = Depends(get_service_supabase_client),
) -> None:
    context = member_actor.context
    _guard_protected_target(admin, tenant_id, member_user_id, reset=True, allow_tenant_admin=member_actor.is_platform_owner)
    try:
        await asyncio.to_thread(admin.auth.admin.update_user_by_id, str(member_user_id), {"password": payload.password})
    except Exception:
        raise HTTPException(status_code=503, detail="Não foi possível redefinir a senha") from None
    await record_audit_log(tenant_id=tenant_id, actor_user_id=actor.sub, action="MEMBER_PASSWORD_RESET", resource_type="tenant_membership", resource_id=member_user_id, metadata={"member_tenant_id": str(context.tenant_id)})


@router.delete("/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_member(
    tenant_id: UUID,
    member_user_id: UUID,
    member_actor: MemberActor = Depends(get_member_actor),
    actor: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
    admin: Client = Depends(get_service_supabase_client),
) -> None:
    """Remove a staff member from this tenant.

    The login account is removed too, but only when it belongs to no other tenant.
    Tenant administrators can be removed by another tenant administrator or a platform owner, never by a manager, never oneself, and never the last active one.
    Platform users stay protected, as for other member operations.
    """
    if member_user_id == actor.sub:
        raise HTTPException(status_code=403, detail="Você não pode excluir a própria conta.")
    context = member_actor.context
    target = _guard_protected_target(admin, tenant_id, member_user_id, allow_tenant_admin=_can_manage_admins(member_actor))
    # Tenant staff act with their own JWT so RLS stays a second barrier; the service client is used only for
    # administrator targets (hidden from RLS by design) and platform owners, after the guards above.
    database = admin if (member_actor.is_platform_owner or target["role"] == "TENANT_ADMIN") else client
    tenant_key, user_key = str(context.tenant_id), str(member_user_id)

    if target["role"] == "TENANT_ADMIN" and target["is_active"]:
        _ensure_another_active_admin(admin, tenant_key, user_key)

    professionals = execute_query(database.table("professionals").select("id").eq("tenant_id", tenant_key).eq("user_id", user_key), operation="resolve_member_professional")
    if professionals:
        upcoming = execute_query(
            database.table("appointments").select("id").eq("tenant_id", tenant_key)
            .in_("professional_id", [row["id"] for row in professionals])
            .in_("status", list(BLOCKING_STATUSES))
            .gte("ends_at", datetime.now(UTC).isoformat())
            .limit(1),
            operation="check_member_upcoming_appointments",
        )
        if upcoming:
            raise HTTPException(status_code=409, detail="Este profissional tem agendamentos futuros. Cancele ou remaneje esses agendamentos antes de excluir.")
    pickups = execute_query(database.table("pickup_deliveries").select("id,status").eq("tenant_id", tenant_key).eq("driver_user_id", user_key), operation="check_member_open_pickups")
    if any(row["status"] not in {"DELIVERED", "CANCELED"} for row in pickups):
        raise HTTPException(status_code=409, detail="Este motorista tem entregas em andamento. Conclua ou reatribua essas entregas antes de excluir.")

    other_memberships = execute_query(admin.table("tenant_memberships").select("tenant_id").eq("user_id", user_key), operation="check_member_other_tenants")
    remove_auth_account = all(str(row["tenant_id"]) == tenant_key for row in other_memberships)
    email: str | None = None
    try:
        response = await asyncio.to_thread(admin.auth.admin.get_user_by_id, user_key)
        auth_user = getattr(response, "user", None) or getattr(getattr(response, "data", None), "user", None)
        email = getattr(auth_user, "email", None)
    except Exception:
        email = None

    if professionals:
        # Past appointments keep their professional reference; the record just stops being bookable.
        execute_query(database.table("professionals").update({"is_active": False, "user_id": None}).eq("tenant_id", tenant_key).eq("user_id", user_key), operation="retire_member_professional")
    execute_query(database.table("tenant_memberships").delete().eq("tenant_id", tenant_key).eq("user_id", user_key), operation="delete_tenant_member")
    # RLS can turn a denied delete into a silent no-op, so confirm the membership is really gone.
    if execute_query(admin.table("tenant_memberships").select("id").eq("tenant_id", tenant_key).eq("user_id", user_key).limit(1), operation="verify_tenant_member_deleted"):
        raise HTTPException(status_code=403, detail="Não foi possível excluir este funcionário.")
    await record_audit_log(
        tenant_id=tenant_id,
        actor_user_id=actor.sub,
        action="tenant_member.delete",
        resource_type="tenant_membership",
        resource_id=UUID(str(target["id"])),
        metadata={"member_user_id": user_key, "email": email, "role": target["role"], "auth_account_removed": remove_auth_account},
    )
    if remove_auth_account:
        try:
            await asyncio.to_thread(admin.auth.admin.delete_user, user_key)
        except Exception as exc:
            # Access is already gone with the membership; never surface provider details.
            logger.warning("member_auth_account_removal_failed error_type=%s", type(exc).__name__)
