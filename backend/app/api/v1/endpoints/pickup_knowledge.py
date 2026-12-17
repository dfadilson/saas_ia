from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from supabase import Client

from app.api.v1.schemas import KnowledgeApproval, KnowledgeEntryCreate, PickupUpdate
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.services.customer_notices import PICKUP_EVENTS, notify_status_event
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, require_module, require_roles, require_tenant_admin_mfa

router = APIRouter(prefix="/tenants/{tenant_id}")
PICKUP_STATUSES = {"SCHEDULED", "EN_ROUTE_PICKUP", "PICKED_UP", "AT_SHOP", "EN_ROUTE_DELIVERY", "DELIVERED", "CANCELED"}

# Status steps a driver may take, by leg: the round trip walks every step; a one-way leg skips the half the shop does not run.
_DRIVER_TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "BOTH": {"SCHEDULED": {"EN_ROUTE_PICKUP", "CANCELED"}, "EN_ROUTE_PICKUP": {"PICKED_UP"}, "PICKED_UP": {"AT_SHOP"}, "AT_SHOP": {"EN_ROUTE_DELIVERY"}, "EN_ROUTE_DELIVERY": {"DELIVERED"}},
    "PICKUP_ONLY": {"SCHEDULED": {"EN_ROUTE_PICKUP", "CANCELED"}, "EN_ROUTE_PICKUP": {"PICKED_UP"}, "PICKED_UP": {"AT_SHOP"}, "AT_SHOP": {"DELIVERED"}},
    "DELIVERY_ONLY": {"SCHEDULED": {"AT_SHOP", "CANCELED"}, "AT_SHOP": {"EN_ROUTE_DELIVERY"}, "EN_ROUTE_DELIVERY": {"DELIVERED"}},
}


def _scope_pickup_query(query: Any, role: str, user_id: UUID) -> Any:
    return query.eq("driver_user_id", str(user_id)) if role == "DRIVER" else query


