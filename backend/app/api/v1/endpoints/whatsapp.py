import asyncio
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from supabase import Client

from app.core.audit import record_audit_log
from app.core.database import execute_query
from app.core.rate_limit import webhook_auth_failed, webhook_blocked
from app.core.supabase import get_service_supabase_client
from app.services.ai_agent import PetShopAIAgent
from app.services.ai_resume import should_auto_resume
from app.integrations.whatsapp.agent import process_customer_message
from app.integrations.whatsapp.base import InboundWhatsAppMessage
from app.integrations.whatsapp.evolution import CONNECTION_STATE_TO_STATUS, EvolutionAPIAdapter
from app.integrations.whatsapp.media import media_to_text
from app.services.ai_usage import record_ai_usage
from app.services import whatsapp_guard as guard
from app.security.auth import AuthenticatedUser, TenantContext, get_authenticated_supabase, get_current_user, require_roles

logger = logging.getLogger(__name__)
router = APIRouter(tags=["whatsapp"])
staff_router = APIRouter(prefix="/tenants/{tenant_id}/conversations", tags=["whatsapp"])
MAX_WEBHOOK_BYTES = 1_000_000


def _channel(client: Any, instance: str) -> list[dict[str, Any]]:
    return execute_query(client.table("whatsapp_channels").select("id,tenant_id,instance_name,webhook_secret_hash,is_active,connection_status,send_paused,send_paused_reason").eq("instance_name", instance).eq("provider", "EVOLUTION_API").eq("is_active", True).limit(1), operation="resolve_whatsapp_channel")


def _media_content(message: InboundWhatsAppMessage, described: str | None) -> tuple[str, str | None]:
    """Text stored (and given to the AI) for a voice note or photo, plus a fixed reply when it could not be read."""
    caption = message.text_content.strip()
    if message.media_type == "audio":
        if described:
            return f"🎤 Áudio do cliente (transcrição): {described}", None
        return "🎤 Áudio do cliente (não foi possível transcrever)", "Não consegui ouvir seu áudio 😕 Pode me mandar por escrito, por favor?"
    if described:
        return f"📷 Imagem do cliente (descrição automática): {described}" + (f"\nLegenda: {caption}" if caption else ""), None
    if caption:
        return f"📷 Imagem do cliente (não foi possível abrir)\nLegenda: {caption}", None
    return "📷 Imagem do cliente (não foi possível abrir)", "Recebi sua imagem, mas não consegui abri-la 😕 Pode me explicar por escrito o que precisa?"


async def _insert_message(client: Any, data: dict[str, Any]) -> bool:
    existing = execute_query(client.table("messages").select("id").eq("tenant_id", data["tenant_id"]).eq("conversation_id", data["conversation_id"]).eq("external_message_id", data["external_message_id"]).limit(1), operation="check_whatsapp_duplicate")
    if existing:
        return False
    try:
        execute_query(client.table("messages").insert(data).select("id"), operation="persist_whatsapp_message")
        return True
    except HTTPException as exc:
        if exc.status_code == 409:
            return False
        raise


_GUARD_KIND = {"AI_AGENT": "AI", "HUMAN_AGENT": "HUMAN"}


def _status_reason(data: Any) -> int | None:
    """Disconnect code Evolution/Baileys reports on a `close` state (401 = logged out, 403 = forbidden)."""
    if not isinstance(data, dict):
        return None
    for key in ("statusReason", "reason"):
        try:
            if data.get(key) is not None:
                return int(data[key])
        except (TypeError, ValueError):
            continue
    return None


def connection_update_fields(channel: dict[str, Any], status: str, data: Any, now_iso: str) -> dict[str, Any]:
    """Columns to write for a connection.update event: status, last disconnect reason and the send pause (Bloco U)."""
    fields: dict[str, Any] = {"connection_status": status, "connection_updated_at": now_iso}
    if status == "DISCONNECTED":
        code = _status_reason(data)
        fields["last_disconnect_at"] = now_iso
        fields["last_disconnect_reason"] = (str(code) if code is not None else "close")[:60]
        if code in guard.PAUSING_DISCONNECT_CODES:
            fields.update({"send_paused": True, "send_paused_at": now_iso, "send_paused_reason": f"disconnect_{code}"})
    elif status == "CONNECTED" and channel.get("connection_status") != "CONNECTED":
        fields["connected_since"] = now_iso  # restarts the new-number ramp-up
        if channel.get("send_paused_reason") == "disconnect_401":
            # The session was logged out and the number paired again: back to normal. Other pauses need the platform owner.
            fields.update({"send_paused": False, "send_paused_at": None, "send_paused_reason": None, "consecutive_send_failures": 0})
    return fields


