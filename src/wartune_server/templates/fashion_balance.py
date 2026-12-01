"""Reborn's bounded clothing collection progression (not historical rates).

Keep the original skill IDs and Grades so saved stars and the Flash book work.
All ranks grant one primary stat per star; the category cap applies to the
whole wardrobe, not to each piece. Client export uses the same constants.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from xml.etree import ElementTree as ET

STAR_COST = 20_000
ATTRIBUTE_CAP = 400
FAMILIES = {
    "111": (5200, "Power", "Strength"),
    "110": (5250, "Intellect", "Intellect"),
    "109": (5300, "Physique", "Endurance"),
    "112": (5350, "Agility", "Armor"),
}


def appraisal_skill(item: Mapping[str, str], stars: int) -> int | None:
    family = FAMILIES.get(item.get("SonType", ""))
    if item.get("MasterType") != "1" or family is None or not 1 <= stars <= 5:
        return None
    rank = item.get("TransformId")
    if rank not in ("1", "2", "3", "4", "5"):
        return None
    rank = int(rank)
    return family[0] + (rank - 1) * 5 + stars - 1


def appraisal_stars(skill: int) -> int:
    for base, _, _ in FAMILIES.values():
        if base <= skill < base + 25:
            return (skill - base) % 5 + 1
    return 0


def capped_bonuses(entries: Iterable[tuple[Mapping[str, str], int]]) -> dict[str, str]:
    """Count earned stars for valid clothing, including legacy rank/attribute rolls."""
    totals = {field: 0 for _, field, _ in FAMILIES.values()}
    for item, skill in entries:
        stars = appraisal_stars(skill)
        if not stars or appraisal_skill(item, stars) is None:
            continue
        _, field, _ = FAMILIES[item["SonType"]]
        totals[field] = min(ATTRIBUTE_CAP, totals[field] + stars)
    return {field: str(value) for field, value in totals.items() if value}


def restore_xml(root: ET.Element) -> None:
    """Scale the existing appraisal template rows for the Flash client."""
    by_id = {
        str(base + offset): (field, label, offset % 5 + 1)
        for base, field, label in FAMILIES.values()
        for offset in range(25)
    }
    for node in root.findall("./SkillTempInfos/SkillTempInfo"):
        if entry := by_id.get(node.get("TemplateId", "")):
            _, label, stars = entry
            node.set("TemplateName", f"{label}+{stars}")
    for node in root.findall("./SkillPropertyTempInfos/SkillPropertyTempInfo"):
        if entry := by_id.get(node.get("TemplateId", "")):
            field, _, stars = entry
            node.set(field, str(stars))
    for node in root.findall("./ItemTempInfos/ItemTempInfo"):
        if appraisal_skill(node.attrib, 1) is not None:
            node.set("Property1", str(STAR_COST))
