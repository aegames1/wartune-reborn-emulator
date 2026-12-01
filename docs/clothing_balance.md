# Reborn clothing identification balance

Intentional departure from the original monetized collection system.

- Level 27 and an activated clothing book entry are still required.
- Opcode 8781 buys exactly one star for 20,000 gold; the fifth star is the maximum.
- No randomness or Fashion Cores are involved. Cores remain available for synthesis.
- Each star grants +1 primary attribute: weapon Strength (Power), hat Intellect,
  armor Armor (Agility), wings Endurance (Physique). Rank S–D has no multiplier.
- Combat bonuses from the entire book are capped at +400 independently for
  each of those four attributes. Stars beyond the cap remain collectible.
- Existing skill IDs, earned stars, wardrobe unlocks and item synthesis are
  preserved. Migration 0178 and login normalization still fix legacy rank/slot
  mismatches; no new database migration is required for the rebalance.

The server cap is in `game/rules.py` and `templates/fashion_balance.py`.
The `wartune-server templates export` command applies the matching client
skill names, property values and initial identification cost while preserving
the imported source templates. Re-export the client XML after pulling.

The Flash UI additionally needs the clothing patch to numbered modules
2.png (FashionModel and EquipTip) and 14.png (FashionSwitchItem), plus
language.txt. The decompiled source changes are in aegames1/wartune_client.
Patch your **current** deployed modules, not pristine copies: other
incremental client fixes must be preserved. Back up the live files and
smoke-test login before relying on the patched interface.

Regression tests: `uv run pytest tests/test_fashion_balance.py tests/game/test_fashion.py`.