async def _guard_handoff(service: Any, channel: dict[str, Any], conversation: dict[str, Any], reason: str) -> None:
    """The guard refused the reply: the team takes the conversation (tenant-filtered) and the event is audited."""
    tenant_id = channel["tenant_id"]
    await asyncio.to_thread(execute_query, service.table("conversations").update({"mode": "HUMAN_HANDOFF", "pending_appointment": None, "pending_appointment_expires_at": None}).eq("tenant_id", tenant_id).eq("id", conversation["id"]), operation="whatsapp_guard_handoff")
    await asyncio.to_thread(execute_query, service.table("audit_logs").insert({"tenant_id": tenant_id, "actor_type": "SYSTEM", "action": "whatsapp.guard_blocked", "resource_type": "conversation", "resource_id": conversation["id"], "metadata": {"reason": reason}}), operation="audit_whatsapp_guard_blocked")


async def _send_and_store(client: Any, adapter: EvolutionAPIAdapter, channel: dict[str, Any], conversation: dict[str, Any], text: str, sender: str) -> None:
    # The guard reads platform settings and writes the circuit breaker with the service role, whichever client called us.
    await guard.guarded_send(
        get_service_supabase_client() if guard.guard_enabled() else None, adapter,
        tenant_id=channel["tenant_id"], channel_id=channel["id"], instance_name=channel["instance_name"],
        phone=conversation["remote_phone_e164"], text=text, kind=_GUARD_KIND.get(sender, "SYSTEM"), conversation_id=conversation["id"],
    )
    await asyncio.to_thread(execute_query, client.table("messages").insert({
        "tenant_id": channel["tenant_id"], "conversation_id": conversation["id"],
        "direction": "OUTBOUND", "sender_type": sender, "content": text,
    }), operation="persist_whatsapp_reply")


_PHOTO_REFRESH = timedelta(hours=24)
_ECHO_WINDOW = timedelta(minutes=3)


async def _refresh_profile_picture(service: Client, adapter: EvolutionAPIAdapter, channel: dict[str, Any], customer: dict[str, Any], phone: str) -> None:
    """Best effort, at most once a day per contact; a provider failure never blocks the message flow."""
    checked = customer.get("profile_picture_checked_at")
    if checked:
        try:
            if datetime.now(UTC) - datetime.fromisoformat(str(checked).replace("Z", "+00:00")) < _PHOTO_REFRESH:
                return
        except ValueError:
            pass
    try:
        url = await asyncio.wait_for(adapter.fetch_profile_picture_url(channel["instance_name"], phone), timeout=4)
    except Exception as exc:
        logger.warning("whatsapp_profile_picture_failed error_type=%s", type(exc).__name__)
        return
    await asyncio.to_thread(execute_query, service.table("customers").update({"profile_picture_url": url, "profile_picture_checked_at": datetime.now(UTC).isoformat()}).eq("tenant_id", channel["tenant_id"]).eq("id", customer["id"]), operation="whatsapp_profile_picture_save")


async def _store_phone_message(service: Client, channel: dict[str, Any], message: Any) -> bool:
    """A message typed on the phone: staff message in an existing conversation, never answered by the AI."""
    conversations = await asyncio.to_thread(execute_query, service.table("conversations").select("id").eq("tenant_id", channel["tenant_id"]).eq("channel_id", channel["id"]).eq("remote_phone_e164", message.remote_phone_e164).limit(1), operation="resolve_phone_message_conversation")
    if not conversations:
        return False
    conversation_id = conversations[0]["id"]
    since = (datetime.now(UTC) - _ECHO_WINDOW).isoformat()
    # Everything this system sends (AI, staff screen, notices) comes back as a fromMe event: skip those echoes.
    echo = await asyncio.to_thread(execute_query, service.table("messages").select("id").eq("tenant_id", channel["tenant_id"]).eq("conversation_id", conversation_id).eq("direction", "OUTBOUND").eq("content", message.text_content).gte("created_at", since).limit(1), operation="check_whatsapp_echo")
    if echo:
        return False
    return await _insert_message(service, {"tenant_id": channel["tenant_id"], "conversation_id": conversation_id, "external_message_id": message.external_message_id, "direction": "OUTBOUND", "sender_type": "HUMAN_AGENT", "content": message.text_content})


