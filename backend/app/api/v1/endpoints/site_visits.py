"""Public anonymous visit beacon for the public sites (platform-level metric, not tenant data)."""
import logging
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Response, status
from supabase import Client

from app.api.v1.schemas import SiteVisitCreate
from app.core.supabase import get_service_supabase_client
from app.services.site_visits import classify_source, clean_campaign

router = APIRouter(prefix="/public/visits", tags=["public-visits"])
logger = logging.getLogger(__name__)

# The Next.js proxy hides the visitor IP from the API, so a per-IP limit is not possible (and no IP
# should be stored anyway). A small global budget per worker keeps a flood from inflating the counters.
_MAX_BEACONS_PER_MINUTE = 300
_recent: deque[float] = deque()


def _within_budget() -> bool:
    now = time.monotonic()
    while _recent and now - _recent[0] > 60:
        _recent.popleft()
    if len(_recent) >= _MAX_BEACONS_PER_MINUTE:
        return False
    _recent.append(now)
    return True


@router.post("", status_code=status.HTTP_204_NO_CONTENT)
def record_visit(payload: SiteVisitCreate, client: Client = Depends(get_service_supabase_client)) -> Response:
    if not _within_budget():
        raise HTTPException(status_code=429, detail="Too many requests")
    try:
        client.rpc("record_site_visit", {
            "p_site": payload.site,
            "p_source": classify_source(payload.utm_source, payload.referrer_host),
            "p_campaign": clean_campaign(payload.utm_campaign),
            "p_is_new_visitor": payload.is_new_visitor,
        }).execute()
    except Exception as exc:  # A counter must never break the page.
        logger.warning("site_visit_failed error_type=%s", type(exc).__name__)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
