"""Quest progress from reconstructed campaign blitz routes, without external templates."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast

from wartune_server.domain.models import Account, Character, GameServer, PlayerSnapshot, Quest
from wartune_server.game.handlers import dungeon
from wartune_server.game.session import GameSession
from wartune_server.templates.repository import GameTemplates


def test_blitz_quest_round(monkeypatch):
    templates = GameTemplates.parse(b"""
        <root>
          <PawnTempInfos>
            <PawnTempInfo TemplateId="2131" SonType="2130"/>
            <PawnTempInfo TemplateId="2132" SonType="2130"/>
          </PawnTempInfos>
          <QuestCondictionInfos>
            <QuestConditionInfo TemplateId="510" CondictionType="25" Para1="2130" Para2="40" Para3="1106"/>
            <QuestConditionInfo TemplateId="500" CondictionType="26" Para1="1131" Para2="1" Para3="1106"/>
            <QuestConditionInfo TemplateId="520" CondictionType="27" Para1="2100013" Para2="40" Para3="1106"/>
            <QuestConditionInfo TemplateId="521" CondictionType="27" Para1="2100012" Para2="1" Para3="1106"/>
          </QuestCondictionInfos>
        </root>
    """)
    now = datetime.now(UTC)
    kill, boss, collect, closed = [Quest(1, tid, now) for tid in (510, 500, 520, 521)]
    closed.completed = True
    snap = PlayerSnapshot(
        Account("test", "", now),
        GameServer(1, "test", "test", "localhost", 80, 8000, now),
        Character(1, 1, now),
        quests=[kill, boss, collect, closed],
    )
    pawn = {"tempId": 2131, "side": 2}
    reinforcement = {"tempId": 2132, "side": 2}
    content = {
        "stages": [[1231, 1232, 1233, 1234], [1241]],
        "maps": {
            str(mid): {"nodes": [{"campDataId": mid * 100 + 1}]}
            for mid in (1231, 1232, 1233, 1234, 1241)
        },
        "portals": {"123102": [1232, 1233]},
        "battles": {
            "123101": {"soldiers": [pawn, {"tempId": 2131, "side": 1}], "reinforce": [[reinforcement]]},
            "123201": {"soldiers": [pawn]},
            "123301": {"soldiers": [pawn] * 10},
            "123401": {"heroes": [{"tempId": 1131, "side": 2}]},
            "124101": {"soldiers": [pawn] * 20},
        },
        "drops": {
            "123101": [[2100013, 2, 1.0], [2100012, 1, 1.0]],
            "123201": [[2100013, 3, 1.0], [2100013, 99, 0.0]],
            "123301": [[2100013, 99, 1.0]],
            "124101": [[2100013, 20, 1.0]],
        },
    }
    session = cast(GameSession, SimpleNamespace(
        snapshot=snap, ctx=SimpleNamespace(templates=templates, world=SimpleNamespace(campaigns={1106: content}))
    ))
    monkeypatch.setattr(dungeon.random, "choice", lambda options: options[0])
    updated, goods = dungeon._blitz_quest_round(session, 1106, 0)
    assert kill in updated and boss in updated
    assert kill.progress == 3
    assert boss.progress == 1
    assert goods == [(2100013, 2), (2100013, 3)]
    updated, goods = dungeon._blitz_quest_round(session, 1106, 1)
    assert kill in updated and kill.progress == 23
    assert goods == [(2100013, 20)]
    collect.completed = True
    _, goods = dungeon._blitz_quest_round(session, 1106, 0)
    assert goods == []
