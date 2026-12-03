from pathlib import Path

from tests.game.harness import logged_in
from tests.game.test_shop import me
from wartune_server.domain.models import Item, Quest
from wartune_server.game import bag, rules
from wartune_server.game.handlers.campaign import fighting_pet
from wartune_server.protocol.messages import wartune_pb2 as pb


async def test_starter_sylph_quest_and_seal(tmp_path: Path) -> None:
    async with logged_in(tmp_path, novice=45000) as g:
        snap = me(g)
        snap.character.grades = 50
        templates = g.server.services.templates
        session = g.server.online.get(g.user_id)
        assert session is not None
        q = Quest(g.user_id, 920, session.ctx.clock.now())
        essence = Item(g.user_id, 2100025, pos=0)
        snap.quests.append(q)
        snap.items.append(essence)
        await g.server.services.characters.save(q, essence)
        assert (3062001, 1) in rules.quest_rewards(snap, templates, 920)[1]
        g.client.send(5014, pb.QuestFinishedReqMsg(templateId=920))
        await g.until(52)
        assert q.completed
        assert bag.count_of(snap, 3062001) == 1
        await g.idle()
        seal = next(i for i in snap.items if i.template_id == 3062001)
        g.client.send(5006, pb.ItemUseMsg(pos=seal.pos, count=1, bagType=1))
        got = await g.until(4540)
        assert 115 in [p.code for p in got]
        assert bag.count_of(snap, 3062001) == 0
        assert len(snap.pets) == 1
        pet = snap.pets[0]
        assert (pet.template_id, pet.quality, pet.grade) == (102101, 1, 1)
        assert pet.id is not None and pet.growth_rate > 0
        assert pet.intel_apti > 0 and pet.change_skills
        # A level-one active Iris can awaken without first reaching level 55.
        pet.is_fight = True
        hero = pb.HeroMsg(grade=50, awake=3000)
        assert fighting_pet(session, hero) is not None
        expected = [
            int(skill) for skill in pet.change_skills.split(",") if skill
            and (templates.get("SkillTempInfos", int(skill)) or {}).get("UseWay") != "2"
        ]
        assert expected and list(hero.changeSkillId) == expected
        g.client.send(5014, pb.QuestFinishedReqMsg(templateId=920))
        await g.idle()
        assert bag.count_of(snap, 3062001) == 0
