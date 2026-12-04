"""Automatic allocation for clients without the sylph point controls."""

import pytest

from wartune_server.domain.models import Pet
from wartune_server.game.handlers import pets
from wartune_server.templates.repository import GameTemplates


def templates() -> GameTemplates:
    return GameTemplates({
        "PetTempInfos": [
            {"TemplateId": "101101", "PowerApt": "100,200", "IntelApt": "10,20"},
            {"TemplateId": "102101", "PowerApt": "10,20", "IntelApt": "100,200"},
            {"TemplateId": "103101", "PowerApt": "100,200", "IntelApt": "100,200"},
        ],
        "UpGradeTempInfos": [
            {"Types": "25", "Grades": "1", "Data": "0"},
            {"Types": "25", "Grades": "2", "Data": "100"},
            {"Types": "25", "Grades": "3", "Data": "100"},
        ],
    })


@pytest.mark.parametrize(("tid", "expected"), [(101101, (12, 0)), (102101, (0, 12)), (103101, (6, 6))])
def test_backfill_preserves_allocated_points(tid: int, expected: tuple[int, int]) -> None:
    pet = Pet(1, tid, "Sylph", grade=4, physi=3)
    data = templates()
    assert pets.auto_allocate_points(pet, data)
    assert (pet.power, pet.intel) == expected
    assert pet.physi == 3
    assert pets.remain_points(pet) == 0
    assert not pets.auto_allocate_points(pet, data)


def test_level_up_allocates_all_earned_points() -> None:
    pet = Pet(1, 102101, "Sylph")
    data = templates()
    pets.add_pet_gp(pet, data, 200, 3)
    assert (pet.grade, pet.power, pet.intel) == (3, 0, 10)
    assert pets.remain_points(pet) == 0


def test_hybrid_allocation_is_independent_of_level_batch_size() -> None:
    data = templates()
    single = Pet(1, 103101, "Sylph")
    batch = Pet(1, 103101, "Sylph")
    pets.add_pet_gp(single, data, 100, 3)
    pets.add_pet_gp(single, data, 100, 3)
    pets.add_pet_gp(batch, data, 200, 3)
    assert (single.power, single.intel) == (batch.power, batch.intel) == (5, 5)


def test_unknown_template_and_level_one_are_unchanged() -> None:
    data = templates()
    for pet in (Pet(1, 999999, "Unknown", grade=5), Pet(1, 101101, "New")):
        assert not pets.auto_allocate_points(pet, data)
        assert (pet.power, pet.intel) == (0, 0)
