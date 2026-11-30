"""Quest packet dates must use the same clock as the Flash client's daily reset."""

from datetime import UTC, date, datetime, timedelta

from wartune_server.domain import gameday
from wartune_server.domain.models import Quest
from wartune_server.game.builders.login import NEVER
from wartune_server.game.builders.player import quest_info
from wartune_server.game.rules import _repeat_ok


def test_repeat_quest_dates_match_game_day() -> None:
    gameday.set_timezone("America/New_York")
    added = datetime(2026, 11, 30, 4, 30, tzinfo=UTC)
    completed = datetime(2026, 11, 30, 5, 30, tzinfo=UTC)
    q = Quest(1, 313, added, completed=True, progress=3, completed_at=completed)
    msg = quest_info(q)

    assert msg.addDate == "2026-11-29 23:30:00"
    assert msg.completedDate == "2026-11-30 00:30:00"
    assert msg.isComplete and not msg.isAccept and msg.condition_1 == 3

    # TaskManage.checkInRepeatTime subtracts five hours from both wire dates.
    def client_day(text: str) -> date:
        return (datetime.fromisoformat(text) - timedelta(hours=5)).date()

    for now in (
        datetime(2026, 11, 30, 9, 59, tzinfo=UTC),
        datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
    ):
        client_can_repeat = client_day(msg.completedDate) != client_day(
            gameday.local(now).strftime("%Y-%m-%d %H:%M:%S")
        )
        assert client_can_repeat == _repeat_ok({"IsRepeat": "true"}, q, now)

    assert not _repeat_ok({"IsRepeat": "true"}, q, datetime(2026, 11, 30, 9, 59, tzinfo=UTC))
    assert _repeat_ok({"IsRepeat": "true"}, q, datetime(2026, 11, 30, 10, 0, tzinfo=UTC))


def test_unfinished_quest_keeps_never_sentinel() -> None:
    gameday.set_timezone("America/New_York")
    q = Quest(1, 313, datetime(2026, 11, 30, 5, 30, tzinfo=UTC))
    msg = quest_info(q)
    assert msg.addDate == "2026-11-30 00:30:00"
    assert msg.completedDate == NEVER
    assert not msg.isComplete and msg.isAccept
