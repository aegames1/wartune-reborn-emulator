# Container reward reconstruction (SonType 206)

Migration 0164 installs `game_settings.container_rewards.*`, keyed by container
template ID. Opening an item never parses its name or tooltip. The existing
gem tables (TransformInfos), summoner-kit rarity settings, and SonType 298
GradeDrop boxes retain their existing paths.

The adjacent 0164_container_rewards.json is an audit of all 561 English
client SonType 206 entries: 330 reconstructed, 12 delegated to existing
handlers, 219 unresolved. The compatibility pass preserves 120 formerly
accepted definitions; 15 previously accepted tooltips remain unresolved
because the former parser interpreted only a partial or ambiguous list. The exact client commit is recorded in the audit.
Fixed contents are derived from client descriptions; uniform pool weights
and variable quantity distributions are estimates, not verified official odds.
Existing single-pool and recoverable mixed boxes keep the emulator's previous
one-roll assumption, even where the official chance was not disclosed; these
estimates are explicitly tagged. Legacy duplicate-name tie-breaks are retained
for compatibility and tagged in the audit. Other ambiguous or incomplete
reward descriptions remain unopened pending better evidence.
No guaranteed rewards are silently discarded when the remaining contents are
unknown.

Schema: `fixed` lists [template ID, min count, max count]; `pools` lists
independent chance [numerator, denominator] plus weighted options
[template ID, min, max, weight]. A pool that succeeds grants one option.
Multiple fixed rewards and pools may coexist. `source` documents provenance.
Negative IDs are supported currency/EXP tokens, not inventory items. The
catalog is split into 100-ID buckets to fit MySQL TEXT columns.

To reproduce the audit from the matching client repository:
```sh
node tools/reconstruct_containers.mjs ../wartune_client/tables "aegames1/wartune_client@a5020138721ae75e49e9de4c5e218ef8e120ad1f: tables/ItemTempInfos.*.xml" > /tmp/container_rewards.json
```
Review changes against the audit. Add a new migration for corrections rather
than changing the applied 0164 seed. Never run the reconstruction in the
server's item-use handler.


Migration 0177 adds Tank Trials Victory Chest (2131009) and Failure Chest
(2131010) using the Turkish Flash descriptions. The English-only Tanks Mount
Shard has no identifiable template or associated mount in the English client
and is deliberately omitted. Each chest rolls one equally weighted listed
outcome (official probabilities unknown). The optional `unbound` list marks
item IDs that must be granted unbound; all other items keep the existing bound
default. Blood and Healing Runestones are unbound in the Victory Chest.
