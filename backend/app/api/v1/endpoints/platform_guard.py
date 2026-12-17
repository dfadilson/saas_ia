"""Platform-owner view and controls for the WhatsApp number protection (Bloco U)."""
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, create_model, model_validator
from supabase import Client

from app.api.v1.schemas import StrictModel
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.security.auth import AuthenticatedUser, require_mfa_aal2, require_platform_roles
from app.services import whatsapp_guard as guard

router = APIRouter(prefix="/platform/whatsapp-guard", tags=["platform-admin"])

# One optional integer per limit, bounded by the same ranges the database enforces.
_LimitsBase = create_model(
    "WhatsAppGuardLimitsBase",
    __base__=StrictModel,
    **{name: (int | None, Field(default=None, ge=low, le=high)) for name, (low, high, _default) in guard.LIMIT_FIELDS.items()},
)


class GuardLimitsUpdate(_LimitsBase):  # type: ignore[valid-type,misc]
    @model_validator(mode="after")
    def validate_gap_order(self) -> "GuardLimitsUpdate":
        low, high = getattr(self, "min_gap_ms"), getattr(self, "max_gap_ms")
        if low is not None and high is not None and low > high:
            raise ValueError("min_gap_ms must not exceed max_gap_ms")
        return self


def _limit_values(row: dict[str, Any] | None) -> dict[str, int]:
    return {name: int(row[name]) for name in guard.LIMIT_FIELDS if row and row.get(name) is not None}


