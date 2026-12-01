"""The real battle engine emits hero (not soldier) reinforcement packets."""
from unittest.mock import AsyncMock

from wartune_server.game.battle import Battle, S_LOAD_RES, S_REINFORCE
from wartune_server.protocol.messages import wartune_pb2 as pb


class Templates:
    def get(self, table, tid, **kwargs):
        return {'DefaultSkill': '60429', 'Live': '3000000'}


def hero(tid, living, side, hp):
    return dict(tempId=tid, livingId=living, heroId=1300000000 + living,
                side=side, type=3, pos=5, hp=hp, initHp=hp, maxHp=hp,
                skillId=[60429], res='boss027b' if tid == 3124 else 'boss027')


def spec():
    return dict(battleType=13, attackModel=2, mapTempId=2253, soldiers=[],
                heroes=[hero(1011, 1, 1, 1000), hero(3123, 4, 2, 3000000)],
                reinforce=[[hero(3124, 5, 2, 2500000)]], ordered_hero_waves=True)


def test_azakar_waits_for_initial_defeat_and_emits_hero_wave():
    source = spec()
    sent = []
    battle = Battle(source, None, Templates(), None, lambda code, msg: sent.append((code, msg)), AsyncMock())
    assert not battle._reinforce()
    battle._preload_waves()
    code, preload = sent[-1]
    assert code == S_LOAD_RES and isinstance(preload, pb.ArmyResMsg)
    assert list(preload.loadRes[0].heroSkill) == [60429]
    assert not preload.loadRes[0].soldierTempId
    assert [h.tempId for h in battle.prepare_msg().heros if h.side == 2] == [3123]
    battle.units[1].hp = 0
    assert battle._reinforce()
    code, msg = sent[-1]
    assert code == S_REINFORCE and isinstance(msg, pb.ReinforceMsg)
    assert msg.side == 2 and not msg.soldiers
    assert [(h.tempId, h.livingId, h.hp, h.pos) for h in msg.hero] == [(3124, 5, 2500000, 5)]
    assert battle.units[-1].hero and battle.units[-1].alive
    assert battle._side_alive(False) and not battle._reinforce()
    assert [h.tempId for h in battle.prepare_msg().heros if h.side == 2] == [3124]
    assert len(source['heroes']) == 2  # a future run starts with the first form again
    assert [h['tempId'] for h in battle.spec['heroes'] if h['side'] == 2] == [3123, 3124]
    battle.units[-1].hp = 0
    assert not battle._side_alive(False) and not battle._reinforce()


def test_hero_wave_does_not_spawn_after_party_defeat():
    battle = Battle(spec(), None, Templates(), None, lambda *_: None, AsyncMock())
    for u in battle.units:
        u.hp = 0
    assert not battle._reinforce()
    assert len(battle._waves) == 1


def test_ordinary_soldier_wave_keeps_original_protocol():
    s = spec()
    s.pop('ordered_hero_waves')
    s['reinforce'] = [[dict(tempId=4123, livingId=5, side=2, type=1, pos=5,
                            hp=100000, initHp=100000, skillId=[60429])]]
    sent = []
    battle = Battle(s, None, Templates(), None, lambda code, msg: sent.append((code, msg)), AsyncMock())
    battle._preload_waves()
    assert list(sent[-1][1].loadRes[0].soldierTempId) == [4123]
    battle.units[1].hp = 0
    assert battle._reinforce()
    assert not sent[-1][1].hero and sent[-1][1].soldiers[0].tempId == 4123
