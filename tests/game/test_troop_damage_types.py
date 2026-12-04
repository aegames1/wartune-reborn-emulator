"""Regression coverage for hero and troop damage-type classification."""
import random

import pytest

from wartune_server.game.battle import FORMULA, STATS, Battle, Unit


@pytest.mark.parametrize(
    ("count_way", "coefficient", "expected"),
    [
        ("4", 100, 4000),  # Warlock basic attack (90)
        ("4", 80, 3200),   # Dark Pulse (91)
        ("2", 100, 4000),  # Hero magic
        ("1", 100, 200),   # Hero physical
        ("3", 100, 200),   # Troop physical
    ],
)
def test_damage_uses_correct_attack_and_defence(
    count_way: str, coefficient: int, expected: int
) -> None:
    battle = Battle.__new__(Battle)
    battle.formula = FORMULA | {"spread": 0.0}
    battle.rng = random.Random(0)
    battle.buffs = []
    battle.spec = {}
    battle._improve = 0
    attacker = Unit(
        1, 1, 10000, [], 90,
        dict.fromkeys(STATS, 0) | {"PhyAttack": 1000, "MagicAttack": 11000},
    )
    target = Unit(
        2, 2, 10000, [], 0,
        dict.fromkeys(STATS, 0) | {"PhyDefence": 600, "MagicDefence": 3000},
    )
    row = {"CountWay": count_way, "Parameter1": str(coefficient), "Parameter2": "0"}
    assert battle._hit(attacker, target, row, 1) == (expected, False, False)
