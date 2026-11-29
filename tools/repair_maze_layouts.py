"""Generate Catacombs layouts for floors 31–100 from the local CDN collision maps.

Place in tools/ alongside gera_masmorras.py. Dry run by default.
"""
import argparse
import json
from pathlib import Path

import gera_masmorras as gen

ROOT = Path(__file__).resolve().parents[1]
LAYOUT_FILE = ROOT / 'src/wartune_server/content/maze_floors.json'


def distance(a, b):
    return sum((x-y)**2 for x, y in zip(a, b))


def generate_layout(base, tiles):
    # Use the same collision decoding and connected-component repair as campaigns.
    names = ('start', 'monster', 'portal', 'chest')
    nodes = []
    for name, master in zip(names, (40, 42, 62, 61)):
        x, y, fx, fy, *reset = base[name]
        nodes.append(dict(masterType=master, posX=x, posY=y, curX=x, curY=y,
                          fixX=fx, fixY=fy, resetX=reset[0] if reset else 0,
                          resetY=reset[1] if reset else 0))
    entry = {'start': list(base['start'][:2]), 'nodes': nodes}
    component = gen.repair_positions(entry, tiles)
    portal = nodes[2]
    occupied = {(n['posX'], n['posY']) for i, n in enumerate(nodes) if i != 2}
    target = tuple(base['portal'][:2])
    # Prefer two tiles of clearance (40 world pixels) on all sides;
    # require at least one. Keep the other encounter tiles distinct.
    for radius in (2, 1):
        candidates = [p for p in component - occupied
                      if all((p[0]+dx, p[1]+dy) in component
                             for dx in range(-radius, radius+1)
                             for dy in range(-radius, radius+1))
                      and all(max(abs(p[0]-q[0]), abs(p[1]-q[1])) > 1
                              for q in occupied)]
        if candidates:
            break
    else:
        raise ValueError('No reachable portal with at least one tile of clearance')
    x, y = min(candidates, key=lambda p: (distance(p, target), p))
    # Preserve the approximate interaction/reset offset, but keep it reachable.
    ox, oy, _, _, rx, ry = base['portal']
    desired = (x + rx - ox, y + ry - oy)
    resets = component - occupied - {(x, y)}
    reset = min(resets, key=lambda p: (distance(p, desired), distance(p, (x,y)), p))
    portal.update(posX=x, posY=y, curX=x, curY=y, fixX=x*20+9, fixY=y*20+9,
                  resetX=reset[0], resetY=reset[1])
    out = {}
    for name, n in zip(names, nodes):
        out[name] = [n['posX'], n['posY'], n['fixX'], n['fixY']]
        if name in ('portal', 'chest'):
            out[name] += [n['resetX'], n['resetY']]
    return out, radius


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--maps', required=True, type=Path, help='CDN maps directory')
    p.add_argument('--apply', action='store_true', help='Write the JSON after all seven maps pass')
    args = p.parse_args()
    gen.MIRROR = args.maps
    data = json.loads(LAYOUT_FILE.read_text(encoding='utf-8'))
    base = data['layouts']['21']
    generated = {}
    for map_id in range(8004, 8011):
        floor = (map_id - 8001)*10 + 1
        try:
            layout, clearance = generate_layout(base, gen.walkable(map_id))
        except (OSError, ValueError, KeyError, IndexError) as exc:
            p.exit(1, f'Map {map_id} failed: {exc}; no changes written.\n')
        generated[str(floor)] = layout
        print(f'Floors {floor}-{floor+9}, map {map_id}: portal {base["portal"][:2]} -> {layout["portal"][:2]} (clearance {clearance} tiles)')
        print('  ' + json.dumps(layout))
    if args.apply:
        data['layouts'].update(generated)
        # Match the one-space indentation used by maze_floors.json.
        LAYOUT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print(f'Updated {LAYOUT_FILE}. Restart server to reload the layouts.')
    else:
        print('Dry run; no changes written. Use --apply to save the generated layouts.')


if __name__ == '__main__':
    main()
