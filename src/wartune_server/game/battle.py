"""Batalha simulada no servidor, em tempo real (o cliente só toca o que recebe).

Relógio em quadros de 40 ms (25 fps) a partir do 156. Cada ação vai num 153 no quadro em que
acontece; mandar adiantado faz o cliente saltar o relógio. Detalhes do protocolo em
``docs/batalha.md``.

Modelo observado na captura: rodadas em que cada unidade viva age uma vez; ações do mesmo lado
começam com 12 quadros de diferença, a troca de lado e a rodada seguinte vêm ~9 quadros depois do
fim da última animação (``frameNum``); a primeira ação sai por volta do quadro 100. O herói do
jogador usa a ordem (10008) do cliente; sem ordem na vez dele, dá o golpe básico. Com ``spec["undying"]`` (as
lutas roteirizadas do tutorial e o chefe do mundo antes do ``killTurn``) o lado dele não morre; nas outras ele morre
e pode perder (visto: #1466 o herói
na masmorra 1021, #1657 e #1930 os três). Com ``spec["pvp"]`` o herói inimigo anuncia a skill no 75.
Sem herói do jogador (torneio de fadas) a luta é toda automática e, depois de ``notice`` quadros,
o 4361 avisa que o dano sobe ``damageImprove`` %.

Dano pelos atributos reais (``damage``) e buffers de ``SkillBufferTempInfos`` (``Buff``): passivas do
herói (talento, destino, skills ``UseWay`` 2) entram no 157; os das skills, no golpe.
"""

from __future__ import annotations

import asyncio
import itertools
import random
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import structlog
from google.protobuf.json_format import ParseDict
from google.protobuf.message import Message

from ..protocol.messages import wartune_pb2 as pb
from ..services.clock import Clock
from ..templates.repository import GameTemplates, Row
from . import elemental_forest, taxas
from .builders.login import fmt_time

log = structlog.get_logger(__name__)

S_PREPARE, S_START, S_ATTACK, S_OVER, S_ORDER, S_STOP, S_NOTICE = 157, 156, 153, 154, 75, 69, 4361
S_VIEW_CLOSE = 4803  # U_CROSS_BATTLE_VIEW: fecha a tela de quem assiste
S_REINFORCE, S_LOAD_RES = 72, 4149
_WAVE_IDS = itertools.count(1)  # armyId do 4149
TRIAL_TYPE = 25  # battleType da Spire (cliente TrailCountView.isTrail)
SPIRE_CLEAR = 24  # (cliente) pular para além do 24 é "clear instantly"


def skip_to(layer: int, turns: int, battle_type: int) -> int:
    """O próximo andar ao vencer o ``layer`` com o chefe em ``turns`` turnos (cliente TrailCountView.refreshTurn).
    Spire (battleType 25): até 3 turnos pula para layer+4 ("Defeat within {0} turns to skip to Stage {1}");
    nos andares 1 e múltiplos de 5 abaixo de 36: até 5 turnos pula para layer+5 (o 1 vai para o 5)."""
    if battle_type == TRIAL_TYPE:
        return layer + 4 if turns <= 3 else layer + 1
    if layer < 36 and (layer % 5 == 0 or layer == 1) and turns <= 5:
        return 5 if layer == 1 else layer + 5
    return layer + 1


def _shuffled_waves(waves: Iterable[Iterable[Mapping[str, Any]]]) -> list[list[dict[str, Any]]]:
    """As ondas em ordem sorteada; os livingIds seguem a ordem nova (a primeira onda pega os menores). (visto) nó
    103105 da 1003: 171155 #2135/#3445 com 2032 e depois 2033, 153200 #444 com 2033 e depois 2032; nos três a
    primeira onda vem com livingId 6."""
    out = [[dict(s) for s in w] for w in waves]
    ids = sorted(s["livingId"] for w in out for s in w)
    random.shuffle(out)
    it = iter(ids)
    for w in out:
        for s in w:
            s["livingId"] = next(it)
    return out


S_AWAKE = 4600  # AwakeMsg: despertar do herói com mascote
MORPH, UNMORPH = 700001, 700002  # (cliente SelfAwakenView) transformar no mascote e desfazer

FRAME_SECONDS = 0.04
FIRST_ACTION = 100
SAME_SIDE_GAP = 12  # entre inícios de ações do mesmo lado
NEXT_GAP = 9  # depois do fim da animação: troca de lado ou rodada nova
ORDER_DELAY = 25  # ordem recebida -> golpe
QTE_GRACE_SECONDS = 0.25  # network allowance beyond the client timer
QTE_MIN_SECONDS = 0.35  # client sends success after a 400 ms animation
END_DELAY = 90  # último golpe -> 154
COUNTDOWN_MS = 60000
DAMAGE_HP, DAMAGE_SP = 6, 9  # DamageMsg.damageType: vida (bloodA), fúria (cliente BloodType)
VICTORY, DEFEAT = 3, 4  # PrepareOverLivingMsg.calcType = SkillTempInfo 3 "Victory!"/4 "Failure!"
ALL_ENEMIES, SELF = "3", "4"  # SkillTempInfo.AcceptObject
PASSIVE = "2"  # SkillTempInfo.UseWay: passiva (vira buffer no 157, não se usa)
MAGIC = "2"  # Hero magic; CountWay 1 and 3 are physical.
TROOP_MAGIC = "4"  # Priest, Angel and Warlock magic attacks (client SkillTempInfos).
SYLPH_MAGIC = {"10", "12", "18"}  # Magical elemental attacks, including Apollo HP-dependent skills.
SYLPH_IGNORE_DEFENCE = {"17", "18"}  # Physical/magical following skills explicitly ignore defence.
HEALING_MAGIC = "7"  # mage support skills: Restoration, Suntoria, Blessed Light
PLAYER_SIDE = 1
AUTO = 1  # AttackModeMsg.mode / BattlePrepareMsg.attackModel
TEAM_POS = (4, 7, 2, 5, 8)  # TODO(inventado) lugares dos outros jogadores no lado 1 (o 157 da captura não decodifica)
ORDER_TIMEOUT = 112  # PvP: espera a ordem até 4,5 s (castTime do herói) antes de agir sozinho
# HeroOrderMsg.castTime do herói inimigo, fixo por skill (visto: tutorial_en #1662, #1675, #1689 e os coliseus
# turcos 171155/215937/231733). Não sai dos frames do ActionTempInfos (33 frames -> 3500, 23 -> 4500, 27 -> 4900)
# Skill fora da tabela usa taxas.enemy_cast_ms (0135, 3500, o valor mais visto); aguarda dump: acrescentar a cada
# captura nova
ENEMY_CAST_MS = {10711: 3500, 10000: 4500, 10811: 4900, 20721: 3500, 20811: 3900, 30721: 3900, 30821: 4500, 31211: 3900}

# Fórmula de dano (visto tutorial_en, 153 contra os atributos do 150 e dos templates; docs/batalha.md):
# base = max((A - D) × defence_factor, A × floor); golpe = base × Parameter1/100 + Parameter2, ±spread,
# dividido pelos AttackTimes. Crítico (extraData & 1, cliente DannyAction) ×crit_damage; bloqueio (parry)
# ×block_damage. Chances (internet) https://breezewiki.discard.no/wartune/wiki/Statistics: 1 - 0,9995^pontos.
# O banco pode trocar qualquer chave (game_settings.battle_formula).
FORMULA: dict[str, float] = {
    "defence_factor": 0.5,
    "floor": 0.1,
    "spread": 0.08,
    "crit_base": 0.9995,
    "crit_damage": 1.5,
    "block_base": 0.9995,
    "block_damage": 0.75,
    # despertar: teto (cliente HeroRoleInfo.updateAwaken), ganho por ação/golpe e gasto no modo mascote (só turco:
    # exp_kitabi +250 depois de cada 153 do herói; peri_uyanis -150 a cada ação transformado; internet: wiki Sylph,
    # +250 e 3000 para despertar)
    "awake_max": 3000,
    "awake_gain": 250,
    "awake_cost": 150,
    # (cliente) PetFrame.help01: abaixo do nível 55 o despertar sobe devagar; TODO(inventado) quanto (a metade)
    "awake_level": 55,
    "awake_gain_low": 250,
    # TODO(inventado): resistência elemental. O cliente não calcula dano (só repassa fireResi..reduceResi no
    # HeroMsg/DebugBattleCreater); dedução: golpe de elemento × (1 - (resistência do alvo - ReduceResi do autor) /
    # resist_div), com o fator entre resist_min e resist_max (template: mascote 200 no próprio, -200 na fraqueza)
    "resist_div": 1000,
    "resist_min": 0.5,
    "resist_max": 1.5,
    # alvo e iniciativa: o cliente só reproduz o 153 (DebugBattleCreater e BattleModel.attackOrders não decidem nada;
    # nenhum XML/texto do mirror fala de ordem ou alvo). TODO(inventado): target_random = chance de o golpe de alvo
    # único ir num inimigo vivo sorteado (senão o de menor livingId); hero_first 1 põe o herói no início da rodada
    "target_random": 0.0,
    "hero_first": 0.0,
}
# PetTempInfos.PetType (= Property1 das gemas da guarda) -> coluna de resistência (conferido nos templates:
# Lvl. 1 Fire Resistance Crystal 101 FireResi; Pan 104 com WindResi 200)
PET_ELEMENT = {101: "FireResi", 102: "WaterResi", 103: "ElectResi", 104: "WindResi", 105: "DarkResi", 106: "LightResi"}
RESIST_KEYS = (*PET_ELEMENT.values(), "ReduceResi")
# SkillPropertyTempInfos -> atributo da luta (a vida, Live, vai no max_hp)
PROPERTY_STATS = {
    "Attack": "PhyAttack",
    "Defence": "PhyDefence",
    "MagicAttack": "MagicAttack",
    "MagicDefence": "MagicDefence",
    "ForceHit": "ForceHit",
    "Parry": "Parry",
}
STATS = ("PhyAttack", "PhyDefence", "MagicAttack", "MagicDefence", "ForceHit", "Parry")
TEMPLATE_STATS = dict(
    zip(STATS, ("Attack", "Defence", "MagicAttack", "MagicDefence", "ForceHit", "Parry"), strict=True)
)

