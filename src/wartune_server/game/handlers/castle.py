"""Castelo: prédios, tecnologias, filas de construção, cobrança de ouro e recursos (docs/castelo.md).

O upgrade (8203) e a construção de tecnologia (8202) são imediatos, como no oficial: o 4130 já sai
com o template novo e a fila fica ocupada ``UpgradeTime`` segundos (151). Toda validação é daqui:
dono do prédio, nível do jogador, pré-requisitos, fila livre e custo.
"""

from __future__ import annotations

import random

from ...domain import gameday
from ...domain.models import Building, PlayerSnapshot
from ...protocol.messages import wartune_pb2 as pb
from ...services.ledger import pay
from ...templates.repository import GameTemplates, Row
from .. import buffs, rules
from .. import castle as cs
from ..builders import login as b
from ..builders.army import castle_pawns, unlocked_pawns
from ..builders.player import quest_update
from ..castle import castle_yield
from ..router import router
from ..session import GameSession
from .login import player_info
from .player import balens_changed
from .vip import free_cool

S_PLAYER, S_CHAT, S_ALERT, S_QUESTS = 3, 83, 111, 112
S_BUILDINGS, S_ORDER_USE, S_ORDER_ADD, S_ORDER_QUICK, S_ORDER_LIST = 4130, 151, 104, 102, 4187
S_IMPOSE, S_TRANSFER, S_CASTLE_TIME, S_ARMY_PAWN = 4242, 103, 4452, 100
BUY_ORDER_PRICE = 395  # (cliente inglês) QueueBar.buyQueueItem: "mainBar.QueueBar.content" com 395
IMPOSE_COOLDOWN = 3600  # só turco: city_city_upgrade #3, 151 remainTime 3600
S_BLESSING = 4391  # BlessingMsg: bênção do seminário (8489)
S_EFFECT, S_POLITICS, S_HERO_BLOOD = 110, 152, 113
ATTR_EFFECT = 3  # 110.propertyType das tecnologias de atributo (só turco: teknoloji_upgrade #3)
# (cliente) SeminaryBlessFrame: o giro mostra um número de 0 a 200 e a bênção só sobe se ele passar da atual; o
# wiki (Blessing Wheel) só diz "a spinner (showing boosts)". (só turco: city_city_upgrade #140) o 1º giro do dia deu
# 10 -> 50. TODO(inventado): o quanto sobe, sorteado entre os dois números (média 40, o visto);
# ``game_settings.seminary_bless_gain`` troca
BLESS_GAIN = (10, 70)
_bless_rng = random.Random()  # os testes trocam
# (visto) tempinfos: 111-113 ("Accelerate Building Construction Cooldown 1/3/7 times") e 763 ("Collect Levy")
ACCELERATE, LEVY = 12, 42  # QuestCondictionInfos.CondictionType


def _send_player(s: GameSession) -> None:
    assert s.snapshot is not None
    s.send(S_PLAYER, b.complete(player_info(s, s.snapshot)))


def _buildings(s: GameSession, only: list[Building]) -> pb.BuildingInfoListMsg:
    snap = s.snapshot
    assert snap is not None and snap.castle is not None
    return b.buildings_msg(snap, s.ctx.templates, only, cs.impose_used(snap.castle, s.ctx.clock.now()))


def _refuse(s: GameSession, code: int, why: str, **extra: object) -> None:
    s.log.info(f"{code} recusado", motivo=why, **extra)


@router.on(5015)
async def castle_update(s: GameSession, _: object) -> None:
    """Sincroniza recursos: acumula a produção no banco e manda o 109."""
    snap = s.snapshot
    assert snap is not None and snap.castle is not None
    if snap.castle.produced_at is not None:
        cs.settle(snap, s.ctx.templates, s.ctx.clock.now())
        await s.ctx.characters.save(snap.character, snap.castle)
    castle_yield(s)


