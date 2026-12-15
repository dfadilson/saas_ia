"""Tenant-local staff invitations and membership management."""
import asyncio
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import TenantMemberInvite, TenantMemberUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, require_roles, require_tenant_admin_mfa

router = APIRouter(prefix="/tenants/{tenant_id}/members", tags=["tenant-members"])


def _user_from_auth_response(response: Any) -> Any:
    user = getattr(response, "user", None)
    if user is None:
        data = getattr(response, "data", None)
        user = getattr(data, "user", None) or data
    if user is None or getattr(user, "id", None) is None:
        raise ValueError("Auth provider did not return invited user")
    return user


def _get_email(service_client: Client, user_id: str) -> str | None:
    try:
        response = service_client.auth.admin.get_user_by_id(user_id)
        user = getattr(response, "user", None)
        if user is None:
            data = getattr(response, "data", None)
            user = getattr(data, "user", None) or data
        return getattr(user, "email", None)
    except Exception:
        return None


def _ensure_professional(client: Client, context: TenantContext, user_id: str, display_name: str) -> None:
    existing = execute_query(
        client.table("professionals").select("id,is_active")
        .eq("tenant_id", str(context.tenant_id)).eq("user_id", user_id).limit(1),
        operation="resolve_member_professional",
    )
    if existing:
        execute_query(
            client.table("professionals").update({"is_active": True})
            .eq("tenant_id", str(context.tenant_id)).eq("id", existing[0]["id"]),
            operation="reactivate_member_professional",
        )
    else:
        execute_query(
            client.table("professionals").insert({
                "tenant_id": str(context.tenant_id),
                "user_id": user_id,
                "display_name": display_name[:160],
                "is_active": True,
            }),
            operation="create_member_professional",
        )


def _set_professional_active(client: Client, tenant_id: UUID, user_id: str, active: bool) -> None:
    execute_query(
        client.table("professionals").update({"is_active": active})
        .eq("tenant_id", str(tenant_id)).eq("user_id", user_id),
        operation="set_member_professional_status",
    )


@router.get("")
def list_members(
    tenant_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    client: Client = Depends(get_authenticated_supabase),
    service_client: Client = Depends(get_service_supabase_client),
) -> list[dict[str, Any]]:
    memberships = execute_query(
        client.table("tenant_memberships").select("tenant_id,user_id,role,is_active,created_at")
        .eq("tenant_id", str(context.tenant_id)).order("created_at"),
        operation="list_tenant_members",
    )
    result: list[dict[str, Any]] = []
    for member in memberships:
        user_id = str(member["user_id"])
        professional = execute_query(
            client.table("professionals").select("id,display_name,is_active")
            .eq("tenant_id", str(context.tenant_id)).eq("user_id", user_id).limit(1),
            operation="list_member_professional",
        )
        result.append({
            **member,
            "email": _get_email(service_client, user_id),
            "professional": professional[0] if professional else None,
        })
    return result


