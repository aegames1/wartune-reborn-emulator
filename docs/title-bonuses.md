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

This change does not implement every missing title achievement condition.
In particular Wilds lifetime kill progress, class wars, Sylph arena and
other unfinished conditions will still need separate reconstruction.
Current Reborn title rows have no Buffs attachments and Time=0; ownership
expiry and loss of ranking eligibility remove their stat contributions.
