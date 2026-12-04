# Feature status at archival snapshot

This is a practical status inventory, not a claim of full compatibility. It combines actual local gameplay, fork history through December 4, 2026, and the detailed [upstream implementation tracker](../progresso.md). The latter distinguishes captured, deduced and invented behavior; many handlers have no official capture or complete runtime validation.

**Played:** core behavior observed in local gameplay, not every variant. **Partial:** usable or implemented in part, with limitations. **Fix awaiting confirmation:** code committed for a known issue, not confirmed by a subsequent playthrough. **Implemented/unverified:** code or upstream documentation indicates support, but no release-specific gameplay validation. **Broken/missing:** known unusable or absent behavior. Unknown systems are not implicitly working.

## Core play, combat and progression

| Feature | Status | Notes |
|---|---|---|
| Login, character creation, castle and Cloud City | Played | Local existing character; fresh installation/account flow still requires smoke test |
| Tutorial | Partial | Upstream tutorial reconstruction, client overlay fixes; optional skip; not all classes retested |
| Basic solo PvE combat, rage, skills, troops | Played | Many formulas and animations corrected; not exact official balance |
| Mage healing, target selection, QTE | Partial | Fixes for healing/targeting/manual QTE; all variants unverified |
| Magical troop damage | Fix awaiting confirmation | Corrected attack/defence type in 77d232fa |
| Skill learning, talents, alternate builds, hotbars | Partial | Allocation/combat/hotbar persistence fixes; regression coverage added |
| Runes | Partial | Exposed as battle items; Holy/class rune packs recovered; action timing and all effects not fully validated |
| Equipment, sockets, gems, strengthening, refinement | Played/partial | Basic progression used; not all items or recipes verified |
| Set bonuses and Will Destroyer | Partial | Damage/rage and astral effects implemented; balance not exhaustively tested |
| Soul Engraving | Played/partial | Basic system used; senior branch absent |
| Astrals | Played/partial | Drawing, inventory, upgrades and effects; high tiers not exhaustively verified |
| Mounts, training, riding, recycling | Played/partial | Persistence, rendering and UI corrections; advanced operations/events incomplete |
| Troop enlightenment | Fix awaiting confirmation | Roll and specialty progression corrections |
| Dragon Soul | Played/partial | Feeding and Legendary screen; late progression incomplete |
| Level 80 class advancement | Broken/partial | Server transfer state exists; English client shows no transfer control in observed state; forced type 102 changed Dragon Soul panel but no meaningful new class experience observed |
| Destiny, cards, fashion, resistance/Battle Guard | Partial | Several systems implemented or rebalanced; orange cards deliberately disabled; not all effects or tiers covered |

## PvE content and quests

| Feature | Status | Notes |
|---|---|---|
| Solo campaigns | Played/partial | Many playable; reconstructed later layouts, rewards, monster waves and portals; source mismatch possible |
| Multiplayer dungeons and rooms | Played/partial | Party/formation/reinforcement support; completion and exit bugs fixed but latest paths not comprehensively retested |
| Optional AI dungeon companions | Played/experimental | Off by default; class-aware builds, movement, parallel encounters and reinforcement; balance and route selection imperfect |
| Campaign Blitz | Partial | Quest kill/drop credit added; late route and reward cases await confirmation |
| Collection and revival quests | Partial | Ordinary enemies, boss drops and labels repaired; not all quests covered |
| Main quests, bounty board, daily/repeatable quests | Played/partial | Many corrections; previously observed stuck daily tasks and reset/credit issues |
| Forgotten Catacombs | Played/partial | Playtested deep into the tower, including floor 100 boss; portal/unlock and attempt corrections; whole run not retested after fixes |
| Underground Necropolis | Partial | Unlock, deployed troops, blitz and Forgotten Stone quest drop fixes; latest behavior unverified |
| Temple of Fire | Fix awaiting confirmation | Migration 0182 relocates exit and explicitly gates it on ghost fights |
| Temple of Kings / Tower of Kings | Fix awaiting confirmation | Final victory exit patch; earlier softlock and missing assets |
| Spire | Partial / fix awaiting confirmation | Known incomplete gameplay; final victory exit patch committed |
| Roaming Summoner, optional chambers, alternate routes | Partial | Recovered layouts/encounters; reconstructed not exact guarantee |
| Gods Descent, Sky Trails, other late PvE events | Implemented/unverified | Historical/approximate behavior; not release-tested |

