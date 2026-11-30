import xml.etree.ElementTree as ET
import zlib

from datetime import UTC, datetime, timedelta

from tests.game.harness import logged_in
from wartune_server.domain import gameday, rank_periods
from wartune_server.domain.models import EventState
from wartune_server.game import leaderboards


def test_period_keys_and_expiry(monkeypatch):
    monkeypatch.setattr(gameday, "GAME_TZ", UTC)
    now = datetime(2026, 1, 5, 6, tzinfo=UTC)
    day, week = rank_periods.periods(now)
    states = [
        EventState(1, "leaderboard:gp:day", now, value=10, text=day),
        EventState(1, "leaderboard:gp:week", now, value=20, text=week),
    ]
    assert rank_periods.gains(states, now) == {(1, "gp:day"): 10, (1, "gp:week"): 20}
    assert rank_periods.gains(states, now + timedelta(days=1)) == {(1, "gp:week"): 20}
    assert rank_periods.gains(states, now + timedelta(days=7)) == {}
    states[0].text = f"{day}|5000000000"
    assert rank_periods.gains(states, now)[1, "gp:day"] == 5_000_000_000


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


async def test_personal_and_title_rank_use_the_same_snapshot(tmp_path):
    from wartune_server.game.handlers import login, events
    from wartune_server.game import titles

    async with logged_in(tmp_path, novice=19000) as a:
        s = a.server.online.get(a.user_id)
        services = a.server.services
        s.snapshot.character.geste = 50
        s.snapshot.character.charm = 10
        await services.characters.save(s.snapshot.character)
        board = await leaderboards.current(services.characters, services.guilds, 1, services.clock,
                                            services.templates, a.server.online, force=True)
        await events.title_ranks(s)
        msg = login.player_info(s, s.snapshot)
        assert msg.gpOrder == board.player(a.user_id)["gp"] == 1
        assert msg.order.fightCapacityOrder == s.title_ranks[titles.POWER] == 1
        assert msg.order.geste_Order == s.title_ranks[titles.HONOR_RANK] == 1
        assert msg.order.charm_Order == s.title_ranks[titles.CHARM_RANK] == 1


def test_sylph_power_formula_includes_equipment():
    from wartune_server.game.handlers.pets import battle_rating
    from wartune_server.protocol.messages import wartune_pb2 as pb

    info = pb.PetInfoMsg(power=100, powerApti=1000, intel=50, intelApti=1000,
                         armor=100, armorApti=1000, maxHp=1000, bagAttack=10,
                         bagMagicattack=20, bagDefence=30, bagMagicdefence=40)
    assert battle_rating(info) == 700 + 180 + 90 + 180 + 135 + 200 + 100
