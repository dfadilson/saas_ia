"""Public lead capture. IP rate limiting stores only a keyed fingerprint."""
import hashlib
import hmac
import logging
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from supabase import Client

from app.api.v1.schemas import PublicLeadCreate
from app.core.client_ip import client_ip
from app.core.config import Settings, get_settings
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client

router = APIRouter(prefix="/public/leads", tags=["public-leads"])
logger = logging.getLogger(__name__)


def _normalize_phone(raw: str) -> str:
    digits = "".join(char for char in raw if char.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) in {10, 11}:
        digits = "55" + digits
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        raise HTTPException(status_code=422, detail="Informe um telefone válido com DDD")
    return "+" + digits


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_public_lead(
    payload: PublicLeadCreate,
    request: Request,
    client: Client = Depends(get_service_supabase_client),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    if payload.website.strip():
        # Honeypot submissions are silently accepted to avoid helping bot tuning.
        return {"status": "received"}
    ip = client_ip(request, settings)  # the visitor's address behind Cloudflare, not our own proxy's
    key = settings.LEAD_RATE_LIMIT_HMAC_KEY or settings.SUPABASE_SERVICE_ROLE_KEY
    fingerprint = hmac.new(key.get_secret_value().encode(), ip.encode(), hashlib.sha256).hexdigest()
    rate = client.rpc("consume_platform_lead_rate_limit", {"p_ip_fingerprint": fingerprint}).execute()
    if rate.data is not True:
        raise HTTPException(status_code=429, detail="Muitas solicitações. Tente novamente mais tarde.")

    phone = _normalize_phone(payload.phone)
    values = payload.model_dump(exclude={"phone", "website"})
    values.update(phone_e164=phone, interests=list(dict.fromkeys(payload.interests)))
    rows = execute_query(client.table("platform_leads").insert(values).select("id,created_at"), operation="create_platform_lead")
    if not rows:
        raise HTTPException(status_code=503, detail="Não foi possível registrar sua solicitação")
    lead = rows[0]
    if settings.LEAD_WEBHOOK_URL:
        body = {
            **values,
            "target_email": "adilson.domingues@outlook.com",
            "timestamp": datetime.now(UTC).isoformat(),
            "whatsapp_direct_url": "https://wa.me/" + phone.lstrip("+"),
            "lead_id": str(lead["id"]),
        }
        headers = {"X-Webhook-Secret": settings.LEAD_WEBHOOK_SECRET.get_secret_value()} if settings.LEAD_WEBHOOK_SECRET else {}
        try:
            async with httpx.AsyncClient(timeout=5.0) as session:
                response = await session.post(settings.LEAD_WEBHOOK_URL, json=body, headers=headers)
            if 200 <= response.status_code < 300:
                client.table("platform_leads").update({"webhook_dispatched": True}).eq("id", lead["id"]).execute()
            else:
                logger.warning("lead_webhook_failed lead_id=%s status=%s", lead["id"], response.status_code)
        except Exception as exc:
            logger.warning("lead_webhook_failed lead_id=%s error_type=%s", lead["id"], type(exc).__name__)
    else:
        logger.info("lead_webhook_not_configured lead_id=%s", lead["id"])
    return {"status": "received"}