# SkillBufferTempInfo.AttackType (nomes dos templates; o cliente só trata 19 como "restrito")
PATK, PDEF, MATK, MDEF, HP, RAGE, RECEIVED, CRIT, CRIT_DAMAGE = 1, 2, 3, 4, 5, 6, 15, 16, 17
STUN, CONFUSED, AMNESIA, DEALT, HP_PERCENT, DEALT2, IGNORE_PDEF, IGNORE_MDEF = 19, 38, 39, 20, 33, 40, 28, 29
RAGE_COST = 11  # redução do custo de fúria (Castinator e talentos)
HEALING_BOOST = 14  # Healing Empowerment: outgoing healing percentage
REVIVE = 37  # buffer 103 "Revive" (Sacred Nirvana): volta com ValuePercent % da vida (dedução)
NO_ACTION = {STUN, 101}  # 101 "昏迷，无法行动" (desmaio, não age)
STAT_BUFF = {"PhyAttack": PATK, "PhyDefence": PDEF, "MagicAttack": MATK, "MagicDefence": MDEF}
# AttackWay = cliente BufferEffectiveType/BufferActiveTime: 1 ao agir, 2 ao levar dano, 3 ao causar, 4 na hora
ON_ACTION, ON_HIT, ON_DEALT, AT_ONCE = 1, 2, 3, 4
CHANCE = re.compile(r"(\d+)% chance")


def _parse[M: Message](data: dict[str, Any], msg: M) -> M:
    # as specs levam chaves só do servidor ("attack", "stats", "defaultSkill"), fora do protobuf
    return ParseDict(data, msg, ignore_unknown_fields=True)


def damage(attack: float, defence: float, p1: int, p2: int, formula: Mapping[str, float] = FORMULA) -> float:
    """Golpe antes do sorteio: ``max((A - D) × fator, A × piso) × P1/100 + P2``. (visto) tutorial_en: maga
    MAtk 20 Lightning Bolt (102%+15) -> 25; Lancer 64 contra Def 66 -> 6; 10102 (84) skill 11 (150%) contra
    PDef 44 -> 30; cura (P1 0, P2 -50) -> -50."""
    base = max((attack - defence) * formula["defence_factor"], attack * formula["floor"])
    return base * p1 / 100 + p2


def resist_factor(unit: Unit, target: Unit, formula: Mapping[str, float] = FORMULA) -> float:
    """Multiplicador do golpe de elemento pela resistência do alvo menos o ReduceResi (Willpower) do autor."""
    if not unit.element:
        return 1.0
    base = target.resists.get(unit.element, 0)
    res = max(base - unit.resists.get("ReduceResi", 0), min(base, 0))  # a redução não passa de 0 (dedução)
    return min(formula["resist_max"], max(formula["resist_min"], 1 - res / formula["resist_div"]))


@dataclass
class Buff:
    """Um buffer de ``SkillBufferTempInfos`` sobre ``target`` (visto tutorial_en #1484-#1493 e o 30111).

    ``turn``: turnos que faltam; cai 1 a cada ação do portador e some no 0. Permanente (ValidCount -1)
    começa em -1 e segue negativo. ``see``: 0 novo, 1 em efeito, 2 removido (cliente BufferProcessType);
    ``way``: o último AttackWay executado (0 antes do primeiro)."""

    id: int
    row: Row
    source: int
    target: int
    turn: int
    see: int = 0
    way: int = 0
    damage: list[pb.DamageMsg] = field(default_factory=list)

    @property
    def kind(self) -> int:
        return int(self.row["AttackType"])

    @property
    def value(self) -> int:
        return int(self.row.get("AttackValue") or 0)

    @property
    def percent(self) -> int:
        return int(self.row.get("ValuePercent") or 0)

    @property
    def active(self) -> bool:
        return self.turn != 0

    def msg(self, battle_turns: bool = True) -> pb.BufferMsg:
        out = pb.BufferMsg(
            bufferId=self.id,
            templateId=int(self.row["Id"]),
            sourceId=self.source,
            targetId=self.target,
            curTurn=self.turn,
            execFrame=0,
            seeType=self.see,
            exeWay=self.way,
            pressedNum=1,
        )
        out.damage.extend(self.damage)
        if battle_turns:  # no 157 o oficial não manda maxTurn
            out.maxTurn = int(self.row["ValidCount"])
        return out


@dataclass
class Unit:
    living_id: int
    side: int
    hp: int
    skills: list[int]
    default_skill: int
    stats: dict[str, int]
    max_hp: int = 0
    is_player: bool = False
    sp: int = 0
    turn: int = 0
    hero: bool = False  # herói NPC (o PvP anuncia a skill dele no 75)
    reject: frozenset[int] = frozenset()  # GameHeroTemp.RejectType: tipos de buffer que não pegam
    element: str = ""  # coluna de resistência do golpe (mascote: PetType -> PET_ELEMENT); "" = sem elemento
    resists: dict[str, int] = field(default_factory=dict)  # FireResi..DarkResi e ReduceResi (guarda/template)

    true_damage: int = 0
    rage_per_action: int = 0
    will_destroyer: int = 0

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass
class SharedHp:
    """Vida de uma unidade que vive fora da luta (chefe do mundo: todo o servidor bate no mesmo). Antes de cada
    ação a vida da unidade vem de ``hp()``; o dano nela passa por ``hit()``, que devolve o que tirou de fato."""

    living_id: int
    hp: Callable[[], int]
    hit: Callable[[int], int]
    bonus: int = 0  # dano a mais por golpe do lado do jogador (moral do chefe)
    dealt: int = 0  # o que esta luta tirou


@dataclass(frozen=True, slots=True)
class PlayerHero:
    """O que a batalha precisa do herói do jogador (montado pela sessão).

    ``stats``: ``HeroStats.total``. ``passives``: skills passivas de talento e destino (viram buffers no 157,
    como as ``UseWay`` 2 da lista de skills). ``army``: pilhas da tropa (``outer_city.army_soldiers``) que
    trocam as do jogador na spec; ``None`` não mexe. ``once``: skills de runa, uma vez por batalha. ``pet``: o
    mascote em batalha (entrada do ``pets``, livingId posto pela luta; ``follow``: as skills com que ele age,
    ``change``: as do modo mascote). ``on_awake``: grava o despertar novo (ele passa de uma luta para outra)."""

    msg: pb.HeroMsg
    stats: Mapping[str, int]
    default_skill: int
    passives: tuple[int, ...] = ()
    army: tuple[dict[str, Any], ...] | None = None
    once: frozenset[int] = frozenset()
    pet: Mapping[str, Any] | None = None
    on_awake: Callable[[int], None] | None = None
    true_damage: int = 0
    rage_per_action: int = 0
    will_destroyer: int = 0

    @property
    def attack(self) -> int:
        return max(int(self.stats.get("PhyAttack", 0)), int(self.stats.get("MagicAttack", 0)))


def is_player_troop(templates: GameTemplates, soldier: Mapping[str, Any]) -> bool:
    """Pilha da tropa do jogador na spec: lado 1 e PawnTempInfos.MasterType 1 (os monstros são 101)."""
    row = templates.get("PawnTempInfos", soldier["tempId"]) or {}
    return soldier["side"] == PLAYER_SIDE and row.get("MasterType") == "1"


@dataclass(slots=True)
class QteCast:
    skill: int
    enhanced: int
    started: float
    deadline: float
    success: bool = False


