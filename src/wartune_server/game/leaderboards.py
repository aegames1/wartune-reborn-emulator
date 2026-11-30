"""Main rankings (SortController) and maze rankings, based on actual character state.

The client reads zlib-compressed XML from TEMPLATE_PATH, with historical spellings
such as nikcName and fightCapaity. Cross-server files currently mirror this server.
"""
from __future__ import annotations

import json
import zlib
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

from ..domain import gameday, rank_periods
from ..domain.models import BagType, Character, PlayerSnapshot, StarBag
from ..domain.repositories import UnitOfWork
from ..services.characters import CharacterService
from ..templates.repository import GameTemplates
from . import maze, rankings, rules

if TYPE_CHECKING:
    from .guild import Guilds
    from .session import OnlinePlayers

TOP = rankings.FIGHT_TOP


@dataclass
class Entry:
    character: Character
    power: int
    soul: int
    pets: list[dict[str, object]]
    vip: tuple[bool, int]
    attrs: dict[str, object]
    children: list[ET.Element]


def pet_row(snap: PlayerSnapshot, pet, templates: GameTemplates) -> dict[str, object]:
    # PetData.calculatefightPower and its four attack/defence getters.
    from .handlers.pets import pet_info, pet_items

    info = pet_info(pet, templates, pet_items(snap, pet))
    strength = info.power * info.powerApti
    intel = info.intel * info.intelApti
    armor = info.armor * info.armorApti
    power = (
        700 + 18 * strength // 10000 + 18 * intel // 10000
        + 9 * (armor + strength) // 10000 + 9 * (armor + intel) // 10000
        + info.bagAttack + info.bagMagicattack + info.bagDefence + info.bagMagicdefence
        + info.maxHp // 5
    )
    return dict(
        PetId=info.petId, TemplateId=info.templateId, PetName=info.petName,
        IsBinding=str(info.isBind).lower(), InitQuality=info.initQuality, Quality=info.quality,
        CurQualityGp=info.curQualityGp, CurGrade=info.curGrade, CurGp=info.curGp, TotalGp=info.totalGp,
        PowerApt=info.powerApti, IntelApt=info.intelApti, PhysiApt=info.physiApti, ArmorApt=info.armorApti,
        Power=info.power, Intel=info.intel, Physi=info.physi, Armor=info.armor,
        FireResi=info.fireResi, WaterResi=info.waterResi, ElectResi=info.electResi,
        WindResi=info.windResi, DarkResi=info.darkResi, LightResi=info.lightResi,
        FollowSkills=info.followSkills, ChangeSkills=info.changeSkills, FightCapacity=power,
    )


def _attrs(values: dict[str, object]) -> dict[str, str]:
    return {k: str(v) for k, v in values.items()}


def _element(tag: str, values: dict[str, object]) -> ET.Element:
    return ET.Element(tag, _attrs(values))


def _details(snap: PlayerSnapshot, templates: GameTemplates, now: datetime) -> tuple[int, dict[str, object], list[ET.Element]]:
    leader = snap.leader
    if leader is None:
        return snap.character.fighting_capacity, {}, []
    stats = rules.leader_stats(snap, templates, now)
    # Use the same derived stats as the normal character sheet.
    from .builders.login import hero_info

    info = hero_info(leader, snap.character.id or 0, stats, rules.talent_points(leader, templates))
    attrs: dict[str, object] = {"HideFashion": str(leader.hide_fashion).lower()}
    # The HeroInfo protobuf and XML do not always use the same field names.
    for xml, names in {
        "totalPhyAttack": ("attack", "phyAttack"),
        "totalPhyDefence": ("defence", "phyDefence"),
        "totalMagicAttack": ("magicAttack",),
        "totalMagicDefence": ("magicDefence",),
        "live": ("live",),
        "parry": ("parry",),
        "totalForceHit": ("forceHit",),
        "totalConatArmy": ("conat",),
        "Tenacity": ("tenacity",),
        "Strength": ("strength",),
        "power": ("power",),
        "agility": ("agility",),
        "intellect": ("intellect",),
        "captain": ("captain",),
        "physique": ("physique",),
    }.items():
        for name in names:
            if name in info.DESCRIPTOR.fields_by_name:
                attrs[xml] = getattr(info, name)
                break
    children = []
    for item in snap.items:
        if item.bag_type not in (BagType.HERO, BagType.HONOR) or item.object_id != leader.id:
            continue
        children.append(_element("Item", dict(
            id=item.id or 0, pos=item.pos, objectId=item.object_id, bagType=item.bag_type,
            templateId=item.template_id, strengthenGrade=item.strengthen_grade,
            join1=item.join_1, join2=item.join_2, join3=item.join_3, join4=item.join_4,
            randomSkill1=item.random_skill, randomSkill2=item.random_skill_2,
            randomSkill3=item.random_skill_3, randomSkill4=item.random_skill_4,
            randomSkill5=item.random_skill_5,
        )))
    for star in snap.stars:
        if star.bag_type == StarBag.EQUIP:
            children.append(_element("StarInfo", dict(
                id=star.id or 0, userId=snap.character.id or 0, bagType=star.bag_type,
                pos=star.pos, templateId=star.template_id, grade=star.grade, gp=star.gp,
            )))
    for pet in snap.pets:
        if pet.is_fight and not pet.held:
            children.append(_element("PetInfo", pet_row(snap, pet, templates)))
    return stats.fighting_capacity, attrs, children


