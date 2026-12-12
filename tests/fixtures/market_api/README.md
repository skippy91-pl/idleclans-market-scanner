# Market API fixture data

The regular JSON files in this directory are **synthetic test fixtures**, not captures from the live Idle Clans API. They intentionally contain only minimal example fields needed to exercise current client code. Numeric values and item ID/name are invented for tests.

`prices_summary_1d_live_sample.json` is the exception: it contains one public item row copied from `GET https://query.idleclans.com/api/PlayerMarket/items/prices/summary?period=1d` on 2026-12-12 UTC. It is a small, read-only sample with no player data. The row's `tradeVolume` equals the sum of its `volumes` buckets. The unit is documented from Dee IdleClans Market's live verification in [DATA-PROVENANCE.md](https://github.com/letiendat1002/dee-idleclans-market/blob/6c0abc4607b79a34c6d1f87de5deeefefa6e39c1/docs/DATA-PROVENANCE.md): `tradeVolume` is units traded, not listing depth.

Do not use fixture values as current market data. The live sample demonstrates one observed response, not a guarantee of future API shape. The limits of the current upstream OpenAPI document and unresolved field naming are documented in [the consumer contract](../../../docs/api/market-api-contract.md).

Tests must use these fixtures offline and must not contact the actual API or send webhook notifications.
