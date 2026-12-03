"""Ephemeral, template-backed characters for server-controlled activities.

No database writes, player gear copies, or scaling from the owner's combat stats.
"""
from __future__ import annotations

import random
from datetime import datetime
from typing import Any

from ..domain.models import Account, BagType, Building, Character, GameServer, Hero, Item, Job, PlayerSnapshot, PlayerSystems, Star, StarBag
from ..templates.repository import GameTemplates, Row
from . import bag, rules
from .arena import NAMES, copy_hero

# Normal combat equipment; secondary progression is generated separately.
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
        rows = [row for row in rows if _number(row, "NeedGrades") >= tier - 5]
        best_profile = max(_number(row, "Profile") for row in rows)
        # A sparse catalog may omit Profile entirely (treated as zero).
        # Retain the best available tier even when all candidates are zero.
        minimum_profile = min(best_profile, max(1, best_profile - 1))
        rows = [row for row in rows if _number(row, "Profile") >= minimum_profile]
        rows.sort(key=lambda row: (
            sum(max(0, _number(row, stat)) for stat in rules.STAT_KEYS.split()),
            _number(row, "TemplateId"),
        ))
        for pos in bag.HERO_SLOTS[son]:
            q = min(1.0, max(0.0, quality + rng.uniform(-0.15, 0.15)))
            row = rows[round(q * (len(rows) - 1))]
            enhance = min(_number(row, "StrengthenMax"), max(0, round(leader.grades * (0.15 + q * 0.22))))
            item = Item(
                leader.character_id, _number(row, "TemplateId"), bag_type=BagType.HERO,
                object_id=leader.id, pos=pos, strengthen_grade=enhance,
            )
            item.random_skills = bag.roll_random_skills(templates, item.template_id, rng)
            snap.items.append(item)


def _progression(snap: PlayerSnapshot, templates: GameTemplates, rng: random.Random, quality: float) -> None:
    """Generate legal secondary progression, not a multiplier on final combat stats."""
    c = snap.character
    grade = c.grades
    job = rules.job_type(c.job)
    if grade >= 20:
        # Six normal gem families; use the class attack plus both defenses and HP.
        # The IDs and attributes come from the existing client item catalog.
        gem_level = min(9, max(1, round(grade / 6 * (0.7 + quality * 0.65))))
        c.store_grade = min(80, round(grade * quality * 0.85))
        families = (3 if job == 3 else 1, 2, 4, 6)
        for item in snap.items:
            row = templates.get("ItemTempInfos", item.template_id) or {}
            holes = min(3, max(_number(row, "Property1"), 1 + int(grade >= 25) + int(grade >= 35)))
            selected = list(families)
            # Always favor attack, alternate defensive sockets across pieces.
            tail = selected[1:]
            rng.shuffle(tail)
            selected = selected[:1] + tail
            joins = []
            for family in selected[:holes]:
                level = gem_level
                while level > 0:
                    tid = 2050000 + family * 100 + level
                    gem = templates.get("ItemTempInfos", tid)
                    if gem and gem.get("SonType") == "205" and _number(gem, "NeedGrades") <= grade:
                        break
                    level -= 1
                joins.append(tid if level else 0)
            item.joins = joins + [-1] * (4 - len(joins))

    if grade >= 20:
        desired = min(10, max(1, round(grade * quality / 4)))
        for kind, field in rules.GUILD_SKILL_FIELDS.items():
            if kind == rules.GUILD_GOLD:
                continue
            levels = [_number(r, "Levels") for r in templates.find("ConsortiaLevelInfos", Types=kind)]
            setattr(c, field, max((level for level in levels if level <= desired), default=0))

    # One normal academy technology per effect; no advanced technologies at low levels.
    target = max(1, round(grade * (0.4 + quality * 0.4)))
    chosen: dict[int, Row] = {}
    for row in templates.find("BuildingTempInfos", MasterType=rules.TECH_ATTR):
        effect = templates.get("EffectTempInfos", _number(row, "Property1")) or {}
        kind = _number(effect, "PropertyType1")
        level = _number(row, "BuildingGrade")
        if kind not in rules.HERO_TECH or not 0 < level <= target:
            continue
        if max(_number(row, "NeedGrades"), _number(row, "PlayerGrades"),
               _number(effect, "PlayerGrade")) > grade:
            continue
        if level > _number(chosen.get(kind, {}), "BuildingGrade"):
            chosen[kind] = row
    snap.buildings.extend(Building(c.id or 0, _number(row, "TemplateId")) for row in chosen.values())

    # Astral slots and unique families follow the same rules as normal equipment.
    stats = ("MagicAttack" if job == 3 else "Attack", "Defence", "MagicDefence", "Live", "Parry", "ForceHit")
    for pos, stat in enumerate(stats[:min(8, grade // 10)]):
        candidates = [
            row for row in templates.rows("starTempInfos")
            if _number(row, stat) > 0 and 2 <= _number(row, "Profile") <= 5
            and _number(row, "NeedGrades") <= grade
            and not any(
                (templates.get("starTempInfos", s.template_id) or {}).get("MasterType") == row.get("MasterType")
                for s in snap.stars
            )
        ]
        if candidates:
            candidates.sort(key=lambda row: (_number(row, stat), _number(row, "TemplateId")))
            row = candidates[round(quality * (len(candidates) - 1))]
            snap.stars.append(Star(c.id or 0, _number(row, "TemplateId"),
                                   bag_type=StarBag.EQUIP, pos=pos,
                                   grade=min(10, max(1, round(grade * quality / 5)))))


def generate_character(
    templates: GameTemplates, server: GameServer, now: datetime, *,
    grade: int, job: Job, name: str, seed: str, quality: float = 0.65,
) -> PlayerSnapshot:
    """Build a standalone in-memory snapshot using ordinary hero/equipment rules.

    IDs here are local placeholders; activities assign their own public IDs.
    """
    rng = random.Random(seed)
    quality = min(1.0, max(0.0, quality))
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
    _progression(snap, templates, rng, quality)
    character.fighting_capacity = rules.leader_stats(snap, templates, now).fighting_capacity
    return snap


def companion_snapshots(
    owner: PlayerSnapshot, templates: GameTemplates, now: datetime, count: int, *, seed: str,
) -> list[PlayerSnapshot]:
    """Cover missing classes first, then fill remaining seats with varied builds."""
    rng = random.Random(seed)
    own_class = rules.job_type(owner.character.job)
    jobs = [j for j in (1, 2, 3) if j != own_class]
    rng.shuffle(jobs)
    if count > len(jobs):
        jobs.extend([own_class])
    jobs.extend(rng.choice((1, 2, 3)) for _ in range(max(0, count - len(jobs))))
    names = rng.sample([n for n in NAMES if n != owner.character.nickname], min(count, len(NAMES) - 1))
    result = []
    for index, (job_type, name) in enumerate(zip(jobs, names)):
        job = Job(job_type + rng.choice((3, 3)))
        snap = generate_character(
            templates, owner.server, now, grade=owner.character.grades, job=job,
            name=name, seed=f"{seed}:{index}", quality=rng.uniform(0.72, 0.95),
        )
        result.append(snap)
    return result


def companion_party(
    owner: PlayerSnapshot, templates: GameTemplates, now: datetime, count: int, *, seed: str,
) -> list[dict[str, Any]]:
    return [copy_hero(snap, templates, now) | {"userPics": snap.character.job}
            for snap in companion_snapshots(owner, templates, now, count, seed=seed)]
