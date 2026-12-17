"""Win-back suggestions: customers/pets without a completed service for N days, with a ready-to-send WhatsApp text."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from supabase import Client

from app.api.v1.schemas import StrictModel
from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.integrations.whatsapp.evolution import EvolutionAPIAdapter
from app.services import whatsapp_guard as guard
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, require_roles

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tenants/{tenant_id}/reengagement", tags=["reengagement"])
_ROLES = {"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"}
_ACTIVE = {"PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS"}
_SENT_ACTION = "whatsapp.reengagement_send"
_COLD_CONTACT = "Este cliente ainda não conversou com a loja pelo WhatsApp. Para proteger o número contra bloqueio, entre em contato por ligação ou outro canal."


class ReengagementSend(StrictModel):
    customer_id: UUID
    text: str = Field(min_length=1, max_length=1000)


def _first_name(full_name: str) -> str:
    parts = (full_name or "").split()
    return parts[0] if parts else "tudo bem"


def suggested_message(*, pet_business: bool, customer_name: str, pet_name: str | None, days: int) -> str:
    """Friendly text the staff can send as is or edit."""
    first = _first_name(customer_name)
    if pet_business:
        subject = pet_name or "seu pet"
        return f"Olá, {first}! Vimos que {subject} não recebe um atendimento especial há mais de {days} dias. Temos horários livres, gostaria de agendar? 🐾"
    return f"Olá, {first}! Vimos que você não corta o cabelo ou faz a barba conosco há mais de {days} dias. Gostaria de marcar um horário? ✂️"


def build_candidates(
    *, pet_business: bool, days: int, now: datetime, completed: list[dict[str, Any]], upcoming: list[dict[str, Any]],
    customers: list[dict[str, Any]], pets: list[dict[str, Any]], contacted_customer_ids: set[str],
) -> list[dict[str, Any]]:
    """Pure rule: last COMPLETED service per pet (pet shop) or per customer (barbershop) older than `days`."""
    cutoff = now - timedelta(days=days)
    customer_by_id = {str(row["id"]): row for row in customers}
    pet_by_id = {str(row["id"]): row for row in pets}
    busy_customers = {str(row["customer_id"]) for row in upcoming}
    busy_pets = {str(row["pet_id"]) for row in upcoming if row.get("pet_id")}
    last: dict[str, tuple[datetime, str, str | None]] = {}
    for row in completed:
        when = datetime.fromisoformat(str(row["starts_at"]).replace("Z", "+00:00"))
        pet_id = str(row["pet_id"]) if row.get("pet_id") else None
        key = (pet_id or str(row["customer_id"])) if pet_business else str(row["customer_id"])
        if key not in last or when > last[key][0]:
            last[key] = (when, str(row["customer_id"]), pet_id)
    items: list[dict[str, Any]] = []
    for when, customer_id, pet_id in last.values():
        customer = customer_by_id.get(customer_id)
        if customer is None or not customer.get("phone_e164") or when > cutoff:
            continue
        if customer_id in contacted_customer_ids:
            continue
        if pet_business and pet_id and pet_id in busy_pets:
            continue
        if not pet_business and customer_id in busy_customers:
            continue
        pet = pet_by_id.get(pet_id) if pet_id else None
        pet_name = pet["name"] if pet else None
        items.append({
            "customer_id": customer_id, "customer_name": customer["full_name"], "phone_e164": customer["phone_e164"],
            "pet_id": pet_id, "pet_name": pet_name, "last_service_at": when.isoformat(),
            "days_since": (now - when).days,
            "suggested_message": suggested_message(pet_business=pet_business, customer_name=customer["full_name"], pet_name=pet_name, days=days),
        })
    return sorted(items, key=lambda item: item["last_service_at"])


@router.get("")
def list_reengagement(
    tenant_id: UUID,
    days: int = Query(default=30, ge=7, le=365),
    context: TenantContext = Depends(require_roles(_ROLES)),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    tid = str(context.tenant_id)
    now = datetime.now(timezone.utc)
    completed = execute_query(client.table("appointments").select("customer_id,pet_id,starts_at").eq("tenant_id", tid).eq("status", "COMPLETED").order("starts_at", desc=True).limit(5000), operation="reengagement_completed")
    upcoming = execute_query(client.table("appointments").select("customer_id,pet_id").eq("tenant_id", tid).in_("status", list(_ACTIVE)).gt("starts_at", now.isoformat()).limit(5000), operation="reengagement_upcoming")
    customers = execute_query(client.table("customers").select("id,full_name,phone_e164").eq("tenant_id", tid), operation="reengagement_customers")
    pets = execute_query(client.table("pets").select("id,name").eq("tenant_id", tid), operation="reengagement_pets")
    since = (now - timedelta(days=days)).isoformat()
    sent = execute_query(get_service_supabase_client().table("audit_logs").select("resource_id").eq("tenant_id", tid).eq("action", _SENT_ACTION).gte("created_at", since).limit(5000), operation="reengagement_recent_sends")
    return build_candidates(
        pet_business=context.vertical_type == "PETSHOP", days=days, now=now, completed=completed, upcoming=upcoming,
        customers=customers, pets=pets, contacted_customer_ids={str(row["resource_id"]) for row in sent},
    )


@router.post("/send", status_code=201)
async def send_reengagement(
    tenant_id: UUID,
    payload: ReengagementSend,
    context: TenantContext = Depends(require_roles(_ROLES)),
    user: AuthenticatedUser = Depends(get_current_user),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, str]:
    tid = str(context.tenant_id)
    text = payload.text.strip()
    if not text:
        raise HTTPException(422, "Message text is required")
    customers = execute_query(client.table("customers").select("id,phone_e164").eq("tenant_id", tid).eq("id", str(payload.customer_id)).limit(1), operation="reengagement_customer")
    if not customers:
        raise HTTPException(404, "Customer not found")
    phone = customers[0]["phone_e164"]
    channels = execute_query(client.table("whatsapp_channels").select("id,tenant_id,instance_name").eq("tenant_id", tid).eq("is_active", True).limit(1), operation="reengagement_channel")
    if not channels:
        raise HTTPException(409, "WhatsApp channel is unavailable")
    channel = channels[0]
    service = get_service_supabase_client()
    conversations = execute_query(service.table("conversations").select("id,tenant_id").eq("tenant_id", tid).eq("channel_id", channel["id"]).eq("remote_phone_e164", phone).limit(1), operation="reengagement_conversation")
    # Bloco U: only customers who already wrote to the shop. Cold contact is the strongest ban signal.
    if not conversations:
        raise HTTPException(409, _COLD_CONTACT)
    conversation = conversations[0]
    prior = execute_query(service.table("messages").select("id").eq("tenant_id", tid).eq("conversation_id", conversation["id"]).eq("direction", "INBOUND").limit(1), operation="reengagement_prior_contact")
    if not prior:
        raise HTTPException(409, _COLD_CONTACT)
    if guard.guard_enabled():
        try:
            await guard.reengagement_gate(service, tid, await guard.load_limits(service, tid), action=_SENT_ACTION)
        except guard.GuardBlocked as exc:
            raise HTTPException(429, exc.message) from None
    try:
        await guard.guarded_send(
            service if guard.guard_enabled() else None, EvolutionAPIAdapter(),
            tenant_id=tid, channel_id=channel["id"], instance_name=channel["instance_name"], phone=phone, text=text, kind="SYSTEM", conversation_id=conversation["id"],
        )
    except guard.GuardBlocked as exc:
        raise HTTPException(409, exc.message) from None
    except Exception as exc:
        logger.warning("reengagement_send_failed error_type=%s", type(exc).__name__)
        raise HTTPException(503, "Não foi possível enviar a mensagem: o WhatsApp está indisponível no momento. Tente novamente em instantes.") from None
    await asyncio.to_thread(execute_query, service.table("messages").insert({"tenant_id": tid, "conversation_id": conversation["id"], "direction": "OUTBOUND", "sender_type": "HUMAN_AGENT", "content": text}), operation="reengagement_store_message")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action=_SENT_ACTION, resource_type="customer", resource_id=payload.customer_id)
    return {"status": "sent"}
