"""Read-only audit of implemented map dependencies, not all historical templates."""
import argparse
import asyncio
from collections import defaultdict, Counter
import json
from pathlib import Path
import zlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine
from wartune_server.config import Settings
from wartune_server.content import tutorial, pet_island
from wartune_server.game import maze
from wartune_server.persistence.schema import campaign_contents, world_mines, world_monster_counts, game_settings
from wartune_server.templates.repository import GameTemplates
from build_asset_manifest import CDN, safe, Inventory

MAP_ASSET_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".swf", ".bswf", ".atf", ".webp"}


def map_asset_path(value):
    if not isinstance(value, str):
        return None
    path = value.replace("\\", "/").lstrip("/")
    if not safe(path) or "/" not in path or Path(path).suffix.lower() not in MAP_ASSET_EXTENSIONS:
        return None
    return path
import xml.etree.ElementTree as ET
from gera_masmorras import _amf3


async def used_maps(settings):
    used = defaultdict(set)
    def add(mid, source):
        used[int(mid)].add(source)
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.connect() as conn:
            for row in await conn.execute(select(campaign_contents)):
                content = json.loads(row.data)
                for mid in content.get("maps", {}):
                    add(mid, f"campaign:{row.campaign_id}")
            for table in (world_mines, world_monster_counts):
                for mid in (await conn.execute(select(table.c.map_id).distinct())).scalars():
                    add(mid, table.name)
            cfg = {r.key: json.loads(r.value) for r in await conn.execute(select(game_settings))}
    finally:
        await engine.dispose()
    for source, content in (("tutorial", tutorial()), ("pet island", pet_island())):
        for mid in content.get("maps", {}):
            add(mid, source)
    for kind in maze.KINDS:
        for floor in range(1, int(maze.settings(cfg, kind)["floors"]) + 1):
            add(kind.first_map + floor, kind.key)
    # These scenes also have dedicated handlers outside campaign_contents.
    for mid in (1, 2, 3, 4, 5, 100):
        add(mid, "outer_city.map_allowed / BASE_MAP")
    add(3001, "vehicles.CAMPAIGN")
    add(4501, "guildwar.WAR_MAP")
    return used


def floor_urls(value):
    # Follow actual URL fields, not arbitrary strings or inferred tile rectangles.
    seen = set()
    def walk(node):
        if not isinstance(node, (dict, list)) or id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, dict):
            url = node.get("url")
            if (path := map_asset_path(url)) is not None:
                yield path
            children = node.values()
        else:
            children = node
        for child in children:
            yield from walk(child)
    yield from walk(value)


def audit(used, templates, cdn):
    assets = {}
    problems = []
    files = defaultdict(set)
    def add(path, sources):
        path = path.replace("\\", "/").lstrip("/")
        if not safe(path):
            problems.append(f"Unsupported asset URL: {path}")
            return
        row = assets.setdefault(path, dict(path=path, candidate=False, sources=set(),
                                           present=(cdn / path).is_file()))
        row["sources"].update(sources)
    for mid, sources in sorted(used.items()):
        lookup = 100 if mid >= 100000 and "world_mines" in sources else mid
        row = templates.get("MapInfos", lookup, key="Id")
        if row is None:
            problems.append(f"Missing MapInfos row: {mid} ({', '.join(sorted(sources))})")
            continue
        fid = int(row.get("MapFileId") or 0)
        if fid <= 0:
            problems.append(f"Map {mid} has no positive MapFileId")
            continue
        evidence = {f"map:{mid} ({row.get('MapName', '')})", *sources}
        files[fid].update(evidence)
        # BgLayer / BgModel: Atoll uses a runtime 300px background tile grid,
        # independently of the AMF3 scenery URLs in the .maps descriptor.
        if 20001 <= mid <= 20004:
            width, height = int(row.get("Width") or 0), int(row.get("Height") or 0)
            cols, rows = (width + 299) // 300, (height + 299) // 300
            if width <= 0 or height <= 0 or cols * rows > 100000:
                problems.append(f"Invalid background tile dimensions for map {mid}: {width}x{height}")
            else:
                for x in range(cols):
                    for y in range(rows):
                        add(f"mapmaterial/land/{fid}/tile_{x}_{y}.jpg", evidence)
            add(f"images/mapName/{fid}.png", evidence)
        bg = int(row.get("BattleGround") or 0)
        if bg > 0:
            add(f"sceneIma/{bg}/map{bg}.swf", evidence)
    for fid, sources in sorted(files.items()):
        for ext in ("maps", "titles"):
            add(f"maps/{fid}/{fid}.{ext}", sources)
        path = cdn / f"maps/{fid}/{fid}.maps"
        if not path.is_file():
            problems.append(f"Cannot enumerate scenery until {path.name} is recovered")
            continue
        try:
            raw = path.read_bytes()
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                pass
            objects = _amf3(raw, reset_refs=True)
            if not objects or not isinstance(objects[0], dict):
                raise ValueError("Missing floor object")
            floor = objects[0]
            if fid in (10001, 10002) and "row" in floor and "column" in floor:
                rows, cols = int(floor["row"]), int(floor["column"])
                if rows < 0 or cols < 0 or (rows+1)*(cols+1) > 100000:
                    raise ValueError("Invalid tile dimensions")
                for x in range(rows+1):
                    for y in range(cols+1):
                        add(f"mapmaterial/land/{fid}/tile_{x}_{y}.jpg", sources)
            else:
                for url in floor_urls(floor):
                    if url == "mapmaterial/floor/grassland/a00.jpg":
                        url = "mapmaterial/floor/greeland/greenland_floor/at01.jpg"
                    add(url, sources)
            # Movie/top objects contain explicit URL fields too. No ID guesses.
            for obj in objects[1:3]:
                for url in floor_urls(obj):
                    add(url, sources)
        except (OSError, ValueError, TypeError, IndexError, KeyError, RecursionError) as exc:
            problems.append(f"Unable to decode {path.name}: {exc}")
    for row in assets.values():
        row["sources"] = sorted(row["sources"])
    return sorted(assets.values(), key=lambda r: r["path"]), problems, len(files)


