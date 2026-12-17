"""Per-tenant WhatsApp connection through Evolution API (QR code pairing).

Isolation rules:
- the tenant always comes from the validated membership (``get_member_actor``), never from the body;
- the Evolution instance name is derived from the tenant id on the server (``zx-<tenant hex>``);
- every table access filters by ``tenant_id`` explicitly because the service client bypasses RLS;
- each channel gets its own random webhook secret; only its SHA-256 hash is stored.
"""
import asyncio
import hashlib
import logging
import re
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from supabase import Client

from app.api.v1.endpoints.members import MemberActor, get_member_actor
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.integrations.whatsapp.evolution import CONNECTION_STATE_TO_STATUS, EvolutionAPIAdapter, EvolutionError
from app.security.auth import AuthenticatedUser, get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tenants/{tenant_id}/whatsapp/channel", tags=["whatsapp-channel"])

_COLUMNS = "id,tenant_id,instance_name,is_active,connection_status,connection_updated_at,send_paused,send_paused_reason,last_disconnect_at,last_disconnect_reason"
_QR_PREFIX = "data:image/png;base64,"
_QR_RE = re.compile(r"^[A-Za-z0-9+/=]{20,200000}$")


def get_evolution_adapter() -> EvolutionAPIAdapter:
    return EvolutionAPIAdapter()


def instance_name_for(tenant_id: UUID) -> str:
    return f"zx-{tenant_id.hex}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _is_platform_managed(channel: dict[str, Any]) -> bool:
    return channel["instance_name"] == instance_name_for(UUID(str(channel["tenant_id"])))


def _public(channel: dict[str, Any] | None, *, provider_reachable: bool = True) -> dict[str, Any]:
    if channel is None:
        return {"configured": False, "status": "DISCONNECTED", "is_active": False, "updated_at": None, "provider_reachable": provider_reachable, "send_paused": False, "send_paused_reason": None, "last_disconnect_at": None, "last_disconnect_reason": None}
    return {
        "configured": True,
        "status": channel["connection_status"],
        "is_active": bool(channel["is_active"]),
        "updated_at": channel.get("connection_updated_at"),
        "provider_reachable": provider_reachable,
        # Bloco U: lets the portal warn the team when sending is paused (the tenant never edits these).
        "send_paused": bool(channel.get("send_paused")),
        "send_paused_reason": channel.get("send_paused_reason"),
        "last_disconnect_at": channel.get("last_disconnect_at"),
        "last_disconnect_reason": channel.get("last_disconnect_reason"),
    }


def _clean_qr(raw: str | None) -> str | None:
    """Accept only a base64 PNG payload so the browser never receives arbitrary provider content."""
    if not raw:
        return None
    payload = raw[len(_QR_PREFIX):] if raw.startswith(_QR_PREFIX) else raw
    return f"{_QR_PREFIX}{payload}" if _QR_RE.fullmatch(payload) else None


async def _load_channel(admin: Client, tenant_id: UUID) -> dict[str, Any] | None:
    rows = await asyncio.to_thread(
        execute_query,
        admin.table("whatsapp_channels").select(_COLUMNS).eq("tenant_id", str(tenant_id)).eq("provider", "EVOLUTION_API").limit(1),
        operation="load_whatsapp_channel",
    )
    return rows[0] if rows else None


async def _update_channel(admin: Client, channel: dict[str, Any], values: dict[str, Any], *, operation: str) -> dict[str, Any]:
    rows = await asyncio.to_thread(
        execute_query,
        admin.table("whatsapp_channels").update(values).eq("tenant_id", str(channel["tenant_id"])).eq("id", str(channel["id"])).select(_COLUMNS),
        operation=operation,
    )
    if not rows:
        raise HTTPException(status_code=404, detail="WhatsApp channel not found")
    return {**channel, **rows[0]}


async def _sync_status(admin: Client, channel: dict[str, Any], status: str) -> dict[str, Any]:
    if channel["connection_status"] == status:
        return channel
    values: dict[str, Any] = {"connection_status": status, "connection_updated_at": _now()}
    if status == "CONNECTED":
        values["connected_since"] = _now()  # restarts the new-number ramp-up of the guard (Bloco U)
    return await _update_channel(admin, channel, values, operation="sync_whatsapp_status")


