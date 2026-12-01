"""Elemental Forest rules scoped to reconstructed encounters.

Source: 2016 Elemental Forest announcement, 7ROAD Reborn 2025 patch notes,
and Turkish web HeroAI/formation tables. Round and probability policies are
inferred where the original server's implementation is unavailable.
"""
from __future__ import annotations

import random
from collections.abc import Mapping
from typing import Any


def choose_boss(options: list[dict[str, Any]], camp: int, choices: dict[int, int]) -> dict[str, Any]:
    """Keep one selected hero across retries and members of the same run."""
    if camp not in choices:
        choices[camp] = random.randrange(len(options))
    return options[choices[camp]]


def immune(spec: Mapping[str, Any], living_id: int, magic: bool) -> bool:
    twins = spec.get('symbiosis') or {}
    return living_id == twins.get('magic_immune' if magic else 'physical_immune')


def revive_twin(spec: Mapping[str, Any], units: list[Any]) -> Any | None:
    """At a round boundary, revive only when exactly one twin survives."""
    twins = spec.get('symbiosis') or {}
    if not twins or not any(u.alive and u.side == 1 for u in units):
        return None
    pair = [u for u in units if u.living_id in twins.values()]
    if len(pair) != 2 or sum(u.alive for u in pair) != 1:
        return None
    fallen = next(u for u in pair if not u.alive)
    fallen.hp = fallen.max_hp
    return fallen


def scripted_skill(spec: Mapping[str, Any], unit: Any) -> int | None:
    """Use source AI sequences; interpret the HP and turn thresholds literally."""
    entry = next((h for h in spec.get('heroes', []) if h['livingId'] == unit.living_id), None)
    ai = (entry or {}).get('source_ai')
    if not ai:
        return None
    if ai['CrazySkill'] and ai['CrazyTurn'] and unit.turn >= ai['CrazyTurn']:
        return int(ai['CrazySkill'])
    if ai['BottomHp'] and ai['BottomSkills'] and unit.hp * 100 <= unit.max_hp * ai['BottomHp']:
        skills = ai['BottomSkills']
    else:
        skills = ai['Skills']
    return int(skills[unit.turn % len(skills)])


def completion_drop(pool: list[list[int]]) -> tuple[int, int]:
    """One weighted row from the source's AppearType 4 completion group."""
    item, count, _ = random.choices(pool, weights=[r[2] for r in pool])[0]
    return int(item), int(count)
