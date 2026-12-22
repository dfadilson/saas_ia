"""Platform-owner-only lead and monitoring views."""
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends
from supabase import Client

from app.api.v1.schemas import PlatformLeadStatusUpdate
from app.core.audit import record_audit_log
from app.core.config import Settings, get_settings
from app.core.database import execute_query
from app.core.supabase import get_service_supabase_client
from app.services.ai_usage import errors_today, summarize_usage
from app.services.site_visits import summarize, today_brazil
from app.security.auth import AuthenticatedUser, get_authenticated_supabase, get_current_user, require_mfa_aal2, require_platform_roles

router = APIRouter(prefix="/platform", tags=["platform-admin"])


@router.get("/leads")
def list_platform_leads(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
) -> list[dict[str, Any]]:
    return execute_query(client.table("platform_leads").select("*").order("created_at", desc=True), operation="platform_list_leads")


@router.patch("/leads/{lead_id}")
async def update_platform_lead(
    lead_id: str,
    payload: PlatformLeadStatusUpdate,
    roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    user: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_authenticated_supabase),
) -> dict[str, Any]:
    rows = execute_query(client.table("platform_leads").update({"status": payload.status}).eq("id", lead_id).select("id,status,created_at"), operation="platform_update_lead")
    result = rows[0] if rows else None
    if result is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Lead not found")
    await record_audit_log(tenant_id=None, actor_user_id=user.sub, action="platform_lead.status_update", resource_type="platform_lead", resource_id=lead_id, metadata={"status": payload.status})
    return result


@router.get("/site-visits")
def platform_site_visits(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
) -> dict[str, Any]:
    """Anonymous visit counters of the public sites: today / 7 / 30 days, daily series and top sources."""
    today = today_brazil()
    first_day = today - timedelta(days=29)
    rows = execute_query(
        client.table("site_visit_daily").select("day,site,source,campaign,visits,uniques").gte("day", first_day.isoformat()).limit(5000),
        operation="platform_site_visits",
    )
    return summarize(rows, today)


@router.get("/ai-usage")
def platform_ai_usage(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """AI (Gemini) consumption per tenant: tokens, estimated cost in BRL and failures. Counters only."""
    today = today_brazil()
    first_day = today - timedelta(days=29)
    base_columns = "day,tenant_id,kind,calls,input_tokens,output_tokens,errors,last_error_at,last_error_code"
    try:
        rows = execute_query(
            client.table("ai_usage_daily").select(base_columns + ",cached_tokens,thinking_tokens").gte("day", first_day.isoformat()).limit(10000),
            operation="platform_ai_usage",
        )
    except Exception:  # noqa: BLE001 - migration 202612210001 (cache/thinking columns) not applied yet: show the legacy counters
        rows = execute_query(
            client.table("ai_usage_daily").select(base_columns).gte("day", first_day.isoformat()).limit(10000),
            operation="platform_ai_usage",
        )
    tenants = execute_query(client.table("tenants").select("id,name").limit(2000), operation="platform_ai_usage_tenants")
    return summarize_usage(rows, {str(item["id"]): str(item["name"]) for item in tenants}, today, settings)


@router.get("/monitoring")
def platform_monitoring(
    _roles: list[str] = Depends(require_platform_roles({"PLATFORM_OWNER"})),
    _mfa: AuthenticatedUser = Depends(require_mfa_aal2()),
    client: Client = Depends(get_service_supabase_client),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    started = time.perf_counter()
    def count(table: str, filters: tuple[str, Any] | None = None) -> int:
        query = client.table(table).select("id", count="exact")
        if filters:
            query = query.eq(*filters)
        response = query.limit(1).execute()
        return int(getattr(response, "count", 0) or 0)
    try:
        active_tenants = count("tenants", ("is_active", True))
        channels = count("whatsapp_channels", ("is_active", True))
        pending_leads = count("platform_leads", ("status", "NEW"))
        try:
            usage_rows = client.table("ai_usage_daily").select("day,errors").eq("day", today_brazil().isoformat()).limit(2000).execute().data or []
            ai_errors_today: int | None = errors_today(usage_rows)
        except Exception:
            ai_errors_today = None  # table not migrated yet: do not break the monitoring page
        db = {"connected": True, "latency_ms": round((time.perf_counter() - started) * 1000, 2)}
    except Exception:
        db = {"connected": False, "latency_ms": None}
        active_tenants = channels = pending_leads = ai_errors_today = None
    return {"api_status": "ok", "database": db, "active_tenants": active_tenants, "whatsapp_channels": channels, "pending_leads": pending_leads, "ai_errors_today": ai_errors_today, "app_env": settings.APP_ENV}
