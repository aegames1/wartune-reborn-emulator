from wartune_server.game.agent_navigation import paths, route


def test_route_around_wall():
    tiles = frozenset((x, y) for x in range(5) for y in range(5)
                      if x != 2 or y == 4)
    path = route(paths(tiles, (0, 0)), (4, 0))
    assert path and path[-1] == (4, 0)
    assert (2, 4) in path
    assert all(p in tiles for p in path)


def test_no_diagonal_wall_cut():
    tiles = frozenset({(0, 0), (1, 1)})
    assert route(paths(tiles, (0, 0)), (1, 1)) is None


def test_interaction_radius():
    assert route(paths(frozenset({(0, 0), (1, 0)}), (0, 0)), (2, 0), 1) == [(1, 0)]
