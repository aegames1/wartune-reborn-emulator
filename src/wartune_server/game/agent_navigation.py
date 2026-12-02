"""Collision-aware navigation for simulated map participants."""
from __future__ import annotations

import contextlib
import os
import re
import struct
import zlib
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Any

def _amf3(data: bytes) -> list[Any]:
    """Leitor AMF3 mínimo (o que os .titles usam: objetos, arrays, strings, números)."""
    pos, strs, objs, traits = 0, [], [], []

    def u29() -> int:
        nonlocal pos
        v = 0
        for n in range(4):
            c = data[pos]
            pos += 1
            if n == 3:
                return (v << 8) | c
            v = (v << 7) | (c & 0x7F)
            if not c & 0x80:
                return v
        return v

    def string() -> str:
        nonlocal pos
        r = u29()
        if not r & 1:
            return strs[r >> 1]
        s = data[pos : pos + (r >> 1)].decode("utf-8", "replace")
        pos += r >> 1
        if s:
            strs.append(s)
        return s

    def val() -> Any:
        nonlocal pos
        t = data[pos]
        pos += 1
        if t in (0, 1, 2, 3):
            return None if t < 2 else t == 3
        if t == 4:
            v = u29()
            return v - (1 << 29) if v & (1 << 28) else v
        if t == 5:
            pos += 8
            return struct.unpack(">d", data[pos - 8 : pos])[0]
        if t == 6:
            return string()
        if t == 9:
            r = u29()
            if not r & 1:
                return objs[r >> 1]
            d: dict[str, Any] = {}
            objs.append(d)
            while k := string():
                d[k] = val()
            d.update(enumerate(val() for _ in range(r >> 1)))
            return d
        if t == 10:
            r = u29()
            if not r & 1:
                return objs[r >> 1]
            if r & 2:
                dyn, _ = bool(r & 8), string()
                traits.append((dyn, [string() for _ in range(r >> 4)]))
            dyn, keys = traits[r >> 2] if not r & 2 else traits[-1]
            d = {}
            objs.append(d)
            for k in keys:
                d[k] = val()
            while dyn and (k := string()):
                d[k] = val()
            return d
        raise ValueError(f"AMF3 tipo {t} em {pos}")

    out = []
    while pos < len(data):
        out.append(val())
    return out



@lru_cache(maxsize=128)
def collision(map_file: int, directory: str) -> frozenset[tuple[int, int]]:
    try:
        raw = (Path(directory) / str(map_file) / f"{map_file}.titles").read_bytes()
        with contextlib.suppress(zlib.error):
            raw = zlib.decompress(raw)
        return frozenset(tuple(map(int, k.split("_"))) for k, v in _amf3(raw)[0].items()
                         if v and isinstance(k, str) and re.fullmatch(r"\d+_\d+", k))
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError, struct.error):
        return frozenset()


def map_tiles(map_file: int) -> frozenset[tuple[int, int]]:
    directory = os.environ.get("WARTUNE_MAPS_DIR")
    if not directory:
        # Read the same .env used by the server, without requiring an exported shell variable.
        from dotenv import dotenv_values
        directory = dotenv_values(".env").get("WARTUNE_MAPS_DIR")
    return collision(map_file, directory) if directory else frozenset()


def paths(tiles: frozenset[tuple[int, int]], start: tuple[int, int]) -> dict:
    """Breadth-first search; diagonal moves cannot cut through blocked corners."""
    if start not in tiles:
        return {}
    prev = {start: None}
    queue = deque([start])
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
            p = x + dx, y + dy
            if p not in tiles or p in prev:
                continue
            if dx and dy and ((x + dx, y) not in tiles or (x, y + dy) not in tiles):
                continue
            prev[p] = (x, y)
            queue.append(p)
    return prev


def route(prev: dict, target: tuple[int, int], radius: int = 0) -> list[tuple[int, int]] | None:
    """Nearest reachable tile within interaction range; None means unreachable."""
    candidates = [p for p in prev if (p[0]-target[0])**2 + (p[1]-target[1])**2 <= radius**2]
    if not candidates:
        return None
    point = min(candidates, key=lambda p: ((p[0]-target[0])**2 + (p[1]-target[1])**2, p))
    result = []
    while prev[point] is not None:
        result.append(point)
        point = prev[point]
    return result[::-1]