@router.on(8281)
async def building_init(s: GameSession, _: object) -> None:
    """Fim do tutorial na cidade externa: prédios iniciais e a fila de prédios (``sendInitBuildAndQueue``)."""
    snap = s.snapshot
    assert snap is not None and snap.castle is not None
    now = s.ctx.clock.now()
    cs.start_production(snap, now)
    new = [] if next(cs.orders_of(snap, cs.BUILD), None) else [cs.new_order(snap, cs.BUILD, now, 1)]
    await s.ctx.characters.save(snap.castle, *new)
    castle_yield(s)
    castle_yield(s)
    s.send(S_ARMY_PAWN, castle_pawns(snap, s.ctx.templates))
    s.send(S_BUILDINGS, _buildings(s, snap.buildings))
    for order in new:  # o cliente acrescenta sem checar repetição: só a ordem recém-criada
        s.send(S_ORDER_ADD, cs.order_info(order, now))


def _check_target(s: GameSession, snap: PlayerSnapshot, target: Row) -> str | None:
    if int(target["BuildingGrade"]) > int(_config(s, "BUILD_MAX_GRADE", 80)):
        return "nível máximo"
    if int(target["PlayerGrades"]) > snap.character.grades:
        return "nível do jogador"
    if cs.missing_requirements(snap, s.ctx.templates, target):
        return "pré-requisito"
    return None


def _config(s: GameSession, name: str, default: int) -> int:
    row = next(s.ctx.templates.find("ConfigInfos", ConfigName=name), None)
    return int(row["ConfigValue"]) if row else default


