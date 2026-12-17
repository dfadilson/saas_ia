"""Bloco U: protects each tenant's WhatsApp number.

Evolution (Baileys) is an unofficial client, so the number can be banned by WhatsApp's anti-automation systems.
We cannot remove that risk, but we avoid the behaviours that raise it: bursts, fixed robot-like intervals,
loops with other bots, cold contact and a number that keeps sending while it is failing or logged out.

Everything here is pure policy plus small database reads/writes. Limits come from `whatsapp_guard_settings`
(platform defaults + optional per-tenant override) and are clamped to safe ranges. Every query filters by tenant_id.
The guard fails OPEN on its own infrastructure errors (a broken limits lookup must not silence a customer), but
explicit decisions (paused channel, caps, loop) always block.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Awaitable, Callable
from uuid import UUID

from app.core.config import get_settings
from app.core.database import execute_query

logger = logging.getLogger(__name__)

SETTINGS_TABLE = "whatsapp_guard_settings"

# name -> (minimum, maximum, default). The database CHECKs mirror these ranges.
LIMIT_FIELDS: dict[str, tuple[int, int, int]] = {
    "min_gap_ms": (500, 30000, 2000),
    "max_gap_ms": (1000, 60000, 6000),
    "typing_ms_per_char": (0, 100, 25),
    "max_typing_ms": (0, 15000, 8000),
    "per_minute": (1, 20, 6),
    "per_hour": (5, 200, 60),
    "per_day": (20, 1000, 300),
    "new_number_days": (0, 30, 7),
    "new_number_percent": (10, 100, 50),
    "batch_wait_ms": (0, 15000, 4000),
    "ai_replies_per_hour": (3, 60, 12),
    "ai_replies_per_day": (10, 200, 40),
    "reengagement_per_day": (0, 100, 20),
    "reengagement_min_gap_s": (10, 600, 45),
    "breaker_failures": (2, 20, 5),
}

# Baileys/Evolution disconnect codes that mean the session was ended by WhatsApp (logged out / forbidden).
PAUSING_DISCONNECT_CODES = {401, 403}
MAX_QUEUE_WAIT_S = 25.0


@dataclass(frozen=True)
class GuardLimits:
    min_gap_ms: int = 2000
    max_gap_ms: int = 6000
    typing_ms_per_char: int = 25
    max_typing_ms: int = 8000
    per_minute: int = 6
    per_hour: int = 60
    per_day: int = 300
    new_number_days: int = 7
    new_number_percent: int = 50
    batch_wait_ms: int = 4000
    ai_replies_per_hour: int = 12
    ai_replies_per_day: int = 40
    reengagement_per_day: int = 20
    reengagement_min_gap_s: int = 45
    breaker_failures: int = 5


def resolve_limits(global_row: dict[str, Any] | None, tenant_row: dict[str, Any] | None) -> GuardLimits:
    """Tenant override, else platform default, else built-in default; always clamped to the safe range."""
    values: dict[str, int] = {}
    for name, (low, high, default) in LIMIT_FIELDS.items():
        raw: Any = None
        for row in (tenant_row, global_row):
            if row and row.get(name) is not None:
                raw = row[name]
                break
        try:
            number = int(raw) if raw is not None else default
        except (TypeError, ValueError):
            number = default
        values[name] = min(high, max(low, number))
    if values["max_gap_ms"] < values["min_gap_ms"]:
        values["max_gap_ms"] = values["min_gap_ms"]
    return GuardLimits(**values)


def guard_enabled() -> bool:
    """The guard adds real waiting time, so unit tests (APP_ENV=test) run without it unless they switch it on."""
    return get_settings().APP_ENV != "test"


# --- Errors -----------------------------------------------------------------------------------------------

class GuardBlocked(RuntimeError):
    """A send was refused on purpose. `reason` is a short code, `message` is safe to show to the staff."""

    reason = "blocked"
    message = "Envio bloqueado por segurança."

    def __str__(self) -> str:
        return self.reason


class SendPaused(GuardBlocked):
    reason = "paused"
    message = "O envio deste WhatsApp está pausado por segurança. Fale com o suporte da ZuxoIA para liberar."


class RateExceeded(GuardBlocked):
    reason = "rate"
    message = "O limite de envios deste número foi atingido. Para proteger o número, o envio volta ao normal em instantes."


class LoopSuspected(GuardBlocked):
    reason = "loop"
    message = "Muitas respostas automáticas seguidas para o mesmo contato. A conversa foi passada para a equipe."


class ReengagementLimit(GuardBlocked):
    reason = "reengagement"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# --- Limits loading (cached) -------------------------------------------------------------------------------

_LIMITS_TTL_S = 60.0
_limits_cache: dict[str, tuple[float, GuardLimits]] = {}


def reset_state() -> None:
    """Forget cached limits, pacing and pending batches (used after the admin changes limits, and by tests)."""
    _limits_cache.clear()
    _PACERS.clear()
    COALESCER.clear()


def invalidate_limits_cache() -> None:
    _limits_cache.clear()


async def load_limits(service: Any, tenant_id: UUID | str, *, clock: Callable[[], float] = time.monotonic) -> GuardLimits:
    key = str(tenant_id)
    cached = _limits_cache.get(key)
    if cached and clock() - cached[0] < _LIMITS_TTL_S:
        return cached[1]
    try:
        global_rows = await asyncio.to_thread(execute_query, service.table(SETTINGS_TABLE).select("*").is_("tenant_id", "null").limit(1), operation="guard_global_limits")
        tenant_rows = await asyncio.to_thread(execute_query, service.table(SETTINGS_TABLE).select("*").eq("tenant_id", key).limit(1), operation="guard_tenant_limits")
        limits = resolve_limits(global_rows[0] if global_rows else None, tenant_rows[0] if tenant_rows else None)
    except Exception as exc:  # noqa: BLE001 - fail open on infrastructure errors
        logger.warning("whatsapp_guard_limits_unavailable error_type=%s", type(exc).__name__)
        return GuardLimits()
    _limits_cache[key] = (clock(), limits)
    return limits


# --- Channel state -----------------------------------------------------------------------------------------

async def channel_state(service: Any, tenant_id: UUID | str, channel_id: UUID | str) -> dict[str, Any]:
    rows = await asyncio.to_thread(
        execute_query,
        service.table("whatsapp_channels").select("send_paused,connected_since").eq("tenant_id", str(tenant_id)).eq("id", str(channel_id)).limit(1),
        operation="guard_channel_state",
    )
    return rows[0] if rows else {}


async def is_paused(service: Any, tenant_id: UUID | str, channel_id: UUID | str) -> bool:
    try:
        return bool((await channel_state(service, tenant_id, channel_id)).get("send_paused"))
    except Exception as exc:  # noqa: BLE001 - fail open
        logger.warning("whatsapp_guard_state_unavailable error_type=%s", type(exc).__name__)
        return False


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def ramp_factor(connected_since: Any, limits: GuardLimits, *, now: datetime | None = None) -> float:
    """A freshly connected number starts with a fraction of the limits (a cold number that suddenly sends a lot is a flag)."""
    since = _parse_time(connected_since)
    if since is None or limits.new_number_days <= 0:
        return 1.0
    moment = now or datetime.now(UTC)
    if moment - since < timedelta(days=limits.new_number_days):
        return limits.new_number_percent / 100
    return 1.0


# --- Counting (uses the messages table; no extra tables) -------------------------------------------------------

async def _count_outbound(service: Any, tenant_id: UUID | str, since: datetime, cap: int, *, sender_type: str | None = None, conversation_id: UUID | str | None = None) -> int:
    query = service.table("messages").select("id").eq("tenant_id", str(tenant_id)).eq("direction", "OUTBOUND").gte("created_at", since.isoformat())
    if sender_type:
        query = query.eq("sender_type", sender_type)
    if conversation_id:
        query = query.eq("conversation_id", str(conversation_id))
    rows = await asyncio.to_thread(execute_query, query.limit(cap + 1), operation="guard_count_outbound")
    return len(rows)


async def _enforce_caps(service: Any, tenant_id: UUID | str, limits: GuardLimits, factor: float) -> None:
    hour_cap = max(1, int(limits.per_hour * factor))
    day_cap = max(1, int(limits.per_day * factor))
    now = datetime.now(UTC)
    if await _count_outbound(service, tenant_id, now - timedelta(hours=1), hour_cap) >= hour_cap:
        raise RateExceeded("hour")
    if await _count_outbound(service, tenant_id, now - timedelta(days=1), day_cap) >= day_cap:
        raise RateExceeded("day")


async def _enforce_loop(service: Any, tenant_id: UUID | str, conversation_id: UUID | str, limits: GuardLimits) -> None:
    now = datetime.now(UTC)
    if await _count_outbound(service, tenant_id, now - timedelta(hours=1), limits.ai_replies_per_hour, sender_type="AI_AGENT", conversation_id=conversation_id) >= limits.ai_replies_per_hour:
        raise LoopSuspected("hour")
    if await _count_outbound(service, tenant_id, now - timedelta(days=1), limits.ai_replies_per_day, sender_type="AI_AGENT", conversation_id=conversation_id) >= limits.ai_replies_per_day:
        raise LoopSuspected("day")


async def reengagement_gate(service: Any, tenant_id: UUID | str, limits: GuardLimits, *, action: str) -> None:
    """Win-back messages are proactive contact: cap them per day and keep a minimum gap between two of them."""
    if limits.reengagement_per_day <= 0:
        raise ReengagementLimit("O contato de reengajamento está desativado para este estabelecimento.")
    now = datetime.now(UTC)
    rows = await asyncio.to_thread(
        execute_query,
        service.table("audit_logs").select("created_at").eq("tenant_id", str(tenant_id)).eq("action", action).gte("created_at", (now - timedelta(days=1)).isoformat()).order("created_at", desc=True).limit(limits.reengagement_per_day + 1),
        operation="guard_reengagement_recent",
    )
    if len(rows) >= limits.reengagement_per_day:
        raise ReengagementLimit(f"Limite diário de {limits.reengagement_per_day} contatos de reengajamento atingido. Tente novamente amanhã.")
    last = _parse_time(rows[0].get("created_at")) if rows else None
    if last is not None:
        wait = limits.reengagement_min_gap_s - (now - last).total_seconds()
        if wait > 0:
            raise ReengagementLimit(f"Aguarde {int(wait) + 1} segundos antes do próximo contato, para proteger o número do WhatsApp.")


# --- Pacing and sending ----------------------------------------------------------------------------------------

@dataclass
class _Pacer:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_sent: float | None = None
    window: deque[float] = field(default_factory=deque)


_PACERS: dict[str, _Pacer] = {}


async def _best_effort(awaitable: Awaitable[Any]) -> None:
    try:
        await awaitable
    except Exception as exc:  # noqa: BLE001 - the typing indicator is cosmetic
        logger.info("whatsapp_presence_failed error_type=%s", type(exc).__name__)


async def _record_result(service: Any, tenant_id: UUID | str, channel_id: UUID | str, ok: bool, limits: GuardLimits) -> None:
    try:
        result = await asyncio.to_thread(
            lambda: service.rpc("record_whatsapp_send_result", {"p_tenant_id": str(tenant_id), "p_channel_id": str(channel_id), "p_ok": ok, "p_threshold": limits.breaker_failures}).execute(),
        )
        if not ok and getattr(result, "data", None) is True:
            logger.error("whatsapp_send_paused tenant_id=%s reason=send_failures", tenant_id)
    except Exception as exc:  # noqa: BLE001 - bookkeeping must never break the reply flow
        logger.warning("whatsapp_send_result_failed error_type=%s", type(exc).__name__)


async def guarded_send(
    service: Any,
    adapter: Any,
    *,
    tenant_id: UUID | str,
    channel_id: UUID | str,
    instance_name: str,
    phone: str,
    text: str,
    kind: str = "AI",
    conversation_id: UUID | str | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
    rng: Callable[[float, float], float] = random.uniform,
) -> None:
    """Send one text through the adapter with pacing, caps, loop guard and circuit breaker.

    kind: "AI" (agent replies: caps + loop guard), "SYSTEM" (notices, win-back: caps) or "HUMAN" (staff: pacing only).
    Raises GuardBlocked subclasses when the send is refused; provider errors propagate unchanged.
    """
    if not guard_enabled():
        await adapter.send_text(instance_name, phone, text)
        return
    limits = await load_limits(service, tenant_id)
    factor = 1.0
    try:
        state = await channel_state(service, tenant_id, channel_id)
        if state.get("send_paused"):
            raise SendPaused("paused")
        factor = ramp_factor(state.get("connected_since"), limits)
        if kind != "HUMAN":
            await _enforce_caps(service, tenant_id, limits, factor)
            if kind == "AI" and conversation_id:
                await _enforce_loop(service, tenant_id, conversation_id, limits)
    except GuardBlocked:
        raise
    except Exception as exc:  # noqa: BLE001 - fail open on infrastructure errors
        logger.warning("whatsapp_guard_check_unavailable error_type=%s", type(exc).__name__)

    pacer = _PACERS.setdefault(instance_name, _Pacer())
    per_minute = max(1, round(limits.per_minute * factor))
    async with pacer.lock:
        now = clock()
        while pacer.window and now - pacer.window[0] >= 60:
            pacer.window.popleft()
        wait = 0.0
        if len(pacer.window) >= per_minute:
            wait = 60 - (now - pacer.window[0])
            if wait > MAX_QUEUE_WAIT_S:
                raise RateExceeded("minute")
        if pacer.last_sent is not None:
            gap = rng(limits.min_gap_ms, limits.max_gap_ms) / 1000
            wait = max(wait, pacer.last_sent + gap - now)
        if wait > 0:
            await sleep(wait)
        typing_ms = min(limits.max_typing_ms, len(text) * limits.typing_ms_per_char)
        presence_task: asyncio.Task[None] | None = None
        if typing_ms > 0:
            presence = getattr(adapter, "send_presence", None)
            if presence is not None:
                presence_task = asyncio.create_task(_best_effort(presence(instance_name, phone, typing_ms)))
            await sleep(typing_ms / 1000)
        try:
            await adapter.send_text(instance_name, phone, text)
        except Exception:
            await _record_result(service, tenant_id, channel_id, False, limits)
            raise
        finally:
            if presence_task is not None:
                await presence_task
        sent_at = clock()
        pacer.last_sent = sent_at
        pacer.window.append(sent_at)
    await _record_result(service, tenant_id, channel_id, True, limits)


# --- Joining a customer's quick messages -------------------------------------------------------------------------

class MessageCoalescer:
    """Several messages from the same customer within a few seconds get ONE reply (not one reply per message)."""

    def __init__(self) -> None:
        self._seq: dict[str, int] = {}
        self._pending: dict[str, list[str]] = {}

    def clear(self) -> None:
        self._seq.clear()
        self._pending.clear()

    async def collect(self, key: str, text: str, wait_ms: int, *, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> str | None:
        """Returns the joined text when this call is the last to arrive during the wait; None when a newer one will answer."""
        seq = self._seq.get(key, 0) + 1
        self._seq[key] = seq
        self._pending.setdefault(key, []).append(text)
        if wait_ms > 0:
            await sleep(wait_ms / 1000)
        if self._seq.get(key) != seq:
            return None
        parts = self._pending.pop(key, [])
        self._seq.pop(key, None)
        return "\n".join(parts)


COALESCER = MessageCoalescer()


def coalescing_key(tenant_id: UUID | str, conversation_id: UUID | str) -> str:
    return f"{tenant_id}:{conversation_id}"
