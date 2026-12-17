"""Automatic WhatsApp notices to the customer when the team moves a visit forward.

Best effort by design: a failure to notify must never block the status change the team just made.
Every query is filtered by tenant_id; the customer's own conversation (same tenant) is the only destination.
"""
import asyncio
import logging
from typing import Any
from uuid import UUID

from app.core.database import execute_query

logger = logging.getLogger(__name__)

PICKUP_STARTED = "PICKUP_STARTED"
SERVICE_STARTED = "SERVICE_STARTED"
RETURNING = "RETURNING"

# Appointment / pickup status that triggers each notice.
APPOINTMENT_EVENTS = {"IN_PROGRESS": SERVICE_STARTED}
PICKUP_EVENTS = {"EN_ROUTE_PICKUP": PICKUP_STARTED, "EN_ROUTE_DELIVERY": RETURNING}


def notice_text(event: str, *, pet_name: str | None, pet_business: bool) -> str | None:
    subject = pet_name or "seu pet"
    if event == PICKUP_STARTED:
        return f"Estamos indo buscar {subject}! 🚗"
    if event == SERVICE_STARTED:
        return f"{subject.capitalize() if not pet_name else pet_name} já está recebendo nossos cuidados! 🛁" if pet_business else "Seu atendimento já começou! ✂️"
    if event == RETURNING:
        return f"UHUUL! {subject.capitalize() if not pet_name else pet_name} já está voltando para casa! 🎉"
    return None


async def notify_status_event(tenant_id: UUID, appointment_id: str, event: str) -> bool:
    """Entry point for endpoints: resolves the service client itself and never raises."""
    try:
        from app.core.supabase import get_service_supabase_client
        service = get_service_supabase_client()
    except Exception as exc:
        logger.warning("customer_notice_unavailable error_type=%s", type(exc).__name__)
        return False
    return await notify_customer(service, tenant_id, appointment_id, event)


async def notify_customer(service: Any, tenant_id: UUID, appointment_id: str, event: str, *, adapter: Any = None) -> bool:
    """Send the notice for `event` about an appointment; returns True when it was sent and stored."""
    try:
        return await asyncio.wait_for(_notify(service, tenant_id, appointment_id, event, adapter), timeout=12)
    except Exception as exc:
        logger.warning("customer_notice_failed event=%s error_type=%s", event, type(exc).__name__)
        return False


async def _notify(service: Any, tenant_id: UUID, appointment_id: str, event: str, adapter: Any) -> bool:
    tenant = str(tenant_id)
    appointments = await asyncio.to_thread(execute_query, service.table("appointments").select("id,customer_id,pet_id").eq("tenant_id", tenant).eq("id", appointment_id).limit(1), operation="notice_appointment")
    if not appointments or not appointments[0].get("customer_id"):
        return False
    appointment = appointments[0]
    tenants = await asyncio.to_thread(execute_query, service.table("tenants").select("vertical_type").eq("id", tenant).limit(1), operation="notice_tenant")
    pet_name = None
    if appointment.get("pet_id"):
        pets = await asyncio.to_thread(execute_query, service.table("pets").select("name").eq("tenant_id", tenant).eq("id", appointment["pet_id"]).limit(1), operation="notice_pet")
        pet_name = pets[0]["name"] if pets else None
    text = notice_text(event, pet_name=pet_name, pet_business=bool(tenants) and tenants[0].get("vertical_type") == "PETSHOP")
    if text is None:
        return False
    conversations = await asyncio.to_thread(execute_query, service.table("conversations").select("id,channel_id,remote_phone_e164").eq("tenant_id", tenant).eq("customer_id", appointment["customer_id"]).order("updated_at", desc=True).limit(1), operation="notice_conversation")
    if not conversations:
        return False
    channels = await asyncio.to_thread(execute_query, service.table("whatsapp_channels").select("id,instance_name").eq("tenant_id", tenant).eq("id", conversations[0]["channel_id"]).eq("is_active", True).limit(1), operation="notice_channel")
    if not channels:
        return False
    if adapter is None:
        from app.integrations.whatsapp.evolution import EvolutionAPIAdapter
        adapter = EvolutionAPIAdapter()
    from app.services.whatsapp_guard import guarded_send
    # Pacing, caps and the circuit breaker of the tenant's number (Bloco U); a refused notice is simply not sent.
    await guarded_send(
        service, adapter, tenant_id=tenant, channel_id=channels[0].get("id"), instance_name=channels[0]["instance_name"],
        phone=conversations[0]["remote_phone_e164"], text=text, kind="SYSTEM", conversation_id=conversations[0]["id"],
    )
    await asyncio.to_thread(execute_query, service.table("messages").insert({"tenant_id": tenant, "conversation_id": conversations[0]["id"], "direction": "OUTBOUND", "sender_type": "SYSTEM", "content": text}), operation="notice_store_message")
    return True
