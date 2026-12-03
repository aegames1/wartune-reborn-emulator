"""Templates no banco: importar e exportar dá a mesma árvore, e o ``GameTemplates`` do banco é o do arquivo."""

import zlib
from xml.etree import ElementTree

import pytest
from sqlalchemy import func, select

from tests.test_templates import REAL_FILE, XML
from wartune_server.app import _templates
from wartune_server.config import Settings
from wartune_server.persistence.database import Database
from wartune_server.persistence.schema import template_imports, template_nodes
from wartune_server.templates import store
from wartune_server.templates.repository import GameTemplates

NESTED = b"""<root>
  <Empty/>
  <Groups><Group Kind="A"><Reward Id="1" Count="2"/><Reward Id="2"/></Group></Groups>
  <Items><ItemTempInfo TemplateId="10" Name="Espada &amp; &lt;escudo&gt;"/><ItemTempInfo TemplateId="11"/></Items>
</root>"""


def _tree(e: ElementTree.Element) -> tuple[object, ...]:
    return (e.tag, dict(e.attrib), [_tree(c) for c in e])


async def _round_trip(database: Database, data: bytes) -> None:
    await store.import_xml(database.engine, data, "teste")
    raw = zlib.decompress(data) if data[:1] == b"\x78" else data
    exported = await store.export_xml(database.engine)
    assert _tree(ElementTree.fromstring(zlib.decompress(exported))) == _tree(ElementTree.fromstring(raw))
    loaded, parsed = await store.load(database.engine), GameTemplates.parse(data)
    assert loaded.categories == parsed.categories
    assert all(list(loaded.rows(c)) == list(parsed.rows(c)) for c in parsed.categories)


async def test_volta_igual_com_aninhado_vazio_e_escape(database: Database) -> None:
    await _round_trip(database, NESTED)
    await _round_trip(database, XML)  # o segundo import troca o conjunto inteiro
    async with database.engine.connect() as conn:
        assert await conn.scalar(select(func.count()).select_from(template_imports)) == 2
        # só o segundo arquivo: GameHeroTemp (1 linha) e MapInfos (2 linhas) = 2 categorias + 3 linhas
        assert await conn.scalar(select(func.count()).select_from(template_nodes)) == 5


async def test_row_key_liga_a_linha_pelo_id(database: Database) -> None:
    assert not await store.has_templates(database.engine)
    await store.import_xml(database.engine, NESTED, "teste")
    assert await store.has_templates(database.engine)
    async with database.engine.connect() as conn:
        rows = (
            await conn.execute(select(template_nodes.c.tag, template_nodes.c.key_name, template_nodes.c.row_key))
        ).all()
    assert ("Items", "TemplateId", None) in rows and ("ItemTempInfo", None, "10") in rows
    assert ("Group", None, "A") in rows
    assert ("Reward", None, None) in rows  # o nível aninhado (TollgateReward) fica sem chave


def test_texto_dentro_do_elemento_e_recusado() -> None:
    with pytest.raises(ValueError):
        store._nodes(ElementTree.fromstring(b"<root><A><B>texto</B></A></root>"))


@pytest.mark.skipif(not REAL_FILE.exists(), reason="precisa de data/templates/tempinfos.xml")
async def test_volta_igual_com_o_tempinfos_real(database: Database) -> None:
    await _round_trip(database, REAL_FILE.read_bytes())
    async with database.engine.connect() as conn:
        item = await conn.scalar(select(template_nodes.c.attrs).where(template_nodes.c.row_key == "2100001"))
    assert item is not None and '"TemplateId":"2100001"' in item  # o Worg Tooth da 1001, achado pelo id


async def test_servidor_le_do_banco_quando_importado_e_do_arquivo_senao(database: Database, tmp_path) -> None:  # type: ignore[no-untyped-def]
    arquivo = tmp_path / "tempinfos.xml"
    arquivo.write_bytes(XML)
    settings = Settings(templates_file=arquivo, _env_file=None)  # type: ignore[call-arg]
    assert (await _templates(database, settings)).categories == ["GameHeroTemp", "MapInfos"]  # banco vazio: arquivo
    await store.import_xml(database.engine, NESTED, "teste")
    assert (await _templates(database, settings)).categories == ["Empty", "Groups", "Items"]  # importado: banco



