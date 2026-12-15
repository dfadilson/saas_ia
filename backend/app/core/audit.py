import asyncio
import json
import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder

from app.core.supabase import get_service_supabase_client

logger = logging.getLogger(__name__)


def _normalize_audit_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    encoded = jsonable_encoder(metadata or {}, custom_encoder={Decimal: str})
    safe_metadata = json.loads(json.dumps(encoded, default=str, allow_nan=False))
    if not isinstance(safe_metadata, dict):
        return {"value": safe_metadata}
    return safe_metadata


async def record_audit_log(
    *,
    tenant_id: UUID | None,
    actor_user_id: UUID,
    action: str,
    resource_type: str,
    resource_id: UUID | str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Write minimal audit metadata via service_role; use this client only for audit_logs."""
    # Ensure the PostgREST client only receives JSON-native values, including
    # when metadata contains nested UUID, datetime, Decimal, or model values.
    safe_metadata = _normalize_audit_metadata(metadata)

    row = {
        "tenant_id": str(tenant_id) if tenant_id else None,
        "actor_user_id": str(actor_user_id),
        "actor_type": "USER",
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id) if resource_id else None,
        "metadata": safe_metadata,
    }

    def write() -> None:
        get_service_supabase_client().table("audit_logs").insert(row).execute()

    try:
        await asyncio.to_thread(write)
    except Exception as exc:
        logger.error("audit_write_failed error_type=%s action=%s", type(exc).__name__, action)
        raise