@router.post("", status_code=status.HTTP_201_CREATED)
async def invite_member(
    tenant_id: UUID,
    payload: TenantMemberInvite,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
    service_client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    if payload.role == "DRIVER" and context.enabled_modules.get("pickup_delivery") is not True:
        raise HTTPException(status_code=422, detail="Pickup module is not enabled for this tenant")

    invited_user = None
    membership_id: UUID | None = None
    try:
        invite_response = await asyncio.to_thread(service_client.auth.admin.invite_user_by_email, payload.email)
        invited_user = _user_from_auth_response(invite_response)
        invited_id = UUID(str(invited_user.id))
        membership = execute_query(
            client.table("tenant_memberships").insert({
                "tenant_id": str(context.tenant_id), "user_id": str(invited_id), "role": payload.role, "is_active": True,
            }).select("id,tenant_id,user_id,role,is_active,created_at"),
            operation="invite_tenant_member",
        )[0]
        membership_id = UUID(str(membership["id"]))
        professional = None
        if payload.role == "PROFESSIONAL":
            _ensure_professional(client, context, str(invited_id), payload.email.split("@", 1)[0])
            rows = execute_query(
                client.table("professionals").select("id,display_name,is_active")
                .eq("tenant_id", str(context.tenant_id)).eq("user_id", str(invited_id)).limit(1),
                operation="read_invited_professional",
            )
            professional = rows[0] if rows else None
    except HTTPException:
        raise
    except Exception as exc:
        if invited_user is not None:
            invited_id = str(invited_user.id)
            try:
                if membership_id is not None:
                    await asyncio.to_thread(
                        lambda: client.table("tenant_memberships").delete()
                        .eq("tenant_id", str(context.tenant_id)).eq("id", str(membership_id)).execute()
                    )
                await asyncio.to_thread(service_client.auth.admin.delete_user, invited_id)
            except Exception:
                pass
        code = getattr(exc, "code", None)
        if code == "23505":
            raise HTTPException(status_code=409, detail="User is already a member of this tenant") from None
        raise HTTPException(status_code=409, detail="The invitation could not be completed") from None

    await record_audit_log(
        tenant_id=context.tenant_id, actor_user_id=user.sub, action="tenant_member.invite",
        resource_type="tenant_membership", resource_id=membership_id,
        metadata={"role": payload.role},
    )
    return {**membership, "email": payload.email, "professional": professional}


@router.patch("/{member_user_id}")
async def update_member(
    tenant_id: UUID,
    member_user_id: UUID,
    payload: TenantMemberUpdate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
    service_client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    current_rows = execute_query(
        client.table("tenant_memberships").select("id,user_id,role,is_active")
        .eq("tenant_id", str(context.tenant_id)).eq("user_id", str(member_user_id)).limit(1),
        operation="resolve_tenant_member",
    )
    if not current_rows:
        raise HTTPException(status_code=404, detail="Member not found")
    current = current_rows[0]
    changes = payload.model_dump(exclude_unset=True)
    next_role = changes.get("role", current["role"])
    next_active = changes.get("is_active", current["is_active"])
    if next_role == "DRIVER" and context.enabled_modules.get("pickup_delivery") is not True:
        raise HTTPException(status_code=422, detail="Pickup module is not enabled for this tenant")

    if current["role"] == "TENANT_ADMIN" and current["is_active"] and (next_role != "TENANT_ADMIN" or next_active is False):
        active_admins = execute_query(
            client.table("tenant_memberships").select("user_id")
            .eq("tenant_id", str(context.tenant_id)).eq("role", "TENANT_ADMIN").eq("is_active", True),
            operation="count_active_tenant_admins",
        )
        if len(active_admins) <= 1:
            raise HTTPException(status_code=409, detail="The last active tenant administrator cannot be removed")

    result = execute_query(
        client.table("tenant_memberships").update(changes)
        .eq("tenant_id", str(context.tenant_id)).eq("user_id", str(member_user_id))
        .select("id,tenant_id,user_id,role,is_active,created_at"),
        operation="update_tenant_member",
    )
    if not result:
        raise HTTPException(status_code=404, detail="Member not found")

    if current["role"] == "PROFESSIONAL" and (next_role != "PROFESSIONAL" or next_active is False):
        _set_professional_active(client, context.tenant_id, str(member_user_id), False)
    elif next_role == "PROFESSIONAL" and next_active is True:
        _ensure_professional(client, context, str(member_user_id), _get_email(service_client, str(member_user_id)) or "Profissional")

    await record_audit_log(
        tenant_id=context.tenant_id, actor_user_id=user.sub, action="tenant_member.update",
        resource_type="tenant_membership", resource_id=UUID(str(result[0]["id"])),
        metadata={"changed_fields": sorted(changes)},
    )
    return {**result[0], "email": _get_email(service_client, str(member_user_id))}
