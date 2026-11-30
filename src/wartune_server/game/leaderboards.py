"""Main rankings (SortController) and maze rankings, based on actual character state.

The client reads zlib-compressed XML from TEMPLATE_PATH, with historical spellings
such as nikcName and fightCapaity. Cross-server files currently mirror this server.
"""
from __future__ import annotations

import json
import zlib

import structlog
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

from ..domain import gameday, rank_periods
from ..domain.models import BagType, Character, EventState, Pet, PlayerSnapshot, StarBag
from ..domain.repositories import UnitOfWork
from ..services.characters import CharacterService
from ..services.clock import Clock
from ..templates.repository import GameTemplates
from . import maze, rankings, rules

if TYPE_CHECKING:
    from .guild import Guilds
    from .session import OnlinePlayers

TOP = rankings.FIGHT_TOP
log = structlog.get_logger(__name__)


@dataclass
class Entry:
    character: Character
    power: int
    soul: int
    pets: list[dict[str, object]]
    vip: tuple[bool, int]
    attrs: dict[str, object]
    children: list[ET.Element]
    pet_equipment: dict[int, list[ET.Element]]


def pet_row(snap: PlayerSnapshot, pet: Pet, templates: GameTemplates) -> dict[str, object]:
    # PetData.calculatefightPower and its four attack/defence getters.
    from .handlers.pets import pet_info, pet_items

    info = pet_info(pet, templates, pet_items(snap, pet))
    return dict(
        PetId=info.petId, TemplateId=info.templateId, PetName=info.petName,
        IsBinding=str(info.isBind).lower(), InitQuality=info.initQuality, Quality=info.quality,
        CurQualityGp=info.curQualityGp, CurGrade=info.curGrade, CurGp=info.curGp, TotalGp=info.totalGp,
        PowerApt=info.powerApti, IntelApt=info.intelApti, PhysiApt=info.physiApti, ArmorApt=info.armorApti,
        Power=info.power, Intel=info.intel, Physi=info.physi, Armor=info.armor,
        FireResi=info.fireResi, WaterResi=info.waterResi, ElectResi=info.electResi,
        WindResi=info.windResi, DarkResi=info.darkResi, LightResi=info.lightResi,
        FollowSkills=info.followSkills, ChangeSkills=info.changeSkills, FightCapacity=info.fightingCapacity,
    )


def _pet_element(tag: str, values: dict[str, object], equipment: list[ET.Element]) -> ET.Element:
    row = _element(tag, values)
    row.extend(equipment)
    return row


