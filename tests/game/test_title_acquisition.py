"""Phase 1 title acquisition: persistent counters, weekly ranks and shared wave credit."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest

from wartune_server.domain.models import Account, ChallengeLog, Character, EventState, GameServer, PlayerSnapshot, WorldBossFight
from wartune_server.domain.world import WorldBoss
from wartune_server.game import arena, boss_fight, titles
from wartune_server.game.handlers import altar, events
from wartune_server.game.session import GameContext, GameSession
from wartune_server.persistence.database import Database
from wartune_server.persistence.repositories import SqlAlchemyUnitOfWork
from wartune_server.templates.repository import GameTemplates

NOW = datetime(2026, 11, 25, 12, tzinfo=UTC)
XML = b"""<root>
<AppellInfos>
  <AppellInfo TemplateId="31" Job="0" CondtionType="1" Para="1000" Skills="" Buffs=""/>
  <AppellInfo TemplateId="114" Job="0" CondtionType="100" Para="1,40,40" Skills="" Buffs=""/>
  <AppellInfo TemplateId="115" Job="0" CondtionType="100" Para="1,60,80" Skills="" Buffs=""/>
  <AppellInfo TemplateId="117" Job="0" CondtionType="100" Para="2,40,30" Skills="" Buffs=""/>
  <AppellInfo TemplateId="47" Job="0" CondtionType="26" Para="1" Skills="8805" Buffs=""/>
  <AppellInfo TemplateId="48" Job="0" CondtionType="26" Para="2" Skills="8804" Buffs=""/>
  <AppellInfo TemplateId="49" Job="0" CondtionType="26" Para="3" Skills="8803" Buffs=""/>
</AppellInfos>
<SkillPropertyTempInfos>
  <SkillPropertyTempInfo TemplateId="8805" Power="50"/>
  <SkillPropertyTempInfo TemplateId="8804" Power="40"/>
  <SkillPropertyTempInfo TemplateId="8803" Power="30"/>
