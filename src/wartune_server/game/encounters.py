"""Map-local encounter ownership shared by human and simulated participants."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .battle import Battle


@dataclass
class Encounter:
    camp: int
    target: tuple[int, int]
    initiator: int
    battle: Battle
    participants: set[int] = field(default_factory=set)
    autonomous: bool = False
    resolving: bool = False


@dataclass
class Encounters:
    active: dict[int, Encounter] = field(default_factory=dict)

    def add(self, encounter: Encounter) -> None:
        if encounter.camp in self.active or any(self.of(pid) for pid in encounter.participants):
            raise ValueError("Encounter or participant already occupied")
        self.active[encounter.camp] = encounter

    def of(self, pid: int) -> Encounter | None:
        return next((e for e in self.active.values() if pid in e.participants), None)

    def release(self, encounter: Encounter) -> bool:
        if self.active.get(encounter.camp) is not encounter:
            return False
        del self.active[encounter.camp]
        return True

    def cancel(self) -> None:
        for e in self.active.values():
            e.battle.cancel()
        self.active.clear()
