"""Evidence for map sprites, derived from captures and the Turkish layout export.

The maps are keyed by combat template ID, never by a raw combat model ID.
A missing entry means no unambiguous evidence was found. Values are
(sprite, evidence type); do not invent an unknown sprite.
"""
import json
from pathlib import Path

EVIDENCE = json.loads(Path(__file__).with_name("campaign_visual_evidence.json").read_text(encoding="utf-8"))


def sprite_for(kind, template_id):
    row = EVIDENCE[kind].get(str(template_id))
    return row[0] if row else None
