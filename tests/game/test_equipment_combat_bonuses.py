"""Regression tests for equipment sets and special astrals (no external templates)."""
from datetime import UTC, datetime
from types import SimpleNamespace

from wartune_server.domain.models import BagType, StarBag
from wartune_server.game import rules
from wartune_server.templates.repository import GameTemplates


def test_set_and_will_destroyer() -> None:
    templates = GameTemplates({
        "SuiteTempInfos": [{
            "Template1": "1", "Template1s": "11", "Template2": "2",
            "Template3": "3", "Template4": "4", "Property2": "21", "Property4": "22",
        }],
        "SkillTempInfos": [
            {"TemplateId": "21", "UseWay": "2", "BufferIds": "31"},
            {"TemplateId": "22", "UseWay": "2", "BufferIds": "32"},
        ],
        "SkillBufferTempInfos": [
            {"Id": "31", "AttackType": "20", "AttackValue": "200"},
            {"Id": "32", "AttackType": "6", "AttackWay": "1", "AttackValue": "10"},
            {"Id": "33", "BufferName": "Disable crit strike but regular damage is increased by {ValuePercent}%",
             "ValuePercent": "5"},
        ],
        "starTempInfos": [{"TemplateId": "41", "DefaultSkill": "33",
                           "TemplateName": "Enhanced Will Destroyer"}],
    })
    snap = SimpleNamespace(
        leader=SimpleNamespace(id=1),
        items=[SimpleNamespace(template_id=i, bag_type=BagType.HERO, object_id=1,
                               expired=lambda _: False) for i in (1, 11, 2, 3, 4)],
        stars=[SimpleNamespace(template_id=41, grade=4, bag_type=StarBag.EQUIP)],
    )
    now = datetime.now(UTC)
    assert rules.equipment_combat_bonuses(snap, templates, now) == (200, 10)
    assert rules.minimum_rage(snap, templates, now) == 0
    assert rules.will_destroyer_percent(snap, templates) == 20
    snap.items.pop()
    assert rules.equipment_combat_bonuses(snap, templates, now) == (200, 0)
    snap.stars.clear()
    assert rules.will_destroyer_percent(snap, templates) == 0
