from dataclasses import dataclass

import pytest

from wartune_server.game.encounters import Encounter, Encounters


@dataclass
class FakeBattle:
    cancelled: bool = False

    def cancel(self):
        self.cancelled = True


def test_parallel_encounters_release_only_own_participants():
    registry = Encounters()
    a = Encounter(1, (0, 0), 10, FakeBattle(), {10, 11})
    b = Encounter(2, (5, 5), 12, FakeBattle(), {12})
    registry.add(a)
    registry.add(b)
    assert registry.of(11) is a
    assert registry.of(12) is b
    with pytest.raises(ValueError):
        registry.add(Encounter(3, (9, 9), 11, FakeBattle(), {11}))
    assert registry.release(a)
    assert registry.of(11) is None
    assert registry.of(12) is b
    registry.cancel()
    assert b.battle.cancelled
    assert not registry.active


def test_stale_completion_does_not_remove_replacement():
    registry = Encounters()
    a = Encounter(1, (0, 0), 10, FakeBattle(), {10})
    b = Encounter(1, (0, 0), 11, FakeBattle(), {11})
    registry.add(a)
    registry.release(a)
    registry.add(b)
    assert not registry.release(a)
    assert registry.of(11) is b
