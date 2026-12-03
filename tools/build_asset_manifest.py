"""Reconstruct CDN asset paths from the sibling wartune_client checkout.

Run offline first. Paths inferred from incomplete metadata are marked candidate.
The output is a reproducible JSON inventory, not a claim of CDN completeness.
"""
import argparse
from collections import defaultdict, Counter
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zlib

CDN = Path("F:/xampp/htdocs/wartune-reborn/cdn")
CLIENT = Path(__file__).resolve().parents[2] / "wartune_client"
EXT = r"(?:bswf|swf|png|jpe?g|gif|webp|atf|mp3|ogg|wav|xml|maps|titles|rd|path|txt|sq)"
ROOT = r"(?:swf|equip|equip_show|icon|images|maps|mapmaterial|sceneIma|skillEffect|ui|vehicle|show_pawn|fish|timestory|dragonic|skillname)"
PATH = re.compile(r"(?<![\w/])/?(" + ROOT + r"/[A-Za-z0-9_./-]+\." + EXT + r")\b", re.I)
SAFE = re.compile(r"[A-Za-z0-9_./-]+")
TOKEN = re.compile(r"[A-Za-z0-9_/-]+")


def safe(path):
    return bool(SAFE.fullmatch(path)) and all(
        p not in ("", ".", "..") and not p.endswith(".")
        for p in path.split("/")
    )


class Inventory:
    def __init__(self):
        self.entries = {}

    def add(self, path, source, candidate=False):
        path = path.lstrip("/")
        if not safe(path):
            return
        entry = self.entries.setdefault(path, {"path": path, "candidate": True, "sources": set()})
        entry["candidate"] &= candidate
        entry["sources"].add(source)

    def literals(self, text, source):
        for match in PATH.finditer(text):
            self.add(match[1], source)

    def table(self, node, source):
        a = node.attrib
        tag = node.tag
        def add(path, candidate=False):
            self.add(path, source + ":" + tag, candidate)
        def number(key):
            v = a.get(key, "")
            return v if v.isdigit() and int(v) > 0 else None
        def token(key):
            v = a.get(key, "")
            return v if TOKEN.fullmatch(v) else None
        for key in ("Icon", "Icons"):
            v = a.get(key, "")
            if re.fullmatch(r"/[A-Za-z0-9_./-]+\.(?:png|jpg|jpeg|swf)", v, re.I):
                add("icon" + v, tag != "ItemTempInfo")
        if tag == "MountTempInfo":
            v = token("AvatarPath")
            if v and v.startswith("/"):
                add("swf/avatar" + v + "/2.bswf")
                add("equip_show" + v + "/2.swf", True)
                add("equip_show" + v + "/2.png", True)
        if tag == "PetTempInfo":
            v = token("PetAvatar")
            if v and v.startswith("/"):
                for suffix in ("", "_follow"):
                    add("swf/avatar" + v + suffix + "/2.bswf", True)
                    for root in ("equip", "equip_show"):
                        add(root + v + suffix + "/2.swf", True)
        if tag == "ItemTempInfo":
            v = token("Avata")
            # GoodsType.EQUIP and GoodsSonType visual slots only.
            # Sexs: 0=female, 1=male, 2=either. Job: 1..3 or 0=all.
            slot = a.get("SonType")
            if a.get("MasterType") == "1" and v and v.startswith("/") and slot in ("101", "103", "104", "109", "110", "111", "112"):
                sexes = (0, 1) if a.get("Sexs") == "2" else tuple(s for s in (0, 1) if str(s) == a.get("Sexs"))
                jobs = set(a.get("Job", "").split(","))
                classes = [j for j in (1, 2, 3) if "0" in jobs or str(j) in jobs]
                fashion = slot in ("109", "110", "111", "112")
                if classes:
                    for sex in sexes:
                        names = [f"{j}_{sex}" for j in classes] if fashion else [str(sex)]
                        for name in names:
                            # HeroLoadDataFactory and ShowAvatar.
                            add(f"equip{v}/{name}.swf")
                            if slot in ("103", "110"):
                                add(f"equip_show{v}/front/{name}.swf")
                                add(f"equip_show{v}/back/{sex}.swf", fashion)
                                for suffix in ("up", "down"):
                                    add(f"swf/avatar{v}{suffix}/{name}.bswf", fashion)
                            else:
                                add(f"equip_show{v}/{name}.swf")
                                add(f"swf/avatar{v}/{name}.bswf", fashion)
                        if slot == "104":
                            add(f"equip{v}_cloak/{sex}.swf", True)
                            add(f"swf/avatar{v}_cloak/{sex}.bswf", True)
                            for side in ("front", "back"):
                                add(f"equip_show{v}_cloak/{side}/{sex}.swf", True)
        if tag == "SkillTempInfo":
            n = number("SonType")
            if n and n != "1" and a.get("UseWay") == "1":
                add(f"skillname/{n}.png", True)
        if tag == "PawnTempInfo":
            v = token("Swf")
            if v and "/" not in v:
                add(f"swf/{v}/{v}.swf")
            n = number("TemplateId")
            if n:
                add(f"show_pawn/{n}.swf", True)
        if tag == "MapInfo":
            n = number("MapFileId")
            if n:
                for ext in ("maps", "titles", "rd", "path"):
                    add(f"maps/{n}/{n}.{ext}", True)
            n = number("BattleGround")
            if n:
                add(f"sceneIma/{n}/map{n}.swf")
            n = number("Id")
            if n:
                add(f"images/mapName/{n}.png", True)
        if tag == "MapPhysicsTempInfo":
            n = number("SonType")
            if n:
                add(f"mapmaterial/build/{n}.swf", True)
        if tag == "CampaignInfo":
            n = number("CampaignId")
            if n:
                for name in ("name.png", "icon.jpg", "small.png", "center.jpg", "big.jpg", "open.png", "over.png"):
                    add(f"images/InstanceImg/{n}/{name}", True)
        for v in a.values():
            self.literals(v, source + ":" + tag)

    def scan(self, file, source, language):
        raw = file.read_bytes()
        # Wartune ships some XML indexes as zlib streams, regardless of suffix.
        if file.name.lower() in ("avata.xml", "resource.xml", "resouececheck.sq"):
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                pass
        # Binary checksum indexes are reported rather than silently treated as text.
        if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            print(f"Unparsed binary index: {file}")
            return
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", errors="replace")
        self.literals(text, source)
        if file.suffix.lower() == ".as":
            for name in re.findall(r'getUISourcePath\(\s*"([A-Za-z0-9_-]+)"\s*\)', text):
                self.add(f"ui/{language}/swf/{name}.swf", source)
            for name in re.findall(r'getProjectSourcePath\(\s*"([A-Za-z0-9_.-]+)"\s*\)', text):
                self.add(name, source)
        if file.suffix.lower() in (".xml", ".sq"):
            try:
                for node in ET.fromstring(text).iter():
                    self.table(node, source)
                    if file.name.lower() == "resouececheck.sq" and node.tag == "Item":
                        path = node.get("name", "").replace("\\", "/")
                        digest = node.get("md5", "")
                        if safe(path) and re.fullmatch(r"[0-9a-fA-F]{32}", digest):
                            self.add(path, source)
                            self.entries[path].setdefault("original_md5", digest.lower())
                    elif file.name.lower() == "avata.xml" and node.tag == "Avata":
                        v = node.get("AvataSource", "")
                        if TOKEN.fullmatch(v) and v.startswith("/"):
                            # This index is a preload hint, not a job/sex mapping.
                            # Item templates supply the actual variants.
                            pass
            except ET.ParseError as exc:
                print(f"XML parse failed: {file}: {exc}")


