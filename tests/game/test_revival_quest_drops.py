"""Quest 680 boss loot: real battle rewards, inventory persistence and quest readiness."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tests.game.harness import logged_in
from tests.game.test_masmorra_1001 import fast_battles, won  # noqa: F401 (fixture)
from tests.test_end_to_end import TEMPLATES
from wartune_server.domain.models import Quest
from wartune_server.game import rules
from wartune_server.game.campaign import StageRun
from wartune_server.game.handlers import campaign as handlers

pytestmark = pytest.mark.skipif(not TEMPLATES.exists(), reason="precisa de data/templates")

MATERIALS = (2100019, 2100020, 2100021)


@pytest.mark.parametrize("swamp_stage", [0, 1])
async def test_revival_materials_from_rewarded_boss_victories(tmp_path: Path, swamp_stage: int) -> None:
    async with logged_in(tmp_path, novice=19000) as g:
        s = g.server.online.get(g.user_id)
        assert s is not None and s.snapshot is not None
        snap, templates = s.snapshot, s.ctx.templates
        now = s.ctx.clock.now()
        quest = Quest(g.user_id, 680, now)
        snap.quests.append(quest)
        await s.ctx.characters.save(quest)
        assert {
            (int(c["CondictionType"]), int(c["Para1"]), int(c["Para2"]), int(c["Para3"]))
            for c in rules.conditions(templates, 680)
        } == {(28, item, 1, cid) for item, cid in zip(MATERIALS, (1202, 1203, 1204), strict=True)}
        assert not rules.quest_done(snap, templates, quest, now)

        for index, (cid, hero, item) in enumerate(
            zip((1202, 1203, 1204), (1161, 1171, 1181), MATERIALS, strict=True)
        ):
            content = s.ctx.world.campaigns[cid]
            stage = swamp_stage if cid == 1203 else 0
            maps = tuple(int(m) for m in content["stages"][stage])
            # The reconstructed layout can renumber nodes; identify the actual final boss.
            (boss,) = [
                int(n["campDataId"]) for n in content["maps"][str(maps[-1])]["nodes"]
                if n["masterType"] == 41
                and any(u["side"] == 2 and u["tempId"] == hero
                        for u in content["battles"].get(str(n["campDataId"]), {}).get("heroes", []))
            ]
            run = StageRun(cid, stage, maps, now, rewarded=True)
            # Start on the final map and bypass unrelated portal/plot interactions.
            # The fight itself and its reward/persistence path are unmocked.
            handlers._enter_dungeon(s, content, maps[-1], run, handlers.ENTER)
            await g.idle()
            assert s.campaign is not None
            assert s.campaign.nodes[boss]["masterType"] == 41
            assert rules.quest_goods_wanted(snap, templates, item, cid)
            spec = copy.deepcopy(s.campaign.battle(boss))
            assert spec is not None
            for unit in spec["soldiers"] + spec["heroes"]:
                if unit["side"] == 2:
                    unit.update(hp=1, initHp=1)
            handlers._start_battle(s, boss, spec=spec)
            await won(g)
            expected = [int(i <= index) for i in range(len(MATERIALS))]
            assert [rules.goods_count(snap, t) for t in MATERIALS] == expected
            persisted = await g.server.services.characters.snapshot(g.user_id)
            assert [rules.goods_count(persisted, t) for t in MATERIALS] == expected
            assert rules.quest_done(snap, templates, quest, now) == (index == 2)

        assert dict(rules.goods_to_take(snap, templates, 680)) == dict.fromkeys(MATERIALS, 1)
