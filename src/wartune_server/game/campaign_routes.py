"""Resolve source portal alternatives once per dungeon run (shared by a party)."""
from __future__ import annotations

import random


def portal_target(target: int | list[int], camp: int, maps: tuple[int, ...], choices: dict[int, int]) -> int | None:
    if not isinstance(target, list):
        return int(target)
    options = [mid for mid in dict.fromkeys(target) if mid in maps and mid != camp // 100]
    if not options:
        return None
    if camp not in choices:
        choices[camp] = random.choice(options)
    return choices[camp] if choices[camp] in options else None