async def collect(characters: CharacterService, server_id: int, clock, templates: GameTemplates,
                  online: OnlinePlayers | None = None) -> tuple[list[Entry], dict[tuple[int, str], int], list]:
    async def query(uow: UnitOfWork):
        return (
            await uow.characters.ranked_characters(server_id),
            await uow.events.by_prefix(server_id, rank_periods.PREFIX),
            await uow.events.by_prefix(server_id, rankings.VIP_KEY),
            [s for kind in maze.KINDS for s in await uow.events.by_prefix(server_id, kind.key)],
        )

    chars, periods, vips, towers = await characters.read(query)
    now = clock.now()
    vip_of = rankings.vips_of(vips, clock)
    from .handlers.systems import avatar_msg

    result = []
    for c in chars:
        if c.id is None:
            continue
        session = online.get(c.id) if online is not None else None
        snap = session.snapshot if session is not None else None
        if snap is None:
            snap = await characters.snapshot(c.id)
        power, attrs, children = _details(snap, templates, now)
        soul = avatar_msg(snap, templates, now).soulScore
        pets = [pet_row(snap, pet, templates) for pet in snap.pets if not pet.held]
        result.append(Entry(c, power, soul, pets, vip_of(c.id), attrs, children))
    return result, rank_periods.gains(periods, now), towers


def _score(entry: Entry, key: str, gains: dict[tuple[int, str], int]) -> int:
    c = entry.character
    if key == "power":
        return entry.power
    if key == "gp":
        return c.total_gp
    if key == "honor":
        return c.geste
    if key == "charm":
        return c.charm
    if key == "soul":
        return entry.soul
    if key == "pet":
        return max((int(p["FightCapacity"]) for p in entry.pets), default=0)
    return gains.get((c.id or 0, key), 0)


def ordered(entries: list[Entry], key: str, gains: dict[tuple[int, str], int]) -> list[Entry]:
    rows = sorted(entries, key=lambda e: (-_score(e, key, gains), e.character.id or 0))
    return [e for e in rows if _score(e, key, gains) > 0 or key in ("gp", "power")]


def positions(entries: list[Entry], gains: dict[tuple[int, str], int]) -> dict[str, dict[int, int]]:
    return {
        key: {e.character.id or 0: i for i, e in enumerate(ordered(entries, key, gains), 1)}
        for key in ("power", "gp", "honor", "charm", "soul", "pet", "gp:day", "gp:week", "charm:day", "charm:week")
    }


PLAYER_BOARDS = (
    ("fight.xml", "PlayerFight", "power"),
    ("total.xml", "TotalAdd", "gp"),
    ("day.xml", "DayAdd", "gp:day"),
    ("week.xml", "WeekAdd", "gp:week"),
    ("geste.xml", "PlayerGeste", "honor"),
    ("totalcharm.xml", "CharmTotalAdd", "charm"),
    ("daycharm.xml", "CharmDayAdd", "charm:day"),
    ("weekcharm.xml", "CharmWeekAdd", "charm:week"),
    ("soulscore.xml", "SoulScoreTotalAdd", "soul"),
)


def _root(now: datetime) -> ET.Element:
    root = ET.Element("list")
    root.append(_element("info", {"createDate": gameday.local(now).strftime("%Y-%m-%d %H:%M:%S")}))
    return root


