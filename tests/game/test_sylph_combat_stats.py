"""Owned Sylph combat uses the same attributes as the client stat panel."""
import random

from wartune_server.game import arena
from wartune_server.game.battle import Battle, FORMULA, STATS, Unit, _stats
from wartune_server.game.handlers.pets import combat_stats, battle_rating
from wartune_server.protocol.messages import wartune_pb2 as pb


def test_owned_sylph_combat_stats() -> None:
    info = pb.PetInfoMsg(
        power=100, powerApti=400, intel=500, intelApti=2400,
        armor=200, armorApti=1500, maxHp=8000, quality=6,
        bagAttack=11, bagMagicattack=123, bagDefence=22, bagMagicdefence=44,
    )
    expected = {
        "PhyAttack": 83, "MagicAttack": 2283,
        "PhyDefence": 328, "MagicDefence": 1394,
    }
    assert combat_stats(info) == expected
    assert battle_rating(info) == 700 + sum(expected.values()) + 1600
    entry = arena.apply_owned_pet_stats({"attack": 400, "hp": 800}, info)
    assert "attack" not in entry
    assert entry["hp"] == entry["initHp"] == entry["maxHp"] == 8000
    assert entry["petQuality"] == 6
    stats = _stats({}, entry)
    assert all(stats[k] == v for k, v in expected.items())

    battle = Battle.__new__(Battle)
    battle.formula = FORMULA | {"spread": 0.0}
    battle.rng = random.Random(0)
    battle.buffs = []
    battle.spec = {}
    battle._improve = 0
    attacker = Unit(1, 1, 8000, [], 0, stats)
    target = Unit(2, 2, 10000, [], 0, dict.fromkeys(STATS, 0))
    row = {"CountWay": "2", "Parameter1": "100", "Parameter2": "0"}
    assert battle._hit(attacker, target, row, 1) == (1141, False, False)
