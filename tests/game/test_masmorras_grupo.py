"""Masmorras em grupo 9000-9112: as capturadas (migração 0100) e as geradas (0101, TODO(inventado)
``tools/gera_masmorras.py grupo``), entrando pela sala de 2 (5023, 5024, 5036, 5039)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.game.harness import Game, logged_in
from tests.game.test_masmorra_1001 import battle, fast_battles  # noqa: F401  (fixture)
from tests.game.test_masmorra_1001 import won as battle_won
from tests.test_end_to_end import TEMPLATES
from wartune_server.protocol.messages import wartune_pb2 as pb

pytestmark = pytest.mark.skipif(not TEMPLATES.exists(), reason="precisa de data/templates")
VERSIONS = Path("src/wartune_server/persistence/migrations/versions")


async def _start(a: Game, b: Game, cid: int) -> None:
    """Sala de 2: b pronto querendo prêmio (``isGet`` = isNoGet false), a começa com prêmio (``paraBool1`` false)."""
    a.client.send(5023, pb.RoomReqMsg(capacity=4))
    room = pb.RoomMsg.FromString(next(p.body for p in await a.idle() if p.code == 12))
    a.client.send(5034, pb.RoomReqMsg(roomId=room.roomId, dungeonId=1, campaignId=cid))
    b.client.send(5024, pb.RoomReqMsg(roomId=room.roomId))
    b.client.send(5036, pb.RoomReqMsg(state=1, isGet=False))
    await b.idle()
    await a.idle()
    a.client.send(5039, pb.CampaignReqMsg(paraInt2=cid, paraBool1=False))


def _weak(g: Game, camp: int) -> None:
    """Inimigos com 1 de vida: o personagem de teste é nível 1 e a luta contra os de nível 30-80 não acaba."""
    s = g.server.online.get(g.user_id)
    assert s is not None and s.campaign is not None
    spec = s.campaign.battle(camp)
    assert spec is not None
    for u in spec["soldiers"] + spec["heroes"]:
        u.update(hp=1, initHp=1)


async def _entered(g: Game, first_map: int, name: str) -> None:
    got = await g.until(83)
    assert pb.RoomCreatedMsg.FromString(next(p.body for p in got if p.code == 125)).room.campaignId == first_map
    text = pb.ChatChannelMsg.FromString(got[-1].body).encodeMsg
    assert text == f"Entered [{name}]. You still have 0/1 multi-player dungeon attempts available."
    s = g.server.online.get(g.user_id)
    assert s is not None and s.snapshot is not None and s.campaign is not None and s.campaign.run is not None
    assert s.campaign.run.rewarded and s.snapshot.character.multi_copy_count == 0


@pytest.mark.parametrize(
    ("cid", "first_map", "name", "fight"),
    [
        (9000, 2091, "Nether Forest", 209102), (9002, 2031, "The Graveyard", 203102),  # capturadas
        (9010, 2211, "Samsara", 221102), (9112, 2261, "Nirvana (Nightmare)", 226102),  # geradas
    ],
)  # fmt: skip
async def test_sala_de_2_entra_e_vence_a_1a_luta(tmp_path: Path, cid: int, first_map: int, name: str, fight: int):
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("outro")
        await _start(a, b, cid)
        await _entered(a, first_map, name)
        await _entered(b, first_map, name)
        _weak(a, fight)
        got = await battle(a, fight)  # vitória (4103 battleResult 1) checada no battle()
        report = pb.BattleReportMsg.FromString(next(p.body for p in got if p.code == 4103))
        assert report.gpBonus > 0  # com prêmio: a captura sem prêmio dava 0 (191924 #4744)


async def test_capturada_chega_ao_chefe(tmp_path: Path) -> None:
    """9000: o grupo 209102-209104 (param3) abre o portal 209105 para o 2092; o chefe 209204 dá as cartas (135)."""
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("outro")
        await _start(a, b, 9000)
        await a.until(83)
        for camp in (209102, 209103, 209104):
            _weak(a, camp)
            await battle(a, camp)
        a.client.send(5125, pb.CampaignReqMsg(paraInt1=209105, paraBool1=True))
        got = await a.idle()
        assert pb.RoomCreatedMsg.FromString(next(p.body for p in got if p.code == 125)).room.campaignId == 2092
        s = a.server.online.get(a.user_id)
        assert s is not None and s.campaign is not None
        boss = s.campaign.node(209204)
        assert boss is not None and boss["masterType"] == 41
        _weak(a, 209204)
        assert 135 in {p.code for p in await battle(a, 209204)}


async def test_gerada_chega_ao_chefe(tmp_path: Path) -> None:
    """9013 (um mapa, o 2033 da 9002 como planta): o chefe 227108 dá as cartas."""
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("outro")
        await _start(a, b, 9013)
        await a.until(83)
        s = a.server.online.get(a.user_id)
        assert s is not None and s.campaign is not None
        boss = s.campaign.node(227108)
        assert boss is not None and boss["masterType"] == 41
        _weak(a, 227108)
        assert 135 in {p.code for p in await battle(a, 227108)}


async def test_sem_premio_nao_gasta(tmp_path: Path) -> None:
    """(visto) 191924 #4525/#4537: ``paraBool1`` true entra com "1/1" e a luta não dá EXP."""
    async with logged_in(tmp_path, novice=19000) as a:
        a.client.send(5023, pb.RoomReqMsg(capacity=4))
        room = pb.RoomMsg.FromString(next(p.body for p in await a.idle() if p.code == 12))
        a.client.send(5034, pb.RoomReqMsg(roomId=room.roomId, dungeonId=1, campaignId=9000))
        await a.idle()
        a.client.send(5039, pb.CampaignReqMsg(paraInt2=9000, paraBool1=True))
        got = await a.until(83)
        assert pb.ChatChannelMsg.FromString(got[-1].body).encodeMsg.endswith(
            " 1/1 multi-player dungeon attempts available."
        )
        report = pb.BattleReportMsg.FromString(next(p.body for p in await battle(a, 209102) if p.code == 4103))
        assert report.gpBonus == 0


