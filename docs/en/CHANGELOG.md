# Fork changelog — archival summary

This is a grouped summary of the fork's changes, not an exhaustive per-commit log and not a statement that all changes have been runtime-verified. See the repository history for exact patches. Erycson's original Python server, protocol implementation, migrations and technical documentation are the foundation.

Reviewed server snapshot: da74f28dd5a8aceeefdfae2e2df0d43d1b4734f7 (December 4, 2026). The late-November fork work extends the upstream migration sequence from 0150 through 0182. Installation still uses the original uv, template import and server startup architecture.

## Campaigns, dungeons and maps

- Corrected terrain reachability and generated campaign coordinates; restored four repeat-stage final maps and source-based campaign layouts.
- Reconstructed Turkish solo layouts and Flash-compatible web layouts, including arrival markers, summoner encounters, quest drops, alternate branches and optional rooms.
- Restored Void, Azakar and Elemental Forest encounters, including second phases/twins/random final bosses where source evidence allowed.
- Added paired portals, corrected barriers, prevented premature completion and improved reward-card/exit handling.
- Repaired Temple of Fire exit (0182), tower/Spire victory exits, multiplayer room exits and World Boss victory return.
- Added campaign Blitz credit for kills, reinforcement waves, collection drops and alternate routes.

## Combat and progression

- Corrected mage healing, friendly targeting, QTE timing, Multi-shot targeting, Castinator rage/proc effects and equipment/fashion appearance in battles.
- Added equipment set damage/rage and Will Destroyer effects; restored troop formation in Catacombs/Necropolis.
- Fixed magical troop attacks to use magical attack/defence; fixed Sylph combat stats and elemental/follow-up damage; removed temporary damage diagnostics.
- Improved talent allocation, alternate skill builds, persistent hotbars, runes as battle items and troop enlightenment.
- Improved mount riding persistence, recycling, training and fashion appraisal/composition; capped/rebalanced fashion progression and corrected display templates.
- Recovered container rewards, rune packs, Legendary Summoner's Kits, Sylph seals and first-recharge package behavior. Disabled unfinished orange power cards while preserving collected cards.

## Optional dungeon companions

- Added opt-in temporary PvE companions with independent class-aware builds, visible formations and automatic readiness.
- Added collision-aware exploration, chest objectives, concurrent encounters, sessionless reinforcement and participant tracking.
- Restored room state, reward handling and return to city. The experimental setting is absent/off by default; no full simulated MMO ecosystem is implemented.

## Catacombs and Sylphs

- Repaired maze coordinates and enemy visuals; corrected crypt attempt consumption, Necropolis unlock/troop deployment and Forgotten Stone reward/quest gating.
- Reconstructed Atoll maps, all six reciprocal portal directions, arrival positions and patrol paths from source evidence; added normal essence encounters and respawn.
- Restored native Stranger/Alice dialogues, Seeking the Legend, starter Iris, seal use and exchange currency synchronization.
- Added automatic Sylph attribute allocation and legacy backfill; corrected awakening payload, combat damage and Sylph Arena history opponent data.

## Social, world and events

- Improved guild identity, honor, title conditions and character inspection; removed daily guild-shop item limits.
- Reconstructed dynamic ranking XML, period scores and historical title stat attachments; synchronized personal ranking panels.
- Fixed several Battleground/Amethyst Mine/Tank Trials transitions, guardian behavior, reward and avatar issues.
- Allowed same-sex marriage proposals; improved wedding room recovery, presence, exits, rings, satisfaction gifts and marriage tree initialization.
- Corrected farm crop timestamps, daily reset/credit behavior, bounty scroll handling and multiple quest reward paths.
- Added authenticated GM mail item grants and level updates; improved active login session lifetime and reconnect party restoration.

## Development and client compatibility

- Added map/terrain/asset auditing, localized asset recovery, manifest/checksum tooling, template extraction and campaign/maze reconstruction utilities.
- Improved template export overlays for titles, quest labels, fashion, composition, guild shop and marriage rings.
- Reduced repeated test database/template setup; added cache-lifetime and fixture isolation improvements, bounded fake-client loops, diagnostics and a serial test memory watchdog. Test outcomes remain subject to local validation.
- Separate client patch set: wings, mining/loading, clothing, quest tooltips, language/resource sizes, level-up toolbar, marriage ring tooltip, mount speed display/preview, farm centering and tutorial overlay. Numbered patch infrastructure retained; client changes require matching assets/templates. Standalone art and the complete CDN are not recreated by the patch set.

## Migration overview

| Revision(s) | Main content |
|---|---|
| 0151–0156 | Campaign drops, arena schedule, positions and reconstructed/final maps |
| 0157–0164 | Mystery shop points, packages, summoner kit, elite/quest drops, visuals and container catalog |
| 0165–0169 | Turkish/web campaign layouts, arrivals, interactions and summoners |
| 0170–0176 | Lair quest items, branches, Void, compatibility, Azakar, Elemental Forest |
| 0177–0181 | Tank chests, fashion appraisal, rune packs, fashion core, Sylph seal packs |
| 0182 | Temple of Fire exit repair |

See the [migration files](../../src/wartune_server/persistence/migrations/versions/) for exact operations and rollback constraints. See [feature status](FEATURES.md) and [known issues](KNOWN_ISSUES.md) for what is incomplete, approximate or still awaiting confirmation.
