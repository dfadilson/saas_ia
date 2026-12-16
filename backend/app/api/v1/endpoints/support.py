"""Support tickets: staff open them from the portal; the platform owner follows them in the global admin."""
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from supabase import Client

from app.api.v1.schemas import SupportTicketCreate, SupportTicketStatusUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, require_mfa_aal2, require_platform_roles, require_roles, require_tenant_admin_mfa

tenant_router = APIRouter(prefix="/tenants/{tenant_id}/support-tickets", tags=["support"])
platform_router = APIRouter(prefix="/platform/support-tickets", tags=["platform-admin"])
_FIELDS = "id,tenant_id,created_by_email,title,description,status,created_at,updated_at"


@tenant_router.get("")
def list_my_tickets(
    tenant_id: UUID,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"})),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    """Each person sees the tickets they opened in this establishment."""
    return execute_query(client.table("support_tickets").select(_FIELDS).eq("tenant_id", str(context.tenant_id)).eq("created_by", str(user.sub)).order("created_at", desc=True).limit(100), operation="list_my_support_tickets")


@tenant_router.post("", status_code=status.HTTP_201_CREATED)
async def create_ticket(
    tenant_id: UUID,
    payload: SupportTicketCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "PROFESSIONAL", "DRIVER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(
        client.table("support_tickets").insert({
            "tenant_id": str(context.tenant_id), "created_by": str(user.sub), "created_by_email": user.email,
            "title": payload.title.strip(), "description": payload.description.strip(),
        }).select(_FIELDS),
        operation="create_support_ticket",
    )
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="support_ticket.create", resource_type="support_ticket", resource_id=rows[0]["id"])
    return rows[0]


@platform_router.get("")
def list_all_tickets(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    tickets = execute_query(client.table("support_tickets").select(_FIELDS).order("created_at", desc=True).limit(500), operation="platform_list_support_tickets")
    ids = sorted({str(row["tenant_id"]) for row in tickets})
    names: dict[str, str] = {}
    if ids:
        tenants = execute_query(get_service_supabase_client().table("tenants").select("id,name").in_("id", ids), operation="platform_support_tenant_names")
        names = {str(row["id"]): row["name"] for row in tenants}
    return [{**row, "tenant_name": names.get(str(row["tenant_id"]), "—")} for row in tickets]


@platform_router.patch("/{ticket_id}")
async def update_ticket_status(
    ticket_id: UUID,
    payload: SupportTicketStatusUpdate,
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("support_tickets").update({"status": payload.status}).eq("id", str(ticket_id)).select(_FIELDS), operation="platform_update_support_ticket")
    if not rows:
        raise HTTPException(status_code=404, detail="Ticket not found")
    await record_audit_log(tenant_id=UUID(str(rows[0]["tenant_id"])), actor_user_id=user.sub, action="support_ticket.status_update", resource_type="support_ticket", resource_id=ticket_id, metadata={"status": payload.status})
    return rows[0]
