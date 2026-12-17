"""AI (Gemini) usage accounting: token counters per tenant/day, cost estimate and admin summaries.

Only counters are stored (calls, tokens, failures). Message content never reaches this module.
Recording is best effort: a failure here must never affect the customer conversation.
"""
import logging
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.services.site_visits import today_brazil

logger = logging.getLogger(__name__)

KINDS = ("chat", "audio", "image")


def _count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def read_usage(response: Any) -> tuple[int, int] | None:
    """(input_tokens, output_tokens) of one Gemini response; thinking tokens are billed as output."""
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return None
    input_tokens = _count(getattr(meta, "prompt_token_count", 0)) + _count(getattr(meta, "tool_use_prompt_token_count", 0))
    output_tokens = _count(getattr(meta, "candidates_token_count", 0)) + _count(getattr(meta, "thoughts_token_count", 0))
    if output_tokens == 0:
        output_tokens = max(0, _count(getattr(meta, "total_token_count", 0)) - input_tokens)
    if input_tokens == 0 and output_tokens == 0:
        return None
    return input_tokens, output_tokens


class UsageTally:
    """Accumulates the tokens of every model call made while answering one customer message."""

    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def add(self, response: Any) -> None:
        usage = read_usage(response)
        if usage is None:
            return
        self.calls += 1
        self.input_tokens += usage[0]
        self.output_tokens += usage[1]


def error_code_of(exc: BaseException) -> str:
    """Short, non-sensitive label for a failure: the HTTP-like code when the SDK gives one, else the class name."""
    code = getattr(exc, "code", None)
    if isinstance(code, (int, str)) and str(code).strip():
        return str(code).strip()[:40]
    return type(exc).__name__[:40]


def record_ai_usage(
    db: Any,
    tenant_id: UUID | str,
    kind: str,
    *,
    calls: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    errors: int = 0,
    error_code: str | None = None,
) -> None:
    """Add to the tenant's daily counters. Never raises."""
    if kind not in KINDS or not (calls or input_tokens or output_tokens or errors):
        return
    try:
        db.rpc("record_ai_usage", {
            "p_tenant_id": str(tenant_id),
            "p_kind": kind,
            "p_calls": calls,
            "p_input_tokens": input_tokens,
            "p_output_tokens": output_tokens,
            "p_errors": errors,
            "p_error_code": error_code,
        }).execute()
    except Exception as exc:  # noqa: BLE001 - accounting must never break the conversation
        logger.warning("ai_usage_record_failed error_type=%s", type(exc).__name__)


def estimate_cost_brl(input_tokens: int, output_tokens: int, settings: Settings) -> float:
    usd = (input_tokens * settings.AI_PRICE_INPUT_USD_PER_MILLION + output_tokens * settings.AI_PRICE_OUTPUT_USD_PER_MILLION) / 1_000_000
    return usd * settings.AI_USD_BRL_RATE


def _empty() -> dict[str, int]:
    return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "errors": 0}


def _add(target: dict[str, int], row: dict[str, Any]) -> None:
    target["calls"] += _count(row.get("calls"))
    target["input_tokens"] += _count(row.get("input_tokens"))
    target["output_tokens"] += _count(row.get("output_tokens"))
    target["errors"] += _count(row.get("errors"))


def _finish(counts: dict[str, int], settings: Settings) -> dict[str, Any]:
    return {**counts, "total_tokens": counts["input_tokens"] + counts["output_tokens"], "cost_brl": round(estimate_cost_brl(counts["input_tokens"], counts["output_tokens"], settings), 2)}


def summarize_usage(rows: list[dict[str, Any]], tenant_names: dict[str, str], today: date, settings: Settings, days: int = 30) -> dict[str, Any]:
    """Totals (today / 7 / 30 days), a zero-filled daily series and a per-tenant ranking (30 days)."""
    first_day = today - timedelta(days=days - 1)
    in_range = [(date.fromisoformat(str(row["day"])), row) for row in rows]
    in_range = [(day, row) for day, row in in_range if first_day <= day <= today]

    def total(span: int) -> dict[str, Any]:
        start, counts = today - timedelta(days=span - 1), _empty()
        for day, row in in_range:
            if day >= start:
                _add(counts, row)
        return _finish(counts, settings)

    daily: list[dict[str, Any]] = []
    for offset in range(days):
        day, counts = first_day + timedelta(days=offset), _empty()
        for row_day, row in in_range:
            if row_day == day:
                _add(counts, row)
        finished = _finish(counts, settings)
        daily.append({"day": day.isoformat(), "calls": finished["calls"], "total_tokens": finished["total_tokens"], "errors": finished["errors"], "cost_brl": finished["cost_brl"]})

    per_tenant: dict[str, dict[str, Any]] = {}
    last_error: tuple[str, str | None] | None = None
    for _day, row in in_range:
        entry = per_tenant.setdefault(str(row["tenant_id"]), {"counts": _empty(), "kinds": {kind: 0 for kind in KINDS}})
        _add(entry["counts"], row)
        if row.get("kind") in entry["kinds"]:
            entry["kinds"][row["kind"]] += _count(row.get("calls"))
        stamp = row.get("last_error_at")
        if stamp and (last_error is None or str(stamp) > last_error[0]):
            last_error = (str(stamp), row.get("last_error_code"))

    tenants = []
    for tenant_id, entry in per_tenant.items():
        finished = _finish(entry["counts"], settings)
        tenants.append({"tenant_id": tenant_id, "name": tenant_names.get(tenant_id, "Estabelecimento removido"), "calls_by_kind": entry["kinds"], **finished})
    tenants.sort(key=lambda item: (-item["cost_brl"], -item["total_tokens"], item["name"]))

    return {
        "today": today.isoformat(),
        "pricing": {"input_usd_per_million": settings.AI_PRICE_INPUT_USD_PER_MILLION, "output_usd_per_million": settings.AI_PRICE_OUTPUT_USD_PER_MILLION, "usd_brl_rate": settings.AI_USD_BRL_RATE},
        "totals": {"today": total(1), "last_7_days": total(7), "last_30_days": total(30)},
        "daily": daily,
        "tenants": tenants,
        "last_error": {"at": last_error[0], "code": last_error[1]} if last_error else None,
    }


def errors_today(rows: list[dict[str, Any]], now: datetime | None = None) -> int:
    today = today_brazil(now)
    return sum(_count(row.get("errors")) for row in rows if str(row.get("day")) == today.isoformat())
