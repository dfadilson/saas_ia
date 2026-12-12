import logging
from typing import Any

from fastapi import HTTPException

logger = logging.getLogger(__name__)


def execute_query(query: Any, *, operation: str) -> list[dict[str, Any]]:
    try:
        result = query.execute()
        return result.data or []
    except Exception as exc:  # Supabase SDK errors have several concrete classes.
        code = getattr(exc, "code", None)
        logger.warning(
            "supabase_query_failed operation=%s error_type=%s",
            operation,
            type(exc).__name__,
        )
        if code == "23505":
            raise HTTPException(status_code=409, detail="Conflicting resource") from None
        if code in {"23P01", "P0001"}:
            raise HTTPException(status_code=409, detail="Requested time is unavailable") from None
        if code == "23503":
            raise HTTPException(status_code=409, detail="Related resource is unavailable") from None
        if code == "23514":
            raise HTTPException(status_code=422, detail="Resource violates a domain constraint") from None
        raise HTTPException(status_code=503, detail="Database operation unavailable") from None
