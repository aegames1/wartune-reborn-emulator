"""Real Battle/protobuf integration for the reconstructed Elemental Forest."""
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from wartune_server.game.battle import Battle, S_ATTACK
from wartune_server.protocol.messages import wartune_pb2 as pb


class Templates:
    def get(self, table, tid, **kwargs):
        if table == 'GameHeroTemp':
            return {'DefaultSkill': '10000', 'Live': '300', 'Attack': '50', 'MagicAttack': '50'}
        if table == 'SkillTempInfos':
            return {'CountWay': '1', 'AcceptObject': '4', 'UseWay': '1', 'Cost': '0'}
        if table == 'SkillBufferTempInfos':
            return {'Id': str(tid), 'AttackType': str({65998: 0, 65999: 69, 66000: 70}[tid]),
                    'AttackWay': '2', 'ValidCount': '-1', 'AttackValue': '0', 'ValuePercent': '0'}
        return None


def hero(tid, living, side):
    return dict(tempId=tid, livingId=living, heroId=1300000000+living, side=side,
                type=3, pos=5 if side==1 else living, hp=300, initHp=300, maxHp=300, skillId=[10000])


def make_battle():
    sent=[]
    spec=dict(battleType=13, mapTempId=2281, attackModel=2, soldiers=[],
              heroes=[hero(1011,1,1),hero(4131,4,2),hero(4132,5,2)],
              symbiosis={'physical_immune':4,'magic_immune':5})
    b=Battle(spec,None,Templates(),SimpleNamespace(now=lambda:datetime.now(UTC)),
             lambda code,msg:sent.append((code,msg)),AsyncMock())
    return b,sent


def test_twin_passives_and_immunity():
    b,_=make_battle(); p,a,z=b.units
    msg=b.prepare_msg()
    assert {h.tempId: {v.templateId for v in h.buffers} for h in msg.heros if h.side==2} == {
        4131:{65998,65999},4132:{65998,66000}}
    assert b._hit(p,a,{'CountWay':'1','Parameter1':'100'},1)==(0,False,False)
    assert b._hit(p,z,{'CountWay':'2','Parameter1':'100'},1)==(0,False,False)
    assert b._hit(p,z,{'CountWay':'1','Parameter1':'100'},1)[0]>0
    assert b._hit(p,a,{'CountWay':'2','Parameter1':'100'},1)[0]>0


def test_revival_packet_and_double_defeat():
    b,sent=make_battle(); p,a,z=b.units; a.hp=0
    b._revive_symbiosis()
    assert a.hp==300
    b._act(p,10000)
    code,msg=sent[-1]
    assert code==S_ATTACK and isinstance(msg,pb.AttackOrderMsg)
    assert [(r.livingId,r.hp) for r in msg.waitRevives]==[(4,300)]
    b._act(p,10000); assert not sent[-1][1].waitRevives
    a.hp=z.hp=0; b._revive_symbiosis()
    assert not b._side_alive(False)
