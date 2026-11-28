import argparse
import collections
import re
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError, URLError
from html import escape
import time

p = argparse.ArgumentParser()
p.add_argument('--cdn', type=Path, default=Path('F:/xampp/htdocs/wartune-reborn/cdn'))
p.add_argument('--base', default='http://res134-bmclas-sq.7road.net/')
p.add_argument('--map', default='10000')
p.add_argument('--max-x', type=int)
p.add_argument('--max-y', type=int)
p.add_argument('--min-x', type=int, default=0)
p.add_argument('--min-y', type=int, default=0)
p.add_argument('--scan-only', action='store_true')
p.add_argument('--report', type=Path, default=Path('map_tiles.html'))
p.add_argument('--log', type=Path, default=Path('F:/xampp/apache/logs/access.log'))
a = p.parse_args()
rel = f'mapmaterial/land/{a.map}/'
folder = a.cdn / rel
coords = set()
for f in folder.glob('tile_*_*.jpg'):
    m = re.fullmatch(r'tile_(\d+)_(\d+)\.jpg', f.name)
    if m: coords.add(tuple(map(int, m.groups())))
if a.log.exists():
    coords.update(tuple(map(int, m)) for m in re.findall(re.escape(rel)+r'tile_(\d+)_(\d+)\.jpg', a.log.read_text(errors='replace')))
if not coords and (a.max_x is None or a.max_y is None):
    p.error('No tile coordinates found; specify --max-x and --max-y')
xmax = a.max_x if a.max_x is not None else max(x for x,y in coords)
ymax = a.max_y if a.max_y is not None else max(y for x,y in coords)
if xmax < a.min_x or ymax < a.min_y: p.error('Invalid bounds')
print(f'Grid: x={a.min_x}..{xmax}, y={a.min_y}..{ymax} (inferred from files/log unless explicitly supplied)')
print(f'Folder: {folder}')
colors = {'local':'#38844b','downloaded':'#368bd6','404':'#c94d4d','error':'#d8a33b','unchecked':'#aaaaaa'}
results = {}
def report():
    counts = collections.Counter(s for s,d in results.values())
    h = ['<!doctype html><meta charset="utf-8"><title>Map tile audit</title><style>body{font:14px system-ui;background:#202020;color:#eee}table{border-spacing:2px}td{width:28px;height:28px;text-align:center}th{font-size:11px}</style>', f'<h1>Map {escape(a.map)} tile audit</h1><p>Bounds inferred unless explicitly supplied. Hover for details.</p>', '<p>'+ ' '.join(f'<span style="color:{c}">{s}: {counts[s]}</span>' for s,c in colors.items())+'</p>', '<table><tr><th>y / x</th>'+''.join(f'<th>{x}</th>' for x in range(a.min_x,xmax+1))+'</tr>']
    for y in range(a.min_y,ymax+1):
        h.append(f'<tr><th>{y}</th>')
        for x in range(a.min_x,xmax+1):
            s,d = results.get((x,y),('unchecked','not yet checked'))
            h.append(f'<td style="background:{colors[s]}" title="{escape(f"tile_{x}_{y}.jpg: {s} {d}", quote=True)}"></td>')
        h.append('</tr>')
    h.append('</table>')
    a.report.write_text('\n'.join(h), encoding='utf-8')
for y in range(a.min_y,ymax+1):
    for x in range(a.min_x,xmax+1):
        name = f'tile_{x}_{y}.jpg'
        target = folder / name
        if target.is_file() and target.stat().st_size > 0:
            result = ('local','')
        elif a.scan_only:
            result = ('unchecked','missing locally')
        else:
            try:
                with urlopen(a.base.rstrip('/')+'/'+rel+name, timeout=15) as r:
                    data = r.read()
                if not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
                    result = ('error','response is not a complete JPEG')
                else:
                    folder.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(data)
                    result = ('downloaded',f'{len(data)} bytes')
            except HTTPError as e:
                result = ('404' if e.code == 404 else 'error',str(e))
            except (URLError, TimeoutError, OSError) as e:
                result = ('error',str(e))
            time.sleep(.1)
        results[x,y] = result
        if result[0] != 'local': print(name, *result, flush=True)
    report()
print(dict(collections.Counter(s for s,d in results.values())))
print('Report:', a.report.resolve())
