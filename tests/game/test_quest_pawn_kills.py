"""Pawn kill quests can target individual templates or a monster family."""

from datetime import UTC, datetime

from wartune_server.domain.models import Account, Character, GameServer, PlayerSnapshot, Quest
from wartune_server.game import rules
from wartune_server.templates.repository import GameTemplates


def test_pawn_kill_family_and_exact_template_credit() -> None:
    # Quest 510 and its four pawn rows come from the English client tables.
    # Quest 999 is synthetic: test exact, family and wildcard matching independently.
    templates = GameTemplates.parse(b"""
        <root>
          <PawnTempInfos>
            <PawnTempInfo TemplateId="2131" SonType="2130"/>
            <PawnTempInfo TemplateId="2132" SonType="2130"/>
            <PawnTempInfo TemplateId="2133" SonType="2130"/>
            <PawnTempInfo TemplateId="2134" SonType="2134"/>
            <PawnTempInfo TemplateId="2041" SonType="2041"/>
          </PawnTempInfos>
          <QuestCondictionInfos>
            <QuestConditionInfo TemplateId="510" CondictionType="25" Para1="2130" Para2="40" Para3="1106"/>
            <QuestConditionInfo TemplateId="999" CondictionType="25" Para1="2131" Para2="40"/>
            <QuestConditionInfo TemplateId="999" CondictionType="25" Para1="2041" Para2="4"/>
            <QuestConditionInfo TemplateId="999" CondictionType="25" Para1="0" Para2="40"/>
            <QuestConditionInfo TemplateId="999" CondictionType="26" Para1="2130" Para2="1"/>
          </QuestCondictionInfos>
        </root>
    """)
    now = datetime.now(UTC)
    undead, other, complete = Quest(1, 510, now), Quest(1, 999, now), Quest(1, 510, now, completed=True)
    snap = PlayerSnapshot(
        Account("test", "", now),
        GameServer(1, "test", "test", "localhost", 80, 8000, now),
        Character(1, 1, now),
        quests=[undead, other, complete],
    )
    for tid, count in ((2131, 4), (2132, 5), (2133, 6)):
        assert rules.quest_event(snap, templates, rules.PAWN_KILL_CONDITION, tid, count) == [undead, other]
    assert undead.progress == 15
    assert other.progress == 4  # exact template only
    assert other.progress_3 == 15  # wildcard counts each kill once
    assert complete.progress == 0
    assert rules.quest_event(snap, templates, rules.PAWN_KILL_CONDITION, 2134, 2) == [other]
    assert rules.quest_event(snap, templates, rules.PAWN_KILL_CONDITION, 2041, 3) == [other]
    assert rules.quest_event(snap, templates, rules.PAWN_KILL_CONDITION, 9999, 1) == [other]
    assert undead.progress == 15
    assert other.progress_2 == 3  # same TemplateId and SonType: no double credit
    assert other.progress_3 == 21
    assert rules.quest_event(snap, templates, rules.HERO_KILL_CONDITION, 2131, 1) == []
    assert other.progress_4 == 0
    assert rules.quest_event(snap, templates, rules.PAWN_KILL_CONDITION, 2132, 25) == [undead, other]
    assert undead.progress == 40