async def _provision(admin: Client, adapter: EvolutionAPIAdapter, tenant_id: UUID, channel: dict[str, Any] | None, webhook_url: str) -> dict[str, Any]:
    """Create (or re-arm) this tenant's instance with a fresh per-channel secret."""
    secret = secrets.token_urlsafe(32)
    digest = hashlib.sha256(secret.encode()).hexdigest()
    name = instance_name_for(tenant_id)
    if channel is None:
        rows = await asyncio.to_thread(
            execute_query,
            admin.table("whatsapp_channels").insert({
                "tenant_id": str(tenant_id), "provider": "EVOLUTION_API", "instance_name": name,
                "webhook_secret_hash": digest, "is_active": False,
                "connection_status": "CONNECTING", "connection_updated_at": _now(),
            }).select(_COLUMNS),
            operation="create_whatsapp_channel",
        )
        channel = rows[0]
    else:
        channel = await _update_channel(admin, channel, {"webhook_secret_hash": digest}, operation="rotate_whatsapp_secret")
    url = f"{webhook_url}?secret={secret}"
    try:
        try:
            await adapter.create_instance(name, url)
        except EvolutionError as exc:
            if exc.status_code not in {403, 409}:
                raise
            # Instance already exists (earlier half-finished attempt): re-arm its webhook with the new secret.
            await adapter.set_webhook(name, url)
    except EvolutionError:
        raise HTTPException(status_code=502, detail="Não foi possível falar com o servidor de WhatsApp. Tente novamente.") from None
    return await _update_channel(admin, channel, {"is_active": True, "connection_status": "CONNECTING", "connection_updated_at": _now()}, operation="activate_whatsapp_channel")


@router.get("")
async def channel_status(
    tenant_id: UUID,
    actor: MemberActor = Depends(get_member_actor),
    admin: Client = Depends(get_service_supabase_client),
    adapter: EvolutionAPIAdapter = Depends(get_evolution_adapter),
) -> dict[str, Any]:
    channel = await _load_channel(admin, actor.context.tenant_id)
    if channel is None:
        return _public(None)
    reachable = True
    if channel["is_active"] and adapter.is_configured:
        try:
            state = await adapter.connection_state(channel["instance_name"])
            channel = await _sync_status(admin, channel, CONNECTION_STATE_TO_STATUS.get(state, "DISCONNECTED"))
        except EvolutionError:
            reachable = False  # keep the last known status
    return _public(channel, provider_reachable=reachable)


@router.post("/connect")
async def connect_channel(
    tenant_id: UUID,
    actor: MemberActor = Depends(get_member_actor),
    user: AuthenticatedUser = Depends(get_current_user),
    admin: Client = Depends(get_service_supabase_client),
    adapter: EvolutionAPIAdapter = Depends(get_evolution_adapter),
) -> dict[str, Any]:
    tenant = actor.context.tenant_id
    if not adapter.is_configured:
        raise HTTPException(status_code=503, detail="A conexão do WhatsApp ainda não está configurada neste ambiente.")
    channel = await _load_channel(admin, tenant)
    provisioned = False
    if channel is None or (not channel["is_active"] and _is_platform_managed(channel)):
        webhook_url = adapter.settings.EVOLUTION_WEBHOOK_URL
        if not webhook_url:
            raise HTTPException(status_code=503, detail="A conexão do WhatsApp ainda não está configurada neste ambiente.")
        channel = await _provision(admin, adapter, tenant, channel, webhook_url)
        provisioned = True
    elif not channel["is_active"]:
        raise HTTPException(status_code=409, detail="O canal de WhatsApp está desativado.")

    try:
        state = await adapter.connection_state(channel["instance_name"])
    except EvolutionError:
        state = "close"
    if state == "open":
        channel = await _sync_status(admin, channel, "CONNECTED")
        return {**_public(channel), "qr_code": None, "pairing_code": None}
    try:
        pairing = await adapter.connect_instance(channel["instance_name"])
    except EvolutionError:
        raise HTTPException(status_code=502, detail="Não foi possível gerar o QR Code agora. Tente novamente.") from None
    qr_code = _clean_qr(pairing.get("qr_code"))
    channel = await _sync_status(admin, channel, "CONNECTING")
    if provisioned:
        await record_audit_log(tenant_id=tenant, actor_user_id=user.sub, action="whatsapp.channel.provision", resource_type="whatsapp_channel", resource_id=channel["id"])
    return {**_public(channel), "qr_code": qr_code, "pairing_code": pairing.get("pairing_code")}


@router.post("/disconnect")
async def disconnect_channel(
    tenant_id: UUID,
    actor: MemberActor = Depends(get_member_actor),
    user: AuthenticatedUser = Depends(get_current_user),
    admin: Client = Depends(get_service_supabase_client),
    adapter: EvolutionAPIAdapter = Depends(get_evolution_adapter),
) -> dict[str, Any]:
    tenant = actor.context.tenant_id
    channel = await _load_channel(admin, tenant)
    if channel is None:
        raise HTTPException(status_code=404, detail="WhatsApp channel not found")
    if adapter.is_configured:
        try:
            await adapter.logout_instance(channel["instance_name"])
        except EvolutionError as exc:
            if exc.status_code not in {400, 404}:  # already logged out / unknown instance is fine
                raise HTTPException(status_code=502, detail="Não foi possível desconectar agora. Tente novamente.") from None
    channel = await _sync_status(admin, channel, "DISCONNECTED")
    await record_audit_log(tenant_id=tenant, actor_user_id=user.sub, action="whatsapp.channel.disconnect", resource_type="whatsapp_channel", resource_id=channel["id"])
    return _public(channel)
