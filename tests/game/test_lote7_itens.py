"""Lote 7 da auditoria (itens/forja): caixas pela descrição, autoBuy da composição, ordem de consumo, lojas de
pontuação, Amethyst e honra, leilão (ordem e reempilhar). Ver docs/itens.md e docs/progresso.md."""

from pathlib import Path

import pytest

from tests.game.harness import Game, logged_in
from tests.game.test_mall import _put, _sell, last
from tests.game.test_shop import buy, me
from wartune_server.domain.models import BagType, Item, PlayerSnapshot
from wartune_server.game import bag, rewards
from wartune_server.game import events as ev
from wartune_server.game.handlers import mall as h
from wartune_server.protocol.messages import wartune_pb2 as pb

GEM1, GEM2, GEM3 = 2050101, 2050102, 2050103  # Lvl. 1-3 Physical Attack Gem (ComposeTempInfos 33 e 34, 4 por 1)


async def _give(g: Game, tid: int, count: int, pos: int, binds: bool = True) -> Item:
    item = Item(g.user_id, tid, pos=pos, count=count, is_binds=binds)
    me(g).items.append(item)
    await g.server.services.characters.save(item)
    return item


async def _grade(g: Game, grades: int) -> None:
    c = me(g).character
    c.grades = grades
    await g.server.services.characters.save(c)


def _count(snap: PlayerSnapshot, tid: int) -> int:
    return bag.count_of(snap, tid)


# --- caixa com conteúdo pelo catálogo ---


