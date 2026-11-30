"""Historical achievement title stats, overlaid without changing captured XML.

Source: https://wartuneaddicts.blogspot.com/2014/08/wartune-title-guide.html
Cross-check: https://wartune.fandom.com/wiki/Title (including Bard entries).
Existing Reborn Skills/Buffs always take precedence. Synthetic property IDs
are in a high signed-int range and collision checked.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from xml.etree import ElementTree as ET

TITLE_LEVEL = 30
PROPERTY_BASE = 2_000_000_000
ATTRS = (
    "Power", "Agility", "Intellect", "Captain", "Physique", "Attack",
    "Defence", "MagicAttack", "MagicDefence", "ForceHit", "Live", "Conat", "Parry",
)
# Class variants receive the same historical bonus.
GROUPS = (
    ("attack", 220, (1, 124)),
    ("attack", 150, (2, 122)),
    ("attack", 110, (6, 7)),
    ("attack", 40, (26,)),
    ("attack", 80, (120,)),
    ("hp", 670, (3, 4, 5, 40, 41, 42, 100, 103)),
    ("hp", 120, (8, 9, 10, 30, 31, 45)),
    ("hp", 230, (11, 12, 13, 114)),
    ("hp", 340, (14, 15, 16, 22, 23, 25, 43, 102, 105)),
    ("hp", 450, (35, 37, 101, 104, 115)),
    ("hp", 880, (116,)),
    ("defence", 125, (17, 28, 29, 121)),
    ("defence", 190, (18, 24, 123)),
    ("defence", 95, (36, 38)),
    ("defence", 35, (51,)),
    ("crit", 65, (19, 21, 117)),
    ("crit", 95, (20, 27, 46, 118, 119)),
)
FIELDS = {
    "attack": ("Attack", "MagicAttack"),
    "defence": ("Defence", "MagicDefence"),
    "hp": ("Live",),
    "crit": ("ForceHit", "Parry"),
}
HISTORICAL = {
    str(tid): {field: str(amount) for field in FIELDS[kind]}
    for kind, amount, ids in GROUPS for tid in ids
}


def restored_rows(
    titles: Sequence[Mapping[str, str]], properties: Sequence[Mapping[str, str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return copies; only fill previously empty title attachments."""
    out = [dict(row) for row in titles]
    skills = [dict(row) for row in properties]
    by_id = {row["TemplateId"]: row for row in skills}
    for row in out:
        tid = row["TemplateId"]
        if tid not in HISTORICAL or row.get("Skills") or row.get("Buffs"):
            continue
        pid = str(PROPERTY_BASE + int(tid))
        prop = {"TemplateId": pid, "AddType": "true"}
        prop.update(dict.fromkeys(ATTRS, "0"))
        prop.update(HISTORICAL[tid])
        if pid in by_id:
            if by_id[pid] != prop:
                raise ValueError(f"Historical title property collision: {pid}")
        else:
            skills.append(prop)
            by_id[pid] = prop
        row["Skills"] = pid
    return out, skills


DISPLAY_NAMES = {
    "Attack": "PATK", "MagicAttack": "MATK", "Defence": "PDEF",
    "MagicDefence": "MDEF", "Live": "HP", "ForceHit": "Crit", "Parry": "Block",
}
# Match the original passive title SkillTempInfo (e.g. 8100). AppellFrame
# reads TemplateName here, not in SkillPropertyTempInfos.
PASSIVE_SKILL = {
    "Icons": "", "MasterType": "0", "SonType": "0", "Grades": "1",
    "PreTemplateId": "", "NextTemplateId": "0", "NeedPlayerGrade": "0",
    "Index": "0", "UseWay": "2", "AppearTime": "1", "AcceptObject": "4",
    "ActionId": "0", "Cost": "0", "QTETime": "0", "Parameter1": "0",
    "Parameter2": "0", "Parameter3": "0", "Priority": "0", "BufferIds": "",
    "ProperType": "0", "CountWay": "0", "CoolDown": "0", "Description": "",
    "IsUseOnDead": "0", "AppearCD": "0", "OwnRequirements": "",
}


def restored_skill_names(
    titles: Sequence[Mapping[str, str]], skills: Sequence[Mapping[str, str]],
) -> list[dict[str, str]]:
    """Add UI display rows for our synthetic passive title skill IDs."""
    out = [dict(row) for row in skills]
    by_id = {row["TemplateId"]: row for row in out}
    for row in titles:
        tid = row["TemplateId"]
        if tid not in HISTORICAL:
            continue
        pid = str(PROPERTY_BASE + int(tid))
        if row.get("Skills") != pid:
            continue
        name = ", ".join(f"{DISPLAY_NAMES[field]} +{value}" for field, value in HISTORICAL[tid].items())
        skill = {"TemplateId": pid, "TemplateName": name, **PASSIVE_SKILL}
        if pid in by_id:
            if by_id[pid] != skill:
                raise ValueError(f"Historical title display skill collision: {pid}")
        else:
            out.append(skill)
            by_id[pid] = skill
    return out


def restore_xml(root: ET.Element) -> None:
    """Apply the same overlay to the client-facing template export in place."""
    titles = root.find("AppellInfos")
    props = root.find("SkillPropertyTempInfos")
    if titles is None or props is None:
        return
    new_titles, new_props = restored_rows([x.attrib for x in titles], [x.attrib for x in props])
    for node, attrs in zip(titles, new_titles, strict=True):
        node.attrib.update(attrs)
    for attrs in new_props[len(props):]:
        ET.SubElement(props, "SkillPropertyTempInfo", attrs)
    skills = root.find("SkillTempInfos")
    if skills is None:
        skills = ET.SubElement(root, "SkillTempInfos")
    new_skills = restored_skill_names(new_titles, [node.attrib for node in skills])
    for attrs in new_skills[len(skills):]:
        ET.SubElement(skills, "SkillTempInfo", attrs)
