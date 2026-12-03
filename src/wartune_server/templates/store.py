"""Templates do jogo no banco: o ``tempinfos.xml`` inteiro, nó por nó, para gerar o XML de volta e cruzar com o
que cada jogador tem ou comprou (``template_nodes.row_key`` = ``TemplateId``/``Id`` da linha).

O arquivo é uma árvore rasa: ``<root>`` > categoria (``ItemTempInfos``) > linha (``ItemTempInfo``, atributos) e, só
no ``TollgateReward``, mais um nível. Cada elemento abaixo da raiz vira uma linha de ``template_nodes`` com o pai, a
posição, a tag e os atributos (JSON na ordem do arquivo). Importar troca o conjunto inteiro numa transação.
"""

from __future__ import annotations

import hashlib
import json
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from xml.etree import ElementTree

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from ..persistence.schema import template_imports, template_nodes
from .repository import GameTemplates, Row

BATCH = 5000


@dataclass(frozen=True, slots=True)
class ImportResult:
    categories: int
    nodes: int
    sha256: str


def _key_name(rows: list[ElementTree.Element]) -> str | None:
    """Coluna id da categoria: o primeiro atributo da primeira linha, se estiver em todas e não repetir."""
    if not rows or not rows[0].attrib:
        return None
    name = next(iter(rows[0].attrib))
    values = [r.get(name) for r in rows]
    return name if None not in values and len(set(values)) == len(values) else None


def _nodes(root: ElementTree.Element) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []

    def walk(element: ElementTree.Element, parent: int | None, key: str | None) -> None:
        """``key``: o atributo que vira ``row_key`` dos filhos (só as linhas de uma categoria têm)."""
        for position, child in enumerate(element):
            if (child.text or "").strip():
                raise ValueError(f"<{child.tag}> com texto: o formato do tempinfos só usa atributos")
            node_id = len(out) + 1
            child_key = _key_name(list(child)) if parent is None else None
            out.append(
                {
                    "id": node_id,
                    "parent_id": parent,
                    "position": position,
                    "tag": child.tag,
                    "key_name": child_key,
                    "row_key": child.get(key) if key else None,
                    "attrs": json.dumps(dict(child.attrib), ensure_ascii=False, separators=(",", ":")),
                }
            )
            walk(child, node_id, child_key)

    walk(root, None, None)
    return out


async def import_xml(engine: AsyncEngine, data: bytes, source: str) -> ImportResult:
    """Troca os templates do banco pelos do arquivo (zlib como o oficial, ou XML puro)."""
    raw = zlib.decompress(data) if data[:1] == b"\x78" else data
    root = ElementTree.fromstring(raw)
    if root.attrib:
        raise ValueError("<root> com atributos: formato inesperado")
    nodes = _nodes(root)
    digest = hashlib.sha256(raw).hexdigest()
    async with engine.begin() as conn:
        await conn.execute(delete(template_nodes))
        for start in range(0, len(nodes), BATCH):
            await conn.execute(insert(template_nodes), nodes[start : start + BATCH])
        await conn.execute(
            insert(template_imports).values(
                source=source[:255], sha256=digest, nodes=len(nodes), imported_at=datetime.now(UTC)
            )
        )
    return ImportResult(categories=len(root), nodes=len(nodes), sha256=digest)


async def _all(engine: AsyncEngine) -> list[tuple[int, int | None, str, str]]:
    query = select(template_nodes.c.id, template_nodes.c.parent_id, template_nodes.c.tag, template_nodes.c.attrs)
    async with engine.connect() as conn:
        rows = await conn.execute(query.order_by(template_nodes.c.parent_id, template_nodes.c.position))
        return [(r.id, r.parent_id, r.tag, r.attrs) for r in rows]


def _children(nodes: list[tuple[int, int | None, str, str]]) -> dict[int | None, list[tuple[int, str, str]]]:
    tree: dict[int | None, list[tuple[int, str, str]]] = {}
    for node_id, parent, tag, attrs in nodes:
        tree.setdefault(parent, []).append((node_id, tag, attrs))
    return tree