async def _build(s: GameSession, code: int, building: Building | None, target: Row) -> None:
    """Paga, troca o template, ocupa a fila e libera o que o nível novo libera (8202 e 8203)."""
    snap = s.snapshot
    assert snap is not None and snap.castle is not None
    c, templates, now = snap.character, s.ctx.templates, s.ctx.clock.now()
    why = _check_target(s, snap, target)
    order = cs.free_order(snap, cs.order_type_for(target), now)
    gold, crystals = int(target["GoldConsume"]), int(target["CrystalsConsume"])
    before = cs.yield_msg(snap, templates, now)  # já conta a produção pendente
    if why is None and order is None:
        why = "fila ocupada"
    if why is None and (before.goldTotalCount < gold or c.crystals < crystals):
        why = "recursos"
    if why is not None:
        _refuse(s, code, why, template=target["TemplateId"])
        return
    assert order is not None
    cs.settle(snap, templates, now)
    c.gold, c.crystals = c.gold - gold, c.crystals - crystals
    if building is None:
        building = Building(c.id or 0, int(target["TemplateId"]))
        snap.buildings.append(building)
    building.template_id = int(target["TemplateId"])
    duration = int(target["UpgradeTime"])
    auto_cool = duration > 0 and free_cool(s, snap)
    order.begin_at, order.need_time = now, 0 if auto_cool else duration
    unlocked = cs.unlock(snap, templates, building)
    quests = rules.update_building_quests(snap, templates)
    # Free VIP acceleration counts just like a manual 5172 building reset.
    if auto_cool and order.order_type == cs.BUILD:
        for quest in rules.quest_event(snap, templates, ACCELERATE, cs.BUILD, 1):
            if quest not in quests:
                quests.append(quest)
    await s.ctx.characters.save(c, snap.castle, building, order, *unlocked, *quests)

    paid = pb.CastleYieldMsg()
    paid.CopyFrom(before)
    paid.goldTotalCount, paid.crystalsCount = before.goldTotalCount - gold, before.crystalsCount - crystals
    s.send(cs.S_CASTLE_YIELD, paid)
    after = cs.yield_msg(snap, templates, now)
    grade, attr_tech = int(target["BuildingGrade"]), target["MasterType"] == rules.TECH_ATTR
    # o efeito sai e volta: (dedução) o 1º 110 é o nível velho negativo (só turco: teknoloji_upgrade #3/#6, -324 e
    # +342 no Hero MATK 18 -> 19; no 0 -> 1 do inglês é -0 = 0). Só o novo quando o prédio nasce (8202)
    steps = ([(grade - 1, -1, paid)] if code == 8203 else []) + [(grade, 1, after)]
    bless = c.seminary_effect
    if (tech := cs.gold_tech(templates, target)) is not None:
        # (visto) oficial_20261023-231733-1 #3971-#3978, Gold Production 0 -> 1: cada efeito com 110 (PropertyType1,
        # ouro do nível), 109 e 152; depois o 109 de sempre. (dedução) o 110 do nível velho vai 0, como na bênção
        # (só turco: city_city_upgrade #132)
        for g, sign, msg in steps:
            value = rules.boosted(tech[1] * g, bless) if sign > 0 else 0
            s.send(S_EFFECT, pb.PropertyUpdatedMsg(propertyType=tech[0], value=value))
            s.send(cs.S_CASTLE_YIELD, msg)
            s.send(S_POLITICS, cs.politics_msg(snap, templates))
    elif attr_tech:
        # (só turco: teknoloji_upgrade #2-#10) cada efeito com 110 tipo 3 e 150 (o 4902 antes do 150 sai no
        # GameSession.send); o 109 final sai mesmo sem mudança. O cliente ignora o tipo 3 (PlayerEffectHelper)
        effect = templates.get("EffectTempInfos", int(target["Property1"])) or {}
        per, kind = int(effect.get("Property1", 0)), int(effect.get("PropertyType1", 0))
        troop = kind - (rules.ADV_TECH if kind >= 2 * rules.ADV_TECH else 0) in rules.TROOP_TECH
        for g, sign, _ in steps:
            _attr_step(s, sign * rules.boosted(per * g, bless), troop)
        if troop:  # (visto) captura 20261029-121453-1 #644-#653: um 4902 depois do último 100, antes do 109
            from .systems import send_fight_add  # systems importa este módulo

            send_fight_add(s)
    if after != paid or attr_tech:  # o oficial manda o segundo 109 só quando rendimento/teto/população mudam
        s.send(cs.S_CASTLE_YIELD, after)
    # nível do quartel que libera um tipo de tropa (NeedBuilding = o template novo): 100 com todas as tropas do
    # castelo e o tipo novo com 0, antes do 151 (tutorial_en #2208-#2213, Barracks Lvl. 4: 109, 100, 151, 4130, 83);
    # subir sem liberar nada não manda o 100 (tutorial_en #1577-#1581, Barracks Lvl. 2)
    fresh = [p for p in unlocked_pawns(snap, templates) if _need_building(templates, p.template_id) in {
        b.template_id for b in (building, *unlocked)}]  # fmt: skip
    if fresh:
        s.send(S_ARMY_PAWN, castle_pawns(snap, templates))
    s.send(S_ORDER_USE, cs.order_info(order, now))
    s.send(S_BUILDINGS, _buildings(s, [building, *unlocked]))
    # texto do oficial inglês (83, tutorial_en #594: "Town Hall has been upgraded to Lvl. 2")
    text = f"{target['BuildingName']} has been upgraded to Lvl. {target['BuildingGrade']}"
    s.send(S_CHAT, pb.ChatChannelMsg(channel=3, encodeMsg=text))
    if quests:
        s.send(S_QUESTS, quest_update(quests, rules.quest_bitmap(snap)))


def _need_building(templates: GameTemplates, pawn_template: int) -> int:
    return int((templates.get("PawnTempInfos", pawn_template) or {}).get("NeedBuilding") or 0)


@router.on(8203)
async def building_upgrade(s: GameSession, msg: pb.BuildingOptionReqMsg) -> None:
    snap = s.snapshot
    assert snap is not None
    building = next((x for x in snap.buildings if x.id == msg.buildingId and x.id), None)
    row = cs.template(s.ctx.templates, building.template_id) if building else None
    target = cs.template(s.ctx.templates, int(row["NextGradeTemplateId"] or 0)) if row else None
    if building is None or target is None:
        _refuse(s, 8203, "prédio inexistente ou no máximo", building=msg.buildingId)
        return
    await _build(s, 8203, building, target)


@router.on(8202)
async def building_create(s: GameSession, msg: pb.BuildingOptionReqMsg) -> None:
    """Só tecnologias (SeminaryFrameBottomView): constrói o nível 1 de um tipo que ainda não existe."""
    snap = s.snapshot
    assert snap is not None
    target = cs.first_grade(s.ctx.templates, msg.sonType)
    if target is None or target["MasterType"] not in cs.TECH or cs.by_son_type(snap, s.ctx.templates, msg.sonType):
        _refuse(s, 8202, "tipo inválido ou já existe", son_type=msg.sonType)
        return
    await _build(s, 8202, None, target)


