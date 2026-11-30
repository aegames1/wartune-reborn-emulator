import xml.etree.ElementTree as ET
import zlib

from datetime import UTC, datetime, timedelta

from tests.game.harness import logged_in
from wartune_server.domain import rank_periods
from wartune_server.domain.models import EventState
from wartune_server.game import leaderboards


def test_period_keys_and_expiry():
    now = datetime(2026, 1, 5, 6, tzinfo=UTC)
    day, week = rank_periods.periods(now)
    states = [
        EventState(1, "leaderboard:gp:day", now, value=10, text=day),
        EventState(1, "leaderboard:gp:week", now, value=20, text=week),
    ]
    assert rank_periods.gains(states, now) == {(1, "gp:day"): 10, (1, "gp:week"): 20}
    assert rank_periods.gains(states, now + timedelta(days=1)) == {(1, "gp:week"): 20}
    assert rank_periods.gains(states, now + timedelta(days=7)) == {}


async def test_main_boards_track_committed_progress_and_emit_client_xml(tmp_path):
    async with logged_in(tmp_path, novice=19000) as a:
        b = await a.join("other")
        services = a.server.services
        one = a.server.online.get(a.user_id).snapshot.character
        two = a.server.online.get(b.user_id).snapshot.character
        one.total_gp += 50
        one.charm += 3
        two.total_gp += 100
        two.geste += 5
        await services.characters.save(one, two)
        await services.characters.save(one)  # saving unchanged values does not double-count
        entries, gains, towers = await leaderboards.collect(
            services.characters, 1, services.clock, services.templates, a.server.online,
        )
        assert gains[one.id, "gp:day"] == 50
        assert gains[one.id, "charm:week"] == 3
        assert gains[two.id, "gp:week"] == 100
        files = leaderboards.build(entries, gains, towers, services.guilds, 1, services.clock.now())
        root = ET.fromstring(zlib.decompress(files["day.xml"]))
        assert [(int(e.attrib["userid"]), int(e.attrib["gp"])) for e in root.findall("DayAdd")][:2] == [
            (two.id, 100), (one.id, 50),
        ]
        assert files["cross/day.xml"] == files["day.xml"]
        assert ET.fromstring(zlib.decompress(files["geste.xml"])).find("PlayerGeste").attrib["userid"] == str(two.id)
        assert ET.fromstring(zlib.decompress(files["totalcharm.xml"])).find("CharmTotalAdd").attrib["charm"] == "3"
        assert "tower.xml" in files and "tower2.xml" in files