def _body(root: ET.Element) -> bytes:
    return zlib.compress(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def _player_attrs(e: Entry, guilds: Guilds, ranks: dict[str, dict[int, int]], key: str,
                  gains: dict[tuple[int, str], int]) -> dict[str, object]:
    c, cid = e.character, e.character.id or 0
    vip, kind = e.vip
    guild = rankings._guild_name(guilds, cid)
    attrs = dict(e.attrs)
    attrs.update(
        orderId=ranks[key][cid], userid=cid, nikcName=c.nickname or "", job=c.job, grades=c.grades,
        serverId=c.server_id, gp=_score(e, key, gains) if key.startswith("gp") else c.total_gp,
        CurrentGp=c.total_gp, fightCapaity=e.power, ConsortiaName=guild, constainName=guild,
        IsVip=str(vip).lower(), VipType=kind,
        gpOrde=ranks["power" if key == "power" else key].get(cid, 0),
        CurrentOrder=ranks["honor" if key == "honor" else "gp"].get(cid, 0),
        charmOrder=ranks["charm"].get(cid, 0), CurrentGeste=c.geste, geste=c.geste,
        charm=_score(e, key, gains) if key.startswith("charm") else c.charm, totalCharm=c.charm,
        CurrentSoulScore=e.soul,
    )
    return attrs


def build(entries: list[Entry], gains: dict[tuple[int, str], int], towers: list, guilds: Guilds,
          server_id: int, now: datetime) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    ranks = positions(entries, gains)
    for filename, tag, key in PLAYER_BOARDS:
        root = _root(now)
        for e in ordered(entries, key, gains)[:TOP]:
            row = _element(tag, _player_attrs(e, guilds, ranks, key, gains))
            row.extend(e.children)
            root.append(row)
        files[filename] = _body(root)

    powers = {e.character.id: e.power for e in entries}
    guild_power = {
        g.id: sum(powers.get(m.character_id, 0) for m in guilds.members_of(g.id or 0))
        for g in guilds.guilds.values()
    }
    for filename, tag, key in (
        ("constain.xml", "orderItems", lambda g: (-g.levels, -g.total_offer, g.id or 0)),
        ("constainfight.xml", "fightItems", lambda g: (-guild_power[g.id], g.id or 0)),
    ):
        root = _root(now)
        for i, guild in enumerate(sorted(guilds.guilds.values(), key=key)[:TOP], 1):
            root.append(_element(tag, dict(
                orderId=i, ConsortiaName=guild.name, Levels=guild.levels, Offer=guild.offer,
                FightPower=guild_power[guild.id], serverId=server_id,
            )))
        files[filename] = _body(root)

    root = _root(now)
    pets = [(e, p) for e in entries for p in e.pets]
    pets.sort(key=lambda ep: (-int(ep[1]["FightCapacity"]), ep[0].character.id or 0, int(ep[1]["PetId"])))
    for i, (e, pet) in enumerate(pets[:TOP], 1):
        c = e.character
        root.append(_element("PetCapabilityRankInfo", pet | dict(
            Rank=i, NickName=c.nickname or "", UserId=c.id or 0, serverId=c.server_id,
            IsVip=str(e.vip[0]).lower(), VipType=e.vip[1],
        )))
    files["petfightcapacityrank.xml"] = _body(root)

    # Cross-server UI expects a separate path. No fake competitors.
    files.update({"cross/" + name: body for name, body in files.items() if name != "petfightcapacityrank.xml"})
    by_id = {e.character.id: e for e in entries}
    for kind, filename in zip(maze.KINDS, ("tower.xml", "tower2.xml"), strict=True):
        records = []
        for st in towers:
            if st.key == kind.key and st.character_id in by_id and st.text:
                data = json.loads(st.text)
                if int(data.get("record", 0)) > 0:
                    records.append((-int(data["record"]), data.get("record_at", ""), st.character_id))
        root = ET.Element("list")
        for floor, _, cid in sorted(records)[:TOP]:
            e = by_id[cid]
            c = e.character
            root.append(_element("item", dict(
                userId=cid, job=c.job, nickName=c.nickname or "", consortiaName=rankings._guild_name(guilds, cid),
                towerOrder=maze.position(towers, cid, kind), towerIndex=-floor,
                grades=c.grades, fightingCapacity=e.power, IsVip=str(e.vip[0]).lower(), VipType=e.vip[1],
            )))
        files[filename] = _body(root)
    return files