class Battle:
    def __init__(
        self,
        spec: dict[str, Any],
        player: PlayerHero | None,
        templates: GameTemplates,
        clock: Clock,
        send: Callable[[int, Message], None],
        on_end: Callable[[Battle, bool], Awaitable[None]],
        shared: SharedHp | None = None,
        settings: Mapping[str, Any] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.id = str(uuid.uuid4())
        self.shared = shared
        self._kill_turn = int(spec.get("killTurn", 0))  # a ação do inimigo que mata o lado do jogador inteiro
        self.templates, self.clock = templates, clock
        self.formula = FORMULA | dict((settings or {}).get("battle_formula") or {})
        self._cast_ms = int(taxas.get(settings or {}, "enemy_cast_ms"))
        self.rng = rng or random.Random()
        self._out, self._on_end = send, on_end
        self.forfeit: Callable[[], Awaitable[None]] | None = None  # quem conduz caiu: fecha a luta (arena em grupo)
        self.joined: list[Any] = []  # reforços de jogador (``join``, 8255/8745): sessões que recebem o resto da luta
        self.viewers: list[Any] = []  # espectadores (8985, ``watch``): recebem tudo e o 4803 no fim
        self._t0: float | None = None  # time.monotonic() do 156
        self._paused_at: float | None = None
        self._paused_total = 0.0
        self.loaded = False
        self._late_player: Any = None
        self._late_wave_soldiers: list[dict[str, Any]] = []
        self.auto = spec["attackModel"] == AUTO
        self._order: tuple[int, int] | None = None  # (skillId, quadro em que chegou)
        self._order_frame: int | None = None  # quadro da ordem usada no golpe atual do herói
        self._qte: QteCast | None = None
        self._task: asyncio.Task[None] | None = None
        self.pvp = bool(spec.get("pvp"))
        self._notice: int | None = spec.get("notice")  # quadro do 4361 (só pets)
        self._improve = 0  # % de dano a mais depois do 4361
        self._skip = False  # finish(): resolve o resto sem esperar nem mandar 153
        self._player_msg = player.msg if player is not None else None
        self._once = set(player.once) if player is not None else set()
        self.spec = self._with_army(spec, player)
        self.pet_id = 0  # livingId do mascote do jogador (0: sem mascote, sem despertar)
        if player is not None and player.pet is not None:
            self.spec = self._with_pet(player, player.pet)
        self.buffs: list[Buff] = []
        self._rage_procs: dict[int, dict[int, int]] = {}
        self._buff_seq = 0  # bufferId: 1, 2... por batalha (visto #1466 e #1484)
        self.units = self._units(player)
        self._pending_revives: list[pb.WaitReviveMsg] = []
        twins = spec.get("symbiosis") or {}
        for unit in self.units:
            if unit.living_id not in twins.values():
                continue
            immunity = 65999 if unit.living_id == twins["physical_immune"] else 66000
            for template_id in (65998, immunity):
                buff = self._apply(unit, unit, template_id)
                if buff is not None:
                    buff.turn, buff.see = -1, 1
        self.layer = 1 if spec.get("trial") else 0  # andar da Spire (cliente ``BattleModel.trialLayer``)
        if self.layer or spec.get("ordered_hero_waves"):
            # Spire floors and explicitly linked boss forms retain source order.
            self._waves = [[dict(s) for s in w] for w in spec.get("reinforce", [])]
        else:
            self._waves = _shuffled_waves(spec.get("reinforce", []))
        self._wave = [u for u in self.units if u.side != PLAYER_SIDE]  # quem conta os turnos do pulo
        # cargas das Spire Runes (skill -> quantas), do ``HeroMsg.trials`` do jogador
        self.trials = {int(t.skillId): int(t.count) for t in player.msg.trials} if player is not None else {}
        self.rune_items = {int(item.skillTempId): item for item in player.msg.item} if player is not None else {}
        for item in self.rune_items.values():
            item.battleId = self.id
        self.player = next((u for u in self.units if u.is_player), None)
        self.wound = self.hurt = 0  # dano causado e sofrido pelo lado do jogador (relatório 137 da masmorra)
        if player is not None and self.player is not None:
            self._passives(self.player, [*player.msg.skillId, *player.passives])
        self.awake = player.msg.awake if player is not None else 0
        # PetFrame.help01 (cliente): "Before Lvl. 55, sylph awakening points increase slowly, after Lvl. 55 ... faster"
        low = player is not None and player.msg.grade < self.formula["awake_level"]
        self._awake_gain = int(self.formula["awake_gain_low" if low else "awake_gain"])
        self.morphed = False
        self._hit_awake = False  # já ganhou pelo golpe levado desde a última ação do herói
        self._hero_skills = list(self.player.skills) if self.player is not None else []
        self._change = list(player.msg.changeSkillId) if player is not None else []
        pet = player.pet if player is not None else None
        self._morph_passives = [s for s in (pet or {}).get("change", []) if not self._usable(s)]
        self._on_awake = player.on_awake if player is not None else None

    def send(self, code: int, msg: Message) -> None:
        """Para quem já estava na luta e para os reforços (``joined``)."""
        self._out(code, msg)
        self.viewers = [v for v in self.viewers if not v.gone.is_set()]  # espectador que caiu sai da lista
        for viewer in [*self.joined, *self.viewers]:
            if viewer is not self._late_player:
                viewer.send(code, msg)

    def watch(self, viewer: Any) -> bool:
        """Espectador entra (8985): o 157 com a vida de agora e, se já começou, o 156 (o cliente só anda com ele);
        daí recebe tudo o que a luta manda. TODO(inventado): nenhuma captura de assistir; o 156 com ``frame`` 0."""
        if not self.running or viewer in self.viewers:
            return False
        viewer.send(S_PREPARE, self.prepare_msg())
        if self._t0 is not None:
            viewer.send(S_START, pb.BattleStartMsg(frame=0, mainType=self.spec["battleType"], countDown=COUNTDOWN_MS))
        self.viewers.append(viewer)
        return True

    def unwatch(self, viewer: Any, close_type: int = 0) -> None:
        """Tira o espectador e fecha a tela dele: 4803 (cliente ``BattleViewManager.onCloseBattleViewHandler``:
        ``param1`` 1 vitória, 2 derrota, outro só sai; ``param7`` saída normal)."""
        if viewer in self.viewers:
            self.viewers.remove(viewer)
            viewer.send(S_VIEW_CLOSE, pb.SimplePropertyMsg(param1=close_type, param7=True))

    def release_viewers(self, won: bool) -> None:
        """Fim da luta: todos os espectadores recebem o 4803 (vitória/derrota do lado 1, o que eles viam)."""
        for viewer in list(self.viewers):
            self.unwatch(viewer, 1 if won else 2)

    @property
    def player_sp(self) -> int:
        return self.player.sp if self.player is not None else 0

    def troops(self) -> tuple[int, int] | None:
        """(vida que sobrou, vida do começo) das pilhas da tropa do jogador; ``None`` sem tropa na luta."""
        ids = {
            s["livingId"]: int(s.get("initHp", s["hp"]))
            for s in self.spec["soldiers"]
            if is_player_troop(self.templates, s)
        }
        if not ids:
            return None
        return sum(max(0, u.hp) for u in self.units if u.living_id in ids), sum(ids.values())

    @property
    def frame(self) -> int:
        """Quadro atual, pelo relógio (somar sleeps acumula erro; no Windows o sleep anda de 15,6 ms)."""
        if self._t0 is None:
            return 0
        now = self._paused_at if self._paused_at is not None else time.monotonic()
        return int((now - self._t0 - self._paused_total) / FRAME_SECONDS)

    @property
    def running(self) -> bool:
        """Começou e não acabou nem foi cancelada (sessão que caiu cancela a luta)."""
        return self._task is not None and not self._task.done()

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    # -- montagem --------------------------------------------------------------------------


    def _with_army(
        self, spec: dict[str, Any], player: PlayerHero | None
    ) -> dict[str, Any]:
        """Replace the player's troop stacks while preserving encounter IDs and positions."""
        if player is None or player.army is None:
            return spec

        # The friendly soldier entries in the encounter define the
        # positions and livingIds reserved for the player's army.
        slots = [
            s for s in spec["soldiers"]
            if s["side"] == PLAYER_SIDE
        ]
        if not slots:
            return spec

        others = [
            s for s in spec["soldiers"]
            if s["side"] != PLAYER_SIDE
        ]

        # Use the player's actual troops, but retain the encounter's
        # original livingIds and positions.
        army = [
            {
                **unit,
                "livingId": slot["livingId"],
                "pos": slot["pos"],
            }
            for unit, slot in zip(player.army, slots)
        ]

        if self._player_msg is not None:
            self._player_msg.pawnTempId = (
                int(army[0]["tempId"]) if army else 0
            )

        return spec | {"soldiers": [*army, *others]}

    def _with_pet(self, player: PlayerHero, pet: Mapping[str, Any]) -> dict[str, Any]:
        """O mascote entra nos ``pets`` com o primeiro livingId livre; ele e o herói se apontam pelo ``livingId2``
        (visto peri_uyanis #50: herói 1 com livingId2 2, pet 2 com livingId2 1)."""
        spec = self.spec
        used = [u["livingId"] for k in ("soldiers", "heroes", "pets") for u in spec.get(k, [])]
        used += [u["livingId"] for wave in spec.get("reinforce", []) for u in wave]
        self.pet_id = max([*used, player.msg.livingId]) + 1
        player.msg.livingId2 = self.pet_id
        entry = dict(pet) | {"livingId": self.pet_id, "livingId2": player.msg.livingId}
        return spec | {"pets": [*spec.get("pets", []), entry]}

    def _units(self, player: PlayerHero | None) -> list[Unit]:
        """Soldados, heróis NPC e pets da spec, mais o herói do jogador. Atributos do template; ``stats`` e
        ``attack``/``defaultSkill`` na spec valem mais (cópia de jogador, robô, pet)."""
        units = [self._soldier(s) for s in self.spec["soldiers"]]
        for kind in ("heroes", "pets"):
            units += [self._npc(kind, h) for h in self.spec.get(kind, [])]
        if player is not None:
            m = player.msg
            stats = {k: int(player.stats.get(k, 0)) for k in STATS}
            units.append(
                Unit(
                    m.livingId, m.side, m.hp, list(m.skillId), player.default_skill, stats, m.maxHp or m.hp, True, m.sp
                )
            )
            units[-1].true_damage = player.true_damage
            units[-1].rage_per_action = player.rage_per_action
            units[-1].will_destroyer = player.will_destroyer
            # as gemas da guarda (HeroMsg.fireResi..reduceResi); o ReduceResi do dono vale para o mascote dele
            units[-1].resists = {k: v for k in RESIST_KEYS if (v := getattr(m, k[0].lower() + k[1:]))}
            reduce = units[-1].resists.get("ReduceResi", 0)
            for u in units:
                if reduce and u.living_id == self.pet_id:
                    u.resists["ReduceResi"] = reduce
        return units

    def _npc(self, kind: str, h: Mapping[str, Any]) -> Unit:
        row = self.templates.get("GameHeroTemp" if kind == "heroes" else "PetTempInfos", h["tempId"]) or {}
        default = int(h.get("defaultSkill") or row.get("DefaultSkill") or row.get("DefaultSkills") or 0)
        skills = list(h.get("follow") or h.get("skillId", [])) or [default]
        hp = int(h["hp"])
        reject = frozenset(int(x) for x in str(row.get("RejectType", "")).split(",") if x)
        unit = Unit(h["livingId"], h["side"], hp, skills, default, _stats(row, h), int(h.get("maxHp") or hp))
        unit.hero, unit.reject = kind == "heroes", reject
        if kind == "pets":
            unit.element = PET_ELEMENT.get(int(row.get("PetType") or 0), "")
            unit.resists = {k: v for k in RESIST_KEYS if (v := int(row.get(k) or 0))}
        return unit

    def _soldier(self, s: Mapping[str, Any]) -> Unit:
        row = self.templates.get("PawnTempInfos", s["tempId"]) or {}
        skills = list(s.get("skillId", [])) or [int(row.get("DefaultSkill", 0))]
        hp = int(s["hp"])
        return Unit(s["livingId"], s["side"], hp, skills, skills[0], _stats(row, s), int(s.get("initHp", hp)))

    def _preload_waves(self) -> None:
        """Um 4149 por onda logo depois do 156, para o cliente carregar os soldados: (visto) oficial_20261023-171155-1
        #2135-#2136 e 231733 #580-#581, ``soldierSkill`` = as skills de cada soldado em fila, ``reinforceCount`` 3 e
        ``reinforceType`` 1 com duas ondas. (cliente) ``ReinfoResTransaction``: carrega as skills, o ``reinforceCount``
        é o total de ondas do painel (``setReinforceWaveInfo``: as ondas mais a tropa inicial) e o ``armyId`` não é
        lido (o oficial usa um número global, ~1300695008)."""
        for wave in self._waves:
            res = pb.ArmyResMsg(reinforceCount=len(self._waves) + 1, reinforceType=1)
            entry = res.loadRes.add(armyId=next(_WAVE_IDS))
            if self.spec.get("ordered_hero_waves"):
                entry.heroSkill.extend(int(k) for h in wave for k in h.get("skillId", []))
            else:
                entry.soldierTempId.extend(int(s["tempId"]) for s in wave)
                entry.soldierSkill.extend(int(k) for s in wave for k in s.get("skillId", []))
            self.send(S_LOAD_RES, res)

    def _reinforce(self) -> bool:
        """O lado inimigo caiu e a luta tem outra onda (``reinforce``, os 72 da captura): (visto) oficial_20261023-
        231733-1 #4458-#4459, o 72 sai logo depois do golpe que mata o último e a luta segue com os novos."""
        if not self._waves or not self._side_alive(True) or self._side_alive(False):
            return False
        if self.layer:
            jump = skip_to(self.layer, max((u.turn for u in self._wave), default=0), self.spec["battleType"])
            if jump > SPIRE_CLEAR:  # "Defeat within {0} turns to clear instantly"
                self.layer, self._waves = len(self._waves) + self.layer, []
                return False
            del self._waves[: jump - self.layer - 1]  # os andares pulados contam como vencidos
            self.layer = jump - 1
            if not self._waves:
                return False
        wave = self._waves.pop(0)
        if self.spec.get("ordered_hero_waves"):
            self._wave = [self._npc("heroes", h) for h in wave]
            # Include the defeated form in kill credit without mutating the
            # original campaign spec or putting it in a late viewer's active formation.
            self.spec = self.spec | {"heroes": [*self.spec.get("heroes", []), *wave]}
            msg = _parse({"side": wave[0]["side"], "hero": wave}, pb.ReinforceMsg())
        else:
            self._wave = [self._soldier(s) for s in wave]
            self._late_wave_soldiers.extend(wave)
            msg = _parse({"side": wave[0]["side"], "soldiers": wave}, pb.ReinforceMsg())
        self.units += self._wave
        if self.layer:  # (cliente) ReinforceHandler: trialLayer = reinforceWave
            self.layer += 1
            msg.reinforceWave = self.layer
        self.send(S_REINFORCE, msg)
        return True

    def join(self, hero: dict[str, Any], viewer: Any = None, *, position: int = 0) -> bool:
        """Reforço de jogador (8255, 8745): o herói (cópia, ``arena.copy_hero``) entra no lado 1 numa posição livre
        e age a partir da próxima rodada (``_round_order`` relê ``units``). Os de dentro recebem o 72 com o herói
        (cliente ``ReinforceHandler``: ``hero`` vira papel novo); ``viewer`` (quem tem ``send``) recebe o 157 com o
        estado atual e daí o resto da luta. TODO(inventado): nenhuma captura tem o 8255; a ordem (72 para os de
        dentro, 157 para quem chega) e as posições são deduções."""
        if self._late_player is not None or not self.running or self._skip or not (
            self._side_alive(True) and self._side_alive(False)
        ):
            return False
        spec = self.spec
        taken = {u["pos"] for k in ("soldiers", "heroes") for u in spec.get(k, []) if u.get("side") == PLAYER_SIDE}
        if self._player_msg is not None:
            taken.add(self._player_msg.pos)
        positions = (1, 3, 4, 6, 7, 9) if spec.get("room_formation") else TEAM_POS
        free = [p for p in positions if p not in taken]
        if not free:
            return False
        used = [u.living_id for u in self.units] + [self.pet_id] + [s["livingId"] for w in self._waves for s in w]
        if hero.get("userId") and any(h.get("userId") == hero["userId"] for h in spec.get("heroes", [])
                                    if h.get("side") == PLAYER_SIDE):
            return False
        hero = hero | {"side": PLAYER_SIDE, "pos": position if position in free else free[0], "livingId": max(used) + 1}
        spec["heroes"] = [*spec.get("heroes", []), hero]
        self.units.append(self._npc("heroes", hero))
        self.send(S_REINFORCE, _parse({"side": PLAYER_SIDE, "hero": [hero]}, pb.ReinforceMsg()))
        if viewer is not None:
            viewer.send(S_PREPARE, self.prepare_msg())
            self.joined.append(viewer)
        return True

    def attach_player(self, hero: PlayerHero, viewer: Any) -> bool:
        """Give a human control of a new hero in an already running autonomous battle."""
        if self.player is not None or not self.running or self._skip or not (
            self._side_alive(True) and self._side_alive(False)
        ):
            return False
        taken = {u["pos"] for k in ("heroes", "soldiers", "pets") for u in self.spec.get(k, [])
                 if u.get("side") == PLAYER_SIDE}
        free = [p for p in (1, 3, 4, 6, 7, 9) if p not in taken]
        if not free:
            return False
        msg = hero.msg
        msg.pos = msg.pos if msg.pos in free else free[0]
        msg.livingId = max([u.living_id for u in self.units] +
                           [u["livingId"] for w in self._waves for u in w]) + 1
        self._player_msg = msg
        self.player = Unit(msg.livingId, PLAYER_SIDE, msg.hp, list(msg.skillId), hero.default_skill,
                           {k: int(hero.stats.get(k, 0)) for k in STATS}, msg.maxHp or msg.hp, True, msg.sp)
        self.player.true_damage = hero.true_damage
        self.player.rage_per_action = hero.rage_per_action
        self.player.will_destroyer = hero.will_destroyer
        self.player.resists = {k: v for k in RESIST_KEYS if (v := getattr(msg, k[0].lower() + k[1:]))}
        self.units.append(self.player)
        self._hero_skills = list(self.player.skills)
        self._once = set(hero.once)
        self.rune_items = {int(item.skillTempId): item for item in msg.item}
        for item in self.rune_items.values():
            item.battleId = self.id
        self._passives(self.player, [*msg.skillId, *hero.passives])
        # Late joining excludes troops and sylphs in this first implementation.
        msg.pawnTempId = 0
        msg.livingId2 = 0
        del msg.changeSkillId[:]
        self.auto = self.spec["attackModel"] == AUTO
        self._late_player = viewer
        self._paused_at = time.monotonic()
        viewer.send(S_PREPARE, self.prepare_msg(late=True))
        self.joined.append(viewer)
        return True

    def _passives(self, unit: Unit, skills: Iterable[int]) -> None:
        """Skills passivas (``UseWay`` 2) viram buffers permanentes do herói no 157: (visto) tutorial_en #1466
        ``buffers {bufferId 1, templateId 30111, curTurn -1, seeType 1, exeWay 0, pressedNum 1}``."""
        for skill in skills:
            row = self.templates.get("SkillTempInfos", skill)
            if row is None or row.get("UseWay") != PASSIVE:
                continue
            if not row.get("BufferIds"):  # alma do dragão (SonType 32/33): só atributo
                self._property(unit, self.templates.get("SkillPropertyTempInfos", skill) or {})
            for buffer_id in filter(None, row.get("BufferIds", "").split(",")):
                template = self.templates.get("SkillBufferTempInfos", int(buffer_id), key="Id")
                if template is not None and int(template["AttackType"]) == RAGE_COST:
                    found = CHANCE.search(str(row.get("Description", "")))
                    if found:
                        self._rage_procs.setdefault(unit.living_id, {})[int(buffer_id)] = int(found.group(1))
                    continue
                buff = self._apply(unit, unit, int(buffer_id))
                if buff is not None:
                    buff.turn, buff.see = -1, 1
                    if self._player_msg is not None:
                        self._player_msg.buffers.append(buff.msg(battle_turns=False))

    def _property(self, unit: Unit, prop: Mapping[str, str]) -> None:
        """Atributo de skill sem buffer (cliente DragonSoulView.buildSkillPropertyTip): ``AddType`` true soma o valor,
        false soma o % do atributo (7101 "Max HP +1%": Live 1; 7201 "PDEF +1000": Defence 1000)."""
        flat = prop.get("AddType") == "true"
        for col, key in PROPERTY_STATS.items():
            if value := int(prop.get(col) or 0):
                unit.stats[key] += value if flat else unit.stats[key] * value // 100
        if live := int(prop.get("Live") or 0):
            extra = live if flat else unit.max_hp * live // 100
            unit.max_hp, unit.hp = unit.max_hp + extra, unit.hp + extra
            if unit.is_player and self._player_msg is not None:
                self._player_msg.maxHp, self._player_msg.hp = unit.max_hp, unit.hp

    def prepare_msg(self, *, late: bool = False) -> pb.BattlePrepareMsg:
        spec = self.spec
        msg = pb.BattlePrepareMsg(
            battleId=self.id,
            battleType=spec["battleType"],
            mapTempId=spec["mapTempId"],
            needAnimation=not late,
            side=PLAYER_SIDE,
            hasAssault=late,
            useWay=0,
            attackModel=spec["attackModel"],
            reinforceCount=0,
            currentReinforce=0,
            battleCapity=1,
            damageImprove=0,
            currentWave=self.layer,  # (cliente) CreateGameTransaction: trialLayer = currentWave
        )
        for s in spec["soldiers"]:
            _parse(s, msg.soldiers.add())
        phase_ids = {u.living_id for u in self._wave} if spec.get("ordered_hero_waves") else None
        for h in spec["heroes"]:
            if phase_ids is not None and h["side"] != PLAYER_SIDE and h["livingId"] not in phase_ids:
                continue
            hero_msg = _parse(h, msg.heros.add())
            if h["livingId"] in (spec.get("symbiosis") or {}).values():
                hero_msg.buffers.extend(
                    b.msg(battle_turns=False) for b in self.buffs if b.target == h["livingId"] and b.active
                )
        for p in spec.get("pets", []):
            _parse(p, msg.pets.add())
        if self._player_msg is not None:
            msg.heros.add().CopyFrom(self._player_msg)
            for skill in self._player_msg.skillId:
                if self._usable(skill):
                    msg.coolDown.add(templatedId=skill, coolDown=0, coolType=1, appearCoolDown=0)
        hp = {u.living_id: max(0, u.hp) for u in self.units}  # quem chega no meio (``join``) vê a vida de agora
        for soldier in msg.soldiers:
            soldier.hp = hp.get(soldier.livingId, soldier.hp)
        for hero in msg.heros:
            hero.hp = hp.get(hero.livingId, hero.hp)
        for pet in msg.pets:
            pet.hp = hp.get(pet.livingId, pet.hp)
        if late:
            # Soldier reinforcements are not appended to spec["soldiers"] by
            # _reinforce; the current wave must be included in a late snapshot.
            units = {u.living_id: u for u in self.units}
            for soldier in self._late_wave_soldiers:
                if soldier["livingId"] not in {x.livingId for x in msg.soldiers}:
                    wire = _parse(soldier, msg.soldiers.add())
                    wire.hp = max(0, units[wire.livingId].hp)
            for hero in [*msg.heros, *msg.pets]:
                unit = units.get(hero.livingId)
                if unit is None:
                    continue
                hero.sp = unit.sp
                hero.curturn = unit.turn
                hero.maxHp = unit.max_hp
                del hero.buffers[:]
                for buff in self.buffs:
                    if buff.active and buff.target == unit.living_id:
                        wire = hero.buffers.add()
                        wire.CopyFrom(buff.msg(battle_turns=False))
                        wire.seeType = 1
        return msg

    # -- comandos do cliente ----------------------------------------------------------------

    def start(self) -> None:
        self.send(S_PREPARE, self.prepare_msg())
        self._task = asyncio.create_task(self._run(), name=f"battle-{self.id}")

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    def load_over(self) -> None:
        self.loaded = True
        if self._late_player is not None:
            viewer, self._late_player = self._late_player, None
            if self._t0 is not None:
                viewer.send(S_START, pb.BattleStartMsg(frame=self.frame, mainType=self.spec['battleType'], countDown=COUNTDOWN_MS))
                self._preload_waves()
            self.resume()

    def pause(self) -> None:
        if self._paused_at is None:
            self._paused_at = time.monotonic()
        self.send(S_STOP, pb.UserStopMsg(type=1, order=0))

    def resume(self) -> None:
        if self._paused_at is None:
            return
        if self._t0 is not None:  # pausa antes do 156 não conta: o relógio nem começou
            self._paused_total += time.monotonic() - self._paused_at
        self._paused_at = None

    def set_auto(self, auto: bool) -> None:
        self.auto = auto
        if auto and self._qte is not None:
            # Do not carry a manual QTE into auto mode or a later turn.
            if self._order is not None and self._order[0] == self._qte.skill:
                self._order = None
            self._qte = None

    def finish(self) -> None:
        """Termina já (8727, "encerrar a luta" do torneio de fadas): o resto é resolvido sem 153."""
        self._skip = True
        self.set_auto(True)

    def use_rune(self, living_id: int, skill_id: int) -> pb.BattleItemMsg | None:
        """Queue an equipped rune via 10499 and consume one battle-local charge."""
        p = self.player
        item = self.rune_items.get(skill_id)
        if (p is None or living_id != p.living_id or not p.alive or item is None
                or item.count <= 0 or self._qte is not None or self._order is not None
                or self.auto or not self._affordable(skill_id)):
            return None
        self._order = (skill_id, self.frame)
        item.count -= 1
        return item

    def use_trial(self, skill_id: int) -> int | None:
        """10507: uma Spire Rune (skill 101-104) vira a próxima ação do herói. Devolve as cargas que sobram, ou
        ``None`` se não tem carga (ou o herói caiu)."""
        p = self.player
        row = self.templates.get("SkillTempInfos", skill_id) or {}
        if p is None or self.trials.get(skill_id, 0) <= 0:
            return None
        if row.get("IsUseOnDead") == "1":  # Sacred Nirvana: "Revives a random team member or yourself" — já
            fallen = [u for u in self.units if u.side == p.side and u.hp <= 0 and (u.hero or u.is_player)]
            if not fallen:
                return None
            target = p if p.hp <= 0 else self.rng.choice(fallen)
            for buffer_id in filter(None, str(row.get("BufferIds", "")).split(",")):
                self._apply(p, target, int(buffer_id))
        elif p.hp <= 0 or self._qte is not None:
            return None
        else:
            self._order = (skill_id, self.frame)
        self.trials[skill_id] -= 1
        return self.trials[skill_id]

    def order(self, living_id: int, skill_id: int) -> None:
        """10008: aceita (75 result 0) ou recusa (result 1) a skill escolhida."""
        p = self.player
        # The client locks the skill bar until the accepted cast finishes. Ignore
        # repeated orders rather than replacing an outstanding QTE or its result.
        if self._qte is not None and p is not None and living_id == p.living_id:
            return
        ok = (
            p is not None
            and living_id == p.living_id
            and (self._awaken_ok(skill_id) or skill_id in p.skills and self._affordable(skill_id))
        )
        targets = [t.living_id for t in self._targets(p, skill_id)] if ok and p is not None else []
        reply = pb.HeroOrderMsg(battleId=self.id, heroIndexId=living_id, skillId=skill_id, result=0 if ok else 1)
        reply.castTime, reply.qteTime = 0, 0
        reply.targetIndexs.extend(targets)
        if ok:
            self._order = (skill_id, self.frame)
            if not self.auto and not self._skip and p is not None and p.alive:
                row = self.templates.get("SkillTempInfos", skill_id) or {}
                duration = int(row.get("QTETime") or 0)
                # Parameter3 has other meanings for non-QTE skills.
                enhanced = int(row.get("Parameter3") or 0) if duration > 0 else 0
                variant = self.templates.get("SkillTempInfos", enhanced) if enhanced else None
                if (
                    duration > 0
                    and variant is not None
                    and enhanced != skill_id
                    and variant.get("SonType") == row.get("SonType")
                    and variant.get("MasterType") == "0"
                    and variant.get("UseWay") == row.get("UseWay")
                    and self._usable(enhanced)
                ):
                    now = time.monotonic()
                    self._qte = QteCast(skill_id, enhanced, now, now + duration / 1000 + QTE_GRACE_SECONDS)
                    reply.qteTime = duration
                    reply.castTime = max(int(ORDER_DELAY * FRAME_SECONDS * 1000), duration)
        self.send(S_ORDER, reply)

    def qte_success(self) -> bool:
        """10015: the original client sends only battleId, not the skill or key sequence."""
        cast = self._qte
        now = time.monotonic()
        if (
            cast is None
            or cast.success
            or self.auto
            or self._skip
            or self.player is None
            or not self.player.alive
            or not cast.started + QTE_MIN_SECONDS <= now <= cast.deadline
        ):
            return False
        cast.success = True
        log.debug("qte success", battle=self.id, skill=cast.skill, enhanced=cast.enhanced)
        return True

    async def _resolve_qte(self, skill: int) -> int:
        """Resolve an already selected manual order, without delaying unrelated actions."""
        cast = self._qte
        # A new order queued during another action belongs to the next turn.
        if cast is None or self._order is not None:
            return skill
        if skill != cast.skill:
            self._qte = None
            return skill
        # QteView uses a wall-clock timer, not the paused battle frame clock.
        while self._qte is cast and not cast.success and not self._skip and time.monotonic() < cast.deadline:
            await self._tick()
        if self._qte is not cast:
            return skill
        self._qte = None
        assert self.player is not None
        if self._has(self.player, {AMNESIA}) or not self._affordable(skill):
            return self.player.default_skill
        if cast.success and not self.auto and not self._skip and self._affordable(cast.enhanced):
            return cast.enhanced
        return skill

    # -- simulação --------------------------------------------------------------------------

    async def _tick(self) -> None:
        await asyncio.sleep(FRAME_SECONDS)
        if self._notice is not None and self.frame >= self._notice:
            self._notice, self._improve = None, int(self.spec.get("damageImprove", 0))
            self.send(
                S_NOTICE, pb.BattleNoticeMsg(battleId=self.id, countDown=COUNTDOWN_MS, damageImprove=self._improve)
            )

    async def _until(self, frame: int) -> None:
        while (self.frame < frame or self._late_player is not None) and not self._skip:
            await self._tick()

    async def _run(self) -> None:
        try:
            while not self.loaded or self.paused:  # noqa: ASYNC110  (dois sinalizadores; 40 ms não importam)
                await asyncio.sleep(FRAME_SECONDS)
            self._t0 = time.monotonic()
            self.send(S_START, pb.BattleStartMsg(frame=0, mainType=self.spec["battleType"], countDown=COUNTDOWN_MS))
            self._preload_waves()
            won = await self._fight()
            winners = [u for u in self.units if u.alive and (u.side == PLAYER_SIDE) == won]
            over = pb.PrepareOverMsg(frame=self.frame)
            for u in winners:
                over.prepareOverLivings.add(calcType=VICTORY, livingId=u.living_id, sp=u.sp)
            self.send(S_OVER, over)
            try:
                await self._on_end(self, won)
            finally:
                self.release_viewers(won)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("batalha quebrou", battle=self.id)

    def _side_alive(self, player_side: bool) -> bool:
        return any(u.alive for u in self.units if (u.side == PLAYER_SIDE) == player_side)

    def _round_order(self) -> list[Unit]:
        # Aguarda dump: a iniciativa do oficial não foi decifrada (#727 e #782 têm as mesmas unidades e ordens
        # diferentes); aliados NPC, inimigos e o herói por último ou primeiro (battle_formula.hero_first, 0130)
        allies = [u for u in self.units if u.side == PLAYER_SIDE and not u.is_player]
        enemies = [u for u in self.units if u.side != PLAYER_SIDE]
        hero = [self.player] if self.player is not None else []
        others = sorted(allies, key=lambda u: u.living_id) + sorted(enemies, key=lambda u: u.living_id)
        return hero + others if self.formula["hero_first"] else others + hero

    async def _fight(self) -> bool:
        start, end, side = 0, FIRST_ACTION - NEXT_GAP, 0
        while True:
            first = True
            for unit in self._round_order():
                self._sync()
                if not unit.alive:
                    continue
                if not (self._side_alive(True) and self._side_alive(False)) and not self._reinforce():
                    break
                if self._has(unit, NO_ACTION):
                    # (dedução) atordoado perde a vez sem 153; o turno do controle conta, e o fim dele vai no
                    # próximo 153 em que a unidade aparecer. Falta captura de uma luta com atordoamento
                    self._turn_buffs(unit)
                    continue
                due = end + NEXT_GAP if first or unit.side != side else start + SAME_SIDE_GAP
                self._order_frame = None
                skill = await self._player_skill(due) if unit.is_player else self._npc_skill(unit)
                if self._has(unit, {AMNESIA}):  # esqueceu as skills: só o golpe básico
                    skill = unit.default_skill
                if self.pvp and unit.hero and unit.side != PLAYER_SIDE and not self._skip:
                    self._announce(unit, skill)
                if self._order_frame is not None:
                    due = max(due, self._order_frame + ORDER_DELAY)
                await self._until(due)
                self._sync()
                if not unit.alive or not self._side_alive(True) or not self._side_alive(False):
                    continue
                if unit.is_player and self._qte is not None and self._order is None:
                    skill = await self._resolve_qte(skill)
                    self._sync()
                    if not unit.alive or not self._side_alive(False):
                        continue
                    if self._has(unit, NO_ACTION):
                        self._turn_buffs(unit)
                        continue
                    # The QTE uses wall time; keep execution on the battle clock when paused.
                    while self.paused and not self._skip:
                        await self._tick()
                start, side, first = self.frame, unit.side, False
                end = start + self._act(unit, skill)
            self._sync()
            self._revive_symbiosis()
            if not (self._side_alive(True) and self._side_alive(False)) and not self._reinforce():
                await self._until(start + END_DELAY)
                return self._side_alive(True)

    def _revive_symbiosis(self) -> None:
        # Both twins must die in the same round. The next action carries
        # the revive message; exact original packet timing is not captured.
        if (unit := elemental_forest.revive_twin(self.spec, self.units)) is not None:
            self._pending_revives.append(pb.WaitReviveMsg(
                battleId=self.id, livingId=unit.living_id, hp=unit.hp, sp=unit.sp,
            ))

    def _sync(self) -> None:
        """A vida compartilhada pode ter caído pelos golpes de outros jogadores enquanto esta luta esperava."""
        if self.shared is not None:
            unit = next((u for u in self.units if u.living_id == self.shared.living_id), None)
            if unit is not None:
                unit.hp = self.shared.hp()

    def _announce(self, unit: Unit, skill: int) -> None:
        """75 do herói inimigo: o cliente mostra a skill que ele vai usar (inglês #1662)."""
        msg = pb.HeroOrderMsg(battleId=self.id, heroIndexId=unit.living_id, skillId=skill, result=0)
        msg.castTime, msg.qteTime = ENEMY_CAST_MS.get(skill, self._cast_ms), 0
        msg.targetIndexs.extend(t.living_id for t in self._targets(unit, skill))
        self.send(S_ORDER, msg)

    async def _player_skill(self, due: int) -> int:
        assert self.player is not None
        self._order_frame = None
        if self.morphed and self.awake <= 0:  # (dedução) o cliente espera o 700002 (isWaitingChangeBody)
            return UNMORPH
        if self.auto:
            return self._auto_skill()
        # manual: sem ordem na vez dele, golpe básico (visto: tutorial_en #152, #271, #274, sem 10008, e o
        # 30000 do #1657 ao #1704, com fúria sobrando). No PvE a vez é o ``due``; o guia que ensina a 30811
        # pausa a luta (10010), e a pausa congela o relógio. No PvP espera até ORDER_TIMEOUT (#1667, quadro 111).
        limit = max(due, self.frame + ORDER_TIMEOUT) if self.pvp else due
        while self._order is None and not self.auto and self.frame < limit:
            await self._tick()
        if self._order is None:
            return self._auto_skill() if self.auto else self.player.default_skill
        skill, self._order_frame = self._order
        self._order = None
        # ordem que não dá mais (fúria): golpe básico (visto #279 recusada, #281 com 30000)
        return skill if self._awaken_ok(skill) or self._affordable(skill) else self.player.default_skill

    def _awaken_ok(self, skill: int) -> bool:
        """Cliente HeroRoleInfo.canMorph/canCancelMorph: transforma com o despertar cheio, desfaz com mais que 0."""
        if skill == MORPH:
            return not self.morphed and bool(self._change) and self.awake >= int(self.formula["awake_max"])
        return skill == UNMORPH and self.morphed and self.awake > 0

    def _auto_skill(self) -> int:
        assert self.player is not None
        return next((s for s in self.player.skills if self._affordable(s)), self.player.default_skill)

    def _npc_skill(self, unit: Unit) -> int:
        if (skill := elemental_forest.scripted_skill(self.spec, unit)) is not None and self._usable(skill):
            return skill
        # rotação da HeroAi, sem as passivas
        for k in range(len(unit.skills)):
            skill = unit.skills[(unit.turn + k) % len(unit.skills)]
            if self._usable(skill):
                return skill
        return unit.default_skill

    def _usable(self, skill: int) -> bool:
        row = self.templates.get("SkillTempInfos", skill)
        return row is not None and row.get("UseWay") != PASSIVE

    def _cost(self, skill: int) -> int:
        row = self.templates.get("SkillTempInfos", skill)
        cost = int(row["Cost"]) if row else 0
        if cost < 0 and self.player is not None:
            percent, flat = self._mods(self.player, {RAGE_COST})
            cost = -max(0, int(-cost * (100 + percent) / 100) + flat)
        return cost

    def _affordable(self, skill: int) -> bool:
        return self._usable(skill) and self.player_sp + self._cost(skill) >= 0

    @staticmethod
    def _heals(row: Mapping[str, str]) -> bool:
        """Flat legacy heals (Dinah) and MATK-based mage heals (including QTE variants)."""
        p1, p2 = int(row.get("Parameter1") or 0), int(row.get("Parameter2") or 0)
        return (p1 == 0 and p2 < 0) or (
            row.get("CountWay") == HEALING_MAGIC and (p1 < 0 or p2 < 0)
        )

    def _targets(self, unit: Unit, skill: int) -> list[Unit]:
        row = self.templates.get("SkillTempInfos", skill) or {}
        if row.get("AcceptObject") == SELF:
            return [unit]
        # CountWay 7 distinguishes friendly mage skills from offensive skills that
        # share AcceptObject=3. Use the same targeting for their enhanced templates.
        friendly_magic = row.get("CountWay") == HEALING_MAGIC and row.get("SonType") in {"312", "313", "314"}
        if friendly_magic or self._heals(row):
            allies = [u for u in self.units if u.alive and u.side == unit.side]
            if friendly_magic and row.get("AcceptObject") == "3":
                return sorted(allies, key=lambda u: u.living_id)
            return sorted(allies, key=lambda u: (u.hp / max(1, u.max_hp), u.living_id))[:1]
        if self._has(unit, {CONFUSED}):  # (dedução) confuso: qualquer um vivo, até aliado
            others = [u for u in self.units if u.alive and u is not unit]
            return [self.rng.choice(others)] if others else []
        foes = sorted((u for u in self.units if u.alive and u.side != unit.side), key=lambda u: u.living_id)
        if not foes or row.get("AcceptObject") == ALL_ENEMIES:
            return foes
        if self.formula["target_random"] and self.rng.random() < self.formula["target_random"]:
            return [self.rng.choice(foes)]
        return [foes[0]]

    # -- buffers ----------------------------------------------------------------------------

    def _has(self, unit: Unit, kinds: set[int]) -> bool:
        return any(b.target == unit.living_id and b.active and b.kind in kinds for b in self.buffs)

    def _mods(self, unit: Unit, kinds: set[int]) -> tuple[int, int]:
        """(% somado, valor fixo somado) dos buffers ativos de ``unit`` desses tipos."""
        mine = [b for b in self.buffs if b.target == unit.living_id and b.active and b.kind in kinds]
        return sum(b.percent for b in mine), sum(b.value for b in mine)

    def _stat(self, unit: Unit, key: str) -> float:
        percent, flat = self._mods(unit, {STAT_BUFF[key]})
        return unit.stats[key] * (100 + percent) / 100 + flat

    def _apply(self, source: Unit, target: Unit, buffer_id: int) -> Buff | None:
        """Põe (ou renova) o buffer. Tipo na ``RejectType`` do alvo não pega (Karda 1023: 19,100,38,39)."""
        row = self.templates.get("SkillBufferTempInfos", buffer_id, key="Id")
        if row is None or int(row["AttackType"]) in target.reject:
            return None
        turns = int(row["ValidCount"])
        old = next((b for b in self.buffs if b.target == target.living_id and b.row is row and b.active), None)
        if old is not None:
            old.turn, old.see = turns, 0
            # Blessed Light's instant rage grant must fire again on a recast.
            if buffer_id == 31301:
                self._effect(old, target, AT_ONCE)
            return old
        self._buff_seq += 1
        buff = Buff(self._buff_seq, row, source.living_id, target.living_id, turns)
        self.buffs.append(buff)
        if int(row["AttackWay"]) == AT_ONCE:
            self._effect(buff, target, AT_ONCE)
        return buff

    def _effect(self, buff: Buff, unit: Unit, way: int) -> None:
        """Efeito de vida (5 fixo, 33 % da vida máxima) ou de fúria (6) do buffer no portador; o valor vai no
        ``damage`` do BufferMsg (visto #1485: sangramento 60023 com damageType 6 e valor 25)."""
        buff.way = way
        if buff.kind in (HP, HP_PERCENT):
            delta = buff.value + unit.max_hp * buff.percent // 100
            if delta < 0:
                delta = -min(-delta, self._floor_hp(unit, -delta))
            if delta > 0:
                delta = min(delta, unit.max_hp - unit.hp)
            unit.hp = max(0, min(unit.max_hp, unit.hp + delta))
            buff.damage.append(pb.DamageMsg(livingId=unit.living_id, damageType=DAMAGE_HP, damageValue=-delta,
                                            leftValue=unit.hp, parry=False))  # fmt: skip
        elif buff.kind == REVIVE and unit.hp <= 0:
            unit.hp = max(1, unit.max_hp * buff.percent // 100)
            buff.damage.append(pb.DamageMsg(livingId=unit.living_id, damageType=DAMAGE_HP, damageValue=-unit.hp,
                                            leftValue=unit.hp, parry=False))  # fmt: skip
        elif buff.kind == RAGE and buff.value:
            unit.sp += buff.value
            buff.damage.append(pb.DamageMsg(livingId=unit.living_id, damageType=DAMAGE_SP, damageValue=buff.value,
                                            leftValue=unit.sp, parry=False))  # fmt: skip

    def _turn_buffs(self, unit: Unit) -> None:
        """Ação do portador: cada buffer dele perde um turno (o permanente vai a -2, -3...) e os de ação
        (sangramento, cura por turno, fúria por ação) agem. No 0 o buffer sai (seeType 2)."""
        for buff in self.buffs:
            if buff.target != unit.living_id or not buff.active:
                continue
            buff.turn -= 1
            buff.see = 2 if buff.turn == 0 else 1
            if int(buff.row["AttackWay"]) == ON_ACTION:
                self._effect(buff, unit, ON_ACTION)

    def _listed(self, ids: set[int]) -> list[Buff]:
        """Buffers que vão no 153: os do autor e dos alvos (visto: #1486 sem buffer nenhum envolvido, vazio)."""
        return [b for b in self.buffs if b.target in ids and (b.active or b.see == 2)]

    # -- golpe ------------------------------------------------------------------------------

    def _floor_hp(self, target: Unit, value: int) -> int:
        """Com ``undying`` (tutorial roteirizado, chefe do mundo) o lado do jogador não cai abaixo de 1 de vida."""
        if target.side == PLAYER_SIDE and self.spec.get("undying") and not self.pvp:
            return min(value, max(0, target.hp - 1))
        return value

    def _hit(self, unit: Unit, target: Unit, row: Mapping[str, str], hits: int) -> tuple[int, bool, bool]:
        """Um golpe em ``target``: (valor, crítico, bloqueio). Valor negativo é cura."""
        f = self.formula
        p1, p2 = int(row.get("Parameter1") or 100), int(row.get("Parameter2") or 0)
        spread = self.rng.uniform(1 - f["spread"], 1 + f["spread"])
        if self._heals(row):
            if row.get("CountWay") == HEALING_MAGIC:
                # Healing coefficients are signed; use full MATK, not attack minus
                # the recipient's defence. No damage floor, crit or block.
                heal = -(self._stat(unit, "MagicAttack") * p1 / 100 + p2)
                percent, flat = self._mods(unit, {HEALING_BOOST})
                return -max(0, int((heal * (100 + percent) / 100 + flat) * spread / hits)), False, False
            return int(p2 * spread), False, False
        if row.get("CountWay") == HEALING_MAGIC and row.get("SonType") == "313":
            return 0, False, False  # Suntoria applies a buff, not direct damage
        count_way = row.get("CountWay")
        magic = count_way in {MAGIC, TROOP_MAGIC} or count_way in SYLPH_MAGIC
        if elemental_forest.immune(self.spec, target.living_id, magic):
            return 0, False, False
        attack = self._stat(unit, "MagicAttack" if magic else "PhyAttack")
        ignore = self._mods(unit, {IGNORE_MDEF if magic else IGNORE_PDEF})[1]
        raw_defence = self._stat(target, "MagicDefence" if magic else "PhyDefence")
        defence = 0.0 if count_way in SYLPH_IGNORE_DEFENCE else max(0.0, raw_defence - ignore)
        value = damage(attack, defence, p1, p2, f)
        base_damage = value
        dealt_pct, dealt_flat = self._mods(unit, {DEALT, DEALT2})
        taken_pct, taken_flat = self._mods(target, {RECEIVED})
        value = value * (100 + dealt_pct) / 100 + dealt_flat
        value = value * (100 + taken_pct) / 100 + taken_flat
        resistance = resist_factor(unit, target, f)
        value *= (100 + self._improve) / 100 * spread * resistance
        crit_pct, crit_flat = self._mods(unit, {CRIT})
        value *= (100 + unit.will_destroyer) / 100
        crit = not unit.will_destroyer and (row.get("SonType") == "208" or (
            self.rng.random() < 1 - f["crit_base"] ** unit.stats["ForceHit"] + (crit_pct + crit_flat) / 100
        ))
        if crit:
            value *= f["crit_damage"] + self._mods(unit, {CRIT_DAMAGE})[0] / 100
        block = self.rng.random() < 1 - f["block_base"] ** target.stats["Parry"]
        if block:
            value *= f["block_damage"]
        result = max(1, int(value / hits)) + unit.true_damage
        if unit.side == PLAYER_SIDE and unit.living_id == getattr(self, "pet_id", 0):
            log.info(
                "sylph damage", battle=self.id, skill=row.get("TemplateId"), count_way=count_way,
                attacker=unit.living_id, target=target.living_id, patk=unit.stats["PhyAttack"],
                matk=unit.stats["MagicAttack"], attack=attack, raw_defence=raw_defence,
                defence=defence, coefficient=p1, flat=p2, base_damage=base_damage,
                resistance=resistance, dealt_pct=dealt_pct, dealt_flat=dealt_flat,
                taken_pct=taken_pct, taken_flat=taken_flat, spread=spread, hits=hits,
                improve=self._improve, crit=crit, block=block, damage=result,
            )
        return result, crit, block

    def _act(self, unit: Unit, skill: int) -> int:
        """Executa e manda o 153; devolve a duração da animação em quadros."""
        row = self.templates.get("SkillTempInfos", skill) or {}
        action = self.templates.get("ActionTempInfos", int(row.get("ActionId", skill)), key="ActionId") or {}
        frames = int(action.get("FrameNum", 30)) + 5
        hits = max(1, int(action.get("AttackTimes", 1)))
        cost = self._cost(skill) if unit.is_player else 0
        if unit.is_player and int(row.get("Cost", 0)) < 0:
            for buff in self._listed({unit.living_id}):
                if buff.active and buff.kind == RAGE_COST:
                    buff.turn, buff.see, buff.way = 0, 2, ON_ACTION
        unit.sp += cost
        if unit.rage_per_action:
            bonus = min(unit.rage_per_action, max(0, 100 - unit.sp))
            unit.sp += bonus
            cost += bonus  # packet reports the actual net rage change
        unit.turn += 1
        if unit.is_player and skill in self._once:
            self._once.discard(skill)
            unit.skills = [s for s in unit.skills if s != skill]  # runa: uma vez por batalha
        msg = pb.AttackOrderMsg(
            battleId=self.id,
            frame=self.frame,
            orderId=skill,
            isPassive=False,
            livingId=unit.living_id,
            spAdded=cost,
            execFrame=self.frame,
            frameNum=frames,
            attackMillis=fmt_time(self.clock.now()),
            awake=self.awake if unit.is_player else 0,  # (visto) só o 153 do herói leva o despertar
            curturn=unit.turn,
        )
        msg.waitRevives.extend(self._pending_revives)
        self._pending_revives.clear()
        self._turn_buffs(unit)  # sangramento antes do golpe (visto #1485: 222 -> 197, depois o golpe)
        shared = self.shared
        kills = unit.side != PLAYER_SIDE and 0 < self._kill_turn <= unit.turn
        if kills:
            targets = [u for u in self.units if u.alive and u.side == PLAYER_SIDE]
        else:
            targets = self._targets(unit, skill) if unit.alive else []
        # Multi-shot (SonType 208): two logical attacks, but action 20020 has one animation hit.
        # Parameters are per shot; choose a living target independently for each shot.
        multi = row.get("SonType") == "208" and not kills
        if multi:
            hits = 1
            targets = []
        def multishot_targets() -> Iterable[Unit]:
            for _ in range(2):
                pool = [
                    u for u in self.units if u.alive and u is not unit
                    and (u.side != unit.side or self._has(unit, {CONFUSED}))
                ]
                if not pool or not unit.alive:
                    break
                target = self.rng.choice(pool)
                targets.append(target)
                yield target

        dealt = 0
        for target in multishot_targets() if multi else targets:
            if target is unit and row.get("AcceptObject") == SELF:  # (visto #562) Fury: dano 0, leftValue 0
                msg.damages.add(livingId=unit.living_id, damageType=DAMAGE_HP, damageValue=0, leftValue=0, parry=False)
                continue
            for k in range(hits):
                value, crit, block = (target.hp, False, False) if kills else self._hit(unit, target, row, hits)
                if value < 0:
                    value = -min(-value, target.max_hp - target.hp)
                    target.hp -= value
                else:
                    value = value if kills else self._floor_hp(target, value)
                    if shared is not None and target.living_id == shared.living_id:
                        value = shared.hit(value + shared.bonus)  # síncrono: dois golpes nunca levam a mesma vida
                        shared.dealt += value
                        target.hp = shared.hp()
                    else:
                        target.hp = max(0, target.hp - value)
                    if unit.side == PLAYER_SIDE and target.side != PLAYER_SIDE:
                        self.wound += value
                    elif target.side == PLAYER_SIDE and unit.side != PLAYER_SIDE:
                        self.hurt += value
                    dealt += target.side != unit.side
                # The Flash client groups entries by target and animation hit. For a
                # one-hit animation, combine repeated shots on the same target.
                previous = next((d for d in msg.damages if d.livingId == target.living_id), None) if multi else None
                if previous is not None:
                    previous.damageValue += value
                    previous.leftValue = target.hp
                    previous.parry = previous.parry and block
                    continue
                msg.damages.add(
                    livingId=target.living_id,
                    damageType=DAMAGE_HP,
                    damageValue=value,
                    leftValue=target.hp,
                    extraData=int(crit),
                    parry=block,
                    order=k,
                )
        for buff in self._listed({unit.living_id}):  # fúria por golpe causado (30111: +1 por dano, visto #3136)
            if int(buff.row["AttackWay"]) == ON_DEALT and buff.active:
                buff.way = ON_DEALT
                for _ in range(dealt if buff.kind == RAGE else 0):
                    self._effect(buff, unit, ON_DEALT)
        if multi:
            targets = list({t.living_id: t for t in targets}.values())
        self._skill_buffs(unit, row, targets)
        if dealt and not self._has(unit, {RAGE_COST}):
            for buffer_id, chance in self._rage_procs.get(unit.living_id, {}).items():
                if self.rng.random() * 100 < chance:
                    self._apply(unit, unit, buffer_id)
                    break
        msg.sp = unit.sp
        listed = self._listed({unit.living_id} | {t.living_id for t in targets})
        msg.buffers.extend(b.msg() for b in listed)
        for buff in listed:
            buff.damage = []
        sent = {id(b) for b in listed}  # o removido sai depois de ir num 153 (o do atordoado espera o próximo)
        self.buffs = [b for b in self.buffs if b.active or id(b) not in sent]
        if not self._skip:
            self.send(S_ATTACK, msg)
        self._awaken(unit, skill, targets)
        return frames

    def _awaken(self, unit: Unit, skill: int, targets: list[Unit]) -> None:
        """Despertar (4600 depois do 153, só com mascote): ganha por ação do herói e por golpe levado (um só entre
        duas ações dele; dedução: exp_kitabi #59-#63, três golpes e um 4600); transformado, cada ação gasta e golpe
        não dá. 700001 troca as skills pelas ``changeSkillId`` e põe as passivas do mascote; 700002 desfaz."""
        hero, f = self.player, self.formula
        if hero is None or not self.pet_id:
            return
        old = self.awake
        if unit is hero:
            if skill == MORPH:
                self.morphed, hero.skills = True, list(self._change)
                self._morph_buffs(hero, on=True)
            elif skill == UNMORPH:
                self.morphed, hero.skills = False, list(self._hero_skills)
                self._morph_buffs(hero, on=False)
            if self.morphed:
                self.awake -= int(f["awake_cost"])
            elif skill != UNMORPH:
                self.awake += self._awake_gain
            self._hit_awake = False
        elif hero in targets and unit.side != hero.side and not self.morphed and not self._hit_awake:
            self.awake += self._awake_gain
            self._hit_awake = True
        self.awake = max(0, min(int(f["awake_max"]), self.awake))
        if self.awake == old:
            return
        if self._on_awake is not None:
            self._on_awake(self.awake)
        if not self._skip:
            self.send(S_AWAKE, pb.AwakeMsg(awake=[pb.AwakeInfoMsg(livingId=hero.living_id, awake=self.awake)]))

    def _morph_buffs(self, hero: Unit, on: bool) -> None:
        """Passivas do modo mascote (731201 Breath Shield): buffer permanente ao transformar, sai ao desfazer
        (visto peri_uyanis #60: 731201 no herói com curTurn -1)."""
        for skill in self._morph_passives:
            row = self.templates.get("SkillTempInfos", skill) or {}
            for buffer_id in filter(None, str(row.get("BufferIds", "")).split(",")):
                if on:
                    buff = self._apply(hero, hero, int(buffer_id))
                    if buff is not None:
                        buff.turn = -1
                    continue
                for b in self.buffs:
                    if b.target == hero.living_id and b.active and int(b.row["Id"]) == int(buffer_id):
                        b.turn, b.see = 0, 2

    def _skill_buffs(self, unit: Unit, row: Mapping[str, str], targets: list[Unit]) -> None:
        """BufferIds da skill nos alvos vivos (no próprio autor se ``AcceptObject`` 4). A chance vem do texto
        da skill ("50% chance", cliente SkillTempInfo.Description); sem texto, sempre (dedução)."""
        ids = [int(x) for x in str(row.get("BufferIds", "")).split(",") if x]
        if not ids or row.get("UseWay") == PASSIVE:
            return
        found = CHANCE.search(str(row.get("Description", "")))
        if found and self.rng.random() * 100 >= int(found.group(1)):
            return
        for target in [unit] if row.get("AcceptObject") == SELF else [t for t in targets if t.alive]:
            for buffer_id in ids:
                if row.get("SonType") == "313":
                    # Suntoria normal/QTE and different levels are alternate
                    # versions of one regeneration buff, not additive stacks.
                    for buff in self.buffs:
                        if (
                            buff.target == target.living_id
                            and buff.active
                            and int(buff.row["Id"]) in {30701, 30702, 30711, 30712, 30721, 30722}
                            and int(buff.row["Id"]) != buffer_id
                        ):
                            buff.turn, buff.see = 0, 2
                self._apply(unit, target, buffer_id)


def _stats(row: Mapping[str, str], spec: Mapping[str, Any]) -> dict[str, int]:
    """Atributos do template (Attack, Defence...), trocados pelos ``stats`` e pelo ``attack`` da spec."""
    stats = {k: int(row.get(col) or 0) for k, col in TEMPLATE_STATS.items()}
    stats.update({k: int(v) for k, v in (spec.get("stats") or {}).items() if k in stats})
    if spec.get("attack"):
        stats["PhyAttack"] = stats["MagicAttack"] = int(spec["attack"])
    return stats
