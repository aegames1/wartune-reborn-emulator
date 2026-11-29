"""Títulos (``AppellInfos``) e o 4484 ``AppellsMsg``.

(visto) em todas as capturas inglesas o 4484 traz 221 dos 225 títulos: os de ``Job`` 0 e os da classe do
jogador (a maga não recebe Top Archer/Top Knight/Warlord/Eagle Eye), na ordem de um HashMap Java de 1024 posições
(``id % 1024``, depois o id), todos com ``isGet`` falso e ``validDate`` 2000-01-01. O ``value`` é o progresso da
condição: só o 30 ("Love Thy Guild", CondtionType 10) saiu diferente de 0 no inglês (10, 11, 200, 240 na 171155,
a contribuição da guilda); o turco mostra 384 nos de Honor (CondtionType 7, o geste).
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta

from ..domain.models import ChallengeLog, Character, EventState, PlayerSnapshot
from ..protocol.messages import wartune_pb2 as pb
from ..templates.repository import GameTemplates, Row
from ..templates.title_bonuses import TITLE_LEVEL
from . import arena as ar
from . import events as ev
from . import maze as mz
from . import rules

HASH_BUCKETS = 1024
NO_DATE = "2000-01-01 00:00:00"
ALTAR, WILDS, SYLPH_ARENA = "1", "100", "26"
HONOR, GUILD_OFFER, OWN_ITEM = "7", "10", "22"  # AppellInfos.CondtionType
# contadores (Descript do template: "Accumulated 1000 Arena wins", "Cleared Lvl. 100 of the Forgotten Catacombs"...):
# o progresso é o número e o título sai com ``progress >= Para``
ARENA_WINS, FIELD_KILLS, GUILD_WAR_FIRST, ASTRAL_10, CATACOMBS, NECROPOLIS = "2", "3", "4", "6", "8", "9"
COUNTED = (
    ALTAR, HONOR, GUILD_OFFER, ARENA_WINS, FIELD_KILLS, GUILD_WAR_FIRST, ASTRAL_10, CATACOMBS, NECROPOLIS, "5", "12",
)
# posições de ranking ("#1 in Battle Rating Rankings", "Top 10 in Arena Rankings", "#2 in Fishing Points Ranking"): o
# progresso é a posição (0 = fora) e o título sai com ``0 < posição <= Para``; 26/40/41 pedem a posição exata (1, 2, 3)
POWER, POWER_ARCHER, POWER_KNIGHT, POWER_MAGE, ARENA_RANK, CROSS = "15", "16", "17", "18", "14", "21"
FISH, GEMS = "40", "41"
HONOR_RANK, MOUNT_RANK, CHARM_RANK, SYLPH_RANK = "13", "19", "20", "25"
RANKED = (
    POWER,
    POWER_ARCHER,
    POWER_KNIGHT,
    POWER_MAGE,
    ARENA_RANK,
    CROSS,
    HONOR_RANK,
    MOUNT_RANK,
    CHARM_RANK,
    SYLPH_RANK,
)
# rankings sem xml próprio: cada jogador grava a sua pontuação em ``rank:*`` (``scores``) no login e no 8597, e a
# posição sai de todas as linhas do servidor. shortcut: quem não entra fica com a última pontuação gravada
RANK_KEYS = {HONOR_RANK: "rank:honor", CHARM_RANK: "rank:charm", MOUNT_RANK: "rank:mount", SYLPH_RANK: "rank:sylph"}
BOSS_BLOW, GUILD_MASTER = "11", "12"  # "Struck the fatal blow to the World BOSS"; líder da guilda vencedora da guerra
EXACT = (FISH, GEMS, SYLPH_ARENA)
OWN_ONE = ("39", "202")  # ter o item/montaria ``Para`` ("Collect the mount Kitty UFO to activate the title")
OWN_SET = (OWN_ITEM, "203")  # ter todos os itens de ``Para``
# eventos dos contadores sem coluna própria (EventState.value, para sempre)
GUILD_WAR_WINS, GUILD_WAR_LOSSES = "guildwar:win", "guildwar:lose"  # matchWin/matchFailed da lista de membros
WILD_PREFIX = "title:wild:"
SYLPH_RANK_KEY = "title:sylph_week_rank"
KEYS = {
    ALTAR: "title:altar_kills",
    ARENA_WINS: "title:arena_wins",
    FIELD_KILLS: "title:field_kills",
    GUILD_WAR_FIRST: GUILD_WAR_WINS,
    BOSS_BLOW: "title:boss_blow",
    GUILD_MASTER: "title:guild_master",
}


def scores(snap: PlayerSnapshot, templates: GameTemplates) -> dict[str, int]:
    """As pontuações dos rankings ``RANK_KEYS``: honra (geste), charme, força da montaria em uso (soma dos 4
    atributos, ``rules.mount_stats``) e o melhor Sylph. TODO(inventado): o Sylph pelo nível do melhor pet (o cliente
    não mostra a fórmula do ranking)."""
    c = snap.character
    sylph = max((p.grade for p in snap.pets), default=0)
    mount = sum(rules.mount_stats(snap, templates).values())
    return {HONOR_RANK: c.geste, CHARM_RANK: c.charm, MOUNT_RANK: mount, SYLPH_RANK: sylph}


def count(snap: PlayerSnapshot, kind: str, now: datetime, n: int = 1) -> EventState:
    """+``n`` no contador de título ``kind`` (``KEYS``); devolve a linha para gravar."""
    st = ev.state(snap, KEYS[kind], now)
    st.value, st.updated_at = st.value + n, now
    return st


def wild_key(kind: int, level: int) -> str:
    return f"{WILD_PREFIX}{kind}:{level}"


def count_wild(
    snap: PlayerSnapshot, templates: GameTemplates, kind: int, level: int, now: datetime,
) -> EventState | None:
    """Count actual defeats independently of the daily loot cap."""
    if not any(
        row.get("Para", "").startswith(f"{kind},{level},")
        for row in templates.rows("AppellInfos")
        if row.get("CondtionType") == WILDS
    ):
        return None
    st = ev.state(snap, wild_key(kind, level), now)
    st.value += 1
    st.updated_at = now
    return st


def counter_unlocked(templates: GameTemplates, state: EventState) -> bool:
    """True on the exact kill that reaches a Wilds/Altar title threshold."""
    for row in templates.rows("AppellInfos"):
        kind = row.get("CondtionType")
        if kind == WILDS:
            boss_type, level, threshold = map(int, row["Para"].split(","))
            if state.key == wild_key(boss_type, level) and state.value == threshold:
                return True
        elif kind == ALTAR and state.key == KEYS[ALTAR] and state.value == int(row["Para"]):
            return True
    return False


def sylph_week_start(now: datetime) -> datetime:
    """Same ISO week boundary as arena.week (not the daily 05:00 reset)."""
    return (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def sylph_week_ranks(logs: Sequence[ChallengeLog], now: datetime) -> dict[int, int]:
    """Replay persisted weekly attack results, with the arena's zero floor.

    Defenders' history entries do not affect points. Break ties by character ID,
    like pet_board. Zero-point players do not qualify.
    """
    start = sylph_week_start(now)
    scores: dict[int, int] = {}
    for log in sorted(logs, key=lambda row: (row.created_at, row.id or 0)):
        if log.kind != ar.PETS or not log.is_attack or not start <= log.created_at <= now:
            continue
        scores[log.character_id] = max(0, scores.get(log.character_id, 0) + log.rank)
    ranked = sorted((cid for cid, score in scores.items() if score > 0), key=lambda cid: (-scores[cid], cid))
    return {cid: pos for pos, cid in enumerate(ranked[:3], 1)}


def sylph_position(snap: PlayerSnapshot, now: datetime) -> int:
    st = ev.peek(snap, SYLPH_RANK_KEY)
    return st.value if st is not None and st.text == ar.week(now) else 0


def counters(snap: PlayerSnapshot) -> dict[str, int]:
    """O progresso das condições contadas que vêm do próprio jogador (sem ranking)."""
    out = {k: st.value for k, key in KEYS.items() if (st := ev.peek(snap, key)) is not None}
    out[CATACOMBS], out[NECROPOLIS] = mz.record(snap, mz.CATACOMBS), mz.record(snap, mz.NECROPOLIS)
    out.update({st.key: st.value for st in snap.events if st.key.startswith(WILD_PREFIX)})
    out["5"] = snap.character.store_grade  # Soulmate: Soul Engraving level
    out[ASTRAL_10] = sum(st.grade >= 10 for st in snap.stars)  # "Own a Lvl. 10 Astral"
    return out


def _progress(c: Character, row: Row, extra: Mapping[str, int]) -> int:
    """Resolve scalar conditions and the Wilds composite (type, level, count)."""
    if row["CondtionType"] == WILDS:
        kind, level, _ = map(int, row["Para"].split(","))
        return extra.get(wild_key(kind, level), 0)
    if row["CondtionType"] == HONOR:
        return c.geste
    if row["CondtionType"] == GUILD_OFFER:
        return c.consortia_total_offer
    return extra.get(row["CondtionType"], 0)


def _got(row: Row, progress: int, owned: Collection[int]) -> bool:
    """(dedução do template) ``Para`` é o limiar das condições contadas ("Have at least 2000 Honor", "Guild Contribution
    of more than 100,000"), a posição máxima nos rankings ("Top 10") e, no 22, os itens que é preciso ter ("Has both
    Lover's Hat and Lover's Gown")."""
    para, kind = row.get("Para") or "", row["CondtionType"]
    if kind == BOSS_BLOW:  # Para = os chefes (5001,5002,5003): qualquer um deles
        return progress >= 1
    if kind == WILDS:
        return progress >= int(para.rsplit(",", 1)[1])
    if kind in COUNTED:
        return progress >= int(para)
    if kind in RANKED:
        return 0 < progress <= int(para)
    if kind in EXACT:
        return progress == int(para)
    if kind in OWN_SET:
        return all(int(t) in owned for t in para.split(",") if t)
    if kind in OWN_ONE:
        return int(para) in owned
    return False


RANK_CACHE = "title:rank_positions"


def rank_positions(snap: PlayerSnapshot) -> dict[str, int]:
    """Last authoritative ranking refresh, also available in offline snapshots."""
    st = ev.peek(snap, RANK_CACHE)
    if st is None or not st.text:
        return {}
    positions: dict[str, int] = json.loads(st.text)
    return positions


def owned_templates(snap: PlayerSnapshot, now: datetime) -> set[int]:
    """The same ownership check for the title packet and combat stats."""
    owned = {i.template_id for i in snap.items if not i.expired(now)}
    if snap.systems is not None:
        sy = snap.systems
        ends = {int(a): int(b) for a, b in (x.split(":") for x in sy.mount_expiry.split(",") if x)}
        owned.update(
            int(m) for m in sy.mount_avatars.split(",")
            if m and (int(m) not in ends or ends[int(m)] > now.timestamp())
        )
    return owned


def earned(c: Character, row: Row, progress: int, owned: Collection[int]) -> bool:
    return c.grades >= TITLE_LEVEL and _got(row, progress, owned)


def stat_bonuses(snap: PlayerSnapshot, templates: GameTemplates, now: datetime | None) -> list[Row]:
    """Stack every acquired title's property rows (not only the displayed title).

    The client AppellModel.getAdditionFromSkill sums even repeated skill IDs.
    Reborn's current AppellInfos has no Buffs and Time is zero on all rows;
    timed ranking/ownership titles follow the existing current eligibility.
    """
    c = snap.character
    if c.grades < TITLE_LEVEL:
        return []
    now = now or datetime.now(UTC)
    extra = counters(snap) | rank_positions(snap) | {SYLPH_ARENA: sylph_position(snap, now)}
    owned = owned_templates(snap, now)
    job = rules.job_type(c.job)
    result: list[Row] = []
    for row in templates.rows("AppellInfos"):
        if not row.get("Skills") or int(row.get("Job") or 0) not in (0, job):
            continue
        if not earned(c, row, _progress(c, row, extra), owned):
            continue
        for skill in filter(None, row["Skills"].split(",")):
            if prop := templates.get("SkillPropertyTempInfos", skill):
                result.append(prop)
    return result


def appells_msg(
    c: Character, templates: GameTemplates, owned: Collection[int] = (), extra: Mapping[str, int] | None = None
) -> pb.AppellsMsg:
    """``owned``: os templates dos itens do jogador (condição 22); ``extra``: o progresso por ``CondtionType``
    (``counters`` e as posições de ``handlers/events.title_ranks``)."""
    job = rules.job_type(c.job)
    rows = [r for r in templates.rows("AppellInfos") if int(r.get("Job") or 0) in (0, job)]
    rows.sort(key=lambda r: (int(r["TemplateId"]) % HASH_BUCKETS, int(r["TemplateId"])))
    msg = pb.AppellsMsg()
    for r in rows:
        progress = _progress(c, r, extra or {})
        # TODO(inventado): validDate de título ganho com ``Time`` (o inglês só mostrou títulos não ganhos)
        msg.appells.add(
            appellId=int(r["TemplateId"]), isGet=earned(c, r, progress, owned), value=str(progress), validDate=NO_DATE
        )
    return msg


def item_checks(templates: GameTemplates) -> int:
    """Quantos 4484 vão depois de um item ganho: (visto) 9 seguidos em toda a sessão inglesa (153200 #207-#215,
    231733 #266-#274), os 9 títulos de ``CondtionType`` 22 (ter o item ``Para``); o turco, com mais desses, manda 11."""
    return sum(r["CondtionType"] == OWN_ITEM for r in templates.rows("AppellInfos"))