@router.on(8279)
async def load_orders(s: GameSession, _: object) -> None:
    assert s.snapshot is not None
    s.send(S_ORDER_LIST, b.complete(cs.order_list(s.snapshot, s.ctx.clock.now())))


@router.on(5172)
async def order_quick(s: GameSession, msg: pb.BuildingReqMsg) -> None:
    """Acelera com diamante: 5 por 10 minutos (``cs.quick_cost``). index 1 = só diamante, 2 = vinculado primeiro,
    0 = privilégio VIP grátis (*(cliente)* ``QueueBar``/``SeminaryFrameBottomView`` mandam index 0 só com VIP:
    ``vip.free_cool``). orderId 0 = todas as filas de prédio."""
    snap = s.snapshot
    assert snap is not None
    c, now = snap.character, s.ctx.clock.now()
    if msg.orderId:
        orders = [o for o in snap.orders if o.order_id == msg.orderId and o.remain(now) > 0]
    else:
        orders = [o for o in cs.orders_of(snap, cs.BUILD) if o.remain(now) > 0]
    cost = sum(cs.quick_cost(o.remain(now)) for o in orders)
    free = msg.index == 0 and free_cool(s, snap)
    valid = bool(orders) and (msg.index in (1, 2) or free)  # validar antes: pay() já debita
    ref = f"order:{msg.orderId}"
    entry = pay(c, cost, bind=msg.index == 2, reason="order_quick", ref=ref, now=now) if valid and not free else None
    if not valid or (entry is None and not free):
        _refuse(s, 5172, "sem ordem, VIP ou sem diamante", order=msg.orderId, index=msg.index, cost=cost)
        return
    for o in orders:
        o.begin_at, o.need_time = now, 0
    # (visto) tempinfos: Para1 1 = cs.BUILD (fila de prédio), Title "... 1 time" = 1 por ação;
    # (cliente) NewbieBaseActionMediator.as case 12 = QueueBar
    build = any(o.order_type == cs.BUILD for o in orders)
    quests = rules.quest_event(snap, s.ctx.templates, ACCELERATE, cs.BUILD, 1) if build else []
    await s.ctx.characters.save(c, *([entry] if entry else []), *orders, *quests)
    _send_player(s)
    from . import events  # handlers.events importa login, que importa este módulo

    # LeedTemp 15 "Consume Balens/Bound Balens": (visto, só turco: replay #1288-#1294) 3, 4152 (totalNum 25), 150,
    # 4434, 111, 102 e o 83 da devoção ("Your devotion level has increased to N.", tutorial_en #16); aqui o 83 vai
    # logo depois do 4152, como nos outros leeds
    # chamado aqui para sair antes do 111/102, como na captura; o gancho geral do on_packet (session.py) vê o leed
    # já feito no dia e não repete. VIP grátis (index 0) não gasta diamante: não conta
    if entry is not None:
        await events.leed_done(s, events.BALEN_LEED)
        balens_changed(s)  # (visto) oficial_20261024-191924-1 #1341-#1346: 3, 150, 4434, 111, 102 (leed já feito)
    s.send(S_ALERT, pb.ChatChannelMsg(channel=7, encodeMsg="Cooldown successful."))  # (visto) 191924 #1345
    s.send(S_ORDER_QUICK, pb.OrderQuickRspMsg(orderInfo=[cs.order_info(o, now) for o in orders]))
    if quests:
        s.send(S_QUESTS, quest_update(quests, rules.quest_bitmap(snap)))


@router.on(5175)
async def order_add(s: GameSession, msg: pb.PayTypeMsg) -> None:
    """Compra a segunda fila de prédios (395 diamantes; payType 0 = pode usar vinculado)."""
    snap = s.snapshot
    assert snap is not None
    c, now = snap.character, s.ctx.clock.now()
    if sum(1 for _ in cs.orders_of(snap, cs.BUILD)) >= cs.BUILD_ORDER_LIMIT:
        _refuse(s, 5175, "limite de filas")
        return
    entry = pay(c, BUY_ORDER_PRICE, bind=msg.payType == 0, reason="order_add", ref="build_order", now=now)
    if entry is None:
        _refuse(s, 5175, "sem diamante")
        return
    order = cs.new_order(snap, cs.BUILD, now)
    await s.ctx.characters.save(c, entry, order)
    _send_player(s)
    s.send(S_ORDER_ADD, cs.order_info(order, now))