async def _maybe_auto_resume(service: Client, tenant_id: str, conversation: dict[str, Any]) -> bool:
    """Return an idle human-handoff chat to the AI when the establishment enabled auto-resume (tenant-filtered queries)."""
    tenant = await asyncio.to_thread(execute_query, service.table("tenants").select("ai_auto_resume_minutes").eq("id", tenant_id).limit(1), operation="whatsapp_auto_resume_setting")
    minutes = tenant[0].get("ai_auto_resume_minutes") if tenant else None
    if not minutes:
        return False
    # The newest message is the inbound one just stored; the one before it is the last real activity.
    rows = await asyncio.to_thread(execute_query, service.table("messages").select("created_at").eq("tenant_id", tenant_id).eq("conversation_id", conversation["id"]).order("created_at", desc=True).limit(2), operation="whatsapp_auto_resume_activity")
    if len(rows) < 2:
        return False
    last = datetime.fromisoformat(str(rows[1]["created_at"]).replace("Z", "+00:00"))
    if not should_auto_resume(int(minutes), last, datetime.now(UTC)):
        return False
    await asyncio.to_thread(execute_query, service.table("conversations").update({"mode": "AI_ACTIVE", "assigned_user_id": None}).eq("tenant_id", tenant_id).eq("id", conversation["id"]), operation="whatsapp_auto_resume")
    await asyncio.to_thread(execute_query, service.table("audit_logs").insert({"tenant_id": tenant_id, "actor_type": "SYSTEM", "action": "whatsapp.auto_resume_ai", "resource_type": "conversation", "resource_id": conversation["id"], "metadata": {"idle_minutes": int(minutes)}}), operation="audit_whatsapp_auto_resume")
    return True


