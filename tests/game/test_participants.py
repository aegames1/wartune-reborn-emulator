"""Template-backed generated party members, independent of the human player's build."""
from datetime import UTC, datetime

from wartune_server.domain.models import GameServer, Job
from wartune_server.game import rules
from wartune_server.game.participants import companion_party, generate_character
from wartune_server.templates.repository import GameTemplates


def test_generated_party_classes_and_independence():
    heroes = [
        dict(TemplateId=str(i), Job=str((i - 1) % 3 + 1), Sexs=str(int(i <= 3)),
             Power="5", Agility="5", Intellect="5", Captain="100", Physique="5",
             Live="100", ForceHit="10", Parry="10", SkillScript=str(((i - 1) % 3 + 1) * 10000 + 711))
        for i in range(1, 7)
    ]
    skills = [
        dict(TemplateId=str(j * 10000 + 711), MasterType=str(j), SonType=str(j * 100 + 7),
             Grades="1", NeedPlayerGrade="1", NextTemplateId="0")
        for j in range(1, 4)
    ]
    gear = [
        dict(TemplateId=str(100 + j), MasterType="1", SonType="101", Job=str(j),
             Sexs="2", NeedGrades="10", Attack="50" if j != 3 else "0",
             MagicAttack="50" if j == 3 else "0", Avata=f"/weapon{j}", StrengthenMax="10")
        for j in range(1, 4)
    ]
    templates = GameTemplates({"GameHeroTemp": heroes, "SkillTempInfos": skills, "ItemTempInfos": gear})
    now = datetime(2026, 1, 1, tzinfo=UTC)
    server = GameServer(1, "test", "", "", 0, 0, now)
    owner = generate_character(templates, server, now, grade=20, job=Job.FEMALE_WIZARD,
                               name="Owner", seed="owner")
    party = companion_party(owner, templates, now, 3, seed="party")
    assert len(party) == 3
    assert len({p["nickName"] for p in party}) == 3
    assert {rules.job_type(p["tempId"]) for p in party} >= {1, 2}
    for p in party:
        job = rules.job_type(p["tempId"])
        assert p["slotAvata"] == f"/weapon{job}"
        assert p["skillId"] == [job * 10000 + 711]
        assert p["maxHp"] > 0 and p["fightCapacity"] > 0
    assert owner.leader is not None
    owner.leader.power += 99999
    owner.items.clear()
    assert companion_party(owner, templates, now, 3, seed="party") == party
