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
     (41, "monster016A", 2126), (46, "monster001C", 2121)],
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
