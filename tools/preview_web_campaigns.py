"""Preview the frozen 0166 migration against a read-only local emulator DB.

This is optional: the migration performs the same checks automatically.
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MIGRATION=ROOT/'src/wartune_server/persistence/migrations/versions/0166_web_campaigns.py'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=ROOT/'data/wartune.db')
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    if not args.db.is_file():p.error(f'No database at {args.db}')
    spec=importlib.util.spec_from_file_location('web_campaigns_0166',MIGRATION)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    with sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro',uri=True) as conn:
        templates=m.local_templates(conn.execute)
        campaigns={int(cid):json.loads(raw) for cid,raw in conn.execute('SELECT campaign_id,data FROM campaign_contents')}
    _,reports=m.plan(campaigns,m.read_bundle(),templates)
    print(dict(collections.Counter(r['mode'] for r in reports)))
    for r in reports:
        if r['mode']!='layout':print(r['campaign_id'],r['map_id'],r['mode'],r['reason'])
    if args.output:args.output.write_text(json.dumps(reports,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