@router.post("/webhooks/evolution")
@router.post("/webhooks/whatsapp/{provider}")
async def evolution_webhook(request: Request, provider: str = "evolution", x_webhook_secret: str | None = Header(default=None), secret: str | None = Query(default=None, max_length=200)) -> dict[str, Any]:
    if provider.casefold() != "evolution":
        raise HTTPException(404, "WhatsApp provider is not supported")
    webhook_blocked(request)  # an IP that keeps failing authentication is refused before any work is done
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Webhook payload too large")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "Webhook payload too large")
        chunks.append(chunk)
    raw = b"".join(chunks)
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid webhook payload") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("instance"), str):
        return {"accepted": True, "processed": 0}
    instance_name = payload["instance"]
    webhook_blocked(request, instance_name)  # failures are counted per (IP, instance): one bad channel never blocks the others
    adapter = EvolutionAPIAdapter()
    service = get_service_supabase_client()
    channels = await asyncio.to_thread(_channel, service, instance_name)
    if not channels:
        # Same answer as a wrong secret, so the response never reveals which instance names exist.
        webhook_auth_failed(request, instance_name)
        raise HTTPException(401, "Invalid webhook credentials")
    channel = channels[0]
    headers = request.headers
    # Channels provisioned by the platform carry their own random secret in the callback URL;
    # legacy channels keep authenticating through the header.
    expected = str(channel["webhook_secret_hash"]).lower()
    candidates = [token for token in (x_webhook_secret, headers.get("apikey"), secret) if token]
    authenticated = False
    for token in candidates:  # evaluate all, so a stray provider header never shadows the URL secret
        if hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected):
            authenticated = True
    if not authenticated:
        webhook_auth_failed(request, instance_name)
        raise HTTPException(401, "Invalid webhook credentials")
    # Deactivated tenants must not receive or answer messages, even though the channel row still exists.
    active_tenant = await asyncio.to_thread(execute_query, service.table("tenants").select("id").eq("id", channel["tenant_id"]).eq("is_active", True).limit(1), operation="check_whatsapp_tenant_active")
    if not active_tenant:
        return {"accepted": True, "processed": 0}
    event = str(payload.get("event") or "").replace("_", ".").lower()
    if event == "connection.update":
        data = payload.get("data")
        state = data.get("state") if isinstance(data, dict) else None
        status = CONNECTION_STATE_TO_STATUS.get(state) if isinstance(state, str) else None
        if status:
            # tenant_id and id come from the authenticated channel row, never from the payload.
            fields = connection_update_fields(channel, status, data, datetime.now(UTC).isoformat())
            await asyncio.to_thread(execute_query, service.table("whatsapp_channels").update(fields).eq("tenant_id", channel["tenant_id"]).eq("id", channel["id"]), operation="whatsapp_connection_update")
            if fields.get("send_paused") is True:
                logger.error("whatsapp_send_paused tenant_id=%s reason=%s", channel["tenant_id"], fields.get("send_paused_reason"))
        return {"accepted": True, "processed": 0}
    messages = adapter.parse_webhook(payload, headers)
    processed = 0
    for message in messages:
        if message.from_me:
            if await _store_phone_message(service, channel, message):
                processed += 1
            continue
        customer = await asyncio.to_thread(execute_query, service.table("customers").select("id,full_name,profile_picture_checked_at").eq("tenant_id", channel["tenant_id"]).eq("phone_e164", message.remote_phone_e164).limit(1), operation="resolve_whatsapp_customer")
        if customer:
            customer_id = customer[0]["id"]
            await _refresh_profile_picture(service, adapter, channel, customer[0], message.remote_phone_e164)
        else:
            # Explicitly leave lgpd_consent_at null. A WhatsApp message is not consent.
            new_customer = await asyncio.to_thread(execute_query, service.table("customers").insert({"tenant_id": channel["tenant_id"], "full_name": message.sender_name or "Cliente WhatsApp", "phone_e164": message.remote_phone_e164}).select("id"), operation="create_whatsapp_customer")
            customer_id = new_customer[0]["id"]
            await _refresh_profile_picture(service, adapter, channel, {"id": customer_id}, message.remote_phone_e164)
        conversations = await asyncio.to_thread(execute_query, service.table("conversations").select("*").eq("tenant_id", channel["tenant_id"]).eq("channel_id", channel["id"]).eq("remote_phone_e164", message.remote_phone_e164).limit(1), operation="resolve_whatsapp_conversation")
        if conversations:
            conversation = conversations[0]
        else:
            rows = await asyncio.to_thread(execute_query, service.table("conversations").insert({"tenant_id": channel["tenant_id"], "channel_id": channel["id"], "customer_id": customer_id, "remote_phone_e164": message.remote_phone_e164}).select("*"), operation="create_whatsapp_conversation")
            conversation = rows[0]
        content, fixed_reply = message.text_content, None
        if message.media_type:
            # A webhook redelivery must not pay again to transcribe the same audio or photo.
            already_stored = await asyncio.to_thread(execute_query, service.table("messages").select("id").eq("tenant_id", channel["tenant_id"]).eq("conversation_id", conversation["id"]).eq("external_message_id", message.external_message_id).limit(1), operation="check_whatsapp_duplicate_media")
            if already_stored:
                continue
            # The instance comes from the authenticated channel row, never from the payload.
            def usage_sink(kind: str, input_tokens: int, output_tokens: int, error_code: str | None, tenant: str = channel["tenant_id"]) -> None:
                record_ai_usage(service, tenant, "audio" if kind == "audio" else "image", calls=1 if error_code is None else 0, input_tokens=input_tokens, output_tokens=output_tokens, errors=0 if error_code is None else 1, error_code=error_code)

            described = await media_to_text(adapter, channel["instance_name"], message, usage_sink=usage_sink)
            content, fixed_reply = _media_content(message, described)
        inserted = await _insert_message(service, {"tenant_id": channel["tenant_id"], "conversation_id": conversation["id"], "external_message_id": message.external_message_id, "direction": "INBOUND", "sender_type": "CUSTOMER", "content": content})
        if not inserted:
            continue
        processed += 1
        if conversation["mode"] == "HUMAN_HANDOFF" and await _maybe_auto_resume(service, channel["tenant_id"], conversation):
            conversation = {**conversation, "mode": "AI_ACTIVE", "assigned_user_id": None}
        if conversation["mode"] != "AI_ACTIVE":
            continue
        guard_on = guard.guard_enabled()
        if guard_on and await guard.is_paused(service, channel["tenant_id"], channel["id"]):
            await _guard_handoff(service, channel, conversation, "paused")  # no AI call (and no tokens) for a paused number
            continue
        if guard_on and not fixed_reply:
            limits = await guard.load_limits(service, channel["tenant_id"])
            # Quick consecutive messages from the same customer get ONE reply; the earlier calls end here.
            combined = await guard.COALESCER.collect(guard.coalescing_key(channel["tenant_id"], conversation["id"]), content, limits.batch_wait_ms)
            if combined is None:
                continue
            content = combined
        if fixed_reply:
            reply, handoff = fixed_reply, False
        else:
            reply, handoff = await process_customer_message(tenant_id=UUID(channel["tenant_id"]), conversation=conversation, text=content, agent=PetShopAIAgent())
        if handoff:
            await asyncio.to_thread(execute_query, service.table("conversations").update({"mode": "HUMAN_HANDOFF", "pending_appointment": None, "pending_appointment_expires_at": None}).eq("tenant_id", channel["tenant_id"]).eq("id", conversation["id"]), operation="whatsapp_handoff")
            await asyncio.to_thread(execute_query, service.table("audit_logs").insert({"tenant_id": channel["tenant_id"], "actor_type": "SYSTEM", "action": "whatsapp.handoff", "resource_type": "conversation", "resource_id": conversation["id"], "metadata": {"source": "AI"}}), operation="audit_whatsapp_handoff")
        if reply:
            try:
                await _send_and_store(service, adapter, channel, conversation, reply, "AI_AGENT")
            except guard.GuardBlocked as exc:
                logger.warning("whatsapp_reply_blocked reason=%s", exc.reason)
                await _guard_handoff(service, channel, conversation, exc.reason)  # also clears the unsent booking proposal
            except Exception as exc:
                logger.warning("whatsapp_reply_failed error_type=%s", type(exc).__name__)
                # Do not accept an affirmation for a proposal that failed to reach the customer.
                await asyncio.to_thread(execute_query, service.table("conversations").update({"pending_appointment": None, "pending_appointment_expires_at": None}).eq("tenant_id", channel["tenant_id"]).eq("id", conversation["id"]), operation="clear_unsent_booking_proposal")
    return {"accepted": True, "processed": processed}


