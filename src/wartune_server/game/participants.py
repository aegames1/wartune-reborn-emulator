"""Ephemeral, template-backed characters for server-controlled activities.

No database writes, player gear copies, or scaling from the owner's combat stats.
"""
from __future__ import annotations

import random
from datetime import datetime
from typing import Any

from ..domain.models import Account, BagType, Character, GameServer, Hero, Item, Job, PlayerSnapshot, PlayerSystems
from ..templates.repository import GameTemplates, Row
from . import bag, rules
from .arena import NAMES, copy_hero

# Normal equipment only; fashion and advanced systems can be added independently.
GEAR_TYPES = (101, 103, 104, 106, 107, 108)


def _number(row: Row, key: str) -> int:
    return int(row.get(key) or 0)


def _skills(hero: Hero, templates: GameTemplates, job: int, rng: random.Random) -> None:
    """Spend the normal skill budget on class-specific branches and valid upgrades."""
    rows = sorted(
        (r for r in templates.rows("SkillTempInfos") if r.get("MasterType") == str(job)),
        key=lambda r: _number(r, "TemplateId"),
    )
    learned = [int(x) for x in hero.skill_script.split(",") if x]
    while rules.skill_points(hero, templates, ",".join(map(str, learned))):
        current = {
            r.get("SonType"): (i, r)
            for i, skill in enumerate(learned)
            if (r := templates.get("SkillTempInfos", skill)) is not None
        }
        options: list[tuple[int | None, int]] = []
        new_branches: set[str | None] = set()
        for row in rows:
            if _number(row, "NeedPlayerGrade") > hero.grades:
                continue
            branch = row.get("SonType")
            tid = _number(row, "TemplateId")
            if not tid or tid in learned:
                continue
            if branch in current:
                index, prev = current[branch]
                if _number(prev, "NextTemplateId") == tid:
                    options.append((index, tid))
            elif _number(row, "Grades") == 1 and len(learned) < 5 and branch not in new_branches:
                options.append((None, tid))
                new_branches.add(branch)
        if not options:
            break
        index, tid = rng.choice(options)
        if index is None:
            learned.append(tid)
        else:
            learned[index] = tid
    hero.skill_script = ",".join(map(str, learned))
    rules.refresh_skill_point(hero, templates)


def _equip(snap: PlayerSnapshot, templates: GameTemplates, rng: random.Random, quality: float) -> None:
    leader = snap.leader
    assert leader is not None and leader.id is not None
    tpl = templates.hero(leader.template_id)
    for son in GEAR_TYPES:
        rows = [
            row for row in templates.rows("ItemTempInfos")
            if row.get("MasterType") == "1" and row.get("SonType") == str(son)
            and bag.fits_hero(snap, row, tpl.job, tpl.sex)
            and any(_number(row, stat) > 0 for stat in rules.STAT_KEYS.split())
        ]
        if not rows:
            continue
        # Choose from the highest available level tier, with quality controlling
        # the strength of the piece rather than inheriting the owner's equipment.
        tier = max(_number(row, "NeedGrades") for row in rows)
        rows = [row for row in rows if _number(row, "NeedGrades") == tier]
        rows.sort(key=lambda row: (
            sum(max(0, _number(row, stat)) for stat in rules.STAT_KEYS.split()),
            _number(row, "TemplateId"),
        ))
        for pos in bag.HERO_SLOTS[son]:
            q = min(1.0, max(0.0, quality + rng.uniform(-0.15, 0.15)))
            row = rows[round(q * (len(rows) - 1))]
            enhance = min(_number(row, "StrengthenMax"), max(0, round(leader.grades * q / 10)))
            snap.items.append(Item(
                leader.character_id, _number(row, "TemplateId"), bag_type=BagType.HERO,
                object_id=leader.id, pos=pos, strengthen_grade=enhance,
            ))


def generate_character(
    templates: GameTemplates, server: GameServer, now: datetime, *,
    grade: int, job: Job, name: str, seed: str, quality: float = 0.65,
) -> PlayerSnapshot:
    """Build a standalone in-memory snapshot using ordinary hero/equipment rules.

    IDs here are local placeholders; activities assign their own public IDs.
    """
    rng = random.Random(seed)
    grade = max(1, grade)
    tpl = templates.hero(job.value)
    character = Character(
        0, server.id, now, nickname=name, job=job.value, sex=int(job.sex),
        active=True, id=0, grades=grade,
    )
    hero = Hero(
        0, tpl.template_id, name, id=0, grades=grade, power=tpl.power,
        agility=tpl.agility, intellect=tpl.intellect, captain=tpl.captain,
        physique=tpl.physique, skill_script=tpl.skill_script,
    )
    for attr, per_level in rules.GROWTH[rules.job_type(job.value)].items():
        growth = per_level * (grade - 1)
        setattr(hero, attr, getattr(hero, attr) + growth)
        setattr(hero, f"{attr}_point", growth)
    snap = PlayerSnapshot(
        Account(name, "", now), server, character, heroes=[hero], systems=PlayerSystems(0),
    )
    _skills(hero, templates, tpl.job, rng)
    _equip(snap, templates, rng, quality)
    character.fighting_capacity = rules.leader_stats(snap, templates, now).fighting_capacity
    return snap


def companion_party(
    owner: PlayerSnapshot, templates: GameTemplates, now: datetime, count: int, *, seed: str,
) -> list[dict[str, Any]]:
    """Cover missing classes first, then fill remaining seats with varied builds."""
    rng = random.Random(seed)
    own_class = rules.job_type(owner.character.job)
    jobs = [j for j in (1, 2, 3) if j != own_class]
    rng.shuffle(jobs)
    jobs.extend(rng.choice((1, 2, 3)) for _ in range(max(0, count - len(jobs))))
    names = rng.sample([n for n in NAMES if n != owner.character.nickname], min(count, len(NAMES) - 1))
    result = []
    for index, (job_type, name) in enumerate(zip(jobs, names)):
        job = Job(job_type + rng.choice((0, 3)))
        snap = generate_character(
            templates, owner.server, now, grade=owner.character.grades, job=job,
            name=name, seed=f"{seed}:{index}", quality=rng.uniform(0.5, 0.8),
        )
        result.append(copy_hero(snap, templates, now) | {"userPics": job.value})
    return result
