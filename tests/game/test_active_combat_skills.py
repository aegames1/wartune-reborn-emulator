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


async def test_active_talent_in_combat(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=30001) as g:
        session = g.server.online.get(g.user_id)
        assert session is not None and session.snapshot is not None
        snap = session.snapshot
        leader = snap.leader
        assert leader is not None
        templates = session.ctx.templates
        active = next(r for r in templates.find("SkillTempInfos", MasterType="10")
                      if r.get("UseWay") != "2")
        passive = next(r for r in templates.find("SkillTempInfos", MasterType="10")
                       if r.get("UseWay") == "2")
        active_id, passive_id = int(active["TemplateId"]), int(passive["TemplateId"])
        leader.talent_script = f"{active_id},{passive_id},"
        spec = {"player": {"livingId": 1, "pos": 6}}
        for index in (0, 1):
            leader.skill_index = index
            leader.active_second = True
            hero = player_hero(session, spec)
            assert active_id in hero.msg.skillId
            assert passive_id not in hero.msg.skillId
            copied = arena.copy_hero(snap, templates, session.ctx.clock.now())
            assert active_id in copied["skillId"]
            assert passive_id not in copied["skillId"]