@router.on(8327)
async def gold_impose(s: GameSession, _: object) -> None:
    """Cobrança de ouro no conselho (LevyView): 901.Property1*6 + mina.Property1*3, 5 por dia,
    fila tipo 3 ocupada por 1 hora. (só turco: login.json/city) 46.620 = 7320*6 + 900*3; (visto)
    oficial_20261023-171155-1 #5876: 11.280 = 1880*6."""
    snap = s.snapshot
    assert snap is not None and snap.castle is not None
    c, templates, now = snap.character, s.ctx.templates, s.ctx.clock.now()
    council = cs.by_son_type(snap, templates, cs.COUNCIL)
    cs.impose_order(snap, now)  # chegou ao 14 sem ``push_level`` (EXP de pacote, ``player.granted``): a fila nasce aqui
    order, used = cs.free_order(snap, cs.IMPOSE, now), cs.impose_used(snap.castle, s.ctx.clock.now())
    if council is None or order is None or used >= b.MAX_IMPOSE or c.grades < cs.IMPOSE_GRADE:
        _refuse(s, 8327, "sem conselho, fila ocupada, sem cobranças ou nível", used=used)
        return
    gold = cs.levy_gold(snap, templates)
    cs.settle(snap, templates, now)  # antes de somar: a cobrança pode passar do teto
    c.gold += gold
    snap.castle.impose_used, snap.castle.imposed_at = used + 1, now
    order.begin_at, order.need_time = now, 0 if free_cool(s, snap) else IMPOSE_COOLDOWN
    # (visto) tempinfos: 763 = tipo 42, Para1 0, "Collect Levy" no Town Hall; (cliente) case 16 = levyBtn
    quests = rules.quest_event(snap, templates, LEVY, 0, 1)  # cada cobrança conta 1 (dedução)
    await s.ctx.characters.save(c, snap.castle, order, *quests)
    # (visto) oficial_20261023-171155-1 #5875-#5880: 112 da missão 763, 109, 111, 151, 4242 e 83, com o texto
    # "Successfully levied 11,280 gold!"
    if quests:
        s.send(S_QUESTS, quest_update(quests, rules.quest_bitmap(snap)))
    castle_yield(s)
    text = f"Successfully levied {gold:,} gold!"
    s.send(S_ALERT, pb.ChatChannelMsg(channel=7, encodeMsg=text))
    s.send(S_ORDER_USE, cs.order_info(order, now))  # antes do 4242: a LevyView redesenha nele
    s.send(S_IMPOSE, pb.GoldImposeMsg(leftImpose=used + 1, maxImpose=b.MAX_IMPOSE))
    s.send(S_CHAT, pb.ChatChannelMsg(channel=3, encodeMsg=text))


@router.on(5174)
async def transfer_energy(s: GameSession, msg: pb.PayTypeMsg) -> None:
    """Enche a energia de teleporte (TransferBuildFrame): (máximo - atual)/5 diamantes; payType 2 = vinculado."""
    snap = s.snapshot
    assert snap is not None and snap.castle is not None
    c, castle, now = snap.character, snap.castle, s.ctx.clock.now()
    top = cs.energy_max(s.ctx.templates)
    cost = (top - castle.energy) // 5
    entry = pay(c, cost, bind=msg.payType == 2, reason="transfer_energy", ref="castle", now=now) if cost > 0 else None
    if entry is None:
        _refuse(s, 5174, "energia cheia ou sem diamante", energy=castle.energy)
        return
    castle.energy = top
    await s.ctx.characters.save(c, castle, entry)
    _send_player(s)
    s.send(S_TRANSFER, pb.TransInfoMsg(currentEnergy=castle.energy, remainTime=0))


