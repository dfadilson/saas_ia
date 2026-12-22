"""In-memory sliding-window rate limits per client IP (one API replica; use a shared store before scaling out).

- `enforce_api_rate_limit`: dependency on the whole /api/v1 router. Reads and writes have separate budgets.
- `WEBHOOK_FAILURES`: failed webhook authentications, counted per (IP, instance) and, with a much larger budget, per IP.
  The webhook itself is not rate limited by volume (all tenants' WhatsApp traffic arrives from the same n8n/Evolution
  container), only sources that keep guessing credentials are blocked. Counting per instance means one channel with a
  wrong secret blocks only itself, not every other tenant that shares the container's IP.
Counters hold IPs and timestamps only, in memory, never request content.
"""
import math
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from app.core.client_ip import client_ip
from app.core.config import get_settings

_MAX_TRACKED_KEYS = 20_000
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_WEBHOOK_PREFIX = "/api/v1/webhooks/"


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _trim(self, key: str, window: float, now: float) -> deque[float]:
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - window:
            events.popleft()
        return events

    def _evict(self, window: float, now: float) -> None:
        if len(self._events) <= _MAX_TRACKED_KEYS:
            return
        for stale in [name for name, events in self._events.items() if not events or events[-1] <= now - window]:
            del self._events[stale]

    def hit(self, key: str, limit: int, window: float = 60.0, now: float | None = None) -> float:
        """Count one event. Returns 0 when allowed, else the seconds until the oldest event leaves the window."""
        moment = time.monotonic() if now is None else now
        with self._lock:
            events = self._trim(key, window, moment)
            if len(events) >= limit:
                return max(1.0, events[0] + window - moment)
            events.append(moment)
            self._evict(window, moment)
            return 0.0

    def blocked_for(self, key: str, limit: int, window: float, now: float | None = None) -> float:
        """Seconds to wait when `key` already has `limit` events in the window (without counting a new one)."""
        moment = time.monotonic() if now is None else now
        with self._lock:
            events = self._trim(key, window, moment)
            return max(1.0, events[0] + window - moment) if len(events) >= limit else 0.0

    def record(self, key: str, window: float, now: float | None = None) -> None:
        moment = time.monotonic() if now is None else now
        with self._lock:
            self._trim(key, window, moment).append(moment)
            self._evict(window, moment)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


API_LIMITER = SlidingWindowLimiter()
WEBHOOK_FAILURES = SlidingWindowLimiter()
WEBHOOK_FAILURE_WINDOW_SECONDS = 600.0


def rate_limiting_enabled() -> bool:
    return get_settings().APP_ENV != "test"


def _too_many(wait: float) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many requests", headers={"Retry-After": str(math.ceil(wait))})


def enforce_api_rate_limit(request: Request) -> None:
    if not rate_limiting_enabled() or request.url.path.startswith(_WEBHOOK_PREFIX):
        return
    settings = get_settings()
    writes = request.method.upper() not in _READ_METHODS
    limit = settings.RATE_LIMIT_WRITE_PER_MINUTE if writes else settings.RATE_LIMIT_READ_PER_MINUTE
    if limit <= 0:
        return
    wait = API_LIMITER.hit(f"{'w' if writes else 'r'}:{client_ip(request)}", limit)
    if wait:
        raise _too_many(wait)


def _webhook_keys(request: Request, instance: str | None) -> list[tuple[str, int]]:
    settings = get_settings()
    ip = client_ip(request)
    keys = [(f"ip:{ip}", settings.WEBHOOK_IP_FAILURES_PER_10_MIN)]
    if instance is not None:
        keys.append((f"{ip}|{instance[:80]}", settings.WEBHOOK_AUTH_FAILURES_PER_10_MIN))
    return keys


def webhook_blocked(request: Request, instance: str | None = None) -> None:
    """Raise 429 for a source that already failed webhook authentication too many times recently.

    Called first without the instance (per-IP budget, before any work), then again once the payload names the instance.
    """
    if not rate_limiting_enabled():
        return
    for key, limit in _webhook_keys(request, instance):
        if limit <= 0:
            continue
        wait = WEBHOOK_FAILURES.blocked_for(key, limit, WEBHOOK_FAILURE_WINDOW_SECONDS)
        if wait:
            raise _too_many(wait)


def webhook_auth_failed(request: Request, instance: str | None = None) -> None:
    if not rate_limiting_enabled():
        return
    for key, _ in _webhook_keys(request, instance):
        WEBHOOK_FAILURES.record(key, WEBHOOK_FAILURE_WINDOW_SECONDS)