</SkillPropertyTempInfos>
</root>"""


def snapshot(cid: int = 1, grade: int = 30) -> PlayerSnapshot:
    return PlayerSnapshot(
        Account(f"test{cid}", "hash", NOW),
        GameServer(1, "test", "test", "localhost", 8080, 5000, NOW),
        Character(cid, 1, NOW, id=cid, grades=grade, job=3),
    )


def log(cid: int, delta: int, at: datetime = NOW, *, attack: bool = True, kind: int = 1) -> ChallengeLog:
    return ChallengeLog(cid, kind, at, 123, "target", attack, delta > 0, delta)


def test_wilds_exact_type_and_level_and_altar_threshold() -> None:
    tpl = GameTemplates.parse(XML).with_historical_titles()
    snap = snapshot(grade=29)
    assert titles.count_wild(snap, tpl, 1, 50, NOW) is None
    for _ in range(39):
        st = titles.count_wild(snap, tpl, 1, 40, NOW)
        assert st is not None and not titles.counter_unlocked(tpl, st)
    assert titles.count_wild(snap, tpl, 2, 40, NOW) is not None
    assert titles.count_wild(snap, tpl, 1, 60, NOW) is not None
    st = titles.count_wild(snap, tpl, 1, 40, NOW + timedelta(days=1))
    assert st is not None and st.value == 40 and titles.counter_unlocked(tpl, st)
    altar_st = titles.count(snap, titles.ALTAR, NOW, 999)
    assert not titles.counter_unlocked(tpl, altar_st)
    assert titles.stat_bonuses(snap, tpl, NOW) == []
    snap.character.grades = 30
    msg = titles.appells_msg(snap.character, tpl, extra=titles.counters(snap))
    assert {x.appellId: x.value for x in msg.appells if x.isGet} == {114: "40"}
    altar_st = titles.count(snap, titles.ALTAR, NOW)
    assert titles.counter_unlocked(tpl, altar_st)
    msg = titles.appells_msg(snap.character, tpl, extra=titles.counters(snap))
    assert {x.appellId for x in msg.appells if x.isGet} == {31, 114}
    assert sum(int(r.get("Live", 0)) for r in titles.stat_bonuses(snap, tpl, NOW)) == 350


def test_sylph_weekly_scores_ties_and_rollover() -> None:
    start = titles.sylph_week_start(NOW)
    logs = [
        log(1, 100, start - timedelta(seconds=1)),
        log(1, -8, start),
        log(1, 10, start + timedelta(seconds=1)),
        log(2, 10),
        log(3, 5),
        log(4, 5),
        log(5, 100, attack=False),
        log(6, 100, kind=0),
        log(7, 100, NOW + timedelta(seconds=1)),
        log(8, -1),
    ]
    assert titles.sylph_week_ranks(logs, NOW) == {1: 1, 2: 2, 3: 3}
    tpl = GameTemplates.parse(XML)
    snap = snapshot()
    snap.events.append(EventState(1, titles.SYLPH_RANK_KEY, NOW, value=2, text=arena.week(NOW)))
    assert titles.sylph_position(snap, NOW) == 2
    assert [r["Power"] for r in titles.stat_bonuses(snap, tpl, NOW)] == ["40"]
    next_week = start + timedelta(days=7)
    assert titles.sylph_position(snap, next_week) == 0
    assert titles.stat_bonuses(snap, tpl, next_week) == []


async def test_altar_wave_credits_contributors_once_and_rejects_old_callbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    tpl = GameTemplates.parse(XML)
    one, two, three = snapshot(1), snapshot(2), snapshot(3)
    sessions = {cid: SimpleNamespace(snapshot=snap) for cid, snap in ((1, one), (2, two), (3, three))}
    save = AsyncMock()
    ctx = cast(GameContext, SimpleNamespace(
        templates=tpl, world=SimpleNamespace(settings={}),
        online=sessions, characters=SimpleNamespace(save=save),
    ))
    monkeypatch.setattr(events, "push_title_progress", Mock())
    boss = cast(WorldBoss, None)  # Pool.hit only needs fight and wounds in this test.
    run = altar.Run(1, NOW, boss_fight.Pool(boss, WorldBossFight(7601, NOW, 0)), 100)
    altar._spawn(ctx, run, NOW)
    wave = run.wave
    assert altar._wave_hit(run, wave, 1, "one", 3, 1, NOW) == 1
    assert altar._wave_hit(run, wave, 3, "three", 3, 0, NOW) == 0
    assert altar._wave_hit(run, wave, 2, "two", 3, run.pool.hp, NOW) > 0
    results = await asyncio.gather(
        altar._advance_defeated_wave(ctx, run, NOW),
        altar._advance_defeated_wave(ctx, run, NOW),
    )
    assert sorted(results) == [False, True]
    assert run.killed == 1 and run.wave == wave + 1
    assert titles.counters(one)[titles.ALTAR] == titles.counters(two)[titles.ALTAR] == 1
    assert titles.counters(three).get(titles.ALTAR, 0) == 0
    assert not run.contributors
    hp = run.pool.hp
    assert altar._wave_hit(run, wave, 1, "one", 3, hp, NOW) == 0
    assert run.pool.hp == hp
    save.assert_awaited_once()


async def test_sylph_rank_refresh_revokes_old_holder_and_updates_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    one, two = snapshot(1), snapshot(2)
    old = EventState(2, titles.SYLPH_RANK_KEY, NOW, id=10, value=1, text=arena.week(NOW))
    two.events.append(old)
    old_offline = EventState(3, titles.SYLPH_RANK_KEY, NOW, id=11, value=2, text=arena.week(NOW))
    read = AsyncMock(return_value=([log(1, 20), log(2, 10)], [old, old_offline]))
    save = AsyncMock()
    ctx = SimpleNamespace(
        clock=SimpleNamespace(now=lambda: NOW),
        online={},
        characters=SimpleNamespace(read=read, save=save),
    )
    s1 = cast(GameSession, SimpleNamespace(snapshot=one, ctx=ctx))
    s2 = cast(GameSession, SimpleNamespace(snapshot=two, ctx=ctx))
    ctx.online.update({1: s1, 2: s2})
    monkeypatch.setattr(events, "push_title_progress", Mock())
    await events.refresh_sylph_titles(s1, notify=True)
    assert titles.sylph_position(one, NOW) == 1
    assert titles.sylph_position(two, NOW) == 2
    assert old_offline.value == 0
    save.assert_awaited_once()


async def test_repository_returns_weekly_attack_logs(database: Database) -> None:
    async with SqlAlchemyUnitOfWork(database.sessions) as uow:
        account = await uow.accounts.add(Account("weekly", "hash", NOW))
        assert account.id is not None
        char = await uow.characters.add(Character(account.id, 1, NOW, grades=30, active=True, nickname="Weekly"))
        assert char.id is not None
        cid = char.id
        start = titles.sylph_week_start(NOW)
        for row in (log(cid, 4), log(cid, 7, start), log(cid, 90, start - timedelta(seconds=1)),
                    log(cid, 9, attack=False), log(cid, 9, kind=0)):
            await uow.save(row)
        await uow.commit()
    async with SqlAlchemyUnitOfWork(database.sessions) as uow:
        rows = await uow.arena.pet_week_logs(1, start, NOW)
        assert [row.rank for row in rows] == [7, 4]
        assert titles.sylph_week_ranks(rows, NOW) == {cid: 1}