async def has_templates(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        return bool(await conn.scalar(select(func.count()).select_from(template_nodes)))


async def load(engine: AsyncEngine) -> GameTemplates:
    """``GameTemplates`` igual ao de ``GameTemplates.parse`` do arquivo importado (linhas na mesma ordem)."""
    tree = _children(await _all(engine))
    categories: dict[str, list[Row]] = {}
    nested: dict[str, list[Row]] = {}
    for node_id, tag, _ in tree.get(None, []):
        categories[tag] = [MappingProxyType(json.loads(attrs)) for _, _, attrs in tree.get(node_id, [])]
        for group_id, group, _ in tree.get(node_id, []):
            if rows := tree.get(group_id):
                nested[group] = [MappingProxyType(json.loads(attrs)) for _, _, attrs in rows]
    return GameTemplates(categories, nested)


def _restore_quest_labels(root: ElementTree.Element) -> None:
    """Correct English objective text without changing quest requirements."""
    labels = {
        ("2100019", "1202"): "Collect Umbral Soul",
        ("2100020", "1203"): "Collect Perene Heart",
        ("2100021", "1204"): "Collect Tranquil Tear",
    }
    for node in root.findall("./QuestCondictionInfos/QuestConditionInfo"):
        if (
            node.get("TemplateId") == "680"
            and node.get("CondictionType") == "28"
            and node.get("CondictionTitle") == "Collect Undead Hearts"
        ):
            label = labels.get((node.get("Para1", ""), node.get("Para3", "")))
            if label is not None:
                node.set("CondictionTitle", label)


def _restore_unupgraded_marriage_ring(root: ElementTree.Element) -> None:
    """Supply Flash's missing grade-zero display data, with no stats or skills.

    The official upgrade catalog starts at grade 1, but MarryTip and
    MarryRingUpgradeFrame both look up grade 0 for newly married characters.
    This overlay is client-only; it does not change the server's ring rules.
    """
    upgrades = root.find("UpGradeTempInfos")
    properties = root.find("SkillPropertyTempInfos")
    if upgrades is None or properties is None:
        return
    ring_rows = [row for row in upgrades if row.get("Types") == "36"]
    if any(row.get("Grades") == "0" for row in ring_rows):
        return
    first = next((row for row in ring_rows if row.get("Grades") == "1"), None)
    if first is None:
        return
    first_property = next((row for row in properties
                           if row.get("TemplateId") == first.get("ActiveObject")), None)
    if first_property is None:
        return
    if any(row.get("Id") == "36000" for row in upgrades):
        raise ValueError("Marriage ring grade-zero display ID 36000 is already occupied")
    if any(row.get("TemplateId") == "8800" for row in properties):
        raise ValueError("Marriage ring grade-zero property ID 8800 is already occupied")

    # A negative happiness threshold sorts strictly before the original
    # grade-one threshold (0), preserving the existing happiness-buff lookup.
    ElementTree.SubElement(upgrades, first.tag, {
        **first.attrib, "Id": "36000", "Grades": "0", "TemplateId": "-1",
        "TemplateName": "", "Data": "0", "ActiveObject": "8800",
    })
    # Keep the original property schema, but grant absolutely no attributes.
    attrs = {key: "0" for key in first_property.attrib}
    attrs["TemplateId"] = "8800"
    if "AddType" in first_property.attrib:
        attrs["AddType"] = first_property.attrib["AddType"]
    ElementTree.SubElement(properties, first_property.tag, attrs)


async def export_xml(
    engine: AsyncEngine, *, historical_titles: bool = False, quest_labels: bool = False,
    balanced_fashion: bool = False, restored_compose: bool = False,
    unlimited_guild_shop: bool = False, marriage_ring_display: bool = False,
) -> bytes:
    """O ``tempinfos.xml`` do banco, comprimido em zlib como o oficial (o cliente descomprime)."""
    tree = _children(await _all(engine))
    root = ElementTree.Element("root")

    def build(parent: ElementTree.Element, node_id: int | None) -> None:
        for child_id, tag, attrs in tree.get(node_id, []):
            build(ElementTree.SubElement(parent, tag, json.loads(attrs)), child_id)

    build(root, None)
    if historical_titles:
        from .title_bonuses import restore_xml

        restore_xml(root)
    if quest_labels:
        _restore_quest_labels(root)
    if balanced_fashion:
        from .fashion_balance import restore_xml as restore_fashion_xml

        restore_fashion_xml(root)
    if restored_compose:
        from .compose_balance import restored_level

        for node in root.findall("./ComposeTempInfos/ComposeTempInfo"):
            if restored_level(node.attrib):
                node.set("NeedMinLevel", "30")
    if unlimited_guild_shop:
        for node in root.findall("./ShopTempInfos/*"):
            if node.get("ShopType") == "2":
                node.set("VIP0Count", "-1")
    if marriage_ring_display:
        _restore_unupgraded_marriage_ring(root)
    ElementTree.indent(root, space="  ")
    return zlib.compress(ElementTree.tostring(root, encoding="utf-8", xml_declaration=True), 9)
