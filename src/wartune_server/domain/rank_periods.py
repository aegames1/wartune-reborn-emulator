"""Persisted EXP and charm gains; no historical gains are fabricated on upgrade."""
from datetime import datetime, timedelta

from . import gameday
from .models import Character, EventState
from .repositories import UnitOfWork

PREFIX = "leaderboard:"
MAX_INT = 2**31 - 1  # event_states.value is a SQL Integer; large EXP totals use text


def periods(now: datetime) -> tuple[str, str]:
    day = gameday.game_day(now)
    return day.isoformat(), (day - timedelta(days=day.weekday())).isoformat()


def _read(state: EventState, marker: str) -> int:
    stored, sep, overflow = state.text.partition("|")
    return (int(overflow) if sep else state.value) if stored == marker else 0


async def record(uow: UnitOfWork, before: Character, after: Character, now: datetime) -> None:
    gains = {"gp": after.total_gp - before.total_gp, "charm": after.charm - before.charm}
    if not any(n > 0 for n in gains.values()) or after.id is None or not after.active:
        return
    states = {s.key: s for s in await uow.events.by_character(after.id)}
    for metric, gain in gains.items():
        if gain <= 0:
            continue
        for window, marker in zip(("day", "week"), periods(now), strict=True):
            key = f"{PREFIX}{metric}:{window}"
            state = states.get(key)
            if state is None:
                state = EventState(after.id, key, now)
            total = _read(state, marker) + gain
            state.value = min(total, MAX_INT)
            state.text = f"{marker}|{total}" if total > MAX_INT else marker
            state.updated_at = now
            await uow.save(state)


def gains(states: list[EventState], now: datetime) -> dict[tuple[int, str], int]:
    day, week = periods(now)
    markers = {"day": day, "week": week}
    out: dict[tuple[int, str], int] = {}
    for state in states:
        if state.key.startswith(PREFIX):
            key = state.key.removeprefix(PREFIX)
            window = key.split(":")[-1]
            if window in markers and state.text.partition("|")[0] == markers[window]:
                out[state.character_id, key] = max(0, _read(state, markers[window]))
    return out
