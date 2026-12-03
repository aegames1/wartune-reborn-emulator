"""Templates estáticos do jogo (``tempinfos.xml``): heróis, itens, prédios, mapas...

É o mesmo arquivo que o cliente baixa de ``TEMPLATE_PATH``, então servidor e
cliente sempre concordam: ``wartune-server templates update`` baixa a versão da CDN
para o arquivo local. O arquivo oficial vem comprimido em zlib; aceitamos
também o XML puro. Somente leitura depois de carregado: pode ser compartilhado
entre corrotinas sem trava.
"""

from __future__ import annotations

import asyncio
import os
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from xml.etree import ElementTree

import aiohttp

Row = Mapping[str, str]


@dataclass(frozen=True, slots=True)
class HeroTemplate:
    template_id: int
    name: str
    job: int
    sex: int
    power: int
    agility: int
    intellect: int
    captain: int
    physique: int
    live: int
    force_hit: int
    parry: int
    skill_script: str

    @classmethod
    def from_row(cls, row: Row) -> HeroTemplate:
        return cls(
            template_id=int(row["TemplateId"]),
            name=row.get("TemplateName", ""),
            job=int(row["Job"]),
            sex=int(row["Sexs"]),
            power=int(row["Power"]),
            agility=int(row["Agility"]),
            intellect=int(row["Intellect"]),
            captain=int(row["Captain"]),
            physique=int(row["Physique"]),
            live=int(row["Live"]),
            force_hit=int(row["ForceHit"]),
            parry=int(row["Parry"]),
            skill_script=row.get("SkillScript", ""),
        )


class GameTemplates:
    def __init__(self, categories: dict[str, list[Row]], nested: dict[str, list[Row]] | None = None) -> None:
        """``nested``: as linhas do nível a mais (só o ``TollgateReward``: ``ScoreRewards``, ``BossRewards``...),
        pelo nome do grupo; ``rows``/``get``/``find`` acham também por esse nome."""
        self._categories = categories
        self._nested = nested or {}
        self._index: dict[tuple[str, str], dict[str, Row]] = {}
        self._heroes = {
            t.template_id: t for t in (HeroTemplate.from_row(r) for r in categories.get("GameHeroTemp", []))
        }

    @classmethod
    def parse(cls, data: bytes) -> GameTemplates:
        if data[:1] == b"\x78":  # cabeçalho zlib
            data = zlib.decompress(data)
        root = ElementTree.fromstring(data)
        categories: dict[str, list[Row]] = {}
        nested: dict[str, list[Row]] = {}
        for category in root:
            categories[category.tag] = [MappingProxyType(dict(item.attrib)) for item in category]
            for group in category:
                if len(group):
                    nested[group.tag] = [MappingProxyType(dict(row.attrib)) for row in group]
        return cls(categories, nested)

    @classmethod
    async def load(cls, path: Path) -> GameTemplates:
        data = await asyncio.to_thread(path.read_bytes)
        return await asyncio.to_thread(cls.parse, data)

    @classmethod
    async def download(cls, url: str, path: Path) -> GameTemplates:
        """Baixa da CDN e troca o arquivo local; um arquivo que não abre não substitui o atual."""
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as http,
            http.get(url) as resp,
        ):
            resp.raise_for_status()
            data = await resp.read()
        templates = await asyncio.to_thread(cls.parse, data)
        await asyncio.to_thread(_replace, path, data)
        return templates

    def with_historical_titles(self) -> GameTemplates:
        """Apply the server/client shared achievement title overlay to a copy."""
        from .title_bonuses import restored_rows, restored_skill_names

        if not self.rows("AppellInfos") or not self.rows("SkillPropertyTempInfos"):
            return self
        titles, props = restored_rows(self.rows("AppellInfos"), self.rows("SkillPropertyTempInfos"))
        categories = dict(self._categories)
        categories["AppellInfos"] = [MappingProxyType(row) for row in titles]
        categories["SkillPropertyTempInfos"] = [MappingProxyType(row) for row in props]
        skills = restored_skill_names(titles, self.rows("SkillTempInfos"))
        categories["SkillTempInfos"] = [MappingProxyType(row) for row in skills]
        return GameTemplates(categories, self._nested)

    def with_restored_compose(self) -> GameTemplates:
        """Restore the historical Fashion Core unlock without changing other recipes."""
        from .compose_balance import restored_level

        rows = self.rows("ComposeTempInfos")
        if not any(restored_level(row) for row in rows):
            return self
        categories = dict(self._categories)
        categories["ComposeTempInfos"] = [
            MappingProxyType(dict(row, NeedMinLevel="30")) if restored_level(row) else row
            for row in rows
        ]
        return GameTemplates(categories, self._nested)

    def fork(self) -> GameTemplates:
        """Independent lists and indexes over the same read-only template rows."""
        return GameTemplates(
            {name: list(rows) for name, rows in self._categories.items()},
            {name: list(rows) for name, rows in self._nested.items()},
        )

    @property
    def categories(self) -> list[str]:
        return sorted(self._categories)

    def rows(self, category: str) -> list[Row]:
        return self._categories.get(category) or self._nested.get(category, [])

    def find(self, category: str, **attrs: object) -> Iterator[Row]:
        wanted = {k: str(v) for k, v in attrs.items()}
        for row in self.rows(category):
            if all(row.get(k) == v for k, v in wanted.items()):
                yield row

    def get(self, category: str, template_id: int | str, key: str = "TemplateId") -> Row | None:
        """Busca indexada pela chave (a primeira linha vence se houver repetição)."""
        index = self._index.get((category, key))
        if index is None:
            index = {}
            for row in self.rows(category):
                index.setdefault(row.get(key, ""), row)
            self._index[(category, key)] = index
        return index.get(str(template_id))

    def hero(self, template_id: int) -> HeroTemplate:
        try:
            return self._heroes[template_id]
        except KeyError:
            raise KeyError(f"template de herói {template_id} não existe") from None


def _replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