def test_todas_9000_9112_tem_conteudo() -> None:
    """3 capturadas + 20 geradas = as 23 campanhas em grupo do ``Campaigns``; as geradas marcadas."""
    captured = json.loads((VERSIONS / "0100_masmorras_grupo.json").read_text(encoding="utf-8"))
    made = json.loads((VERSIONS / "0101_masmorras_grupo_geradas.json").read_text(encoding="utf-8"))
    assert sorted(captured) == ["9000", "9001", "9002"] and len(made) == 20
    assert not set(captured) & set(made) and all(c["inventado"] for c in made.values())
    assert made["9010"]["stages"] == [[2211, 2212, 2213, 2214, 2215]] and made["9013"]["stages"] == [[2271]]


async def test_mapa_e_luta_divididos_pela_sala(tmp_path: Path) -> None:
    """(visto) 232017 #7687/#7875/#7911-#7928: 21 com os dois, o caminho de a chega a b (4185), a luta de a leva o
    herói de b no lado 1 (pos 7, ou o próximo livre), e b recebe o 157, o 4103 com EXP e o nó vencido."""
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("outro")
        await _start(a, b, 9000)
        await a.until(83)
        got_b = await b.until(83) + await b.idle()
        both = [p for p in got_b if p.code == 21][-1]
        assert {p.playerId for p in pb.RoomEnterMsg.FromString(both.body).player} == {a.user_id, b.user_id}
        a.client.send(5124, pb.PosMoveMsg(mapId=2091, armyId=a.user_id, routes=[pb.RouteMsg(x=1760, y=1360)]))
        move = pb.PosMoveMsg.FromString(next(p.body for p in await b.idle() if p.code == 4185))
        assert move.armyId == a.user_id and move.mapId == 2091
        _weak(a, 209102)
        a.client.send(5125, pb.CampaignReqMsg(paraInt1=209102, paraBool1=True))
        prepare = pb.BattlePrepareMsg.FromString((await b.until(157))[-1].body)
        mine = next(h for h in prepare.heros if h.userId == b.user_id)
        assert mine.side == 1 and mine.pos in (1, 3, 4, 6, 7, 9)
        assert len({h.pos for h in prepare.heros if h.side == 1}) == len([h for h in prepare.heros if h.side == 1])
        await battle_won(a)
        report = pb.BattleReportMsg.FromString((await b.until(4103))[-1].body)
        assert report.battleResult == 1 and report.gpBonus > 0
        sb = b.server.online.get(b.user_id)
        assert sb is not None and sb.campaign is not None
        node = sb.campaign.node(209102)
        assert node is not None and node["state"] != 1 and not sb.campaign.fighting


async def test_bau_vip_da_9000_cobra_kyanite(tmp_path: Path) -> None:
    """209109 (VIP Bonus Chest, param2 2000): a caixa da 201110 da 0084 com o texto do nó."""
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("outro")
        await _start(a, b, 9000)
        await a.until(83)
        s = a.server.online.get(a.user_id)
        assert s is not None and s.snapshot is not None
        s.snapshot.character.crystals = 5000
        a.client.send(5125, pb.CampaignReqMsg(paraInt1=209109, paraBool1=True))
        confirm = pb.CampaignConfirmMsg.FromString((await a.until(29))[-1].body)
        assert confirm.body == "Spend 2000 Kyanite to open chest?"
        a.client.send(5033, pb.CampaignReqMsg(paraInt1=confirm.mapId, paraInt2=209109, paraBool1=True))
        await a.until(83)
        assert s.snapshot.character.crystals == 3000


