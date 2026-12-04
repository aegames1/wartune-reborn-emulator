# Known issues and release validation

This archival snapshot is deliberately incomplete. Recent commits address many reported errors but were not all followed by a new Flash playthrough. Do not interpret the absence of a known issue as proof that a feature works.

## Important limitations

- Full level 80 class advancement is not supported in a meaningful verified form. The Dragon Soul transfer handler (8643) changes persistent state and sends response packets; the observed English client does not expose the transfer button at Legendary. Forcing type 102 changed the Dragon Soul screen but did not visibly unlock the expected advanced skills/appearance. Do not expect advanced classes, senior gem progression or a complete endgame.
- Spire, Temple of Kings and late reconstructed dungeons are incomplete. Latest victory-exit fixes are in the snapshot, not independently verified. Temple of Fire exit repair is migration 0182. Earlier exits and portal softlocks may still have other paths.
- World Boss victory and multiplayer dungeon exits had softlocks. Recent commits restore scene/room state or defer exits; retest before relying on them.
- Sylph Arena opening previously produced Flash Error #1009 in PetChallengeController. Latest server history-payload fix is not runtime-confirmed. Sylph awakening, exchanges, evolution and other higher systems are only partially verified.
- Catacombs floor 100 boss was defeated during local gameplay, but portal/Necropolis progression was problematic. Subsequent unlock and attempt fixes exist; no full repeat run after them.
- Daily quests, collection objectives, item packages, events and shop recipes may still fail or lack data. Campaign reconstructions and loot tables mix captured evidence and approximations.
- Assets can be missing, inconsistent or incompatible with the English client; some dungeons use reconstructed layouts and fallback visuals. Retired external mirrors may not supply missing files. The patch set does not recreate a complete CDN.
- PvP and guild events cannot be assumed functional at official population levels. Optional dungeon companions are intentionally disabled by default; they are not general autonomous player accounts.
- The game retains many original progression and spending mechanics. Local GM/testing conveniences do not make it a complete rebalanced free-to-play redesign.
- No full security audit, stress test, public hosting validation or ongoing maintenance commitment. Use locally only.

## Installation troubleshooting

| Symptom | Check |
|---|---|
| Template update reports missing URL | Set WARTUNE_TEMPLATES_URL, supply a URL, or import a local compatible file |
| Server cannot load templates | Verify the source file exists and is valid XML/zlib, and the DB import succeeded |
| Portal shows offline/no servers | Python server running, matching database, public host and port; check socket and portal configuration |
| Cannot create account or obtain ticket | External PHP portal and PDO configuration; the server repo alone cannot supply them |
| Login fails after asset deployment | Correct local config.xml, RSA public key, site, client cache, matching size/version indexes |
| XML parser or missing resource error | Verify the actual HTTP response, game XML/CDN paths and compatible template export; a 404 HTML page is not valid client XML |
| Missing item names or incorrect fashion/ring displays | Re-export tempinfos.xml into TEMPLATE_PATH and deploy the matching client |
| Rankings show official players | Set WARTUNE_RANKING_XML_DIR to the actual served local game XML folder |
| Event closed | Check game timezone, current configured schedule and event dates before assuming a bug |
| Direct DB changes disappear | Stop server first or use authenticated GM coordination; active sessions may overwrite changes |
| Flash error #1009 or game softlock | Record screen, last interaction and relevant log context; restart/relogin if necessary; no universal workaround |

## Minimal release smoke test (not yet completed)

The scope is deliberately small. Use a disposable local environment with separately obtained compatible portal and assets; do not test on the only copy of a personal database.

- Install from a fresh server checkout with uv sync.
- Import a pristine compatible template, migrate a new SQLite database, export client templates.
- Start server and Apache, verify server registration and portal-generated client configuration.
- Build the compatible client overlay if required (not necessary for an already matching deployment).
- Register a new account and character, enter castle, complete one ordinary fight and receive a reward.
- Logout and reconnect, verify persistence; verify dungeon companions are absent unless explicitly enabled.
- Run a representative focused test selection using the real template prerequisites.

Example from the server root:

```powershell
uv run --with psutil python tools/test_safe.py tests/test_template_store.py tests/game/test_blitz_quest_credit.py tests/game/test_quest_pawn_kills.py tests/game/test_maze_models.py
```

The watchdog is designed for serial pytest runs; it rejects parallel flags. The suite includes integration tests and may need external templates/captures/maps. Missing evidence must not be fabricated. The previous local development suite was slow and had substantial memory pressure; do not run multiple full suites in parallel on a constrained machine. Inspect the watchdog and use appropriate local resource limits. This exact selection and the full suite have not been executed as part of the documentation review.

## Publication checklist

Confirm upstream permissions/license, remove secrets and personal data from any material you intend to distribute, document the exact server and compatible client versions, complete the small smoke test if possible, and disclose failures rather than expanding scope into another feature-development cycle. Keep the original Portuguese technical documents for future maintainers.