def catalog_assets(templates, cdn):
    """Explicit loader paths from the active server catalog; no arbitrary ID ranges."""
    inv = Inventory()
    def add(path, source):
        inv.add(path, source)
    def token(value):
        return isinstance(value, str) and value.startswith("/") and safe(value[1:])
    for category in ("ItemTempInfos", "MountTempInfos", "PetTempInfos", "PawnTempInfos", "SkillTempInfos"):
        for row in templates.rows(category):
            source = f"{category}:{row.get('TemplateId', row.get('Id', row.get('SonType', '?')))}"
            if category == "ItemTempInfos":
                # Reuse typed equipment and icon rules, excluding speculative variants.
                inv.table(ET.Element("ItemTempInfo", dict(row)), source)
            elif category == "MountTempInfos":
                v = row.get("AvatarPath", "")
                if token(v):
                    add(f"swf/avatar{v}/2.bswf", source)
                    add(f"equip_show{v}/2.swf", source)
            elif category == "PetTempInfos":
                v = row.get("PetAvatar", "")
                if token(v):
                    for suffix in ("", "_follow"):
                        add(f"equip{v}{suffix}/2.swf", source)
                        add(f"equip_show{v}{suffix}/2.swf", source)
            elif category == "PawnTempInfos":
                v = row.get("Swf", "")
                if v and safe(v) and "/" not in v:
                    add(f"swf/{v}/{v}.swf", source)
            elif category == "SkillTempInfos":
                n = row.get("SonType", "")
                if n.isdigit() and int(n) > 1 and row.get("UseWay") == "1":
                    add(f"skillname/{n}.png", source)
    for name in ("00", "10", "11"):
        add(f"swf/avatar/marriage/{name}.bswf", "PathManager.getMarryCarPathByJob")
    return [dict(path=p, candidate=False, sources=sorted(r["sources"]), present=(cdn / p).is_file())
            for p, r in sorted(inv.entries.items()) if not r["candidate"]]


def merge_assets(*groups):
    merged = {}
    for group in groups:
        for row in group:
            old = merged.setdefault(row["path"], dict(row))
            old["sources"] = sorted(set(old["sources"]) | set(row["sources"]))
    return sorted(merged.values(), key=lambda r: r["path"])


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cdn", type=Path, default=CDN)
    p.add_argument("--output", type=Path, default=Path("map_asset_manifest.json"))
    p.add_argument("--templates", type=Path)
    p.add_argument("--database-url")
    p.add_argument("--include-catalog", action="store_true", help="Also audit explicit active catalog asset paths")
    p.add_argument("--map", type=int, action="append", help="Audit only these implemented map IDs; repeat as needed")
    p.add_argument("--atoll", action="store_true", help="Audit all implemented Sylph Atoll floors")
    args = p.parse_args()
    if not args.cdn.is_dir():
        p.error("CDN directory does not exist")
    settings = Settings()
    if args.database_url:
        settings.database_url = args.database_url
    templates = await GameTemplates.load(args.templates or settings.templates_file)
    used = await used_maps(settings)
    if args.map or args.atoll:
        requested = set(args.map or [])
        if args.atoll:
            requested.update(int(mid) for mid in pet_island()["maps"])
        unknown = requested - used.keys()
        if unknown:
            p.error(f"Map IDs not implemented: {sorted(unknown)}")
        used = {mid: used[mid] for mid in sorted(requested)}
    assets, problems, unique = audit(used, templates, args.cdn)
    if args.include_catalog:
        assets = merge_assets(assets, catalog_assets(templates, args.cdn))
    args.output.write_text(json.dumps(dict(schema=1, assets=assets, problems=problems), indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Implemented map IDs: {len(used)}; distinct MapFileIds: {unique}")
    print("Assets:", dict(Counter("present" if r["present"] else "missing" for r in assets)))
    for r in assets:
        if not r["present"]:
            print("MISSING:", r["path"], "|", "; ".join(r["sources"][:5]),
                  f"(+{len(r['sources'])-5} more)" if len(r["sources"]) > 5 else "")
    for problem in problems:
        print("NOTE:", problem)
    print("Manifest:", args.output)


if __name__ == "__main__":
    asyncio.run(main())