@staff_router.get("")
def list_conversations(tenant_id: UUID, mode: str | None = Query(default=None), context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})), client: Client = Depends(get_authenticated_supabase)) -> list[dict[str, Any]]:
    if mode is not None and mode not in {"AI_ACTIVE", "HUMAN_HANDOFF", "CLOSED"}:
        raise HTTPException(422, "Invalid conversation mode")
    query = client.table("conversations").select("id,tenant_id,customer_id,pet_id,remote_phone_e164,mode,assigned_user_id,created_at,updated_at").eq("tenant_id", str(context.tenant_id))
    if mode:
        query = query.eq("mode", mode)
    conversations = execute_query(query.order("updated_at", desc=True), operation="list_conversations")
    customer_ids = sorted({str(row["customer_id"]) for row in conversations if row.get("customer_id")})
    pet_ids = sorted({str(row["pet_id"]) for row in conversations if row.get("pet_id")})
    customers = execute_query(
        client.table("customers").select("id,full_name,profile_picture_url")
        .eq("tenant_id", str(context.tenant_id)).in_("id", customer_ids),
        operation="list_conversation_customers",
    ) if customer_ids else []
    pets = execute_query(
        client.table("pets").select("id,name")
        .eq("tenant_id", str(context.tenant_id)).in_("id", pet_ids),
        operation="list_conversation_pets",
    ) if pet_ids else []
    customer_names = {str(row["id"]): row["full_name"] for row in customers}
    customer_photos = {str(row["id"]): row.get("profile_picture_url") for row in customers}
    pet_names = {str(row["id"]): row["name"] for row in pets}
    for conversation in conversations:
        conversation["customer_name"] = customer_names.get(str(conversation.get("customer_id")))
        conversation["customer_photo_url"] = customer_photos.get(str(conversation.get("customer_id")))
        conversation["pet_name"] = pet_names.get(str(conversation.get("pet_id")))
    return conversations


