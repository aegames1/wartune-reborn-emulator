"""Session-independent movement along known traversable tile waypoints."""
from collections import deque
from dataclasses import dataclass, field
from math import hypot
from time import monotonic


@dataclass
class Movement:
    pos: tuple[int, int]
    speed: float = 8.0
    pending: deque[tuple[int, int]] = field(default_factory=deque)
    credit: float = 0.0
    updated: float = field(default_factory=monotonic)
    fighting: bool = False

    def follow(self, path: list[tuple[int, int]]) -> None:
        last = self.pending[-1] if self.pending else self.pos
        for point in path:
            if point != last:
                # Client routes may contain compressed straight segments.
                # Expand them so long segments do not teleport at their end.
                dx, dy = point[0] - last[0], point[1] - last[1]
                steps = max(abs(dx), abs(dy))
                for i in range(1, steps + 1):
                    self.pending.append((last[0] + round(dx * i / steps),
                                         last[1] + round(dy * i / steps)))
                last = point

    def advance(self, now: float) -> list[tuple[int, int]]:
        elapsed = max(0.0, now - self.updated)
        self.updated = now
        if self.fighting or not self.pending:
            self.credit = 0
            return []
        self.credit += elapsed * self.speed
        walked = [self.pos]
        while self.pending:
            point = self.pending[0]
            distance = hypot(point[0] - self.pos[0], point[1] - self.pos[1])
            if distance > self.credit:
                break
            self.credit -= distance
            self.pos = self.pending.popleft()
            walked.append(self.pos)
        if not self.pending:
            self.credit = 0
        return walked if len(walked) > 1 else []

    def near(self, point: tuple[int, int], radius: float) -> bool:
        return hypot(self.pos[0] - point[0], self.pos[1] - point[1]) <= radius
