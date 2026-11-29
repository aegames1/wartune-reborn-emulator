"""Historical title overlay and cumulative, level-gated hero bonuses."""
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree as ET

from wartune_server.domain.models import Account, Character, EventState, GameServer, Item, PlayerSnapshot
from wartune_server.game import titles
from wartune_server.templates.repository import GameTemplates
from wartune_server.templates.title_bonuses import HISTORICAL, PROPERTY_BASE, restore_xml

NOW = datetime(2026, 11, 29, tzinfo=UTC)
XML = b"""<root>
<AppellInfos>
  <AppellInfo TemplateId="1" Job="0" CondtionType="15" Para="1" Skills="" Buffs=""/>
  <AppellInfo TemplateId="8" Job="0" CondtionType="7" Para="2000" Skills="" Buffs=""/>
  <AppellInfo TemplateId="9" Job="0" CondtionType="7" Para="4000" Skills="" Buffs=""/>
  <AppellInfo TemplateId="3" Job="2" CondtionType="16" Para="1" Skills="" Buffs=""/>
  <AppellInfo TemplateId="47" Job="0" CondtionType="26" Para="1" Skills="8104" Buffs=""/>
  <AppellInfo TemplateId="1013" Job="0" CondtionType="39" Para="500" Skills="8104" Buffs=""/>
  <AppellInfo TemplateId="1014" Job="0" CondtionType="39" Para="501" Skills="8104" Buffs=""/>
</AppellInfos>
<SkillPropertyTempInfos><SkillPropertyTempInfo TemplateId="8104" Attack="100" MagicAttack="100" Live="1000"/></SkillPropertyTempInfos>
</root>"""


def test_overlay_matches_client_and_is_idempotent():
    raw = GameTemplates.parse(XML)
    tpl = raw.with_historical_titles()
    assert len(HISTORICAL) == 59
    assert raw.get("AppellInfos", 8)["Skills"] == ""
    assert tpl.get("AppellInfos", 8)["Skills"] == str(PROPERTY_BASE + 8)
    assert tpl.get("AppellInfos", 47)["Skills"] == "8104"
    assert tpl.get("SkillPropertyTempInfos", PROPERTY_BASE + 8)["Live"] == "120"
    root = ET.fromstring(XML)
    restore_xml(root)
    before = ET.tostring(root)
    restore_xml(root)
    assert ET.tostring(root) == before
    client = GameTemplates.parse(before)
    assert client.rows("AppellInfos") == tpl.rows("AppellInfos")
    assert client.rows("SkillPropertyTempInfos") == tpl.rows("SkillPropertyTempInfos")


def test_stacks_with_rank_and_two_titles_sharing_a_skill():
    tpl = GameTemplates.parse(XML).with_historical_titles()
    c = Character(1, 1, NOW, grades=29, job=3, geste=4000)
    server = GameServer(1, "test", "test", "localhost", 8080, 5000, NOW)
    snap = PlayerSnapshot(
        Account("test", "hash", NOW), server, c,
        items=[Item(1, 500), Item(1, 501)],
        events=[EventState(1, titles.RANK_CACHE, NOW, text='{"15": 1, "16": 1}')],
    )
    assert titles.stat_bonuses(snap, tpl, NOW) == []
    c.grades = 30
    earned = {x.appellId for x in titles.appells_msg(
        c, tpl, titles.owned_templates(snap, NOW), titles.rank_positions(snap)
    ).appells if x.isGet}
    assert earned == {1, 8, 9, 1013, 1014}

    def totals():
        rows = titles.stat_bonuses(snap, tpl, NOW)
        return tuple(sum(int(row.get(k, 0)) for row in rows) for k in ("Attack", "MagicAttack", "Live"))

    assert totals() == (420, 420, 2240)
    c.appell_id = 8
    assert totals() == (420, 420, 2240)
    snap.items[0].valid_date = 1
    snap.items[0].begin_date = NOW - timedelta(minutes=2)
    assert totals() == (320, 320, 1240)
    snap.events[0].text = '{"15": 2}'
    assert totals() == (100, 100, 1240)