@router.on(5173)
async def transfer_cool(s: GameSession, _: pb.PayTypeMsg) -> None:
    # sem chamador no cliente decompilado e sem recarga de teleporte aqui: só devolve o estado
    assert s.snapshot is not None and s.snapshot.castle is not None
    s.send(S_TRANSFER, pb.TransInfoMsg(currentEnergy=s.snapshot.castle.energy, remainTime=0))


@router.on(8562)
async def castle_time_cancel(s: GameSession, _: object) -> None:
    """Cancela a trégua do castelo (buff 2001; ``PlayerBufferManager.removeBuffer``: o jogador tirou o ícone ou o
    relógio chegou a 0): grava o fim agora e confirma com o 4452 zerado, que tira o ícone."""
    assert s.snapshot is not None
    if (st := buffs.stop(s.snapshot, buffs.PROTECTION, s.ctx.clock.now())) is not None:
        await s.ctx.characters.save(st)
    s.send(S_CASTLE_TIME, pb.BaseCastleMsg(defenceLefttime=0))


def _attr_step(s: GameSession, value: int, troop: bool) -> None:
    """Um 110 tipo 3 de tecnologia de atributo e o exército. Herói: 110 e 150 (com o 4902). Tropa (só turco:
    city_city_upgrade #52-#59): o 110 repetido, 150 sem o 4902 e o 100 das tropas do castelo; (dedução) o 110 vai uma
    vez por tropa do 100 e mais uma (5 no 100, 6 no turco)."""
    from .player import _army  # player importa castle (game)

    snap = s.snapshot
    assert snap is not None
    pawns = castle_pawns(snap, s.ctx.templates) if troop else None
    for _ in range(len(pawns.armyPawn) + 1 if pawns is not None else 1):
        s.send(S_EFFECT, pb.PropertyUpdatedMsg(propertyType=ATTR_EFFECT, value=value))
    _army(s, cards=not troop)
    if pawns is not None:
        s.send(S_ARMY_PAWN, pawns)


HERO_HP = 145  # rules.HERO_TECH: "Live"


def _hp_drop(s: GameSession, old: int, building: Building) -> None:
    """(só turco: city_city_upgrade #37-#41) sem a tecnologia de HP a vida passa do máximo: o excesso volta à reserva
    (hp 23362 -> 22808, blood +554) e sai no 113 antes do 110 negativo."""
    snap, templates, now = s.snapshot, s.ctx.templates, s.ctx.clock.now()
    assert snap is not None and snap.leader is not None
    c, leader = snap.character, snap.leader
    new, c.seminary_effect = c.seminary_effect, old
    before = b.hero_hp(leader, rules.leader_stats(snap, templates, now).live)
    at = snap.buildings.index(building)
    snap.buildings.pop(at)
    after = b.hero_hp(leader, rules.leader_stats(snap, templates, now).live)
    snap.buildings.insert(at, building)
    c.seminary_effect = new
    if before > after:
        leader.blood += before - after
        leader.hp = after
        hero = pb.SimpleHeroInfoMsg(heroId=leader.id or 0, hp=after, blood=leader.blood, bloodId=leader.blood_id)
        s.send(S_HERO_BLOOD, hero)


