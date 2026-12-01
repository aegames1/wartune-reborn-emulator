"""Resolve source portal alternatives once per dungeon run (shared by a party)."""
from __future__ import annotations

import random
from collections.abc import Mapping
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .campaign import CampaignMap, StageRun


def portal_target(target: int | list[int], camp: int, maps: tuple[int, ...], choices: dict[int, int]) -> int | None:
    if not isinstance(target, list):
        return int(target)
    options = [mid for mid in dict.fromkeys(target) if mid in maps and mid != camp // 100]
    if not options:
        return None
    if camp not in choices:
        choices[camp] = random.choice(options)
    return choices[camp] if choices[camp] in options else None


def enable_optional_portals(
    nodes: dict[int, dict[str, Any]], rules: Mapping[str, Any], choices: dict[int, int],
) -> None:
    """Roll once per party run; unlock the secret gate with the ordinary gate."""
    for raw, rule in rules.items():
        gate = int(raw)
        if gate not in nodes:
            continue
        if gate not in choices:
            choices[gate] = int(random.randrange(100) < rule['chance'])
        if choices[gate]:
            for node in nodes.values():
                if node['masterType'] != 42:
                    continue
                targets = str(node.get('param4', '')).split('|')
                if str(gate) not in targets and any(x.split(',')[0] == str(rule['unlock_gate']) for x in targets):
                    node['param4'] += f'|{gate}'


def revisit_map(run: StageRun | None, content: Mapping[str, Any], map_id: int) -> CampaignMap | None:
    """Restore live state only for explicitly configured return destinations."""
    if run is None or str(map_id) not in content.get('return_spawns', {}):
        return None
    cached = run.visited_maps.get(map_id)
    if cached is not None:
        x, y = content['return_spawns'][str(map_id)]
        cached.pos = int(x), int(y)
    return cached


def remember_map(run: StageRun | None, content: Mapping[str, Any], current: CampaignMap) -> None:
    if run is not None and str(current.map_id) in content.get('return_spawns', {}):
        run.visited_maps[current.map_id] = current
