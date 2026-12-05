# Market API fixture data

All JSON files in this directory are **synthetic test fixtures**, not captures from the live Idle Clans API. They intentionally contain only minimal example fields needed to exercise current client code. Numeric values and item ID/name are invented for tests.

Do not use fixture values as current market data and do not interpret passing tests as proof that the upstream service currently returns these exact shapes. The limits of the current upstream OpenAPI document and unresolved field naming are documented in [the consumer contract](../../../docs/api/market-api-contract.md).

Tests must use these fixtures offline and must not contact the actual API or send webhook notifications.
