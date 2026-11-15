# Crafting recipe catalogue: scope and provenance

## Scope

The market-facing catalogue contains **164 distinct recipes** across six skills:

| Skill | Recipes |
|---|---:|
| Carpentry | 11 |
| Smithing | 74 |
| Crafting | 34 |
| Brewing | 11 |
| Cooking | 26 |
| Item Creation | 8 |
| **Total** | **164** |

Every entry has a numeric output item ID and numeric IDs for all listed ingredients. IDs are non-negative integers: **ID 0 is valid** (the Spruce/Normal log). These IDs, not display names, are used to resolve market books. Display labels are retained for reports and may be aliases where a legacy recipe name is already part of the project contract.

## Sources

- Clanlytics game-data export, pinned to commit [`a1ec8b9e0f1895bab7d8a0960fb0741b98362fe5`](https://github.com/TheSirLancelot/clanlytics/commit/a1ec8b9e0f1895bab7d8a0960fb0741b98362fe5), dated 26 May 2026:
  - [Items configuration](https://github.com/TheSirLancelot/clanlytics/blob/a1ec8b9e0f1895bab7d8a0960fb0741b98362fe5/data/game_data_sections/items.json)
  - [Task configuration](https://github.com/TheSirLancelot/clanlytics/blob/a1ec8b9e0f1895bab7d8a0960fb0741b98362fe5/data/game_data_sections/tasks.json)
- Idle Clans Wiki cross-check, 15 November 2026:
  - [Carpentry](https://idleclans.wiki/w/Carpentry) and [Plank bargain](https://idleclans.wiki/w/Plank_bargain)
  - [Smithing](https://idleclans.wiki/w/Smithing)
  - [Crafting](https://idleclans.wiki/w/Crafting)
  - [Brewing](https://idleclans.wiki/w/Brewing)
  - [Cooking](https://idleclans.wiki/w/Cooking)
  - [Item creation](https://idleclans.wiki/w/Item_creation)
- The supplied OpenAPI 3.0.1 Swagger document:
  - `GET /api/Items/metadata` supplies item ID, localized display name, tradeable and discontinued flags. Its schema description says IDs are stable while names can change with localization.
  - `GET /api/PlayerMarket/items/prices/latest/comprehensive/{itemId}` supplies the current detailed order book. The snapshot fetcher remains GET-only.

The Clanlytics export is a dated game-configuration snapshot, not a live recipe API. The wiki cross-check is used to catch newer and renamed records; the public Items metadata endpoint is the runtime authority for whether a market item ID is present, tradeable and discontinued.

## Inclusion and exclusion rules

Included entries are enabled tasks with a distinct, tradeable, non-discontinued output, non-discontinued tradeable ingredients, known item IDs and at least one listed material cost.

Excluded from this market-facing catalogue:

- Disabled tasks (16 in the pinned export).
- Seven Crafting refinement tasks that modify an existing weapon or tool. Their configuration uses `ItemReward = -1` and `ItemIdRequired`, rather than a distinct marketable output item.
- One non-tradeable output (Primeval fangblade).
- Four Item Creation tasks that require non-tradeable components or seals.
- Storage construction and other non-market construction actions, which do not create separate tradable recipe outputs in the task export.

This is intentionally a market catalogue, not an exhaustive list of every activity button in the game. The excluded tasks are not silently converted to tradable inputs or zero-cost products.

## Pricing assumptions

- All Carpentry recipes retain the source gold fee in `base_crafting_fee`. The active `crafting_fee` is set to zero under the project's existing assumption of Plank bargain Tier 3, which removes 100% of Carpentry task gold costs.
- `save_rate` remains zero. Optional material-saving perks are not assumed.
- The catalog includes 18 Smithing tasks whose configured time is zero. Profit and ROI can still be calculated from visible order books, but GP/hour is undefined and is returned as `null`, not infinity.
- A missing market book remains missing data. The valuation engine must not substitute zero prices or infer liquidity.

## Data contract

Each recipe records `skill`, `output_item_id`, `output_qty`, `craft_time_seconds`, `crafting_fee`, `base_crafting_fee`, and ingredient `item_id` values. Names are report labels only. The market snapshot fetcher resolves by explicit IDs first and uses normalized names only as a fallback.
