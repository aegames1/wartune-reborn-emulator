"""Combat must use the selected skill tree, not always the primary tree."""
from pathlib import Path

from tests.game.harness import logged_in
from wartune_server.game import arena
from wartune_server.game.handlers.campaign import player_hero


async def test_active_skill_tree_in_combat(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and session.snapshot is not None
        snap = session.snapshot
        leader = snap.leader
        assert leader is not None
        leader.grades = 43
        leader.active_second = True
        leader.skill_script = "30741,31211,30111,"
        leader.skill_script2 = "30741,31231,30121,"
        spec = {"player": {"livingId": 1, "pos": 6}}
        for index, expected in (
            (0, [30741, 31211, 30111]),
            (1, [30741, 31231, 30121]),
            (0, [30741, 31211, 30111]),
        ):
            leader.skill_index = index
            hero = player_hero(session, spec)
            assert list(hero.msg.skillId) == expected
            copied = arena.copy_hero(snap, session.ctx.templates, session.ctx.clock.now())
            assert copied["skillId"] == expected


async def test_holy_seal_combat_unlock(tmp_path: Path) -> None:
    from wartune_server.game import rules

    async with logged_in(tmp_path, novice=30001) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and session.snapshot is not None
        snap = session.snapshot
        leader = snap.leader
        assert leader is not None
        seal = rules.HOLY_SEAL_SKILLS[rules.job_type(snap.character.job)]
        spec = {"player": {"livingId": 1, "pos": 6}}
        for grade in (49, 50):
            leader.grades = grade
            for index in (0, 1):
                leader.skill_index = index
                hero = player_hero(session, spec)
                copied = arena.copy_hero(snap, session.ctx.templates, session.ctx.clock.now())
                assert (seal in hero.msg.skillId) == (grade >= 50)
                assert (seal in copied["skillId"]) == (grade >= 50)