def build_overview(tenants: list[dict[str, Any]], settings_rows: list[dict[str, Any]], channels: list[dict[str, Any]], outbound_24h: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure summary for the admin screen: platform defaults, per-tenant overrides, connection health and 24h volume."""
    global_row = next((row for row in settings_rows if row.get("tenant_id") is None), None)
    by_tenant = {str(row["tenant_id"]): row for row in settings_rows if row.get("tenant_id") is not None}
    channel_by_tenant = {str(row["tenant_id"]): row for row in channels}
    sent: dict[str, int] = {}
    for row in outbound_24h:
        key = str(row.get("tenant_id"))
        sent[key] = sent.get(key, 0) + 1
    items = []
    for tenant in tenants:
        tid = str(tenant["id"])
        channel = channel_by_tenant.get(tid)
        items.append({
            "tenant_id": tid,
            "name": tenant.get("name"),
            "overrides": _limit_values(by_tenant.get(tid)),
            "sent_24h": sent.get(tid, 0),
            "channel": None if channel is None else {
                "connection_status": channel.get("connection_status"),
                "is_active": bool(channel.get("is_active")),
                "send_paused": bool(channel.get("send_paused")),
                "send_paused_reason": channel.get("send_paused_reason"),
                "send_paused_at": channel.get("send_paused_at"),
                "last_disconnect_at": channel.get("last_disconnect_at"),
                "last_disconnect_reason": channel.get("last_disconnect_reason"),
                "consecutive_send_failures": int(channel.get("consecutive_send_failures") or 0),
                "connected_since": channel.get("connected_since"),
            },
        })
    # Tenants that need attention first: paused, then disconnected, then by name.
    items.sort(key=lambda item: (not (item["channel"] or {}).get("send_paused", False), (item["channel"] or {}).get("connection_status") == "CONNECTED", str(item["name"] or "")))
    effective_defaults = guard.resolve_limits(global_row, None)
    return {
        "defaults": {name: getattr(effective_defaults, name) for name in guard.LIMIT_FIELDS},
        "ranges": {name: {"min": low, "max": high, "default": default} for name, (low, high, default) in guard.LIMIT_FIELDS.items()},
        "tenants": items,
    }


@router.get("")
def whatsapp_guard_overview(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    tenants = execute_query(client.table("tenants").select("id,name").limit(2000), operation="guard_overview_tenants")
    settings_rows = execute_query(client.table(guard.SETTINGS_TABLE).select("*").limit(2000), operation="guard_overview_settings")
    channels = execute_query(
        client.table("whatsapp_channels").select("tenant_id,is_active,connection_status,send_paused,send_paused_reason,send_paused_at,last_disconnect_at,last_disconnect_reason,consecutive_send_failures,connected_since").eq("provider", "EVOLUTION_API").limit(2000),
        operation="guard_overview_channels",
    )
    outbound = execute_query(client.table("messages").select("tenant_id").eq("direction", "OUTBOUND").gte("created_at", since).limit(20000), operation="guard_overview_outbound")
    return build_overview(tenants, settings_rows, channels, outbound)


@router.put("/defaults")
async def update_guard_defaults(
    payload: GuardLimitsUpdate,
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    """Platform defaults. Omitted fields keep their current value (a default can never be empty)."""
    changes = {name: value for name, value in payload.model_dump().items() if value is not None}
    if not changes:
        raise HTTPException(422, "At least one limit must be provided")
    existing = execute_query(client.table(guard.SETTINGS_TABLE).select("*").is_("tenant_id", "null").limit(1), operation="guard_defaults_read")
    row = {**changes, "updated_at": datetime.now(UTC).isoformat(), "updated_by": str(user.sub)}
    merged = {**(existing[0] if existing else {}), **row}
    if merged.get("min_gap_ms") is not None and merged.get("max_gap_ms") is not None and merged["min_gap_ms"] > merged["max_gap_ms"]:
        raise HTTPException(422, "min_gap_ms must not exceed max_gap_ms")
    if existing:
        execute_query(client.table(guard.SETTINGS_TABLE).update(row).eq("id", existing[0]["id"]), operation="guard_defaults_update")
    else:
        execute_query(client.table(guard.SETTINGS_TABLE).insert({"tenant_id": None, **row}), operation="guard_defaults_insert")
    guard.invalidate_limits_cache()
    await record_audit_log(tenant_id=None, actor_user_id=user.sub, action="platform_whatsapp_guard.defaults_update", resource_type="whatsapp_guard_settings", resource_id=None, metadata={"changed": sorted(changes)})
    return {"status": "updated", "changed": sorted(changes)}


@router.put("/tenants/{tenant_id}")
async def update_tenant_guard_limits(
    tenant_id: UUID,
    payload: GuardLimitsUpdate,
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    """Per-tenant override. The body replaces the whole override: any omitted or null field goes back to the platform default."""
    tid = str(tenant_id)
    if not execute_query(client.table("tenants").select("id").eq("id", tid).limit(1), operation="guard_tenant_exists"):
        raise HTTPException(404, "Tenant not found")
    values = {name: value for name, value in payload.model_dump().items() if value is not None}
    existing = execute_query(client.table(guard.SETTINGS_TABLE).select("id").eq("tenant_id", tid).limit(1), operation="guard_tenant_read")
    if not values:
        if existing:
            execute_query(client.table(guard.SETTINGS_TABLE).delete().eq("tenant_id", tid), operation="guard_tenant_clear")
    else:
        row = {**{name: None for name in guard.LIMIT_FIELDS}, **values, "updated_at": datetime.now(UTC).isoformat(), "updated_by": str(user.sub)}
        if existing:
            execute_query(client.table(guard.SETTINGS_TABLE).update(row).eq("tenant_id", tid), operation="guard_tenant_update")
        else:
            execute_query(client.table(guard.SETTINGS_TABLE).insert({"tenant_id": tid, **row}), operation="guard_tenant_insert")
    guard.invalidate_limits_cache()
    await record_audit_log(tenant_id=tenant_id, actor_user_id=user.sub, action="platform_whatsapp_guard.tenant_update", resource_type="whatsapp_guard_settings", resource_id=tenant_id, metadata={"overrides": sorted(values)})
    return {"status": "updated", "overrides": sorted(values)}


@router.post("/tenants/{tenant_id}/resume")
async def resume_tenant_sending(
    tenant_id: UUID,
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
) -> dict[str, str]:
    """Lift the send pause after the owner checked the number. Filtered by tenant_id."""
    rows = execute_query(
        client.table("whatsapp_channels").update({"send_paused": False, "send_paused_at": None, "send_paused_reason": None, "consecutive_send_failures": 0}).eq("tenant_id", str(tenant_id)).eq("provider", "EVOLUTION_API").select("id"),
        operation="guard_resume_sending",
    )
    if not rows:
        raise HTTPException(404, "WhatsApp channel not found")
    await record_audit_log(tenant_id=tenant_id, actor_user_id=user.sub, action="platform_whatsapp_guard.resume", resource_type="whatsapp_channel", resource_id=rows[0]["id"])
    return {"status": "resumed"}
