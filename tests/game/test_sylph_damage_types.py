"""Elemental Sylph damage types and defence bypass from SkillTempInfos."""
import random

import pytest

from wartune_server.game.battle import Battle, FORMULA, STATS, Unit


@pytest.mark.parametrize(
    ("count_way", "p1", "p2", "expected"),
    [
        ("9", 100, 0, 1850),      # Amazon normal physical
        ("10", 100, 0, 3000),     # Iris normal magic
        ("12", 100, 0, 3000),     # Apollo magic (base damage component)
        ("17", 300, 100, 13150),  # Wrathful Blaze
        ("17", 205, 80, 8997),    # Conflagration
        ("18", 300, 100, 13600),  # Iris following magic
        ("4", 100, 0, 3000),      # Warlock remains magical
        ("3", 100, 0, 1850),      # ordinary physical remains physical
    ],
)
def test_sylph_damage_types(count_way: str, p1: int, p2: int, expected: int) -> None:
    battle = Battle.__new__(Battle)
    battle.formula = FORMULA | {"spread": 0.0}
    battle.rng = random.Random(0)
    battle.buffs = []
    battle.spec = {}
    battle._improve = 0
    attacker = Unit(
        1, 1, 24054, [], 0,
        dict.fromkeys(STATS, 0) | {"PhyAttack": 8700, "MagicAttack": 9000},
    )
    target = Unit(
        2, 2, 50000, [], 0,
        dict.fromkeys(STATS, 0) | {"PhyDefence": 5000, "MagicDefence": 3000},
    )
    row = {"CountWay": count_way, "Parameter1": str(p1), "Parameter2": str(p2)}
    assert battle._hit(attacker, target, row, 1) == (expected, False, False)
