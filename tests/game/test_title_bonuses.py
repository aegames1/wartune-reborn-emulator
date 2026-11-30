"""Historical title overlay and cumulative, level-gated hero bonuses."""
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree as ET

from wartune_server.domain.models import Account, Character, EventState, GameServer, Hero, Item, PlayerSnapshot, PlayerSystems
from wartune_server.game import rules, titles
from wartune_server.templates.repository import GameTemplates
from wartune_server.templates.title_bonuses import HISTORICAL, PROPERTY_BASE, restore_xml

NOW = datetime(2026, 11, 29, tzinfo=UTC)
XML = b"""<root>
<GameHeroTemp><Hero TemplateId="3" TemplateName="Mage" Job="3" Sexs="0" Power="1" Agility="1" Intellect="1" Captain="1" Physique="1" Live="100" ForceHit="0" Parry="0" SkillScript=""/></GameHeroTemp>
<AppellInfos>
  <AppellInfo TemplateId="1" Job="0" CondtionType="15" Para="1" Skills="" Buffs=""/>
  <AppellInfo TemplateId="8" Job="0" CondtionType="7" Para="2000" Skills="" Buffs=""/>
  <AppellInfo TemplateId="9" Job="0" CondtionType="7" Para="4000" Skills="" Buffs=""/>
  <AppellInfo TemplateId="3" Job="2" CondtionType="16" Para="1" Skills="" Buffs=""/>
  <AppellInfo TemplateId="47" Job="0" CondtionType="26" Para="1" Skills="8104" Buffs=""/>
  <AppellInfo TemplateId="1013" Job="0" CondtionType="39" Para="500" Skills="8104" Buffs=""/>
  <AppellInfo TemplateId="1014" Job="0" CondtionType="39" Para="501" Skills="8104" Buffs=""/>
</AppellInfos>
<SkillTempInfos><SkillTempInfo TemplateId="8104" TemplateName="Existing bonus"/></SkillTempInfos>
<SkillPropertyTempInfos><SkillPropertyTempInfo TemplateId="8104" Attack="100" MagicAttack="100" Live="1000"/></SkillPropertyTempInfos>
</root>"""


def test_overlay_matches_client_and_is_idempotent() -> None:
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
    assert client.rows("SkillTempInfos") == tpl.rows("SkillTempInfos")
    assert tpl.get("SkillTempInfos", PROPERTY_BASE + 1)["TemplateName"] == "PATK +220, MATK +220"
    assert tpl.get("SkillTempInfos", PROPERTY_BASE + 8)["TemplateName"] == "HP +120"
    assert tpl.get("SkillTempInfos", 8104)["TemplateName"] == "Existing bonus"
    assert tpl.with_historical_titles().rows("SkillTempInfos") == tpl.rows("SkillTempInfos")
    # A client export from the first version already has the property rows
    # but not the corresponding display rows.
    legacy = ET.fromstring(before)
    skills = legacy.find("SkillTempInfos")
    assert skills is not None
    for node in list(skills):
        if int(node.attrib["TemplateId"]) >= PROPERTY_BASE:
            skills.remove(node)
    restore_xml(legacy)
    assert ET.tostring(legacy) == before


def test_stacks_with_rank_and_two_titles_sharing_a_skill() -> None:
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

    def totals() -> tuple[int, ...]:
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


def test_leader_stats_includes_titles_in_combat_and_battle_rating() -> None:
    raw = GameTemplates.parse(XML)
    restored = raw.with_historical_titles()
    c = Character(1, 1, NOW, grades=30, job=3, geste=4000)
    snap = PlayerSnapshot(
        Account("test", "hash", NOW),
        GameServer(1, "test", "test", "localhost", 8080, 5000, NOW),
        c,
        heroes=[Hero(1, 3, "Mage", grades=30)],
        systems=PlayerSystems(1),
        events=[EventState(1, titles.RANK_CACHE, NOW, text='{"15": 1}')],
    )
    before = rules.leader_stats(snap, raw, NOW)
    after = rules.leader_stats(snap, restored, NOW)
    assert after.total["PhyAttack"] - before.total["PhyAttack"] == 220
    assert after.total["MagicAttack"] - before.total["MagicAttack"] == 220
    assert after.live - before.live == 240
    assert after.fighting_capacity > before.fighting_capacity
    c.grades = 29
    assert rules.leader_stats(snap, restored, NOW) == before
