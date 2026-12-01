"""ID-based reward tables for ordinary SonType 206 containers.

The database catalog is reconstructed offline; no descriptions or localized
item names participate in an opening. Each opening rolls independently.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

KEY = "container_rewards"


def key(template_id: int) -> str:
    """Shard the settings by ID range to stay below MySQL TEXT size limits."""
    return f"{KEY}.{template_id // 100}"


def roll(definition: Any, n: int, known: Callable[[int], bool]) -> dict[int, int] | None:
    """Validate the whole definition, then roll n openings without changing inventory.

    fixed: [template ID, minimum count, maximum count]
    pools: chance [numerator, denominator], options [ID, min, max, weight]
    Optional unbound: positive item IDs granted without binding (default: bound).
    Each successful pool selects exactly one option. Independent pools allow
    guaranteed rewards plus optional bonuses. All estimates carry provenance.
    """
    if not isinstance(definition, dict) or n <= 0:
        return None
    fixed, pools = definition.get("fixed"), definition.get("pools")
    if not isinstance(fixed, list) or not isinstance(pools, list) or not (fixed or pools):
        return None

    unbound = definition.get("unbound", [])
    if not isinstance(unbound, list) or any(type(t) is not int or t <= 0 or not known(t) for t in unbound):
        return None

    def valid(entry: Any, length: int) -> bool:
        if not isinstance(entry, list) or len(entry) != length or any(type(x) is not int for x in entry):
            return False
        tid, low, high = entry[:3]
        return known(tid) and 0 < low <= high and (length == 3 or entry[3] > 0)

    if not all(valid(entry, 3) for entry in fixed):
        return None
    for pool in pools:
        if not isinstance(pool, dict):
            return None
        chance, options = pool.get("chance"), pool.get("options")
        if (
            not isinstance(chance, list)
            or len(chance) != 2
            or any(type(x) is not int for x in chance)
            or not 0 <= chance[0] <= chance[1]
            or chance[1] <= 0
            or not isinstance(options, list)
            or not options
            or not all(valid(entry, 4) for entry in options)
        ):
            return None

    drops: dict[int, int] = {}

    def grant(entry: list[int]) -> None:
        tid, low, high = entry[:3]
        drops[tid] = drops.get(tid, 0) + (low if low == high else random.randint(low, high))

    for _ in range(n):
        for entry in fixed:
            grant(entry)
        for pool in pools:
            numerator, denominator = pool["chance"]
            if numerator == denominator or random.randrange(denominator) < numerator:
                options = pool["options"]
                grant(random.choices(options, weights=[e[3] for e in options], k=1)[0])
    return drops
