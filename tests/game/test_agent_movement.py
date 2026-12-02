from wartune_server.game.agent_movement import Movement


def test_follow_uses_waypoints_and_elapsed_time():
    m = Movement((0, 0), speed=2, updated=0)
    m.follow([(0, 4), (4, 4)])
    assert m.advance(1) == [(0, 0), (0, 1), (0, 2)]
    assert m.advance(2)[-1] == (0, 4)
    assert m.advance(3)[-1] == (2, 4)
    assert m.near((4, 4), 2)
    assert not m.near((4, 4), 1)


def test_fighting_stops_movement():
    m = Movement((0, 0), speed=2, updated=0)
    m.follow([(4, 0)])
    m.fighting = True
    assert not m.advance(10)
    assert m.pos == (0, 0)
    m.fighting = False
    assert m.advance(11)[-1] == (2, 0)