def build(client, cdn, indexes, language):
    inv = Inventory()
    for folder, pattern in (("decomp", "*.as"), ("tables", "*.xml")):
        for file in sorted((client / folder).rglob(pattern)):
            inv.scan(file, file.relative_to(client).as_posix(), language)
    # Scan indexes supplied explicitly or already present in the local mirror.
    for name in ("avata.xml", "resource.xml", "resouececheck.sq", "version.xml"):
        indexes.extend(p for p in cdn.rglob(name) if p.is_file())
    for file in sorted(set(indexes)):
        inv.scan(file, "index:" + str(file), language)
    # Existing files are included, but are never used to infer arbitrary ID ranges.
    for file in cdn.rglob("*"):
        if file.is_file():
            p = file.relative_to(cdn).as_posix()
            if re.search(r"\." + EXT + r"$", p, re.I):
                inv.add(p, "local mirror")
    # Fill gaps within observed tile bounds; do not guess bounds for unseen maps.
    tiles = defaultdict(set)
    for path in inv.entries:
        match = re.fullmatch(r"mapmaterial/land/(\d+)/tile_(\d+)_(\d+)\.jpg", path, re.I)
        if match:
            map_id, x, y = match.groups()
            tiles[map_id].add((int(x), int(y)))
    for map_id, coords in tiles.items():
        xmax, ymax = max(x for x, y in coords), max(y for x, y in coords)
        if (xmax + 1) * (ymax + 1) > 100000:
            print(f"Skipping unusually large tile bounds: {map_id}")
            continue
        for x in range(min(x for x, y in coords), xmax + 1):
            for y in range(min(y for x, y in coords), ymax + 1):
                inv.add(f"mapmaterial/land/{map_id}/tile_{x}_{y}.jpg", "observed tile bounds", True)
    entries = []
    for p, item in sorted(inv.entries.items()):
        item["sources"] = sorted(item["sources"])
        item["present"] = (cdn / p).is_file()
        entries.append(item)
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", type=Path, default=CLIENT)
    parser.add_argument("--cdn", type=Path, default=CDN)
    parser.add_argument("--index", type=Path, action="append", default=[])
    parser.add_argument("--language", default="zh_cn")
    parser.add_argument("--output", type=Path, default=Path("asset_manifest.json"))
    args = parser.parse_args()
    if not (args.client / "tables").is_dir() or not (args.client / "decomp").is_dir():
        parser.error("Client checkout must contain tables/ and decomp/")
    if not args.cdn.is_dir():
        parser.error("CDN directory does not exist")
    entries = build(args.client, args.cdn, args.index, args.language)
    args.output.write_text(json.dumps({"schema": 1, "assets": entries}, indent=2) + "\n", encoding="utf-8")
    print(f"Manifest: {args.output} ({len(entries)} paths)")
    for key, count in sorted(Counter(("present" if e["present"] else "missing", "candidate" if e["candidate"] else "referenced") for e in entries).items()):
        print(f"{' / '.join(key)}: {count}")


if __name__ == "__main__":
    main()
