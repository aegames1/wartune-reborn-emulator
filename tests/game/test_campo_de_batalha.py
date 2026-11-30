"""Campo de batalha (4005/4007) e a mina (30000): um teste por pedido (8332, 5125/5032/5033, 8337, 8338, 8599, fim,
8633, 4185 e a janela do 4248). Horários em UTC (o fuso do jogo nos testes é UTC).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.game.harness import logged_in
from wartune_server.game import battlefield as bf
from wartune_server.game.handlers import warfield
from wartune_server.protocol.messages import wartune_pb2 as pb
from wartune_server.services.clock import FakeClock

IN_4005 = datetime(2026, 10, 27, 15, 10, tzinfo=UTC)  # 4005 abre 15:00 e fecha 15:25 (template)
IN_4007 = datetime(2026, 10, 27, 17, 10, tzinfo=UTC)  # 4007 abre 17:00 e fecha 17:25
IN_MINE = datetime(2026, 10, 27, 19, 45, tzinfo=UTC)  # carrinho: 19:30 a 20:00 (texto da mina)
BEFORE_4005 = datetime(2026, 10, 27, 14, 0, tzinfo=UTC)


def _codes(got: list) -> list[int]:
    return [p.code for p in got]


def _body(got: list, code: int, cls: type) -> object:
    return cls.FromString(next(p.body for p in got if p.code == code))


def _texts(got: list, code: int = 111) -> list[str]:
    return [pb.ChatChannelMsg.FromString(p.body).encodeMsg for p in got if p.code == code]


async def _at_field(g, campaign: int, grades: int = 35) -> None:
    s = g.server.online.get(g.user_id)
    assert s is not None and s.snapshot is not None
    s.snapshot.character.grades = grades
    g.client.send(8332, pb.WorldBossMsg(param1=campaign))
    await g.idle()


async def test_8332_entra_no_campo_na_janela_com_o_4248_aberto(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.snapshot is not None
        s.snapshot.character.grades = 35
        g.client.send(8332, pb.WorldBossMsg(param1=4005))
        got = await g.idle()
        assert {125, 140, 21, 127, 4252, 150} <= set(_codes(got))
        room = _body(got, 125, pb.RoomCreatedMsg)
        assert room.room.campaignId == 4005 and room.isCross is True
        assert s.ctx is not None
        assert _body(got, 4252, pb.WarFightInfoMsg).teamId == s.ctx.warfields.fields[4005, 3].mark(g.user_id).team
        assert s.campaign is not None and s.campaign.warfield == 4005
        # o 4248 do login (o clock de 20008 manda de novo) mostra 4005 aberto
        assert dict(warfield._states_tuple(s.ctx.templates, IN_4005))[4005] == 0


async def test_8332_fora_da_janela_ou_do_nivel_nao_responde(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(BEFORE_4005)) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.snapshot is not None
        s.snapshot.character.grades = 35
        g.client.send(8332, pb.WorldBossMsg(param1=4005))  # 14:00, antes de abrir
        assert await g.idle() == []
        assert s.campaign is None


async def test_coleta_e_entrega_do_minerio_no_campo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bf.random, "choice", lambda sides: sides[-1])  # o lado sorteado: 2, dono dos nós abaixo
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4007)) as g:
        await _at_field(g, 4007)
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=4007006, paraBool1=True))  # nó de coleta (superior)
        assert 143 in _codes(await g.idle())
        g.client.send(5032, pb.CallBackReqMsg(mapId=4007, nodeId=4007006, cmd=2))
        got = await g.idle()
        assert _codes(got).count(4175) == 1 and _texts(got) == [warfield.ENTERED_TEXT]
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None
        s.ctx.warfields.fields[4007, 3].mark(g.user_id).carry = "superior"  # a qualidade é sorteada na coleta
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=4007012, paraBool1=True))  # entrega
        assert _body(await g.idle(), 29, pb.CampaignConfirmMsg).body == warfield.DELIVER_BODY
        g.client.send(5033, pb.CampaignReqMsg(paraInt1=4007, paraInt2=4007012, paraBool1=True))
        got = await g.idle()
        assert bf.turn_in_text("superior", 30, 3, 3) in _texts(got)
        assert _body(got, 4252, pb.WarFightInfoMsg).score == bf.START_SCORE + 30
        assert _body(got, 4252, pb.WarFightInfoMsg).twoScore == 30  # o lado soma a entrega
        assert 4471 in _codes(got)  # a honra do dia
        assert s.campaign is not None and s.campaign.warfield == 4007


async def test_8337_lista_quem_esta_no_campo(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4007)) as g:
        await _at_field(g, 4007)
        g.client.send(8337)
        order = _body(await g.until(4255), 4255, pb.WarReportListMsg)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None
        team = s.ctx.warfields.fields[4007, 3].mark(g.user_id).team
        assert [(i.userId, i.teamId, i.score) for i in order.info] == [(g.user_id, team, bf.START_SCORE)]


async def test_8338_restaura_vida_so_dentro_do_campo(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4007)) as g:
        g.client.send(8338)
        assert await g.idle() == []  # fora do campo: nada
        await _at_field(g, 4007)
        g.client.send(8338)
        assert _texts(await g.idle()) == [warfield.FULL_HP]


async def test_8599_entradas_do_campo_aberto(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        g.client.send(8599, pb.CampaignReqMsg(paraInt1=4005))
        got = await g.idle()
        assert _body(got, 4493, pb.CampaignReqMsg).paraBool1 is False


async def test_fim_da_partida_com_o_premio_e_a_saida(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        await _at_field(g, 4005)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None
        field = s.ctx.warfields.fields[4005, 3]
        team = field.mark(g.user_id).team
        field.gain(team, 30)
        await warfield.settle(s.ctx, field)  # o relógio chama isto depois do StopTime
        got = await g.idle()
        assert warfield.END_TEXT in _texts(got, 83)
        assert bf.win_text() in _texts(got, 83)
        assert _body(got, 4254, pb.WarReportListMsg).oneTeamId == team
        assert 22 in _codes(got) and s.campaign is None


async def test_8633_mina_com_carrinho_e_coleta(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_MINE)) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.snapshot is not None
        s.snapshot.character.grades = 30
        g.client.send(8633)
        got = await g.idle()
        assert {125, 140, 21, 127, 4548} <= set(_codes(got))
        tram = _body(got, 4548, pb.TramcarInfoMsg)  # 183522 #6036: o que falta até as 20:00, count 2
        assert (tram.activeTime, tram.count, tram.multiple) == (15 * 60, 2, 2)
        enter = _body(got, 21, pb.RoomEnterMsg).player[0]  # 183522 #6034
        assert (enter.curPosX, enter.curPosY) == bf.START == (167, 183)
        nodes = _body(got, 127, pb.CampaignNodeListMsg)
        dispenser = next(n for n in nodes.node if n.nodeId == 3000003)
        # 92 is FALL_CHEST, which never sends the arrival request from the Flash client.
        assert (dispenser.masterType, dispenser.sonType, dispenser.resource) == (61, 2352, 2)
        assert dispenser.param3 == warfield.CART_BODY
        option, description = dispenser.param3.split("|", 1)
        assert option == "Get Minecart" and description.strip()
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=3000003, paraBool1=True))  # carrinho
        dialog = _body(await g.idle(), 29, pb.CampaignConfirmMsg)
        assert (dialog.mapId, dialog.nodeId, dialog.type) == (bf.MINE, dispenser.nodeId, 5)
        assert dialog.body == dispenser.param3
        # MineralDialogFrame uses the map and runtime node ID from the confirmation.
        g.client.send(5033, pb.CampaignReqMsg(paraInt1=dialog.mapId, paraInt2=dialog.nodeId, paraBool1=False))
        assert await g.idle() == []
        assert g.user_id not in s.ctx.warfields.carts
        g.client.send(5033, pb.CampaignReqMsg(paraInt1=dialog.mapId, paraInt2=dialog.nodeId, paraBool1=True))
        assert _texts(await g.idle()) == [warfield.CART_GOT]
        g.client.send(5033, pb.CampaignReqMsg(paraInt1=dialog.mapId, paraInt2=dialog.nodeId, paraBool1=True))
        assert _texts(await g.idle()) == [warfield.CART_HAS]
        # The visible deposit (2351) and the existing pile both use the collection action.
        ore = next(n for n in nodes.node if n.sonType == 2351)
        assert ore.nodeId == 3000009
        for picks, node_id in enumerate((ore.nodeId, 3000006), start=1):
            g.client.send(5125, pb.CampaignReqMsg(paraInt1=node_id, paraBool1=True))
            movie = _body(await g.idle(), 143, pb.PlayerMovieMsg)
            assert (movie.movieTargetType, movie.targetId, movie.movieType) == (0, node_id, "COLLECTION")
            g.client.send(5032, pb.CallBackReqMsg(mapId=bf.MINE, nodeId=node_id, cmd=2))
            got = await g.idle()
            car = _body(got, 4548, pb.TramcarInfoMsg).carInfo[0]
            assert (car.pickCount, car.minerals) == (picks, picks * 20)
            assert _texts(got) == [f"Collection complete. ({5 - picks} / 5) collections remaining."]


async def test_4185_leva_o_caminho_a_quem_esta_no_mesmo_mapa(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        await _at_field(g, 4005)
        other = await g.join("outro")
        await _at_field(other, 4005)
        move = pb.PosMoveMsg(mapId=4005, armyId=g.user_id)
        move.routes.add(x=200, y=400)
        g.client.send(5124, move)
        got = await other.idle()
        sent = [pb.PosMoveMsg.FromString(p.body) for p in got if p.code == 4185]
        assert sent and sent[0].armyId == g.user_id and sent[0].serverName


def test_pvp_perde_15_por_cento_e_ganha_20_mais_1_a_cada_20() -> None:
    # (visto 152321) 100->15/25, 115->18/25, 127->20/26; 30->21 e 72->23 de ganho
    assert [bf.pvp_loss(n) for n in (100, 115, 127, 110)] == [15, 18, 20, 17]
    assert [bf.pvp_gain(n) for n in (100, 115, 127, 30, 72)] == [25, 25, 26, 21, 23]


def test_all_fields_spawn_guardians() -> None:
    for cid in bf.FIELDS:
        assert {n % 1000 for n, node in bf.field_nodes(cid).items()
                if node["masterType"] == 42 and node["state"] == 1} == set(range(13, 25))


async def test_guardian_alert_waits_for_arrival(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bf.random, "choice", lambda sides: sides[-1])
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4007)) as g:
        await _at_field(g, 4007)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None
        s.campaign.pos = (133, 66)
        camp = 4007021
        g.client.send(8196, pb.NodeLockReqMsg(nodeId=camp, lock=True))
        got = await g.idle()
        assert 4105 in _codes(got) and 157 not in _codes(got)
        g.client.send(8196, pb.NodeLockReqMsg(nodeId=camp, lock=False))
        assert 4122 in _codes(await g.idle())
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=camp, paraBool1=True))
        assert 157 not in _codes(await g.idle())
        g.client.send(8196, pb.NodeLockReqMsg(nodeId=camp, lock=True))
        assert 4105 in _codes(await g.idle())
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=camp, paraBool1=True))
        assert 157 in _codes(await g.idle())


def test_lados_e_vencedor_pelos_pontos_do_lado() -> None:
    field = bf.Field(4005, IN_4005)
    field.mark(1)
    assert {bf.Field(4005, IN_4005).mark(1).team for _ in range(64)} == {1, 2}  # sorteio puro (ajuda do cliente)
    assert field.mark(1).score == bf.START_SCORE and field.score(2) == 0  # entrar não soma ao lado
    assert field.winner() is None  # empate: sem vencedor
    field.gain(1, 30)
    assert field.winner() == 1


def test_frases_de_sequencia_onda_de_renascer_e_posicao_no_caminho() -> None:
    table = [[3, "spree"], [4, "dominating"], [5, "unstoppable"], [7, "god"], [8, "reaper"]]
    assert [bf.streak_text(n, table) for n in (2, 3, 6, 9)] == [
        None,
        bf.STREAK_TEXTS["spree"],
        bf.STREAK_TEXTS["unstoppable"],
        bf.STREAK_TEXTS["reaper"],
    ]
    assert bf.respawn_ms(IN_4005, IN_4005 + timedelta(seconds=65), 30) == 25000
    path = ((10, 10), (11, 10), (12, 10))
    assert bf.position_at(path, 0.15, 10) == (11, 10) and bf.position_at(path, 9, 10) == (12, 10)


def test_minerio_uniforme_e_base_de_cada_lado() -> None:
    from wartune_server.game import taxas

    assert taxas.DEFAULTS["field_ore_weights"] == {"superior": 1, "normal": 1, "inferior": 1}
    assert bf.in_base(1, bf.CAMP[1]) and bf.in_base(2, bf.CAMP[2])
    assert not bf.in_base(1, (100, 75)) and not bf.in_base(2, (100, 75))


async def test_base_inimiga_fechada_e_oficial_inimigo_luta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bf.random, "choice", lambda sides: sides[-1])  # lado 2
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4007)) as g:
        await _at_field(g, 4007)
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=4007124, paraBool1=True))  # entrada da base do time 1
        assert _texts(await g.idle()) == [warfield.ENEMY_BASE]
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=4007011, paraBool1=True))  # oficial do time 1
        got = await g.idle()
        assert 4105 not in _codes(got) and 157 in _codes(got)
        assert _body(got, 128, pb.CampaignNodeUpdateMsg).nodeState == warfield.FIGHTING_NODE


async def test_morto_nao_sai_da_base_ate_a_onda(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        await _at_field(g, 4005)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None and s.campaign is not None
        mark = s.ctx.warfields.fields[4005, 3].mark(g.user_id)
        mark.dead = True
        cx, cy = bf.CAMP[mark.team]
        step = 1 if mark.team == 2 else -1  # para fora da base
        move = pb.PosMoveMsg(mapId=4005, armyId=g.user_id)
        for i in range(60):
            move.routes.add(x=(cx + step * i) * bf.TILE, y=cy * bf.TILE)
        g.client.send(5124, move)
        got = await g.idle()
        back = _body(got, 4104, pb.ArmyPosUpdatedMsg)
        assert bf.in_base(mark.team, (back.curPosX, back.curPosY))
        assert not bf.in_base(mark.team, (back.curPosX + step, back.curPosY))
        assert bf.in_base(mark.team, s.campaign.pos)


def test_lado_cheio_sorteia_o_outro_e_30_enche() -> None:
    field = bf.Field(4005, IN_4005)
    for pid in range(bf.SIDE_MAX):
        field.marks[pid] = bf.Mark(team=1)
    assert {field.mark(100 + i).team for i in range(bf.SIDE_MAX)} == {2}
    assert field.full() and field.count(1) == field.count(2) == bf.SIDE_MAX


def test_faixa_de_nivel_separa_as_partidas_e_fica_a_da_entrada() -> None:
    wf = bf.WarFields()
    a = bf.current_field(wf, 4005, IN_4005, 1, 35)
    a.mark(1)
    assert bf.current_field(wf, 4005, IN_4005, 2, 39) is a
    b = bf.current_field(wf, 4005, IN_4005, 3, 40)
    assert b is not a and (4005, 4) in wf.fields
    assert bf.current_field(wf, 4005, IN_4005, 1, 41) is a  # subiu de nível: a partida é a da entrada


async def test_diferenca_de_5000_encerra_antes_e_o_4248_fecha(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        await _at_field(g, 4005)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None
        field = s.ctx.warfields.fields[4005, 3]
        field.gain(field.mark(g.user_id).team, 4990)
        mark = field.mark(g.user_id)
        mark.carry = "normal"  # +20 na entrega: 5010 de diferença
        officer = 4005000 + bf.DELIVER[mark.team]
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=officer, paraBool1=True))
        await g.idle()
        g.client.send(5033, pb.CampaignReqMsg(paraInt1=4005, paraInt2=officer, paraBool1=True))
        got = await g.idle()
        assert field.settled and 4254 in _codes(got) and s.campaign is None
        assert dict(warfield._states_tuple(s.ctx.templates, IN_4005, warfield._ended(s, IN_4005)))[4005] == 2
        g.client.send(8332, pb.WorldBossMsg(param1=4005))  # acabou: não entra de novo
        await g.idle()
        assert s.campaign is None


async def test_premio_de_2_campos_por_dia(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001, clock=FakeClock(IN_4005)) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None and s.snapshot is not None
        assert bf.fields_left(s.snapshot, IN_4005) == 2
        for _ in range(3):
            await _at_field(g, 4005)
            field = s.ctx.warfields.fields[4005, 3]
            await warfield.settle(s.ctx, field)
            got = await g.idle()
            s.ctx.warfields.fields.clear()  # outra partida no mesmo dia
        assert bf.fields_left(s.snapshot, IN_4005) == 0
        assert bf.win_text(bf.LOSE_INSIGNIA, bf.LOSE_HONOR) not in _texts(got, 83)  # a 3ª não paga
        assert bf.fields_left(s.snapshot, IN_4005 + timedelta(days=1)) == 2  # vira às 5h


async def test_4538_fim_da_class_wars_na_virada_do_periodo_da_arena(tmp_path: Path) -> None:
    from wartune_server.domain.models import ArenaRank
    from wartune_server.game import arena as A

    clock = FakeClock(IN_4005)
    async with logged_in(tmp_path, novice=30001, clock=clock) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.ctx is not None and s.snapshot is not None
        await warfield.class_wars_end(s)  # arranque: só marca o período
        assert s.ctx.warfields.class_wars == A.period(IN_4005)[0] and 4538 not in _codes(await g.idle())

        async def top(_server: int, _low: int, _high: int) -> list[ArenaRank]:
            return [ArenaRank(g.user_id, 1)]

        s.ctx.characters.arena_ranks = top  # type: ignore[method-assign,assignment]
        clock.advance(A.period(IN_4005)[1] * 86400)
        await warfield.class_wars_end(s)
        got = await g.idle()
        msg = pb.SimplePropertyMsg.FromString(next(p.body for p in got if p.code == 4538))
        assert msg.param4 == warfield.CLASS_WARS_END.format(s.snapshot.character.nickname or "", 1)


async def test_entrada_5_min_antes_espera_o_comeco_e_o_4456(tmp_path: Path) -> None:
    """165308 #10067-#10255: 4248 state 0 às 13:55 (o 4004 das 14:00), o 5125 antes do começo devolve o 111 "has not
    started yet" e o 4126; às 14:00 o relógio manda o 4456 (a contagem de 10 s) a quem está no mapa."""
    clock = FakeClock(datetime(2026, 10, 27, 16, 57, tzinfo=UTC))  # 4007 abre às 17:00
    async with logged_in(tmp_path, novice=30001, clock=clock) as g:
        templates = g.server.services.templates
        row = bf.field_row(templates, 4007)
        assert row is not None
        assert bf.state(row, datetime(2026, 10, 27, 16, 54, tzinfo=UTC)) == 1 and bf.state(row, clock.now()) == 0
        await _at_field(g, 4007)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=4007005, paraBool1=True))  # coleta de minério
        got = await g.idle()
        assert _texts(got) == [warfield.NOT_STARTED] and 4126 in _codes(got) and 143 not in _codes(got)
        await warfield.clock(s)
        assert 4456 not in _codes(await g.idle())
        clock.advance(180)
        await warfield.clock(s)
        await warfield.clock(s)  # uma vez só
        assert _codes(await g.idle()).count(4456) == 1