async def test_client_export_corrects_revival_labels_only(database: Database) -> None:
    original = ElementTree.Element("root")
    conditions = ElementTree.SubElement(original, "QuestCondictionInfos")
    for item, campaign in ((2100019, 1202), (2100020, 1203), (2100021, 1204), (2100021, 9999)):
        ElementTree.SubElement(
            conditions, "QuestConditionInfo",
            TemplateId="680", CondictionType="28", CondictionTitle="Collect Undead Hearts",
            Para1=str(item), Para2="1", Para3=str(campaign), Para4="0",
        )
    ElementTree.SubElement(
        conditions, "QuestConditionInfo",
        TemplateId="681", CondictionType="28", CondictionTitle="Collect Undead Hearts",
        Para1="2100019", Para2="1", Para3="1202", Para4="0",
    )
    await store.import_xml(database.engine, ElementTree.tostring(original), "test")
    exported = await store.export_xml(database.engine, quest_labels=True)
    corrected = ElementTree.fromstring(zlib.decompress(exported))
    expected = [
        "Collect Umbral Soul", "Collect Perene Heart", "Collect Tranquil Tear",
        "Collect Undead Hearts", "Collect Undead Hearts",
    ]
    for before, after, label in zip(conditions, corrected[0], expected, strict=True):
        assert after.attrib == dict(before.attrib, CondictionTitle=label)
    raw = await store.export_xml(database.engine)
    assert _tree(ElementTree.fromstring(zlib.decompress(raw))) == _tree(original)
    # Reapplying the presentation-only overlay is harmless.
    store._restore_quest_labels(corrected)
    assert [row.get("CondictionTitle") for row in corrected[0]] == expected


async def test_fashion_core_compose_overlay_matches_client_export(database: Database) -> None:
    data = b'<root><ComposeTempInfos><ComposeTempInfo Id="219" Types="2" Material1="2120043" NewMaterial="208020" NeedMinLevel="46"/><ComposeTempInfo Id="220" NeedMinLevel="40"/></ComposeTempInfos></root>'
    await store.import_xml(database.engine, data, "test")
    raw = await store.load(database.engine)
    restored = raw.with_restored_compose()
    assert raw.get("ComposeTempInfos", 219, key="Id")["NeedMinLevel"] == "46"
    assert restored.get("ComposeTempInfos", 219, key="Id")["NeedMinLevel"] == "30"
    assert restored.get("ComposeTempInfos", 220, key="Id")["NeedMinLevel"] == "40"
    exported = GameTemplates.parse(await store.export_xml(database.engine, restored_compose=True))
    assert exported.rows("ComposeTempInfos") == restored.rows("ComposeTempInfos")


async def test_client_export_removes_only_guild_shop_daily_limits(database: Database) -> None:
    root = ElementTree.Element("root")
    shops = ElementTree.SubElement(root, "ShopTempInfos")
    for ident, kind, limit in (("665", "2", "5"), ("666", "2", "1"), ("667", "2", "-1"), ("668", "4", "5")):
        ElementTree.SubElement(
            shops, "ShopTempInfo", Id=ident, ShopType=kind, VIP0Count=limit,
            ConsortiaOffer="100", NeedConsortiaLevels="3", NeedGrades="40",
        )
    await store.import_xml(database.engine, ElementTree.tostring(root), "test")
    exported = GameTemplates.parse(await store.export_xml(database.engine, unlimited_guild_shop=True))
    for before, after in zip(shops, exported.rows("ShopTempInfos"), strict=True):
        expected = dict(before.attrib)
        if expected["ShopType"] == "2":
            expected["VIP0Count"] = "-1"
        assert after == expected
    raw = await store.export_xml(database.engine)
    assert _tree(ElementTree.fromstring(zlib.decompress(raw))) == _tree(root)


async def test_client_export_displays_unupgraded_marriage_ring(database: Database) -> None:
    original = ElementTree.fromstring(
        '<root><UpGradeTempInfos>'
        '<UpGradeTempInfo Id="36001" Types="36" TemplateId="0" TemplateName="9991" Grades="1" Data="5000" ActiveObject="8801"/>'
        '</UpGradeTempInfos><SkillPropertyTempInfos>'
        '<SkillPropertyTempInfo TemplateId="8801" AddType="true" Power="10" Agility="10" Intellect="10" Physique="10"/>'
        '</SkillPropertyTempInfos></root>'
    )
    await store.import_xml(database.engine, ElementTree.tostring(original), "test")
    raw = await store.export_xml(database.engine)
    assert _tree(ElementTree.fromstring(zlib.decompress(raw))) == _tree(original)
    exported = await store.export_xml(database.engine, marriage_ring_display=True)
    client = ElementTree.fromstring(zlib.decompress(exported))
    zero = client.find("./UpGradeTempInfos/UpGradeTempInfo[@Grades='0']")
    assert zero is not None
    assert zero.get("TemplateName") == ""
    assert int(zero.get("TemplateId", "")) < 0
    prop = client.find("./SkillPropertyTempInfos/SkillPropertyTempInfo[@TemplateId='8800']")
    assert prop is not None and zero.get("ActiveObject") == "8800"
    assert all(prop.get(k) == "0" for k in ("Power", "Agility", "Intellect", "Physique"))
    assert client[0][0].attrib == original[0][0].attrib
    assert client[1][0].attrib == original[1][0].attrib
    before = _tree(client)
    store._restore_unupgraded_marriage_ring(client)
    assert _tree(client) == before
    assert _tree(ElementTree.fromstring(zlib.decompress(await store.export_xml(database.engine)))) == _tree(original)
