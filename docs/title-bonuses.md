# Historical title bonus restoration

59 empty Reborn achievement-title attachments are filled from the 2014 guide
and the Wartune Wiki title table. Six undocumented cosmetic titles are left
unchanged; existing Reborn bonuses are never overwritten. The level-30 unlock
applies to all title bonuses. All acquired titles stack, including distinct
titles using the same property ID. Ranking eligibility uses the server's
existing ranking calculation, refreshed on login, title-list requests and
the periodic army refresh; offline snapshots use the last saved positions.

The official XML remains untouched in the database. The server applies a
deterministic overlay at startup (also after future template imports).
The CLI export applies the identical overlay to the client XML. This avoids
a one-time migration being lost on reimport or skipped on a fresh database.

## Deploy
1. Pull the commits and restart the server.
2. Back up the client CDN's actual tempinfos.xml.
3. Run `uv run wartune-server templates export <path-to-client-tempinfos.xml>`
   against the same database the server uses, then clear the client cache
   and reconnect. The command writes zlib XML like the original.
   Do not import the modified client export unless intentionally changing
   the raw source templates.

Phase 1 implements Wilds lifetime kills, Divine Altar defeats, and the three weekly Sylph Arena ranks.
The remaining Class Wars, Hero Returns, and Cross-Server Guild Battle conditions remain unimplemented.
Current Reborn title rows have no Buffs attachments and Time=0; ownership
expiry and loss of ranking eligibility remove their stat contributions.

## Phase 1 acquisition

- Wilds: count each uniquely defeated monster by exact type and level, including joined party members, independently of daily reward limits or level-gap restrictions. Counts are persisted with the unique death record. Old kill records are pruned by the existing respawn system and cannot be reliably backfilled.
- Divine Altar: each defeated shared-HP wave counts once for every player with positive damage on that wave (including offline contributors). Escaped waves and damage from obsolete battle callbacks do not count. Historic wave contributions were not stored.
- Sylph Arena: rebuild weekly points from saved attack logs, applying the existing zero floor after each result. The ISO week follows the arena's existing UTC week convention; ties are resolved by character ID. Zero-point players do not rank. Titles use the current week's top three; the existing cumulative arena board and reward rules are not changed. Offline rank holders are updated and stale-week titles contribute no stats.

Wilds eligibility and shared Altar credit are reconstruction choices, not verified against original server captures. No database migration or client changes are needed beyond the title bonus installation above.

## Displaying bonuses

Hover the gold helmet icon in the title window for cumulative bonuses. The
individual title property text comes from `SkillTempInfos.TemplateName`, while
the cumulative tooltip reads `SkillPropertyTempInfos`. Both rows are now
included in the overlay/export. If the property section is absent entirely,
check that the client downloads the exported `xml/tempinfos.xml` from its
actual `TEMPLATE_PATH`, not an old mirror or cached response.
