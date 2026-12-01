from xml.etree import ElementTree as ET

from wartune_server.templates.fashion_balance import (
    ATTRIBUTE_CAP, FAMILIES, STAR_COST, appraisal_skill, capped_bonuses, restore_xml,
)


def item(son, rank):
    return {"MasterType": "1", "SonType": son, "TransformId": str(rank)}


def test_capped_collection_stats():
    for son, (_, field, _) in FAMILIES.items():
        entries = [(item(son, 1), appraisal_skill(item(son, 1), 5))] * 79
        entries.append((item(son, 5), appraisal_skill(item(son, 5), 4)))
        assert capped_bonuses(entries) == {field: "399"}
        entries.append((item(son, 2), appraisal_skill(item(son, 2), 5)))
        assert capped_bonuses(entries) == {field: str(ATTRIBUTE_CAP)}
        entries.extend([(item(son, 3), appraisal_skill(item(son, 3), 5))] * 200)
        assert capped_bonuses(entries) == {field: str(ATTRIBUTE_CAP)}
    assert capped_bonuses([(item("110", 1), 5204), (item("111", 2), 0)]) == {"Intellect": "5"}
    assert capped_bonuses([(item("110", 1), 999999), (item("1", 1), 5204)]) == {}


def test_export_scales_every_rank_and_star_without_touching_other_skills():
    root = ET.Element("root")
    skills = ET.SubElement(root, "SkillTempInfos")
    props = ET.SubElement(root, "SkillPropertyTempInfos")
    items = ET.SubElement(root, "ItemTempInfos")
    for son, (base, field, label) in FAMILIES.items():
        for rank in range(1, 6):
            ET.SubElement(items, "ItemTempInfo", {**item(son, rank), "Property1": "1000000"})
            for stars in range(1, 6):
                sid = str(base + (rank - 1) * 5 + stars - 1)
                ET.SubElement(skills, "SkillTempInfo", TemplateId=sid, TemplateName="Old", Grades=str(stars))
                ET.SubElement(props, "SkillPropertyTempInfo", {"TemplateId": sid, field: "100", "AddType": "true"})
    other = ET.SubElement(props, "SkillPropertyTempInfo", TemplateId="8001", Power="99")
    restore_xml(root)
    for son, (base, field, label) in FAMILIES.items():
        for rank in range(1, 6):
            for stars in range(1, 6):
                sid = str(appraisal_skill(item(son, rank), stars))
                skill = skills.find(f"SkillTempInfo[@TemplateId='{sid}']")
                prop = props.find(f"SkillPropertyTempInfo[@TemplateId='{sid}']")
                assert skill.get("TemplateName") == f"{label}+{stars}"
                assert skill.get("Grades") == str(stars)
                assert prop.get(field) == str(stars)
    assert all(node.get("Property1") == str(STAR_COST) for node in items)
    assert other.get("Power") == "99"
