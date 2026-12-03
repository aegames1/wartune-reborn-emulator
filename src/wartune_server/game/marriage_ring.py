"""Wedding ring progression, using the original type-36 upgrade templates."""

from __future__ import annotations

import json
import random
from collections.abc import Callable

from ..domain.models import Marriage, MarriageState, PlayerSnapshot
from ..templates.repository import GameTemplates, Row

MAX_GRADE = 9
EXP_PER_HEART = 10
LUCKY_CHANCE = 0.10
LUCKY_MULTIPLIER = 4
HEART = 208036


def progress(m: Marriage | None, cid: int) -> tuple[int, int]:
    if m is None or m.state != MarriageState.MARRIED:
        return 0, 0
    data = json.loads(m.couple) if m.couple else {}
    ring = data.get("rings", {}).get(str(cid), {})
    return int(ring.get("grade", 1)), int(ring.get("gp", 0))


def row(templates: GameTemplates, grade: int) -> Row | None:
    return next(templates.find("UpGradeTempInfos", Types="36", Grades=grade), None)


def advance(
    templates: GameTemplates, grade: int, gp: int, happy: int, attempts: int,
    *, lucky_chance: float = LUCKY_CHANCE, roll: Callable[[], float] = random.random,
) -> tuple[int, int, int]:
    """Return grade, progress and units used; stop at a satisfaction gate or maximum grade."""
    used = 0
    while used < attempts and grade < MAX_GRADE:
        target = row(templates, grade + 1)
        if target is None:
            break
        need = int(target.get("Data") or 0)
        satisfaction = int(target.get("TemplateId") or 0)
        if need <= 0 or (gp >= need and happy < satisfaction):
            break
        gp += EXP_PER_HEART * (LUCKY_MULTIPLIER if roll() < lucky_chance else 1)
        used += 1
        if gp >= need:
            if happy < satisfaction:
                gp = need
                break
            grade += 1
            gp = 0 if grade == MAX_GRADE else gp - need
    return grade, gp, used


def stat_bonuses(snap: PlayerSnapshot, templates: GameTemplates) -> list[Row]:
    grade, _ = progress(snap.marriage, snap.character.id or 0)
    if not grade or (upgrade := row(templates, grade)) is None:
        return []
    bonus = templates.get("SkillPropertyTempInfos", int(upgrade.get("ActiveObject") or 0))
    return [bonus] if bonus is not None else []