def test_pesadelo_mais_forte_que_a_normal() -> None:
    """(cliente) ``StandardDamage`` 390750/260500 na 9104 contra a 9004: vida 1,5x; EXP pelo ``BaseGp`` (1,2x)."""
    made = json.loads((VERSIONS / "0101_masmorras_grupo_geradas.json").read_text(encoding="utf-8"))
    normal, hard = made["9004"]["battles"]["207102"], made["9104"]["battles"]["208102"]
    assert hard["soldiers"][0]["hp"] == round(normal["soldiers"][0]["hp"] * 1.5)
    assert hard["gpBonus"] == round(normal["gpBonus"] * 1.2)


async def test_completed_group_returns_to_reusable_room(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        a.client.send(5023, pb.RoomReqMsg(capacity=4))
        room_id = pb.RoomMsg.FromString(next(p.body for p in await a.idle() if p.code == 12)).roomId
        a.client.send(5034, pb.RoomReqMsg(roomId=room_id, dungeonId=1, campaignId=9013))
        await a.idle()
        a.client.send(5039, pb.CampaignReqMsg(paraInt2=9013, paraBool1=False))
        await a.until(83)
        s = a.server.online.get(a.user_id)
        assert s is not None and s.campaign is not None
        _weak(a, 227108)
        assert 135 in {p.code for p in await battle(a, 227108)}
        a.client.send(5180, pb.CampaignReqMsg(paraInt1=1))
        packets = await a.idle()
        codes = [p.code for p in packets]
        assert 134 in codes and 12 in codes and codes.index(134) < codes.index(12)
        restored = pb.RoomMsg.FromString(next(p.body for p in packets if p.code == 12))
        assert (restored.roomId, restored.masterId, restored.capacity, restored.campaignId, restored.roomState) == (
            room_id, a.user_id, 4, 9013, 1,
        )
        assert {17, 32, 120, 24, 25, 4186} <= set(codes)
        assert s.campaign is None
        a.client.send(5039, pb.CampaignReqMsg(paraInt2=9013, paraBool1=True))
        await a.until(83)
        assert s.campaign is not None and s.campaign.run is not None and not s.campaign.run.rewarded


@pytest.mark.parametrize("opcode", [5025, 5120])
async def test_group_exit_restores_city(tmp_path: Path, opcode: int) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        a.client.send(5023, pb.RoomReqMsg(capacity=4))
        room_id = pb.RoomMsg.FromString(next(p.body for p in await a.idle() if p.code == 12)).roomId
        a.client.send(5034, pb.RoomReqMsg(roomId=room_id, dungeonId=1, campaignId=9013))
        await a.idle()
        a.client.send(5039, pb.CampaignReqMsg(paraInt2=9013, paraBool1=False))
        await a.until(83)
        s = a.server.online.get(a.user_id)
        assert s is not None and s.campaign is not None
        a.client.send(opcode, pb.RoomExitMsg())
        codes = {p.code for p in await a.idle()}
        assert {15, 22, 4595} <= codes
        assert s.campaign is None and s.ctx.rooms.of(a.user_id) is None


@pytest.mark.parametrize("opcode", [5025, 5120])
async def test_completed_group_exit_restores_city(tmp_path: Path, opcode: int) -> None:
    async with logged_in(tmp_path, novice=33000) as a:
        a.client.send(5023, pb.RoomReqMsg(capacity=4))
        room_id = pb.RoomMsg.FromString(next(p.body for p in await a.idle() if p.code == 12)).roomId
        a.client.send(5034, pb.RoomReqMsg(roomId=room_id, dungeonId=1, campaignId=9013))
        await a.idle()
        a.client.send(5039, pb.CampaignReqMsg(paraInt2=9013, paraBool1=False))
        await a.until(83)
        _weak(a, 227108)
        assert 135 in {p.code for p in await battle(a, 227108)}
        a.client.send(5180, pb.CampaignReqMsg(paraInt1=1))
        await a.idle()
        a.client.send(opcode, pb.RoomExitMsg())
        codes = {p.code for p in await a.idle()}
        assert {15, 4595} <= codes
        s = a.server.online.get(a.user_id)
        assert s is not None and s.campaign is None and s.ctx.rooms.of(a.user_id) is None