@router.get("/pickup-deliveries", tags=["pickup"])
def list_pickups(
    tenant_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    context: TenantContext = Depends(require_module("pickup_delivery")),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    if context.role not in {"TENANT_ADMIN", "MANAGER", "RECEPTIONIST", "DRIVER"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    q = client.table("pickup_deliveries").select("id,tenant_id,appointment_id,driver_user_id,address_line,planned_pickup_at,planned_delivery_at,status,notes,created_at,leg,trip_group_id").eq("tenant_id", str(context.tenant_id))
    q = _scope_pickup_query(q, context.role, user.sub)
    if status_filter:
        if status_filter not in PICKUP_STATUSES:
            raise HTTPException(status_code=422, detail="Invalid pickup status")
        q = q.eq("status", status_filter)
    return execute_query(q.order("created_at"), operation="list_pickups")


@router.patch("/pickup-deliveries/{delivery_id}", tags=["pickup"])
async def update_pickup(
    tenant_id: UUID,
    delivery_id: UUID,
    payload: PickupUpdate,
    context: TenantContext = Depends(require_module("pickup_delivery")),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    if context.role not in {"TENANT_ADMIN", "MANAGER", "DRIVER"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    if context.role == "DRIVER":
        if payload.driver_user_id is not None:
            raise HTTPException(status_code=403, detail="Drivers cannot reassign deliveries")
        if payload.address_line is not None or payload.notes is not None:
            raise HTTPException(status_code=403, detail="Drivers may only update pickup status")
        if payload.status not in PICKUP_STATUSES:
            raise HTTPException(status_code=422, detail="Invalid pickup status")
        q = client.table("pickup_deliveries").select("id,driver_user_id,status,leg").eq("tenant_id", str(context.tenant_id)).eq("id", str(delivery_id)).eq("driver_user_id", str(user.sub)).limit(1)
        current = execute_query(q, operation="get_assigned_pickup")
        if not current:
            raise HTTPException(status_code=403, detail="Delivery is not assigned to this driver")
        allowed = _DRIVER_TRANSITIONS.get(str(current[0].get("leg") or "BOTH"), _DRIVER_TRANSITIONS["BOTH"])
        if payload.status not in allowed.get(current[0]["status"], set()):
            raise HTTPException(status_code=422, detail="Invalid delivery status transition")
    elif payload.status is not None and payload.status not in PICKUP_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid pickup status")
    update = payload.model_dump(exclude_unset=True, mode="json")
    if not update:
        raise HTTPException(status_code=422, detail="No update supplied")
    if payload.driver_user_id is not None:
        if context.role not in {"TENANT_ADMIN", "MANAGER"}:
            raise HTTPException(status_code=403, detail="Insufficient role")
        members = execute_query(client.table("tenant_memberships").select("user_id").eq("tenant_id", str(context.tenant_id)).eq("user_id", str(payload.driver_user_id)).eq("role", "DRIVER").eq("is_active", True).limit(1), operation="validate_driver_assignment")
        if not members:
            raise HTTPException(status_code=422, detail="Driver is not an active tenant member")
    previous = execute_query(client.table("pickup_deliveries").select("status").eq("tenant_id", str(context.tenant_id)).eq("id", str(delivery_id)).limit(1), operation="get_pickup_previous_status") if payload.status else []
    previous_status = previous[0]["status"] if previous else None
    rows = execute_query(client.table("pickup_deliveries").update(update).eq("tenant_id", str(context.tenant_id)).eq("id", str(delivery_id)).select("id,tenant_id,appointment_id,driver_user_id,address_line,planned_pickup_at,planned_delivery_at,status,notes,leg,trip_group_id"), operation="update_pickup")
    if not rows:
        raise HTTPException(status_code=404, detail="Delivery not found")
    # Pets of a shared trip travel together: the driver and the status step apply to the whole trip (a cancel stays with its pet).
    trip_group_id = rows[0].get("trip_group_id")
    shared_update = {key: value for key, value in update.items() if key in {"status", "driver_user_id"} and not (key == "status" and value == "CANCELED")}
    if trip_group_id and shared_update:
        peers = client.table("pickup_deliveries").update(shared_update).eq("tenant_id", str(context.tenant_id)).eq("trip_group_id", str(trip_group_id)).neq("id", str(delivery_id)).neq("status", "CANCELED").neq("status", "DELIVERED")
        if "status" in shared_update and previous_status:
            peers = peers.eq("status", previous_status)
        execute_query(peers, operation="update_pickup_trip_peers")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="pickup.update", resource_type="pickup_delivery", resource_id=delivery_id, metadata={"status": payload.status})
    # The customer hears about the trip only when the status really changed (no repeated messages on retries).
    event = PICKUP_EVENTS.get(payload.status or "")
    if event and previous_status is not None and previous_status != payload.status:
        await notify_status_event(context.tenant_id, str(rows[0]["appointment_id"]), event)
    return rows[0]


@router.delete("/pickup-deliveries/{delivery_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["pickup"])
async def delete_pickup(
    tenant_id: UUID,
    delivery_id: UUID,
    context: TenantContext = Depends(require_module("pickup_delivery")),
    _admin_mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> None:
    """Remove the leva e traz of an appointment; the appointment stays and is marked as without pickup."""
    if context.role not in {"TENANT_ADMIN", "MANAGER"}:
        raise HTTPException(status_code=403, detail="Insufficient role")
    rows = execute_query(client.table("pickup_deliveries").delete().eq("tenant_id", str(context.tenant_id)).eq("id", str(delivery_id)), operation="delete_pickup")
    if not rows:
        raise HTTPException(status_code=404, detail="Delivery not found")
    appointment_id = rows[0].get("appointment_id")
    if appointment_id:
        execute_query(client.table("appointments").update({"requires_pickup": False}).eq("tenant_id", str(context.tenant_id)).eq("id", str(appointment_id)), operation="clear_appointment_pickup_flag")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="pickup.delete", resource_type="pickup_delivery", resource_id=delivery_id)


@router.get("/knowledge-base", tags=["knowledge-base"])
def list_knowledge(
    tenant_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    if status_filter and status_filter not in {"DRAFT", "APPROVED", "ARCHIVED"}:
        raise HTTPException(status_code=422, detail="Invalid knowledge status")
    q = client.table("knowledge_base_entries").select("id,tenant_id,category,question_or_topic,answer_or_rule,status,approved_by,approved_at,created_at").eq("tenant_id", str(context.tenant_id))
    if status_filter:
        q = q.eq("status", status_filter)
    return execute_query(q.order("created_at", desc=True), operation="list_knowledge")


@router.post("/knowledge-base", status_code=status.HTTP_201_CREATED, tags=["knowledge-base"])
async def create_knowledge(
    tenant_id: UUID,
    payload: KnowledgeEntryCreate,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("knowledge_base_entries").insert({**payload.model_dump(), "tenant_id": str(context.tenant_id), "status": "DRAFT"}).select("id,tenant_id,category,question_or_topic,answer_or_rule,status,approved_by,approved_at"), operation="create_knowledge")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="knowledge.create", resource_type="knowledge_base_entry", resource_id=UUID(rows[0]["id"]))
    return rows[0]


@router.post("/knowledge-base/{entry_id}/approve", tags=["knowledge-base"])
async def approve_knowledge(
    tenant_id: UUID,
    entry_id: UUID,
    payload: KnowledgeApproval,
    context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER"})),
    _mfa: TenantContext = Depends(require_tenant_admin_mfa()),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    if payload.status != "APPROVED":
        raise HTTPException(status_code=422, detail="Only explicit approval is supported")
    rows = execute_query(client.table("knowledge_base_entries").update({"status": "APPROVED", "approved_by": str(user.sub), "approved_at": datetime.now(UTC).isoformat()}).eq("tenant_id", str(context.tenant_id)).eq("id", str(entry_id)).eq("status", "DRAFT").select("id,tenant_id,status,approved_by,approved_at"), operation="approve_knowledge")
    if not rows:
        raise HTTPException(status_code=404, detail="Draft knowledge entry not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="knowledge.approve", resource_type="knowledge_base_entry", resource_id=entry_id)
    return rows[0]