## Sylphs

| Feature | Status | Notes |
|---|---|---|
| Sylph acquisition and Iris starter quest | Played/partial | Starter reward and seal use restored |
| Sylph level points | Partial | Automatic offensive-aptitude allocation and legacy backfill; no manual client point assignment |
| Sylph combat damage | Played after fix | Local Amazon Queen hit increased from hundreds to approximately 14k after stats/damage fix; not a universal balance validation |
| Awakening | Fix awaiting confirmation | Lower-level active Sylph and skill payload corrections |
| Holy Seal | Partial | Fixed combat authorization at level 50; other battle item/couple skill support incomplete |
| Atoll farming, NPC dialogue and floor transitions | Partial | Restored source layouts, reciprocal portals, essence respawns, NPC interactions; missing map resources and edge cases possible |
| Alice exchange | Fix awaiting confirmation | Inventory currency mirror and bag refresh corrections |
| Sylph chests/seals, quality, skills, equipment | Partial | Item catalog and opening fixes; not every recipe/evolution tested |
| Sylph Arena | Fix awaiting confirmation | Null reference when opening observed; latest server commit populates opponent history payloads |
| Two-Sylph fusion | Missing/incomplete | Upstream templates lack required results; not a supported progression path |

## World, multiplayer and social

| Feature | Status | Notes |
|---|---|---|
| Wilds, world movement, mines and NPC cities | Partial | Map and combat corrections; NPC city availability and patrols not fully validated |
| World Boss | Played / fix awaiting confirmation | Battle works; victory exit softlock patch not subsequently validated |
| Farm | Played/partial | Crop, position and timezone corrections; some overlay/state issues |
| Guild creation, shop, contribution, skills | Played/partial | Shop limits, honor and profile display corrected; higher events not fully validated |
| Guild War, Divine Altar, guild events | Implemented/unverified | Upstream and fork support; no complete multiplayer validation |
| Marriage and proposals | Played/partial | Same-sex proposals supported; successful marriage observed |
| Wedding room, ring upgrades, gifts, tree | Partial | Room exit/reservations, rings, satisfaction and tree synchronization repaired; carriage and other visual issues remain unverified |
| Friends, chat, mail, marketplace | Implemented/unverified | Broad upstream support; some local interactions and fixes, not end-to-end release-tested |
| Player inspection, titles, rankings | Partial | Historical title bonuses and dynamic ranking XML; incomplete historical records and events |
| Solo arena / Colosseum | Partial | Local opponent/rank behavior; not a faithful live population |
| Group arena, Battleground, Amethyst Mine | Partial | Schedules, guardian AI, routing and honor fixes; real multiplayer testing limited |
| Cross-server PvP | Partial | Local approximation; not an actual official cross-server network |
| Tank Trials | Partial | Combat, garage, avatar and reward/exit repairs; not fully validated |
| Venus Battle / Matelords | Broken/partial | Null opening time corrected; no full event implementation confirmed |

## Other systems

| Feature | Status | Notes |
|---|---|---|
| Common shop, inventory and item use | Played/partial | Many packages restored; some unsupported containers/items remain possible |
| VIP, Spirit Covenant and cooldowns | Partial | Free cooldown bypass and related effects; privileges not exhaustively checked |
| Events, devotion, attendance, daily activity | Partial | Old schedules and reconstructed rewards; not all activity conditions work |
| Fishing, treasure hunt, minigames, lotteries | Implemented/unverified | Some approximate rates; consult detailed tracker |
| GM tools | Partial | Server endpoints for admin operations; external PHP UI not included or audited |
| Anti-addiction, CAPTCHA/SMS/mobile systems | Missing | Not supported as complete systems |
| Official payment services and live operations | Out of scope | Local game mechanics only; not a public service |
| Ruffle, other client versions, all classes to 80 | Unverified | Flash projector local experience does not validate these environments |

For exact packet coverage and finer-grained systems, see [Portuguese progress tracker](../progresso.md), [combat](../batalha.md), [hero/army](../heroi-exercito.md), [campaign rooms](../salas-campanha.md), [quests](../missoes.md), and [PvP](../pvp.md). A registered opcode alone is not a working feature.
