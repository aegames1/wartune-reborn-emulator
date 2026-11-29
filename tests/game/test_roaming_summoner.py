"""Regression tests for captured Roaming Summoners; no downloaded templates needed."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from wartune_server.domain.models import Item
from wartune_server.game import arena
from wartune_server.game.campaign import DONE, NORMAL, CampaignMap
from wartune_server.game.handlers import campaign as hc
from wartune_server.protocol.messages import wartune_pb2 as pb


SEED = Path("src/wartune_server/persistence/migrations/versions/0100_masmorras_grupo.json")
CASES = [(9001, 2012, 201208, 201209, 2), (9002, 2032, 203215, 203216, 3)]


def _map(cid: int, mid: int) -> CampaignMap:
    content = json.loads(SEED.read_text(encoding="utf-8"))[str(cid)]
    return CampaignMap.enter_dungeon(content, mid)


def _session(c: CampaignMap, items: list[Item], pid: int = 1):
    return SimpleNamespace(
        campaign=c, snapshot=SimpleNamespace(items=items), player_id=pid,
        ctx=SimpleNamespace(characters=SimpleNamespace(save=AsyncMock())),
        send=Mock(),
    )


@pytest.mark.parametrize(("cid", "mid", "npc", "boss", "cost"), CASES)
async def test_summon_consumes_full_cost_and_updates_party(monkeypatch, cid, mid, npc, boss, cost):
    c = _map(cid, mid)
    first = Item(1, 208005, pos=0, count=1)
    second = Item(1, 208005, pos=1, count=cost)
    s = _session(c, [first, second])
    other = _session(_map(cid, mid), [Item(2, 208005, count=10)], 2)
    monkeypatch.setattr(hc, "mates", lambda _: [other])
    assert c.node(boss)["state"] == DONE
    msg = pb.CampaignReqMsg(paraInt2=npc, paraBool1=True)
    await hc.campaign_confirm(s, msg)
    assert s.snapshot.items == [second] and second.count == 1
    assert other.snapshot.items[0].count == 10
    s.ctx.characters.save.assert_awaited_once_with(second, delete=[first])
    for member in (s, other):
        assert member.campaign.node(npc)["state"] == DONE
        assert member.campaign.node(boss)["state"] == NORMAL
        assert not hc._map_finished(member.campaign, boss)
        assert sum(call.args[0] == hc.S_NODE for call in member.send.call_args_list) == 2
    await hc.campaign_confirm(s, msg)
    assert second.count == 1
    s.ctx.characters.save.assert_awaited_once()


@pytest.mark.parametrize(("cid", "mid", "npc", "boss", "cost"), CASES)
async def test_insufficient_keys_and_cancel_do_not_activate(monkeypatch, cid, mid, npc, boss, cost):
    c = _map(cid, mid)
    s = _session(c, [Item(1, 208005, count=cost - 1)])
    monkeypatch.setattr(hc, "mates", lambda _: [])
    await hc.campaign_confirm(s, pb.CampaignReqMsg(paraInt2=npc, paraBool1=False))
    await hc.campaign_confirm(s, pb.CampaignReqMsg(paraInt2=npc, paraBool1=True))
    assert c.node(npc)["state"] == NORMAL
    assert c.node(boss)["state"] == DONE
    assert s.snapshot.items[0].count == cost - 1
    s.ctx.characters.save.assert_not_awaited()


@pytest.mark.parametrize(("cid", "mid", "npc", "boss", "cost"), CASES)
def test_mirror_uses_party_and_distinct_ids(monkeypatch, cid, mid, npc, boss, cost):
    c = _map(cid, mid)
    spec = hc._barno_spec(c, boss)
    assert spec is not None and spec["map"] == mid and spec["battleType"] == 13
    assert spec["heroes"] == [] and spec["soldiers"] == []
    lead = {"tempId": 1, "hp": 100, "stats": {"PhyAttack": 20}}
    ally = {"tempId": 2, "hp": 200, "livingId": 2, "pos": 4, "side": 1, "userId": 2}
    companion = {"tempId": 3, "hp": 300, "livingId": 3, "pos": 7, "side": 1, "userId": 99}
    spec["heroes"] = [ally, companion]
    monkeypatch.setattr(arena, "copy_hero", lambda *_: lead)
    s = SimpleNamespace(snapshot=object(), ctx=SimpleNamespace(templates=None, clock=Mock()))
    mirrored = hc._barno_mirror(s, spec)
    assert mirrored["heroes"][:2] == [ally, companion]
    enemies = mirrored["heroes"][2:]
    assert [h["tempId"] for h in enemies] == [1, 2, 3]
    assert [h["hp"] for h in enemies] == [100, 200, 300]
    assert all(h["side"] == 2 and h["type"] == 2 and h["userId"] == 0 for h in enemies)
    assert len({spec["player"]["livingId"], *(h["livingId"] for h in mirrored["heroes"])}) == 6
    assert len(spec["heroes"]) == 2


def test_quarry_dialogue_does_not_leak_to_summoner():
    s = _session(_map(9002, 2032), [])
    s.ctx.world = SimpleNamespace(settings={"npc_chat": {"lines": {"2122": {"idle": ["quarry"]}}}})
    node = s.campaign.node(203215)
    assert not hc._say(s, node, "idle")
    s.send.assert_not_called()
    s.campaign = CampaignMap(6001, {}, (0, 0), quarry=True)
    assert hc._say(s, node, "idle")
    assert s.send.call_args.args[0] == hc.S_NPC_CHAT


@pytest.mark.parametrize(("cid", "mid", "npc", "boss", "cost"), CASES)
@pytest.mark.parametrize(("won", "rewarded"), [(True, True), (False, True), (True, False)])
def test_barno_crystaloid_goes_to_inventory(monkeypatch, cid, mid, npc, boss, cost, won, rewarded):
    from datetime import UTC, datetime

    c = _map(cid, mid)
    now = datetime.now(UTC)
    c.run = SimpleNamespace(campaign_id=cid, wound=0, hurt=0, lost=0,
                            rewarded=rewarded, maps=(mid,))
    s = _session(c, [])
    tid = {9001: 2129001, 9002: 2129002}[cid]
    s.ctx.templates = SimpleNamespace(get=lambda *_: {"SonType": "212"})
    s.ctx.clock = SimpleNamespace(now=lambda: now)
    spec = hc._barno_spec(c, boss)
    assert spec is not None
    battle = SimpleNamespace(spec=spec, wound=0, hurt=0)
    item = Item(1, tid, count=1)
    add = Mock(return_value=[item])
    monkeypatch.setattr(hc.bag, "fits", lambda *_: True)
    monkeypatch.setattr(hc.bag, "add", add)
    monkeypatch.setattr(hc.rewards, "received", lambda *_: "Received Crystaloid x1")
    loot = hc._dungeon_loot(s, battle, boss, won)
    assert not loot.fallen and not c.fallen and not loot.finished
    if won and rewarded:
        assert loot.items == [item]
        assert loot.texts == ["Received Crystaloid x1"]
        add.assert_called_once_with(s.snapshot, s.ctx.templates, tid, 1, now)
    else:
        assert not loot.items and not loot.texts
        add.assert_not_called()
