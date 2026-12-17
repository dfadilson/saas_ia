"""Planning of several pets booked together (same service, same day).

Each pet keeps its own appointment (its own duration and price by breed and size). The planner only decides
the times: pets go at the same time when another attendant is free, otherwise one after the other, with the
tenant's interval between clients already applied by `available_slots` (tentative bookings count as busy).
Database constraints stay authoritative; this module only picks times that should pass them.
"""
from datetime import datetime, timedelta
from typing import Any, Callable

MAX_PETS_PER_BOOKING = 4
MAX_OPTIONS = 8
# Options are spread over the day: starts closer than this to the previous option are skipped, so eight options reach the
# afternoon instead of eight 15-minute steps of the morning.
MIN_OPTION_GAP = timedelta(minutes=60)

Slot = dict[str, Any]
Tentative = tuple[str | None, str, str]
# slots_for(duration_minutes, tentative) -> free slots with tentative bookings counted as busy.
SlotsFor = Callable[[int, list[Tentative]], list[Slot]]
# accepts(slot, already_placed) -> False rejects a slot for this pet (e.g. no driver for its pickup).
Accepts = Callable[[Slot, list[Slot]], bool]
# plan_ok(complete_plan) -> False rejects the whole plan (e.g. no driver for a shared trip around all the pets).
PlanOk = Callable[[list[Slot]], bool]


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def plan_group(durations: list[int], start: datetime, slots_for: SlotsFor, accepts: Accepts | None = None, plan_ok: PlanOk | None = None) -> list[Slot] | None:
    """Place every pet in order. The first pet starts exactly at `start`; each next pet takes the earliest free slot at or
    after `start` that does not collide with the pets already placed (another attendant at the same time if one is free).
    Returns one slot per pet, in the same order as `durations`, or None when someone cannot be placed."""
    placed: list[Slot] = []
    for index, duration in enumerate(durations):
        tentative: list[Tentative] = [(slot["professional_id"], slot["starts_at"], slot["ends_at"]) for slot in placed]
        candidates = [slot for slot in slots_for(duration, tentative) if _parse(slot["starts_at"]) >= start]
        if index == 0:
            candidates = [slot for slot in candidates if _parse(slot["starts_at"]) == start]
        if accepts is not None:
            candidates = [slot for slot in candidates if accepts(slot, placed)]
        if not candidates:
            return None
        # min keeps the first of equal starts: attendants come oldest first, so the first free one is used.
        placed.append(min(candidates, key=lambda slot: _parse(slot["starts_at"])))
    if plan_ok is not None and not plan_ok(placed):
        return None
    return placed


def plan_options(durations: list[int], slots_for: SlotsFor, accepts: Accepts | None = None, limit: int = MAX_OPTIONS, plan_ok: PlanOk | None = None, not_before: datetime | None = None, min_gap: timedelta = MIN_OPTION_GAP) -> list[list[Slot]]:
    """Up to `limit` complete plans, earliest first and spread over the day (at least `min_gap` between the first pet's
    starts). `not_before` drops starts earlier than that moment (the customer asked for the afternoon, say)."""
    first_starts = sorted({_parse(slot["starts_at"]) for slot in slots_for(durations[0], [])})
    options: list[list[Slot]] = []
    last_kept: datetime | None = None
    for start in first_starts:
        if not_before is not None and start < not_before:
            continue
        if last_kept is not None and start - last_kept < min_gap:
            continue
        plan = plan_group(durations, start, slots_for, accepts, plan_ok)
        if plan is not None:
            options.append(plan)
            last_kept = start
        if len(options) >= limit:
            break
    return options