@staff_router.get("/{conversation_id}/messages")
def list_conversation_messages(tenant_id: UUID, conversation_id: UUID, context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})), client: Client = Depends(get_authenticated_supabase)) -> list[dict[str, Any]]:
    owned = execute_query(client.table("conversations").select("id").eq("tenant_id", str(context.tenant_id)).eq("id", str(conversation_id)).limit(1), operation="authorize_conversation_messages")
    if not owned:
        raise HTTPException(404, "Conversation not found")
    return execute_query(client.table("messages").select("id,direction,sender_type,content,created_at").eq("tenant_id", str(context.tenant_id)).eq("conversation_id", str(conversation_id)).order("created_at"), operation="list_conversation_messages")


@staff_router.post("/{conversation_id}/handoff", status_code=204)
async def handoff_conversation(tenant_id: UUID, conversation_id: UUID, context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})), user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase)) -> None:
    rows = execute_query(client.table("conversations").update({"mode": "HUMAN_HANDOFF", "assigned_user_id": str(user.sub), "pending_appointment": None, "pending_appointment_expires_at": None}).eq("tenant_id", str(context.tenant_id)).eq("id", str(conversation_id)).select("id"), operation="handoff_conversation")
    if not rows: raise HTTPException(404, "Conversation not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="whatsapp.handoff", resource_type="conversation", resource_id=conversation_id)


@staff_router.post("/{conversation_id}/resume-ai", status_code=204)
async def resume_ai(tenant_id: UUID, conversation_id: UUID, context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})), user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase)) -> None:
    rows = execute_query(client.table("conversations").update({"mode": "AI_ACTIVE", "assigned_user_id": None}).eq("tenant_id", str(context.tenant_id)).eq("id", str(conversation_id)).select("id"), operation="resume_ai_conversation")
    if not rows:
        raise HTTPException(404, "Conversation not found")
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="whatsapp.resume_ai", resource_type="conversation", resource_id=conversation_id)


@staff_router.post("/{conversation_id}/messages", status_code=201)
async def reply_to_conversation(tenant_id: UUID, conversation_id: UUID, payload: dict[str, str], context: TenantContext = Depends(require_roles({"TENANT_ADMIN", "MANAGER", "RECEPTIONIST"})), user: AuthenticatedUser = Depends(get_current_user), client: Client = Depends(get_authenticated_supabase)) -> dict[str, str]:
    text = payload.get("text", "").strip()
    if not text or len(text) > 4000: raise HTTPException(422, "Message text is required")
    conversation = execute_query(client.table("conversations").select("id,tenant_id,channel_id,remote_phone_e164,mode").eq("tenant_id", str(context.tenant_id)).eq("id", str(conversation_id)).limit(1), operation="resolve_human_conversation")
    if not conversation: raise HTTPException(404, "Conversation not found")
    if conversation[0]["mode"] != "HUMAN_HANDOFF": raise HTTPException(409, "Conversation is not assigned to human support")
    channel = execute_query(client.table("whatsapp_channels").select("id,tenant_id,instance_name").eq("tenant_id", str(context.tenant_id)).eq("id", conversation[0]["channel_id"]).eq("is_active", True).limit(1), operation="resolve_human_channel")
    if not channel: raise HTTPException(409, "WhatsApp channel is unavailable")
    adapter = EvolutionAPIAdapter()
    try:
        await _send_and_store(client, adapter, channel[0], conversation[0], text, "HUMAN_AGENT")
    except HTTPException:
        raise
    except guard.GuardBlocked as exc:
        raise HTTPException(409, exc.message) from None
    except Exception as exc:
        logger.warning("whatsapp_staff_reply_failed error_type=%s", type(exc).__name__)
        raise HTTPException(503, "Não foi possível enviar a mensagem: o WhatsApp está indisponível no momento. Tente novamente em instantes.") from None
    await record_audit_log(tenant_id=context.tenant_id, actor_user_id=user.sub, action="whatsapp.reply", resource_type="conversation", resource_id=conversation_id)
    return {"status": "sent"}
