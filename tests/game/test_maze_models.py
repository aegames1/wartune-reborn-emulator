"""Catacombs map models are independent of the battle sprite filenames."""

import pytest

from wartune_server.game import maze
from wartune_server.templates.repository import GameTemplates


@pytest.mark.parametrize(
    ("swf", "son"),
    [
        ("monster010A", 2403),
        ("monster020A", 2136),
        ("monster012A", 2115),
        ("boss011", 2147),
        ("monster016A", 2126),
        ("boss012", 2148),
        ("boss003", 2410),
        ("monster001C", 2112),
        ("boss006", 2140),
    ],
)
def test_reconstructed_model(swf: str, son: int) -> None:
    assert maze._son_by_swf(GameTemplates({}))[swf] == son


def test_captured_model_has_priority() -> None:
    # Synthetic collision with a reconstructed model, to exercise precedence.
    templates = GameTemplates({"PawnTempInfos": [{"TemplateId": "7001", "Swf": "monster020A"}]})
    models = maze._son_by_swf(templates)
    assert models["monster020A"] == maze._SEEN["floors"]["1"]["son"]
    assert "" not in models


@pytest.mark.parametrize(
    ("floor", "swf", "son"),
    [(31, "monster020A", 2136), (36, "monster012A", 2115),
     (41, "monster016A", 2126)]
    + [(floor, "monster001C", 2112) for floor in range(46, 100) if floor % 5],
)
def test_generated_floor_model(floor: int, swf: str, son: int) -> None:
    templates = GameTemplates({"PawnTempInfos": [{
        "TemplateId": str(7000 + floor),
        "PawnName": "Test monster",
        "Swf": swf,
        "Live": "10000",
        "Attack": "100",
        "Defence": "100",
        "MagicDefence": "100",
        "ForceHit": "100",
    }]})
    content = maze._floor(templates, maze.settings(None), floor, 100, maze.CATACOMBS)
    monster = next(n for n in content["nodes"] if n["campDataId"] == (8000 + floor) * 100 + maze.MONSTER)
    assert monster["sonType"] == son


@pytest.mark.parametrize(("floor", "swf", "son"), [(35, "boss006", 2140)]
                         + [(floor, "boss003", 2410) for floor in range(50, 101, 5)])
def test_generated_boss_model(floor: int, swf: str, son: int) -> None:
    templates = GameTemplates({"GameHeroTemp": [{
        "TemplateId": str(7000 + floor),
        "TemplateName": "Test boss",
        "ResPath": swf,
        "Live": "10000",
        "Attack": "100",
        "Defence": "100",
        "MagicDefence": "100",
        "ForceHit": "100",
    }]})
    content = maze._floor(templates, maze.settings(None), floor, 100, maze.CATACOMBS)
    monster = next(n for n in content["nodes"] if n["campDataId"] == (8000 + floor) * 100 + maze.MONSTER)
    assert monster["sonType"] == son


def test_necropolis_forgotten_stone_defaults():
    assert maze.settings(None, maze.CATACOMBS)["drops"] == []
    assert maze.settings(None, maze.NECROPOLIS)["drops"] == [[2100031, 1, 0.65]]


@pytest.mark.parametrize("quest_id", [927, 928, 929])
def test_necropolis_forgotten_stone_quest_gate(quest_id):
    from datetime import UTC, datetime
    from wartune_server.domain.models import Account, Character, GameServer, PlayerSnapshot, Quest
    from wartune_server.game import rules

    templates = GameTemplates({"QuestCondictionInfos": [
        {"TemplateId": str(q), "CondictionType": "28", "Para1": "2100031",
         "Para2": str(n), "Para3": "8101"} for q, n in [(927, 10), (928, 60), (929, 200)]
    ]})
    now = datetime.now(UTC)
    quest = Quest(1, quest_id, now)
    snap = PlayerSnapshot(Account("test", "", now), GameServer(1, "test", "test", "localhost", 80, 8000, now),
                          Character(1, 1, now), quests=[])
    assert not rules.quest_goods_wanted(snap, templates, 2100031, 8101)
    snap.quests.append(quest)
    assert rules.quest_goods_wanted(snap, templates, 2100031, 8101)
    quest.completed = True
    assert not rules.quest_goods_wanted(snap, templates, 2100031, 8101)