def _rebless(s: GameSession, old: int) -> None:
    """(só turco: city_city_upgrade #14-#137) cada tecnologia já subida sai de novo com a bênção velha (negativa) e a
    nova: herói (141-146), tropa (120-124), na ordem do tipo, e o ouro com 110 (0), 109 sem ele, 152, 110, 109, 152."""
    from .player import hp_pack  # player importa castle (game)

    snap, templates = s.snapshot, s.ctx.templates
    assert snap is not None
    new = snap.character.seminary_effect
    techs = sorted(
        (t for t in rules.attr_techs(snap, templates) if t[2]), key=lambda t: (t[0] in rules.TROOP_TECH, t[0])
    )
    pack = 0
    for kind, _, base, building in techs:
        troop = kind in rules.TROOP_TECH
        hp = kind == HERO_HP and snap.leader is not None
        if hp:
            _hp_drop(s, old, building)
        _attr_step(s, -rules.boosted(base, old), troop)
        hp_pack(s, pack)  # (só turco: #48) o 83 da cura sai depois do passo seguinte
        pack = rules.heal_hero(snap, templates, s.ctx.clock.now()) if hp else 0  # o 150 do +600 já vem cheio (#44)
        _attr_step(s, rules.boosted(base, new), troop)
    hp_pack(s, pack)
    for building in snap.buildings:
        row = cs.template(templates, building.template_id)
        if row is None or (tech := cs.gold_tech(templates, row)) is None or not int(row["BuildingGrade"]):
            continue
        value = rules.boosted(tech[1] * int(row["BuildingGrade"]), new)
        now = s.ctx.clock.now()
        without = cs.yield_msg(snap, templates, now)
        without.goldYield -= value
        s.send(S_EFFECT, pb.PropertyUpdatedMsg(propertyType=tech[0], value=0))
        s.send(cs.S_CASTLE_YIELD, without)
        s.send(S_POLITICS, cs.politics_msg(snap, templates))
        s.send(S_EFFECT, pb.PropertyUpdatedMsg(propertyType=tech[0], value=value))
        s.send(cs.S_CASTLE_YIELD, cs.yield_msg(snap, templates, now))
        s.send(S_POLITICS, cs.politics_msg(snap, templates))


@router.on(8489)
async def seminary_bless(s: GameSession, _: object) -> None:
    """Bênção do seminário (``SeminaryBlessFrame``): gasta cristais e sobe a bênção (``BLESS_GAIN``) até
    ``Blessing_Max``; ``Blessing_Buffer`` (10, "默认祝福效果") é a de todo dia às 5h (``daily.BLESS_BASE``).

    Sempre responde 4391, também na recusa, com o valor atual: sem ele o cliente não reabre fechar e confirmar.
    O custo (``Blessing_Cast``) é do ConfigInfos; o ``Blessing_ItemId`` não entra, o botão só confere cristais.
    Resposta (só turco: city_city_upgrade #13-#142): 109 dos cristais, as tecnologias de novo (``_rebless``), 3,
    4152 do leed 33, 4391 e 83 da devoção; o 3 seguinte (#142) é do 5158 (o inglês também abre com ele: tutorial_en
    #2089), e o 109 do fim (#148, igual ao #136) é a resposta do 5015."""
    assert s.snapshot is not None
    c, now = s.snapshot.character, s.ctx.clock.now()
    cost = _config(s, "Blessing_Cast", 2000)
    top = _config(s, "Blessing_Max", 200)
    count = c.bless_count_today(now)
    if c.seminary_effect >= top or c.crystals < cost:
        s.log.info("8489 recusado", bencao=c.seminary_effect, cristais=c.crystals)
        s.send(S_BLESSING, pb.BlessingMsg(increase=c.seminary_effect, usedCount=count))
        return
    from . import events  # handlers.events importa login, que importa este módulo
    from .player import _player  # player importa castle (game)

    c.crystals -= cost
    castle_yield(s)  # ainda com a bênção velha (#13)
    old = c.seminary_effect
    lo, hi = s.ctx.world.settings.get("seminary_bless_gain") or BLESS_GAIN
    c.seminary_effect = min(top, old + _bless_rng.randint(int(lo), int(hi)))
    c.seminary_count, c.seminary_day = count + 1, gameday.today(now)
    quests = rules.quest_event(s.snapshot, s.ctx.templates, rules.SEMINARY_CONDITION, 0, 1)  # missão 57 (8489)
    await s.ctx.characters.save(c, *quests)
    _rebless(s, old)
    if s.snapshot.leader is not None:
        await s.ctx.characters.save(s.snapshot.leader)
    _player(s)
    devotion = events.devotion(s)
    # LeedTemp 33 "Spin the Blessing Wheel" é esta bênção
    await events.leed_done(s, events.WHEEL_LEED, say=False)
    s.send(S_BLESSING, b.complete(pb.BlessingMsg(increase=c.seminary_effect, usedCount=c.seminary_count)))
    if events.devotion(s) != devotion:
        events.say_devotion(s)
    if quests:
        s.send(S_QUESTS, quest_update(quests, rules.quest_bitmap(s.snapshot)))