async def test_caixa_206_abre_pelo_catalogo(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        await _grade(g, 40)
        await _give(g, 2060044, 1, pos=20)  # Guild Treasure: "Contains: Mount Training Whip x30, Shadow Crystal x10."
        g.client.send(5006, pb.ItemUseMsg(pos=20, count=1, bagType=1))
        got = await g.until(83)
        assert pb.ChatChannelMsg.FromString(got[-1].body).encodeMsg == (
            "Received: Mount Training Whip x30, Shadow Crystal x10"
        )
        assert (_count(me(g), 208017), _count(me(g), 208012), _count(me(g), 2060044)) == (30, 10, 0)

        gold = me(g).character.gold
        await _give(g, 2060028, 2, pos=21)  # Fayden's Reliquary: "one of the following: 50000 Gold, 10000 Daru."
        g.client.send(5006, pb.ItemUseMsg(pos=21, count=2, bagType=1))
        await g.until(83)
        c = me(g).character
        assert (c.gold - gold) // 50000 + c.strategy // 10000 >= 2  # uma das duas por caixa
        assert _count(me(g), 2060028) == 0


async def test_reconstructed_material_packs(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        await _grade(g, 40)
        cases = [
            (2060407, {208014: 200}),
            (2060064, {2129500: 10}),
            (2060488, {3250101: 6, 3260101: 6}),
        ]
        for tid, expected in cases:
            before = {t: _count(snap, t) for t in expected}
            pos = bag.free_positions(snap, g.server.services.clock.now())[-1]
            await _give(g, tid, 3, pos=pos)
            g.client.send(5006, pb.ItemUseMsg(pos=pos, count=2, bagType=1))
            await g.until(83)
            assert _count(snap, tid) == 1
            assert {t: _count(snap, t) - before[t] for t in expected} == expected
            # Finish the stack; its old slot is available for the rewards.
            g.client.send(5006, pb.ItemUseMsg(pos=pos, count=1, bagType=1))
            await g.until(83)
            assert _count(snap, tid) == 0

        souls = [3290101, 3290201, 3290301, 3290401, 3290501]
        before_souls = sum(_count(snap, t) for t in souls)
        pos = bag.free_positions(snap, g.server.services.clock.now())[-1]
        await _give(g, 2060487, 10, pos=pos)
        g.client.send(5006, pb.ItemUseMsg(pos=pos, count=10, bagType=1))
        await g.until(83)
        assert _count(snap, 2060487) == 0
        assert sum(_count(snap, t) for t in souls) == before_souls + 10

        saved = await g.server.services.characters.snapshot(g.user_id)
        assert sum(_count(saved, t) for t in souls) == before_souls + 10


async def test_container_full_inventory_keeps_unopened_pack(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        snap = me(g)
        now = g.server.services.clock.now()
        pos = bag.free_positions(snap, now)[0]
        before = (_count(snap, 3250101), _count(snap, 3260101))
        await _give(g, 2060488, 1, pos=pos)
        # Enchantment pack grants two different items; consuming it frees only one slot.
        for free in bag.free_positions(snap, now):
            await _give(g, GEM1, 1, pos=free)
        g.client.send(5006, pb.ItemUseMsg(pos=pos, count=1, bagType=1))
        await g.idle()
        assert _count(snap, 2060488) == 1
        assert (_count(snap, 3250101), _count(snap, 3260101)) == before


# --- autoBuy da composição de pedras ---


async def test_compose_now_compra_o_que_falta_e_sobe_a_cadeia(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        await _grade(g, 30)
        c = me(g).character
        c.gold, c.gift_token, c.point = 10**5, 1000, 0
        await g.server.services.characters.save(c)
        await _give(g, GEM1, 8, pos=20)  # dá 2 de nível 2; faltam 2, compradas a 85 vinculados (ShopTempInfo 44)
        g.client.send(5153, pb.StoreReqMsg(composeId=34, composeNum=1, autoBuy=True, payType=0))
        await g.until(89)
        assert (_count(me(g), GEM1), _count(me(g), GEM2), _count(me(g), GEM3)) == (0, 0, 1)
        assert me(g).character.gift_token == 1000 - 2 * 85

        await _give(g, GEM1, 3, pos=21)  # sem Balens: recusa e nada muda
        c.gift_token = 0
        g.client.send(5153, pb.StoreReqMsg(composeId=33, composeNum=1, autoBuy=True, payType=0))
        g.client.send(5153, pb.StoreReqMsg(composeId=33, composeNum=1))  # sem autoBuy: falta material
        await g.idle()
        assert _count(me(g), GEM1) == 3


# --- ordem de consumo ---


def test_consome_vinculado_primeiro_e_depois_pela_posicao() -> None:
    from types import SimpleNamespace

    free_late = Item(1, GEM1, pos=1, count=5, is_binds=False)
    bound = Item(1, GEM1, pos=9, count=5, is_binds=True)
    free_early = Item(1, GEM1, pos=0, count=1, is_binds=False)
    snap: PlayerSnapshot = SimpleNamespace(items=[free_late, bound, free_early])  # type: ignore[assignment]
    changed, gone = bag.take(snap, GEM1, 7)
    assert gone == [bound, free_early] and changed == [free_late] and free_late.count == 4
    assert rewards.take_one(snap, GEM1) == (free_late, False)


# --- lojas de pontuação 8/15 e Amethyst (11) ---


async def test_loja_de_selos_paga_com_a_essencia(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        await _give(g, 3101021, 70, pos=20)  # Essence of Water; ShopTempInfo 849 = Water Sylph Seal por 60
        g.client.send(5154, buy(849, 1))
        got = await g.until(90)
        assert pb.ShopMsg.FromString(got[-1].body).buyInfo.result == 1
        assert (_count(me(g), 3101021), _count(me(g), 2060404)) == (10, 1)
        g.client.send(5154, buy(849, 1))  # só 10: falta
        assert pb.ShopMsg.FromString((await g.until(90))[-1].body).buyInfo.result == 4


async def test_amethyst_da_mina_paga_a_loja_de_ametista(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        await _grade(g, 30)
        now = g.server.services.clock.now()
        await g.server.services.characters.save(rewards.add_amethyst(me(g), 250, now))
        g.client.send(5154, buy(1067, 1))  # 2030102 por 200 MineScore
        got = await g.until(90)
        assert pb.ShopMsg.FromString(got[-1].body).buyInfo.result == 1
        assert pb.PlayerMsg.FromString(next(p for p in got if p.code == 3).body).mineScore == 50
        st = ev.peek(me(g), rewards.AMETHYST_KEY)
        assert st is not None and st.value == 50
        g.client.send(5154, buy(1067, 1))
        assert pb.ShopMsg.FromString((await g.until(90))[-1].body).buyInfo.result == 4


# --- leilão: cancelar reempilha ---


async def test_cancelar_leilao_reempilha_na_pilha_incompleta(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as a:
        horn = await _put(a, 208002, 10)
        a.client.send(8448, _sell(horn, count=4, point=40, hour=8))
        await a.until(4352)
        listing = (await a.server.services.characters.read(lambda uow: uow.mall.by_seller(a.user_id)))[0]
        a.client.send(8454, pb.AuctionItemReqMsg(id=listing.id))
        assert last(await a.until(4358), pb.CanceltemRspMsg).result == h.OK
        horns = [i for i in me(a).items if i.template_id == 208002 and i.bag_type == BagType.BAG]
        assert [(i.pos, i.count) for i in horns] == [(5, 10)]


# --- paginação da lista de amigos (4156) ---


async def test_lista_de_amigos_vai_em_paginas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from wartune_server.domain.models import Relation
    from wartune_server.game import social

    monkeypatch.setattr(social, "FRIEND_PAGE", 1)
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("bruxa")
        c = await a.join("corvo")
        me(a).relations.extend(Relation(a.user_id, o.user_id, 1, group_id=2) for o in (b, c))
        session = a.server.online.get(a.user_id)
        assert session is not None
        pages = await social.friend_list(session)
        assert [(p.maxPage, p.curPage, len(p.relationList)) for p in pages] == [(2, 0, 1), (2, 1, 1)]


# --- offline x1,5 / x2 pagos ---


async def test_offline_x2_cobra_balens_e_dobra_a_exp(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=20000) as g:
        c = me(g).character
        c.offline_seconds, c.point, c.gift_token = 7200, 0, 100
        await g.server.services.characters.save(c)
        total = c.total_gp
        g.client.send(8287, pb.OfflineRewardMsg(rateCount=20))
        player = pb.PlayerMsg.FromString((await g.until(3))[-1].body)
        assert player.totalGp == total + 120 * c.grades * 2  # 120 min x nível, x2
        assert me(g).character.gift_token == 100 - 2 * 10  # 10 por hora (0115, TODO inventado)


# --- pergaminhos de %, cartas e mascote na luta ---


def test_pergaminhos_de_porcentagem_somam_na_luta() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from tests.game.test_batalha import _templates  # type: ignore[attr-defined]
    from wartune_server.game import buffs

    now = datetime(2026, 1, 1, tzinfo=UTC)
    snap: PlayerSnapshot = SimpleNamespace(events=[], character=SimpleNamespace(id=1))  # type: ignore[assignment]
    buffs.apply(snap, 2041, 2010101, 10, 60, now)  # Physical Attack Scroll: "PATK +{Grades}%"
    buffs.apply(snap, 2037, 2010102, 5, 60, now)  # Student's Oatmeal: "Defense +{Grades}%"
    stats = buffs.percent_stats(snap, _templates(), now)
    assert stats == {"PhyAttack": 10, "PhyDefence": 5, "MagicDefence": 5}
    assert buffs.percent_stats(snap, _templates(), now.replace(hour=2)) == {}  # venceu


# --- fila de tecnologia no login (visto: 4155 com orderId 3 orderType 2) ---


def test_fila_de_tecnologia_nasce_com_a_academia_como_no_4155_ingles() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from tests.game.test_batalha import _templates  # type: ignore[attr-defined]
    from wartune_server.domain.models import Building
    from wartune_server.game import castle

    t = _templates()
    academy = next(t.find("BuildingTempInfos", SonType=castle.ACADEMY))
    snap: PlayerSnapshot = SimpleNamespace(  # type: ignore[assignment]
        character=SimpleNamespace(id=1), orders=[], buildings=[Building(1, int(academy["TemplateId"]))]
    )
    order = castle.tech_order(snap, t, datetime(2026, 1, 1, tzinfo=UTC))
    assert order is not None and (order.order_id, order.order_type) == (3, castle.TECH_ORDER)


# --- vida do campo (8338) ---


def test_restaurar_vida_no_campo_custa_200_star_points() -> None:
    import inspect

    from wartune_server.game.handlers import warfield

    src = inspect.getsource(warfield.restore_hp)
    assert warfield.RESET_STARS == 200 and "NO_STARS" in src and "FULL_HP" in src and "heal_hero" not in src


# --- loja 20 (Venus Crystal) ---


async def test_loja_venus_paga_com_cristal_e_manda_o_4725(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        now = g.server.services.clock.now()
        st = ev.state(me(g), rewards.ETERNAL_KEY, now)
        st.value = 3
        await g.server.services.characters.save(st)
        g.client.send(5154, buy(2325, 1))  # 208034 por 2 Venus Crystal (Score)
        got = await g.until(90)
        assert pb.ShopMsg.FromString(got[-1].body).buyInfo.result == 1
        assert any(p.code == 4725 for p in got)
        assert ev.peek(me(g), rewards.ETERNAL_KEY).value == 1  # type: ignore[union-attr]
        g.client.send(5154, buy(2325, 1))
        assert pb.ShopMsg.FromString((await g.until(90))[-1].body).buyInfo.result == 4


# --- destino 2100/2200 e vocação do dragão (0116, TODO(inventado)) ---


async def test_destino_2100_2200_abrem_pelo_nivel(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        await _grade(g, 70)
        g.client.send(8628)
        types = [f.fateTypes for f in pb.FateListMsg.FromString((await g.until(4544))[-1].body).fateInfo]
        assert 2100 in types and 2200 not in types


async def test_vocacao_sobe_com_a_comida_e_da_bonus_na_luta(tmp_path: Path) -> None:
    from wartune_server.game import rules
    from wartune_server.game.handlers import systems

    async with logged_in(tmp_path, novice=19000) as g:
        await _grade(g, 40)
        sy = rules.systems(me(g))
        sy.dragon_type, sy.dragon_grade, sy.dragon_gp = systems.DRAGON_DONE, 1, 0
        await g.server.services.characters.save(sy)
        await _give(g, 208032, 10, pos=20)
        g.client.send(8641, pb.FateEditMsg(useItemCount=10))
        info = pb.FateInfoMsg.FromString((await g.until(4557))[-1].body)
        assert (info.fateTypes, info.grades, info.totalGp) == (systems.DRAGON_DONE, 2, 0)  # 107: 10 para o grau 2
        assert systems.vocation_percent(me(g), g.server.services.world.settings) == {}  # 0133: vem das skills
        from wartune_server.game.handlers.campaign import passive_skills

        skills = set(passive_skills(me(g), g.server.services.templates))
        assert {7101, 7105, 7201, 7202} <= skills and 7203 not in skills  # alma inteira + Dragon Soul Heart 1-2


# --- patrulha sem captura e a 9113 montada pelos mapas (0117, TODO(inventado)) ---


async def test_agressivo_sem_pontos_anda_perto_da_origem(tmp_path: Path) -> None:
    from tests.game.test_masmorra_1001 import enter
    from tests.game.test_patrulha import _Always
    from wartune_server.game.handlers import campaign as hc

    async with logged_in(tmp_path, novice=19000) as g:
        await enter(g, 1006)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None
        node = s.campaign.node(115105)
        assert node is not None
        node["campDataId"] = -1  # sem pontos capturados
        hc.patrol_tick(s, _Always(1))
        moves = [pb.NPCMoveMsg.FromString(p.body) for p in await g.idle() if p.code == hc.S_NPC_MOVE]
        [m] = [m for m in moves if m.id == node["nodeId"]]
        x, y = node["posX"], node["posY"]
        assert abs(m.curPosX - x) + abs(m.curPosY - y) == 4


async def test_floresta_elemental_tem_conteudo(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        forest = g.server.services.world.campaigns[9113]
        assert forest["inventado"] and forest["stages"]