def _pet_equipment(snap: PlayerSnapshot, pet: Pet) -> list[ET.Element]:
    from .handlers.pets import pet_items

    return [_element("PetItemInfo", dict(
        TemplateId=i.template_id, Pos=i.pos, IsBinds=str(i.is_binds).lower(),
        Join1=i.join_1, Join2=i.join_2, Join3=i.join_3, Join4=i.join_4,
        RandomSkill1=i.random_skill, RandomSkill2=i.random_skill_2, RandomSkill3=i.random_skill_3,
        RandomSkill4=i.random_skill_4, RandomSkill5=i.random_skill_5, MouldGrade=i.mould_grade,
    )) for i in pet_items(snap, pet)]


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
    for xml, name in {
        "totalPhyAttack": "totalPhyAttack", "totalPhyDefence": "totalPhyDefence",
        "totalMagicAttack": "totalMagicAttack", "totalMagicDefence": "totalMagicDefence",
        "live": "totalLive", "parry": "totalParry", "totalForceHit": "totalForceHit",
        "totalConatArmy": "totalConatArmy", "Tenacity": "totalTenacity", "Strength": "totalStrength",
        "power": "totalPower", "agility": "totalAgility", "intellect": "totalIntellect",
        "captain": "totalCaptain", "physique": "totalPhysique",
    }.items():
        attrs[xml] = getattr(info, name)
    attrs["appellId"] = snap.character.appell_id
    attrs["StoreGrade"] = snap.character.store_grade
    children = []
    for item in snap.items:
        if item.bag_type not in (BagType.HERO, BagType.HONOR) or item.object_id != leader.id or item.expired(now):
            continue
        children.append(_element("Item", dict(
            id=item.id or 0, pos=item.pos, objectId=item.object_id, bagType=item.bag_type,
            templateId=item.template_id, strengthenGrade=item.strengthen_grade, isBinds=str(item.is_binds).lower(),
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
            children.append(_pet_element("PetInfo", pet_row(snap, pet, templates), _pet_equipment(snap, pet)))
    from .handlers.systems import avatar_msg, fight_add_msg, mount_info

    if (mount := mount_info(snap, templates)) is not None:
        children.append(_element("MountInfo", dict(
            PowerGrade=mount.power, IntellectGrade=mount.intellect, PhysiqueGrade=mount.physique,
            AgilityGrade=mount.agility, SoulScore=avatar_msg(snap, templates, now).soulScore,
            MountTempId=mount.mountTempId,
        )))
    if (card_add := fight_add_msg(snap, templates)) is not None:
        for card in card_add.singlefightadd:
            children.append(_element("PowCardFightInfo", dict(
                op=card.op, userId=snap.character.id or 0, camptype=card.campType, add=card.add,
            )))
    for (kind, pos), gems in rules.guard(rules.systems(snap)).items():
        if len(gems) == 3:
            children.append(_element("WatchInfo", dict(
                GridType=kind, GridPos=pos, Jion1=gems[0], Jion2=gems[1], Jion3=gems[2],
            )))
    return stats.fighting_capacity, attrs, children


async def collect(characters: CharacterService, server_id: int, clock: Clock, templates: GameTemplates,
                  online: OnlinePlayers | None = None) -> tuple[list[Entry], dict[tuple[int, str], int], list[EventState]]:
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
        try:
            session = online.get(c.id) if online is not None else None
            snap = session.snapshot if session is not None else None
            if snap is None:
                snap = await characters.snapshot(c.id)
            power, attrs, children = _details(snap, templates, now)
            soul = avatar_msg(snap, templates, now).soulScore
            pets = [pet_row(snap, pet, templates) for pet in snap.pets if not pet.held]
            equipment = {pet.id or 0: _pet_equipment(snap, pet) for pet in snap.pets if not pet.held}
            result.append(Entry(c, power, soul, pets, vip_of(c.id), attrs, children, equipment))
        except Exception:
            # A broken legacy character must not prevent every ranking file from being published.
            log.exception("ranking character detail failed", character_id=c.id)
            result.append(Entry(c, c.fighting_capacity, 0, [], vip_of(c.id), {}, [], {}))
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


def ranked_pets(entries: list[Entry]) -> list[tuple[Entry, dict[str, object]]]:
    pets = [(e, p) for e in entries for p in e.pets]
    return sorted(pets, key=lambda ep: (
        -int(ep[1]["FightCapacity"]), ep[0].character.id or 0, int(ep[1]["PetId"]),
    ))


def positions(entries: list[Entry], gains: dict[tuple[int, str], int]) -> dict[str, dict[int, int]]:
    out = {
        key: {e.character.id or 0: i for i, e in enumerate(ordered(entries, key, gains), 1)}
        for key in ("power", "gp", "honor", "charm", "soul", "gp:day", "gp:week", "charm:day", "charm:week")
    }
    # The client ranks individual sylphs, and the player's title uses their highest-ranked sylph.
    out["pet"] = {}
    for i, (entry, _) in enumerate(ranked_pets(entries), 1):
        out["pet"].setdefault(entry.character.id or 0, i)
    return out


@dataclass
class RankingSnapshot:
    at: datetime
    entries: list[Entry]
    gains: dict[tuple[int, str], int]
    towers: list[EventState]
    ranks: dict[str, dict[int, int]]

    def player(self, cid: int) -> dict[str, int]:
        return {key: rows.get(cid, 0) for key, rows in self.ranks.items()}


async def current(characters: CharacterService, guilds: Guilds, server_id: int, clock: Clock,
                  templates: GameTemplates, online: OnlinePlayers, *, force: bool = False,
                  player_id: int | None = None) -> RankingSnapshot:
    """Shared one-minute cache. A newly registered player must not wait for the first XML refresh."""
    async with online.leaderboard_lock:
        cached = online.leaderboard_snapshot
        now = clock.now()
        if (not force and cached is not None and 0 <= (now - cached.at).total_seconds() < 60
                and rank_periods.periods(now) == rank_periods.periods(cached.at)
                and (player_id is None or player_id in cached.ranks["power"])):
            return cached
        entries, gains, towers = await collect(characters, server_id, clock, templates, online)
        snapshot = RankingSnapshot(now, entries, gains, towers, positions(entries, gains))
        online.leaderboard_snapshot = snapshot
        guilds.ranking_powers = {e.character.id or 0: e.power for e in entries}
        return snapshot


def personal(online: OnlinePlayers, cid: int) -> dict[str, int]:
    snapshot = online.leaderboard_snapshot
    return snapshot.player(cid) if snapshot is not None else {}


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


def build(entries: list[Entry], gains: dict[tuple[int, str], int], towers: list[EventState], guilds: Guilds,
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
    for i, (e, pet) in enumerate(ranked_pets(entries)[:TOP], 1):
        c = e.character
        root.append(_pet_element("PetCapabilityRankInfo", pet | dict(
            Rank=i, NickName=c.nickname or "", UserId=c.id or 0, serverId=c.server_id,
            IsVip=str(e.vip[0]).lower(), VipType=e.vip[1],
        ), e.pet_equipment.get(int(pet["PetId"]), [])))
    files["petfightcapacityrank.xml"] = _body(root)

    # Cross-server UI expects a separate path. No fake competitors.
    files.update({"cross/" + name: body for name, body in files.items()})
    by_id = {e.character.id: e for e in entries}
    for kind, filename in zip(maze.KINDS, ("tower.xml", "tower2.xml"), strict=True):
        records = []
        for st in towers:
            if st.key == kind.key and st.character_id in by_id and st.text:
                try:
                    data = json.loads(st.text)
                    if int(data.get("record", 0)) > 0:
                        records.append((-int(data["record"]), str(data.get("record_at") or ""), st.character_id))
                except (ValueError, TypeError, AttributeError):
                    log.warning("invalid tower ranking record", character_id=st.character_id, key=st.key)
        root = ET.Element("list")
        rank, last = 0, None
        for index, (floor, record_at, cid) in enumerate(sorted(records)[:TOP], 1):
            if (floor, record_at) != last:
                rank, last = index, (floor, record_at)
            e = by_id[cid]
            c = e.character
            root.append(_element("item", dict(
                userId=cid, job=c.job, nickName=c.nickname or "", consortiaName=rankings._guild_name(guilds, cid),
                towerOrder=rank, towerIndex=-floor,
                grades=c.grades, fightingCapacity=e.power, IsVip=str(e.vip[0]).lower(), VipType=e.vip[1],
            )))
        files[filename] = _body(root)
    return files
