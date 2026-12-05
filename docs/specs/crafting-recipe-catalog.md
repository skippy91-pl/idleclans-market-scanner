> **Status:** AKTUALNY  
> **Zakres:** Źródła, zakres i reguły włączania receptur do katalogu Crafting Arbitrage.  
> **Ostatnia merytoryczna zmiana:** 2026-11-15  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Crafting recipe catalogue: source and inclusion rules

Updated: 2026-11-15

## Scope

The catalogue contains 168 market-oriented crafting operations from the six task groups exported by Clanlytics:

| Task group | Included |
| --- | ---: |
| Carpentry | 11 |
| Smithing | 74 |
| Crafting | 34 |
| Brewing | 11 |
| Cooking | 26 |
| ItemCreation (Wiki: Item creation / Invocation) | 12 |
| **Total** | **168** |

The source group name is retained in the JSON `skill` field. `level_requirement` is the task's `LevelRequirement` field from the game configuration; it is not a complete multi-skill requirement model for ItemCreation tasks.

## Sources

- Clanlytics item catalogue: [items.json](https://github.com/TheSirLancelot/clanlytics/blob/main/data/game_data_sections/items.json), blob `e2ab95c3ecf7ae9c77443afc42d5c14107de8eb3`.
- Clanlytics task configuration: [tasks.json](https://github.com/TheSirLancelot/clanlytics/blob/main/data/game_data_sections/tasks.json), blob `946f9394869b15f6a8c2fb9ceaf20f58dddd8231`.
- The exported item list includes stable `ItemId`, internal `Name`, `CanNotBeTraded` and `Discontinued`. Task rows provide `ItemReward`, `ItemAmount`, `BaseTime`, `LevelRequirement` and `Costs`.
- Current public API metadata contract: [Idle Clans API docs](https://query.idleclans.com/api-docs/index.html), `GET /api/Items/metadata`. The snapshot fetcher resolves by IDs first and excludes live metadata records marked `tradeable=false` or `discontinued=true`.
- Wiki cross-checks: [Carpentry](https://idleclans.wiki/w/Carpentry), [Smithing](https://idleclans.wiki/w/Smithing), [Crafting](https://idleclans.wiki/w/Crafting), [Brewing](https://idleclans.wiki/w/Brewing), [Cooking](https://idleclans.wiki/w/Cooking), [Item creation](https://idleclans.wiki/w/Item_creation), and the [24 March 2026 content update](https://idleclans.wiki/w/03/24/2026_-_Invocation_skill,_content_expansion).

The Clanlytics JSON export is a snapshot dated 2026-05-26, not a claim that the export itself is live. The Wiki cross-check was performed on 2026-11-15. Live market metadata remains authoritative at snapshot time.

## Inclusion and exclusion

A task is included when it is enabled, its `ItemReward` resolves to an item, the output is tradeable and not discontinued in the exported item catalogue, the output quantity is a positive integer, and `BaseTime` is finite and non-negative.

The following were excluded:

- 4 disabled Crafting tasks and 12 disabled Brewing tasks.
- 7 Crafting refinement operations with `ItemReward=-1`. These are refinement-station actions without a distinct market output, not market-production recipes.
- 1 ItemCreation result, Primeval fangblade (#894), whose output is non-tradeable.

Four included ItemCreation recipes consume components that are themselves non-tradeable: Citadel helmet component (#971), Citadel platelegs component (#972), Citadel platebody component (#973), and Silhenik's seal (#982). The recipes remain in the full activity catalogue, but current market snapshots will not create order books for those inputs, so those valuations are expected to be infeasible unless the acquisition route is modelled separately.

## Modelling decisions

- Every recipe output and every ingredient stores its source item ID. Item ID `0` is valid and identifies Spruce log / the canonical input label `Normal log`.
- `BaseTime` is converted from milliseconds to seconds. Eighteen Smithing tasks have zero processing time; they remain in the catalogue, but GP/hour is reported as `n/d` because no finite processing-time denominator exists.
- `ItemAmount` is retained as `output_qty`, including batch outputs such as arrows and ingredient materials.
- Gold costs in Carpentry task rows are not added to `inputs` or `crafting_fee`, matching the existing project assumption that Plank bargain Tier 3 reduces Carpentry gold costs by 100%. The assumption must be changed if the scanner is intended to represent accounts without that upgrade.
- ItemCreation is retained as a separate task group even though it is not itself a primary skill page; its Wiki category is Item creation / Invocation.
- This catalogue models recipes and market-facing items, not XP, every skill prerequisite, or acquisition routes for untradeable inputs.

## Notable corrections and newly represented content

The previous 36-row catalogue is retained and enriched with IDs; 132 further rows were added. Platinum bar now correctly requires 3 Platinum ore (#39) and 3 Coal ore (#31). The expansion adds Diamond bar, Tempered obsidian, armour and jewelry variants, arrows, fabric gear, cooking outputs, newer Brewing recipes (including Dragonfire potion #917 and Potion of ascension #964), Crafting ingredients, and ItemCreation outputs.
