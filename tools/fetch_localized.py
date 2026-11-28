import argparse
import concurrent.futures as cf
import re
import shutil
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('--cdn', type=Path, default=Path('F:/xampp/htdocs/wartune-reborn/cdn'))
p.add_argument('--base', default='http://cdn-sqhw.7road.net/')
p.add_argument('--tables', type=Path, help='Extracted client tables directory')
p.add_argument('--workers', type=int, default=3)
p.add_argument('--backup', type=Path, default=Path('localized_backup'))
p.add_argument('--dry-run', action='store_true')
mode = p.add_mutually_exclusive_group()
mode.add_argument('--skills-only', action='store_true')
mode.add_argument('--campaigns-only', action='store_true')
a = p.parse_args()
paths = set()
if not a.cdn.is_dir():
    p.error(f'CDN directory not found: {a.cdn}')
if not a.campaigns_only:
    for folder in (('skillname',) if a.skills_only else ('images/mapname', 'skillname')):
        paths.update(f.relative_to(a.cdn).as_posix() for f in (a.cdn / folder).glob('*.png'))
if not a.skills_only:
    paths.update(f.relative_to(a.cdn).as_posix() for f in (a.cdn / 'images/InstanceImg').glob('*/name.png'))
if a.tables:
    if not a.tables.is_dir():
        p.error(f'Tables directory not found: {a.tables}')
    if not a.skills_only and not a.campaigns_only:
        for f in a.tables.glob('MapInfos.xml'):
            for row in ET.parse(f).getroot().iter():
                id_ = row.get('Id')
                if id_ and re.fullmatch(r'\d+', id_):
                    paths.add(f'images/mapname/{id_}.png')
    if not a.skills_only:
        files = list(a.tables.glob('Campaigns.xml'))
        if not files:
            p.error(f'No Campaigns.xml in {a.tables}')
        campaign_ids = set()
        for f in files:
            for row in ET.parse(f).getroot().iter('CampaignInfo'):
                id_ = row.get('CampaignId', '')
                if re.fullmatch(r'\d+', id_):
                    campaign_ids.add(int(id_))
        print(f'{len(campaign_ids)} unique campaign name IDs')
        paths.update(f'images/InstanceImg/{id_}/name.png' for id_ in campaign_ids)
    if not a.campaigns_only:
        files = list(a.tables.glob('SkillTempInfos*.xml'))
        if not files:
            p.error(f'No SkillTempInfos XML files in {a.tables}')
        skill_ids = set()
        for f in files:
            for row in ET.parse(f).getroot().iter('SkillTempInfo'):
                id_ = row.get('SonType', '')
                if row.get('UseWay') == '1' and id_.isdigit() and int(id_) not in (0, 1):
                    skill_ids.add(int(id_))
        print(f'{len(skill_ids)} unique skill name IDs from {len(files)} tables')
        paths.update(f'skillname/{id_}.png' for id_ in skill_ids)
if not paths:
    p.error('No candidate files found; check --cdn and --tables')
print(f'{len(paths)} candidate files')
if a.dry_run:
    print('\n'.join(sorted(paths)))
    raise SystemExit

def fetch(rel):
    target = a.cdn / rel
    try:
        request = urllib.request.Request(
            a.base.rstrip('/') + '/' + rel,
            headers={'User-Agent': 'Mozilla/5.0'}
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read()
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            return rel, 'invalid PNG signature'
        if target.exists():
            if target.read_bytes() == data:
                return rel, 'identical'
            backup = a.backup / rel
            if not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)
            status = 'replaced'
        else:
            status = 'new'
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix('.png.tmp')
        tmp.write_bytes(data)
        tmp.replace(target)
        return rel, status
    except urllib.error.HTTPError as e:
        return rel, str(e.code)
    except (OSError, ValueError) as e:
        return rel, f'error: {e}'

from collections import Counter
counts = Counter()
with cf.ThreadPoolExecutor(max_workers=a.workers) as pool:
    for rel, status in pool.map(fetch, sorted(paths)):
        print(f'{rel}: {status}', flush=True)
        counts[status] += 1
print(dict(counts))
