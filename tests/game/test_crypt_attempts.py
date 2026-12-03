"""Daily entry accounting for crypt blitzes."""

from types import SimpleNamespace

import pytest

from wartune_server.game import maze, sweep
from wartune_server.templates.repository import GameTemplates


@pytest.mark.parametrize("kind", maze.KINDS)
@pytest.mark.parametrize(("index", "enters", "expected"), [
    (0, 0, 0),
    (0, 1, sweep.BROKEN),
    (1, 1, 0),
    (5, 1, 0),
])
def test_crypt_blitz_attempt_limit(kind, index, enters, expected):
    snap = SimpleNamespace(events=[], character=SimpleNamespace(gold=1000000))
    tower = maze.Tower(index=index, record=20, enters=enters)
    assert sweep.maze_refusal(snap, GameTemplates({}), tower, maze.settings(None, kind), 10) == expected
