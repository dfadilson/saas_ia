import asyncio
import logging
from typing import Any
from uuid import UUID

from app.core.supabase import get_service_supabase_client

logger = logging.getLogger(__name__)


async def record_audit_log(
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    action: str,
    resource_type: str,
    resource_id: UUID,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Write minimal audit metadata via service_role; use this client only for audit_logs."""
    row = {
        "tenant_id": str(tenant_id),
        "actor_user_id": str(actor_user_id),
        "actor_type": "USER",
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id),
        "metadata": metadata or {},
    }

    def write() -> None:
        get_service_supabase_client().table("audit_logs").insert(row).execute()

    try:
        await asyncio.to_thread(write)
    except Exception as exc:
        logger.error("audit_write_failed error_type=%s action=%s", type(exc).__name__, action)
        raise
