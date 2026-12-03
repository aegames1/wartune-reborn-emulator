"""Masmorras solo: as capturadas (migração 0098) e as geradas (0099, TODO(inventado) ``tools/gera_masmorras.py``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.game.harness import Game, logged_in
from tests.game.test_masmorra_1001 import battle, enter, fast_battles  # noqa: F401  (fixture)
from tests.test_end_to_end import TEMPLATES
from wartune_server.protocol.messages import wartune_pb2 as pb

pytestmark = pytest.mark.skipif(not TEMPLATES.exists(), reason="precisa de data/templates")
VERSIONS = Path("src/wartune_server/persistence/migrations/versions")


async def flow_battle(g: Game, camp: int):
    # These tests exercise map progression, not combat balance.
    s = g.server.online.get(g.user_id)
    assert s is not None and s.campaign is not None
    spec = s.campaign.battle(camp)
    assert spec is not None
    for unit in spec["soldiers"] + spec["heroes"]:
        if unit.get("side") == 2:
            unit.update(hp=1, initHp=1)
    return await battle(g, camp)


@pytest.mark.parametrize(
    ("campaign", "first_map", "fight"),
    [
        (1101, 1111, 111102), (1104, 1091, 109102), (1107, 1271, 127102), (1201, 1291, 129102),  # capturadas
        (1202, 1311, 131102), (1307, 1551, 155102), (1602, 1891, 189102),  # geradas
    ],
)  # fmt: skip
async def test_entra_e_luta(tmp_path: Path, campaign: int, first_map: int, fight: int) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        got = await enter(g, campaign)
        assert pb.RoomCreatedMsg.FromString(next(p.body for p in got if p.code == 125)).room.campaignId == first_map
        assert {127, 130} <= {p.code for p in got}
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None and s.campaign.node(fight) is not None
        await flow_battle(g, fight)  # vitória (4103 battleResult 1) checada no battle()


async def test_gerada_chega_ao_chefe(tmp_path: Path) -> None:
    """1205: derrotar Grand Master Jarnica acaba a etapa com as cartas (135)."""
    async with logged_in(tmp_path, novice=19000) as g:
        await enter(g, 1205)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None
        c = s.campaign
        (boss,) = [n for n in c.nodes.values() if n["masterType"] == 41
                   and any(u["side"] == 2 and u["tempId"] == 1191
                           for u in (c.battle(n["campDataId"]) or {}).get("heroes", []))]
        got = await flow_battle(g, boss["campDataId"])
        assert 135 in {p.code for p in got}


def test_gerador_respeita_as_casas_da_captura() -> None:
    """Os nós capturados da 1201 já estão em casas andáveis do .titles: gerar a planta sobre ela não os move.
    Só a Elise do 1292 (129108, NPC da história) fica fora de casa andável: (82,72) vira (80,68)."""
    from tools.gera_masmorras import CAPTURED, MIRROR, MULTI, Gen, stage
    from wartune_server.templates.repository import GameTemplates

    missing = [mid for mid in MULTI[1] if not (MIRROR / mid / f"{mid}.titles").exists()]
    if missing:
        pytest.skip(f"External terrain files missing for {missing}; set WARTUNE_MAPS_DIR")

    captured = json.loads(CAPTURED.read_text(encoding="utf-8"))
    g = Gen(GameTemplates.parse(TEMPLATES.read_bytes()))
    made = stage(g, captured[MULTI[0]], MULTI[1], [1291, 1292], 1201)
    for m in ("1291", "1292"):
        want = {n["campDataId"]: (n["posX"], n["posY"]) for n in captured["1201"]["maps"][m]["nodes"]}
        got = {n["campDataId"]: (n["posX"], n["posY"]) for n in made["maps"][m]["nodes"]}
        if m == "1292":
            assert got.pop(129108) == (80, 68) and want.pop(129108) == (82, 72)
        assert got == want


def test_geradas_marcadas() -> None:
    seed = json.loads((VERSIONS / "0099_masmorras_geradas.json").read_text(encoding="utf-8"))
    assert len(seed) == 33 and all(c["inventado"] for c in seed.values())
    assert seed["1102"]["stages"][0] == [1191, 1192] and seed["1102"]["inventado"] == [1201, 1202]


async def test_serpent_den_teleporters(tmp_path: Path) -> None:
    """The captured type-63 pair transports within map 1091, preserving defeated enemies."""
    async with logged_in(tmp_path, novice=19000) as g:
        await enter(g, 1104)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None
        c = s.campaign
        await flow_battle(g, 109102)
        await flow_battle(g, 109103)
        for source, target in ((109104, 109105), (109105, 109104), (109104, 109105)):
            a, b = c.node(source), c.node(target)
            assert a is not None and b is not None
            g.client.send(5125, pb.CampaignReqMsg(paraInt1=source, paraBool1=True))
            got = await g.idle()
            movies = [pb.PlayerMovieMsg.FromString(p.body) for p in got if p.code == 143]
            assert [(m.movieType, m.targetId) for m in movies] == [
                ("TRANSPORT_START", a["nodeId"]), ("TRANSPORT_END", b["nodeId"])
            ]
            assert s.campaign is c
            assert c.pos == (b["resetX"], b["resetY"])
            assert c.nodes[109102]["state"] == c.nodes[109103]["state"] == 8
        await flow_battle(g, 109106)
        got = await flow_battle(g, 109107)
        assert 135 in {p.code for p in got}


async def test_edena_avenger_is_optional_and_fightable(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        await enter(g, 1106)
        s = g.server.online.get(g.user_id)
        assert s is not None and s.campaign is not None
        assert s.campaign.map_id == 1251
        for camp in (125102, 125106, 125108, 125103):
            await flow_battle(g, camp)
        g.client.send(5125, pb.CampaignReqMsg(paraInt1=125104, paraBool1=True))
        await g.idle()
        c = s.campaign
        assert c is not None and c.map_id == 1252
        spec = c.battle(125204)
        assert spec is not None
        enemies = [h for h in spec["heroes"] if h["side"] == 2]
        assert len(enemies) == 1
        assert enemies[0]["tempId"] == 1132
        assert enemies[0]["maxHp"] == 10230
        assert enemies[0]["res"] == "boss006"
        assert 60144 in enemies[0]["skillId"]
        got = await flow_battle(g, 125204)
        assert 135 not in {p.code for p in got}
        assert s.campaign is c and not c.finished
        assert c.nodes[125204]["state"] == 8
        assert c.nodes[125203]["state"] == 1
        assert c.battle(125203)["heroes"][0]["tempId"] == 1131
        await flow_battle(g, 125202)
        await flow_battle(g, 125205)
        got = await flow_battle(g, 125203)
        assert 135 in {p.code for p in got}
