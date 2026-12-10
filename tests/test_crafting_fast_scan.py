"""Regression tests for the Stage 3 fast Crafting scan and actionable reports."""

from __future__ import annotations

import json
import random
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

import requests

from idleclans_market_flipper.api import MarketApiError, get_json
from idleclans_market_flipper.crafting_depth import (
    MAX_UNBOUNDED_CRAFTS,
    evaluate_depth_path,
)
from idleclans_market_flipper.crafting_discord import build_actionable_profit_payloads
from idleclans_market_flipper.crafting_fast_scan import (
    CACHE_PARAMS_HASH,
    CACHE_SCHEMA_VERSION,
    GLOBAL_REQUEST_LIMIT,
    INGREDIENT_TTL_SECONDS,
    MAX_BOOK_AGE_SECONDS,
    ActionableOpportunity,
    LatestPrice,
    SQLiteMarketCache,
    _books_fresh,
    _cost_opt_factory,
    _opportunity_sort_key,
    _quote_score,
    as_decimal,
    book_freshness_metrics,
    build_price_funnel,
    decimalize_book,
    filter_nontradeable_recipes,
    parse_latest_prices,
    prioritize_funnel_item_names,
    select_actionable_opportunities,
)
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
    validate_recipe_graph,
)


def book(ask: int, bid: int, *, ask_qty: int = 1000, bid_qty: int = 1000, fetched_at: float = 1000.0):
    return {
        "sell_levels": [{"price": Decimal(ask), "quantity": ask_qty}],
        "buy_levels": [{"price": Decimal(bid), "quantity": bid_qty}],
        "fetched_at": fetched_at,
    }


def latest(item_id: int, ask: int | None, bid: int | None, *, ask_volume: int = 1000, bid_volume: int = 1000):
    return LatestPrice(
        item_id,
        Decimal(ask) if ask is not None else None,
        ask_volume if ask is not None else None,
        Decimal(bid) if bid is not None else None,
        bid_volume if bid is not None else None,
    )


class FakeClock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def now(self) -> float:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.value += seconds


class SQLiteMarketCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = FakeClock()
        self.path = Path(self.temp.name) / "cache.sqlite"
        self.cache = SQLiteMarketCache(
            self.path,
            clock=self.clock.now,
            sleeper=self.clock.sleep,
        )

    def test_initializes_wal_schema_and_required_tables(self) -> None:
        with sqlite3.connect(self.path) as connection:
            journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertEqual(journal.lower(), "wal")
        self.assertTrue({"book_cache", "inflight", "req_log"}.issubset(tables))

    def test_product_ttl_returns_cache_hit_then_expires(self) -> None:
        calls = []
        def fetch():
            calls.append(1)
            return {"sell_levels": [{"price": 2, "quantity": 3}], "buy_levels": []}
        first, hit, stamp = self.cache.get_or_fetch(1, fetch, ttl_seconds=75)
        self.assertFalse(hit)
        self.assertEqual(stamp, 1000.0)
        self.clock.value += 74
        second, hit, stamp = self.cache.get_or_fetch(1, fetch, ttl_seconds=75)
        self.assertTrue(hit)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)
        self.clock.value += 2
        self.cache.get_or_fetch(1, fetch, ttl_seconds=75)
        self.assertEqual(len(calls), 2)

    def test_ingredient_ttl_expires_at_snapshot_freshness_limit(self) -> None:
        calls = []

        def fetch():
            calls.append(1)
            return {"sell_levels": [{"price": 3, "quantity": 2}], "buy_levels": []}

        self.assertEqual(INGREDIENT_TTL_SECONDS, MAX_BOOK_AGE_SECONDS)
        self.cache.get_or_fetch(2, fetch, ttl_seconds=INGREDIENT_TTL_SECONDS)
        self.clock.value += MAX_BOOK_AGE_SECONDS - 1
        _, hit, _ = self.cache.get_or_fetch(
            2, fetch, ttl_seconds=INGREDIENT_TTL_SECONDS
        )
        self.assertTrue(hit)
        self.clock.value += 2
        _, hit, _ = self.cache.get_or_fetch(
            2, fetch, ttl_seconds=INGREDIENT_TTL_SECONDS
        )
        self.assertFalse(hit)
        self.assertEqual(len(calls), 2)

    def test_empty_book_uses_sixty_second_negative_ttl(self) -> None:
        calls = []
        def fetch():
            calls.append(1)
            return {
                "lowestSellPricesWithVolume": [],
                "highestBuyPricesWithVolume": [],
            }
        self.cache.get_or_fetch(3, fetch, ttl_seconds=240)
        self.clock.value += 59
        _, hit, _ = self.cache.get_or_fetch(3, fetch, ttl_seconds=240)
        self.assertTrue(hit)
        self.clock.value += 2
        _, hit, _ = self.cache.get_or_fetch(3, fetch, ttl_seconds=240)
        self.assertFalse(hit)
        self.assertEqual(len(calls), 2)

    def test_read_ignores_malformed_and_wrong_schema_cache_rows(self) -> None:
        self.cache._immediate(
            lambda connection: connection.execute(
                "INSERT INTO book_cache VALUES (?,?,?,?,?,?)",
                (20, CACHE_PARAMS_HASH, 1000.0, "[]", CACHE_SCHEMA_VERSION, "test"),
            )
        )
        self.assertIsNone(self.cache._read(20, 75))
        self.cache._immediate(
            lambda connection: connection.execute(
                "INSERT INTO book_cache VALUES (?,?,?,?,?,?)",
                (21, CACHE_PARAMS_HASH, 1000.0, "{}", CACHE_SCHEMA_VERSION + 1, "test"),
            )
        )
        self.assertIsNone(self.cache._read(21, 75))
        self.cache._immediate(
            lambda connection: connection.execute(
                "INSERT INTO book_cache VALUES (?,?,?,?,?,?)",
                (22, CACHE_PARAMS_HASH, 1000.0, "{bad-json", CACHE_SCHEMA_VERSION, "test"),
            )
        )
        self.assertIsNone(self.cache._read(22, 75))
        self.assertTrue(self.cache._available)

    def test_write_guard_rejects_older_fetched_at(self) -> None:
        self.cache._write(4, 1002.0, {"value": "new"}, "test")
        self.cache._write(4, 1001.0, {"value": "old"}, "test")
        cached = self.cache._read(4, 240)
        self.assertIsNotNone(cached)
        self.assertEqual(cached[0]["value"], "new")

    def test_single_flight_lease_blocks_then_expires_after_twelve_seconds(self) -> None:
        claimed, until = self.cache._claim(5, "worker-a")
        self.assertTrue(claimed)
        self.assertEqual(until, 1012.0)
        claimed, until = self.cache._claim(5, "worker-b")
        self.assertFalse(claimed)
        self.assertEqual(until, 1012.0)
        self.clock.value += 12.1
        claimed, _ = self.cache._claim(5, "worker-b")
        self.assertTrue(claimed)

    def test_global_sliding_window_never_keeps_more_than_45_slots(self) -> None:
        for _ in range(GLOBAL_REQUEST_LIMIT):
            self.assertTrue(self.cache.acquire_request_slot())
        self.assertEqual(
            sqlite3.connect(self.path).execute("SELECT COUNT(*) FROM req_log").fetchone()[0],
            GLOBAL_REQUEST_LIMIT,
        )
        self.assertTrue(self.cache.acquire_request_slot())
        with sqlite3.connect(self.path) as connection:
            count = connection.execute("SELECT COUNT(*) FROM req_log").fetchone()[0]
        self.assertEqual(count, 1)
        self.assertGreaterEqual(self.clock.value, 1060.0)

    def test_database_path_failure_fails_open_to_direct_fetch(self) -> None:
        blocker = Path(self.temp.name) / "not-a-directory"
        blocker.write_text("occupied", encoding="utf-8")
        cache = SQLiteMarketCache(blocker / "cache.sqlite")
        calls = []
        payload, hit, stamp = cache.get_or_fetch(
            6, lambda: calls.append(True) or {"ok": True}, ttl_seconds=75
        )
        self.assertEqual(payload, {"ok": True})
        self.assertFalse(hit)
        self.assertEqual(len(calls), 1)

    def test_corrupt_database_fails_open_to_direct_fetch(self) -> None:
        broken = Path(self.temp.name) / "broken.sqlite"
        broken.write_text("not a sqlite database", encoding="utf-8")
        cache = SQLiteMarketCache(broken)
        calls = []
        result, hit, _ = cache.get_or_fetch(
            7, lambda: calls.append(True) or {"status": 200}, ttl_seconds=75
        )
        self.assertEqual(result, {"status": 200})
        self.assertFalse(hit)
        self.assertEqual(len(calls), 1)

    def test_failed_fetch_is_never_cached(self) -> None:
        def fail():
            raise RuntimeError("HTTP 429")

        with self.assertRaisesRegex(RuntimeError, "429"):
            self.cache.get_or_fetch(8, fail, ttl_seconds=75)
        self.assertIsNone(self.cache._read(8, 240))
        with sqlite3.connect(self.path) as connection:
            inflight_count = connection.execute(
                "SELECT COUNT(*) FROM inflight WHERE item_id=8"
            ).fetchone()[0]
        self.assertEqual(inflight_count, 0)

    def test_cache_write_and_release_errors_fail_open(self) -> None:
        with patch.object(
            self.cache, "_write", side_effect=sqlite3.OperationalError("locked")
        ):
            payload, hit, _ = self.cache.get_or_fetch(
                9, lambda: {"sell_levels": [], "buy_levels": []}, ttl_seconds=75
            )
        self.assertEqual(payload["sell_levels"], [])
        self.assertFalse(hit)
        self.assertFalse(self.cache._available)

        release_cache = SQLiteMarketCache(
            Path(self.temp.name) / "release.sqlite",
            clock=self.clock.now,
            sleeper=self.clock.sleep,
        )
        with patch.object(
            release_cache, "_release", side_effect=sqlite3.OperationalError("locked")
        ):
            release_cache.get_or_fetch(
                10, lambda: {"sell_levels": [], "buy_levels": []}, ttl_seconds=75
            )
        self.assertFalse(release_cache._available)

    def test_cache_read_and_claim_errors_fail_open(self) -> None:
        read_cache = SQLiteMarketCache(
            Path(self.temp.name) / "read.sqlite",
            clock=self.clock.now,
            sleeper=self.clock.sleep,
        )
        with patch.object(
            read_cache, "_connect", side_effect=sqlite3.DatabaseError("corrupt")
        ):
            payload, hit, _ = read_cache.get_or_fetch(
                11, lambda: {"ok": "read-fallback"}, ttl_seconds=75
            )
        self.assertEqual(payload, {"ok": "read-fallback"})
        self.assertFalse(hit)
        self.assertFalse(read_cache._available)

        claim_cache = SQLiteMarketCache(
            Path(self.temp.name) / "claim.sqlite",
            clock=self.clock.now,
            sleeper=self.clock.sleep,
        )
        with patch.object(
            claim_cache, "_claim", side_effect=sqlite3.OperationalError("locked")
        ):
            payload, hit, _ = claim_cache.get_or_fetch(
                12, lambda: {"ok": "claim-fallback"}, ttl_seconds=75
            )
        self.assertEqual(payload, {"ok": "claim-fallback"})
        self.assertFalse(hit)
        self.assertFalse(claim_cache._available)

    def test_cache_waiter_reads_peer_result_or_falls_back_after_lease_polls(self) -> None:
        peer_payload = {"sell_levels": [], "buy_levels": []}
        with (
            patch.object(self.cache, "_claim", return_value=(False, 1001.0)),
            patch.object(
                self.cache,
                "_read_with_reason",
                side_effect=[
                    (None, "miss_not_found"),
                    ((peer_payload, 1000.0), "hit_valid"),
                ],
            ),
        ):
            payload, hit, stamp = self.cache.get_or_fetch(
                13, lambda: self.fail("peer cache should avoid a duplicate fetch"),
                ttl_seconds=75,
            )
        self.assertTrue(hit)
        self.assertEqual(payload, peer_payload)
        self.assertEqual(stamp, 1000.0)

        with (
            patch.object(self.cache, "_claim", return_value=(False, 1012.0)),
            patch.object(
                self.cache,
                "_read_with_reason",
                return_value=(None, "miss_not_found"),
            ),
            patch.object(self.cache, "sleeper") as sleep,
        ):
            payload, hit, _ = self.cache.get_or_fetch(
                14, lambda: {"ok": "lease-timeout-fallback"}, ttl_seconds=75
            )
        self.assertEqual(payload, {"ok": "lease-timeout-fallback"})
        self.assertFalse(hit)
        self.assertEqual(sleep.call_count, 64)

    def test_limiter_database_error_fails_open_without_repeated_attempts(self) -> None:
        with patch.object(
            self.cache, "_immediate", side_effect=sqlite3.OperationalError("locked")
        ):
            self.assertFalse(self.cache.acquire_request_slot())
        self.assertFalse(self.cache._available)
        self.assertFalse(self.cache.acquire_request_slot())

    def test_immediate_transaction_rolls_back_failed_operation(self) -> None:
        def fail(connection):
            connection.execute("INSERT INTO req_log(ts) VALUES (123)")
            raise RuntimeError("rollback")

        with self.assertRaisesRegex(RuntimeError, "rollback"):
            self.cache._immediate(fail)
        with sqlite3.connect(self.path) as connection:
            count = connection.execute("SELECT COUNT(*) FROM req_log").fetchone()[0]
        self.assertEqual(count, 0)

    def test_decimal_boundary_rejects_invalid_prices_and_book_levels(self) -> None:
        for invalid in (None, True, "not-a-price", Decimal("Infinity"), Decimal("-1")):
            self.assertIsNone(as_decimal(invalid))
        normalized = decimalize_book(
            {
                "sell_levels": "not-a-list",
                "buy_levels": [
                    None,
                    {"price": "bad", "quantity": 1},
                    {"price": 1, "quantity": True},
                    {"price": 1, "quantity": None},
                    {"price": 1, "quantity": "not-an-int"},
                    {"price": 1, "quantity": 0},
                    {"price": 1, "quantity": 1.5},
                    {"price": 1, "quantity": float("nan")},
                    {"price": 1, "quantity": float("inf")},
                    {"price": "2.5", "quantity": "3"},
                    {"price": 3, "quantity": 4.0},
                ],
                "fetched_at": 1000.0,
                "metadata": "preserved",
            }
        )
        self.assertEqual(normalized["sell_levels"], [])
        self.assertEqual(
            normalized["buy_levels"],
            [
                {"price": Decimal("2.5"), "quantity": 3},
                {"price": Decimal("3"), "quantity": 4},
            ],
        )
        self.assertEqual(
            normalized["level_quality"]["sell_levels"],
            {
                "input_count": None, "accepted_count": 0,
                "rejected_count": None, "invalid_shape": True,
            },
        )
        self.assertEqual(
            normalized["level_quality"]["buy_levels"],
            {
                "input_count": 11, "accepted_count": 2,
                "rejected_count": 9, "invalid_shape": False,
            },
        )
        self.assertEqual(normalized["metadata"], "preserved")
        self.assertEqual(as_decimal(1.25), Decimal("1.25"))

    def test_empty_legacy_book_shape_uses_negative_cache_ttl(self) -> None:
        calls = []

        def fetch():
            calls.append(1)
            return {"sell_levels": [], "buy_levels": []}

        self.cache.get_or_fetch(15, fetch, ttl_seconds=240)
        self.clock.value += 59
        _, hit, _ = self.cache.get_or_fetch(15, fetch, ttl_seconds=240)
        self.assertTrue(hit)
        self.clock.value += 2
        _, hit, _ = self.cache.get_or_fetch(15, fetch, ttl_seconds=240)
        self.assertFalse(hit)
        self.assertEqual(len(calls), 2)

    def test_price_parser_and_decimal_boundary(self) -> None:
        parsed = parse_latest_prices(
            {
                "items": [
                    {
                        "itemId": 123,
                        "lowestSellPrice": 12.5,
                        "lowestPriceVolume": 7,
                        "highestBuyPrice": "11.25",
                        "highestPriceVolume": 8,
                    }
                ]
            }
        )
        self.assertEqual(parsed[123].ask, Decimal("12.5"))
        self.assertEqual(parsed[123].bid, Decimal("11.25"))
        self.assertEqual(as_decimal(0), None)
        self.assertEqual(as_decimal(float("nan")), None)
        self.assertEqual(parse_latest_prices({"unexpected": []}), {})

    def test_decimalize_book_converts_prices_and_preserves_metadata(self) -> None:
        normalized = decimalize_book(
            {
                "sell_levels": [{"price": 1.25, "quantity": 2.0}],
                "buy_levels": [{"price": "1.20", "quantity": 3}],
                "fetched_at": 1000.0,
                "item_id": 12,
            }
        )
        self.assertEqual(normalized["sell_levels"][0]["price"], Decimal("1.25"))
        self.assertEqual(normalized["buy_levels"][0]["price"], Decimal("1.20"))
        self.assertEqual(normalized["item_id"], 12)

    def test_nontradeable_filter_removes_recipe_but_keeps_shared_tradeable_item(self) -> None:
        shared = CraftingRecipe("shared", "Shared item", Decimal(1), ())
        blocked = CraftingRecipe(
            "blocked",
            "Blocked output",
            Decimal(1),
            (RecipeIngredient("Untradeable", 1),),
        )
        valid = CraftingRecipe(
            "valid",
            "Valid output",
            Decimal(1),
            (RecipeIngredient("Shared item", 1),),
        )
        names = {"Shared item": 10, "Untradeable": 11, "Valid output": 12, "Blocked output": 13}
        catalog = {
            10: {"tradeable": True},
            11: {"tradeable": False},
            12: {"tradeable": True},
            13: {"tradeable": True},
        }
        allowed, rejected = filter_nontradeable_recipes(
            [shared, blocked, valid], names, catalog
        )
        self.assertEqual([recipe.recipe_id for recipe in allowed], ["shared", "valid"])
        self.assertEqual(rejected, ["blocked"])


class HttpStatusContractTests(unittest.TestCase):
    def test_non_200_success_status_is_rejected(self) -> None:
        class Response:
            status_code = 201

            @staticmethod
            def raise_for_status() -> None:
                return None

            @staticmethod
            def json() -> dict[str, str]:
                return {"unexpected": "created"}

        session = MagicMock()
        session.get.return_value = Response()

        with self.assertRaisesRegex(MarketApiError, "expected HTTP 200"):
            get_json(
                cast(requests.Session, session),
                base_url="https://query.example",
                path="/api/PlayerMarket/items/prices/latest/comprehensive/42",
                max_attempts=1,
            )


class PriceFunnelTests(unittest.TestCase):
    def test_latest_parser_accepts_wrappers_and_skips_invalid_rows(self) -> None:
        rows = [
            None,
            {},
            {"itemId": "not-an-id"},
            {"itemId": True, "lowestSellPrice": 1},
            {"itemId": 9.0, "lowestSellPrice": 1},
            {"itemId": 0, "lowestSellPrice": 1},
            {
                "itemId": 7,
                "lowestSellPrice": 0,
                "lowestPriceVolume": 10,
                "highestBuyPrice": 5,
                "highestPriceVolume": 10,
            },
            {
                "itemId": 9,
                "lowestSellPrice": 1,
                "lowestPriceVolume": True,
                "highestBuyPrice": 2,
                "highestPriceVolume": 0,
            },
            {
                "itemId": 8,
                "lowestSellPrice": "1.25",
                "lowestPriceVolume": "4",
                "highestBuyPrice": "2.50",
                "highestPriceVolume": "3",
            },
        ]
        for payload in (rows, {"items": rows}, {"data": rows}, {"prices": rows}):
            parsed = parse_latest_prices(payload)
            self.assertEqual(set(parsed), {7, 8, 9})
            self.assertFalse(parsed[9].complete)
            self.assertIsNone(parsed[7].ask)
            self.assertFalse(parsed[7].complete)
            self.assertEqual(parsed[8].ask, Decimal("1.25"))
            self.assertEqual(parsed[8].bid, Decimal("2.50"))
            self.assertTrue(parsed[8].complete)
        self.assertEqual(parse_latest_prices({"items": None}), {})

    def test_nontradeable_product_and_discontinued_input_are_rejected(self) -> None:
        recipes = [
            CraftingRecipe(
                "bad-output", "Bad output", Decimal(1),
                (RecipeIngredient("Input", 1),), output_item_id=2,
            ),
            CraftingRecipe(
                "old-input", "New output", Decimal(1),
                (RecipeIngredient("Old input", 1),), output_item_id=4,
            ),
            CraftingRecipe(
                "unknown", "Unknown output", Decimal(1),
                (RecipeIngredient("Unknown", 1),), output_item_id=5,
            ),
            CraftingRecipe(
                "missing", "Missing output", Decimal(1),
                (RecipeIngredient("No ID", 1),),
            ),
        ]
        names = {
            "Input": 1, "Bad output": 2, "Old input": 3,
            "New output": 4, "Unknown": 999, "Unknown output": 5,
        }
        catalog = {
            1: {"tradeable": True},
            2: {"tradeable": False},
            3: {"tradeable": True, "discontinued": True},
            4: {"tradeable": True},
            5: {"tradeable": True},
        }
        eligible, rejected = filter_nontradeable_recipes(recipes, names, catalog)
        self.assertEqual(
            [recipe.recipe_id for recipe in eligible], ["unknown", "missing"]
        )
        self.assertEqual(rejected, ["bad-output", "old-input"])

    def test_cost_opt_memoizes_missing_market_data_and_caps_recursion_depth(self) -> None:
        missing_cost = _cost_opt_factory([], {"Unknown": 99}, {}, max_passes=5)
        self.assertIsNone(missing_cost(99))
        no_ask = _cost_opt_factory(
            [],
            {"No ask": 100},
            {100: LatestPrice(100, None, 10, Decimal(2), 10)},
            max_passes=5,
        )
        self.assertIsNone(no_ask(100))
        missing_child = CraftingRecipe(
            "missing-child", "Output", Decimal(1),
            (RecipeIngredient("No name", 1),), output_item_id=1,
        )
        missing_child_cost = _cost_opt_factory(
            [missing_child], {"Output": 1}, {1: latest(1, 10, 20)}, max_passes=5
        )
        self.assertEqual(missing_child_cost(1), Decimal(10))

        recipes = []
        names = {}
        prices = {}
        for index in range(6):
            output = f"Item {index}"
            ingredient = f"Item {index + 1}"
            recipes.append(
                CraftingRecipe(
                    f"recipe-{index}", output, Decimal(1),
                    (RecipeIngredient(ingredient, 1),),
                )
            )
            names[output] = index + 1
            names[ingredient] = index + 2
            prices[index + 1] = latest(index + 1, 10, 8)
        cost = _cost_opt_factory(recipes, names, prices, max_passes=5)
        self.assertEqual(cost(1), Decimal(10))
        self.assertEqual(cost(1), Decimal(10))

    def test_explicit_unpriced_product_or_input_fails_open(self) -> None:
        product_mismatch = CraftingRecipe(
            "product-mismatch", "Output", Decimal(1),
            (RecipeIngredient("Input", 1),), output_item_id=5,
        )
        input_mismatch = CraftingRecipe(
            "input-mismatch", "Output", Decimal(1),
            (RecipeIngredient("Input", 1, item_id=4),), output_item_id=1,
        )
        product_bid_missing = CraftingRecipe(
            "product-bid-missing", "Output", Decimal(1),
            (RecipeIngredient("Input", 1),), output_item_id=3,
        )
        names = {"Input": 2, "Output": 1}
        prices = {
            1: latest(1, 10, 20),
            2: latest(2, 10, 8),
            3: LatestPrice(3, Decimal(5), 10, None, 10),
        }
        for recipe in (product_mismatch, input_mismatch, product_bid_missing):
            result = build_price_funnel(
                [recipe], names, prices, tax_rate=Decimal(0)
            )
            self.assertEqual(result.kept_recipe_ids, (recipe.recipe_id,))
            self.assertEqual(result.rejected_recipe_ids, ())

    def test_missing_latest_id_fails_open_and_only_collects_known_dag_ids(self) -> None:
        recipe = CraftingRecipe(
            "unresolved", "Output", Decimal(1),
            (RecipeIngredient("Missing input", 1),),
        )
        result = build_price_funnel(
            [recipe],
            {"Output": 2},
            {2: latest(2, 10, 20)},
            tax_rate=Decimal(0),
        )
        self.assertEqual(result.kept_recipe_ids, ("unresolved",))
        self.assertEqual(result.rejected_recipe_ids, ())
        self.assertEqual(result.item_ids, (2,))

    def test_cycle_in_recipe_dag_uses_market_asks_without_recursing_forever(self) -> None:
        recipe_a = CraftingRecipe(
            "a", "A", Decimal(1), (RecipeIngredient("B", 1),), output_item_id=1
        )
        recipe_b = CraftingRecipe(
            "b", "B", Decimal(1), (RecipeIngredient("A", 1),), output_item_id=2
        )
        result = build_price_funnel(
            [recipe_a, recipe_b],
            {"A": 1, "B": 2},
            {1: latest(1, 10, 20), 2: latest(2, 10, 20)},
            tax_rate=Decimal(0),
        )
        self.assertEqual(set(result.kept_recipe_ids), {"a", "b"})

    def test_funnel_validates_rates_and_handles_empty_or_disabled_audit(self) -> None:
        recipe = CraftingRecipe(
            "loss", "Loss", Decimal(1), (RecipeIngredient("Ore", 1),)
        )
        names = {"Ore": 1, "Loss": 2}
        prices = {1: latest(1, 100, 1), 2: latest(2, 100, 1)}
        for kwargs in (
            {"tax_rate": Decimal("-0.1")},
            {"tax_rate": Decimal(0), "audit_fraction": 1.1},
            {"tax_rate": Decimal(0), "max_passes": 0},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_price_funnel([recipe], names, prices, **kwargs)
        no_audit = build_price_funnel(
            [recipe], names, prices, tax_rate=Decimal(0), audit_fraction=0
        )
        self.assertEqual(no_audit.audit_recipe_ids, ())
        random_audit = build_price_funnel(
            [recipe], names, prices, tax_rate=Decimal(0), audit_fraction=0.10
        )
        self.assertEqual(len(random_audit.audit_recipe_ids), 1)
        empty = build_price_funnel([], {}, {}, tax_rate=Decimal(0), audit_fraction=0)
        self.assertEqual(empty.kept_recipe_ids, ())
        self.assertEqual(empty.item_ids, ())

    def test_expanded_cost_opt_keeps_recipe_when_direct_ingredient_ask_is_loss_making(self) -> None:
        ingot = CraftingRecipe(
            "ingot", "Ingot", Decimal(1), (RecipeIngredient("Ore", 1),)
        )
        plate = CraftingRecipe(
            "plate", "Plate", Decimal(2), (RecipeIngredient("Ingot", 1),)
        )
        recipes = [ingot, plate]
        names = {"Ore": 1, "Ingot": 2, "Plate": 3}
        prices = {
            1: latest(1, 10, 9),
            2: latest(2, 100, 90),
            3: latest(3, 25, 20),
        }
        result = build_price_funnel(
            recipes,
            names,
            prices,
            tax_rate=Decimal(0),
            margin_abs=Decimal(1),
        )
        self.assertIn("plate", result.kept_recipe_ids)
        self.assertGreater(result.margin_by_recipe["plate"], Decimal(0))

    def test_output_qty_greater_than_one_is_included_in_optimistic_revenue(self) -> None:
        potion = CraftingRecipe(
            "potion", "Potion bundle", Decimal(1),
            (RecipeIngredient("Herb", 2),), output_qty=3,
        )
        names = {"Herb": 1, "Potion bundle": 2}
        prices = {1: latest(1, 5, 4), 2: latest(2, 6, 4)}
        result = build_price_funnel(
            [potion], names, prices, tax_rate=Decimal(0), margin_abs=Decimal(1)
        )
        self.assertEqual(result.margin_by_recipe["potion"], Decimal(2))
        self.assertEqual(result.kept_recipe_ids, ("potion",))

    def test_missing_and_zero_latest_values_fail_open(self) -> None:
        recipe = CraftingRecipe(
            "test", "Finished item", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        names = {"Input": 1, "Finished item": 2}
        incomplete = {
            1: latest(1, 10, 8),
            2: latest(2, None, 0),
        }
        missing = {1: latest(1, 10, 8)}
        zero_price = {
            1: latest(1, 10, 8),
            2: latest(2, 6, 0),
        }
        for prices in (incomplete, missing, zero_price):
            result = build_price_funnel(
                [recipe], names, prices, tax_rate=Decimal("0.01")
            )
            self.assertEqual(result.kept_recipe_ids, ("test",))
            self.assertEqual(result.rejected_recipe_ids, ())

    def test_optimistic_dag_recursion_is_limited_to_five_passes(self) -> None:
        recipe = CraftingRecipe(
            "test", "Finished item", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        with self.assertRaisesRegex(ValueError, "max_passes"):
            build_price_funnel(
                [recipe],
                {"Input": 1, "Finished item": 2},
                {1: latest(1, 10, 8), 2: latest(2, 20, 18)},
                tax_rate=Decimal(0),
                max_passes=6,
            )

    def test_audit_sample_rounds_up_to_ten_percent_and_collects_dag_items(self) -> None:
        recipes = [
            CraftingRecipe(
                f"recipe-{index}", f"Product {index}", Decimal(1),
                (RecipeIngredient("Ore", 1),),
            )
            for index in range(10)
        ]
        names = {"Ore": 1, **{f"Product {index}": index + 2 for index in range(10)}}
        prices = {1: latest(1, 100, 90)}
        prices.update({index + 2: latest(index + 2, 100, 1) for index in range(10)})
        result = build_price_funnel(
            recipes, names, prices, tax_rate=Decimal(0),
            audit_fraction=0.10, rng=random.Random(7),
        )
        self.assertEqual(len(result.rejected_recipe_ids), 10)
        self.assertEqual(len(result.audit_recipe_ids), 1)
        self.assertIn(1, result.item_ids)


class FunnelPriorityTests(unittest.TestCase):
    def test_books_follow_highest_optimistic_margin_recipe_first(self) -> None:
        high = CraftingRecipe(
            "high", "High output", Decimal(1),
            (RecipeIngredient("High input", 1),),
        )
        low = CraftingRecipe(
            "low", "Low output", Decimal(1),
            (RecipeIngredient("Low input", 1),),
        )
        graph = validate_recipe_graph([low, high])
        names = {
            "High input": 1,
            "High output": 2,
            "Low input": 3,
            "Low output": 4,
        }
        ordered = prioritize_funnel_item_names(
            ("low", "high"), graph, names,
            {"low": Decimal("10"), "high": Decimal("100")},
        )
        self.assertEqual(ordered, ("High input", "High output", "Low input", "Low output"))

    def test_unscored_recipes_follow_scored_recipes_deterministically(self) -> None:
        first = CraftingRecipe(
            "first", "First output", Decimal(1),
            (RecipeIngredient("First input", 1),),
        )
        second = CraftingRecipe(
            "second", "Second output", Decimal(1),
            (RecipeIngredient("Second input", 1),),
        )
        graph = validate_recipe_graph([second, first])
        names = {
            "First input": 1,
            "First output": 2,
            "Second input": 3,
            "Second output": 4,
        }
        ordered = prioritize_funnel_item_names(
            ("second", "first"), graph, names, {"second": Decimal("5")}
        )
        self.assertEqual(ordered, ("Second input", "Second output", "First input", "First output"))


class ActionableSelectionTests(unittest.TestCase):
    def test_largest_green_batch_accounts_for_output_qty(self) -> None:
        recipe = CraftingRecipe(
            "bundle", "Arrow bundle", Decimal(2),
            (RecipeIngredient("Wood", 1),), output_qty=2,
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Wood": book(1, 1, ask_qty=200, bid_qty=200),
            "Arrow bundle": book(2, 5, ask_qty=500, bid_qty=400),
        }
        result = select_actionable_opportunities(
            [recipe], graph, books, tax_rate=Decimal(0),
            top_n=5, max_batch=500, now=1000,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].crafts, 200)
        self.assertEqual(result[0].q_opt, 400)
        self.assertEqual(result[0].quote.flag, "GREEN")

    def test_zero_orderbook_liquidity_produces_no_actionable_batch(self) -> None:
        recipe = CraftingRecipe(
            "empty", "Empty item", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Input": book(1, 1, ask_qty=0, bid_qty=0),
            "Empty item": book(2, 5, ask_qty=0, bid_qty=0),
        }
        self.assertEqual(
            select_actionable_opportunities(
                [recipe], graph, books, tax_rate=Decimal(0), now=1000
            ),
            [],
        )

    def test_unbounded_orderbook_capacity_is_capped_by_max_batch(self) -> None:
        recipe = CraftingRecipe(
            "bundle", "Arrow bundle", Decimal(1),
            (RecipeIngredient("Wood", 1),), output_qty=2,
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Wood": book(
                1, 1, ask_qty=MAX_UNBOUNDED_CRAFTS,
                bid_qty=MAX_UNBOUNDED_CRAFTS,
            ),
            "Arrow bundle": book(
                2, 5, ask_qty=MAX_UNBOUNDED_CRAFTS,
                bid_qty=MAX_UNBOUNDED_CRAFTS * 2,
            ),
        }
        result = select_actionable_opportunities(
            [recipe], graph, books, tax_rate=Decimal(0), max_batch=500, now=1000
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].q_opt, 500)

    def test_expanded_path_wins_when_direct_buy_is_unprofitable(self) -> None:
        ingot = CraftingRecipe(
            "ingot", "Ingot", Decimal(2), (RecipeIngredient("Ore", 1),)
        )
        plate = CraftingRecipe(
            "plate", "Plate", Decimal(3), (RecipeIngredient("Ingot", 1),)
        )
        graph = validate_recipe_graph([ingot, plate])
        books = {
            "Ore": book(10, 9),
            "Ingot": book(100, 90),
            "Plate": book(15, 20),
        }
        quotes = [
            evaluate_depth_path(plate, graph, books, 1, path, Decimal(0))
            for path in ("direct", "expanded")
        ]
        self.assertLess(quotes[0].net_profit or Decimal(0), Decimal(0))
        self.assertGreater(quotes[1].net_profit or Decimal(0), Decimal(0))
        result = select_actionable_opportunities(
            [plate], graph, books, tax_rate=Decimal(0), max_batch=1, now=1000
        )
        self.assertEqual(result[0].path, "expanded")
        self.assertEqual(result[0].requirements, {"Ore": 1})
        self.assertEqual(result[0].intermediate_steps, (("Ingot", 1),))

    def test_stale_book_older_than_180_seconds_is_excluded(self) -> None:
        recipe = CraftingRecipe(
            "stale", "Stale output", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Input": book(1, 1, fetched_at=700),
            "Stale output": book(2, 5, fetched_at=1000),
        }
        result = select_actionable_opportunities(
            [recipe], graph, books, tax_rate=Decimal(0), now=1000
        )
        self.assertEqual(result, [])

    def test_stale_path_rejection_is_reported_in_selection_diagnostics(self) -> None:
        recipe = CraftingRecipe(
            "stale", "Stale output", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Input": book(1, 1, fetched_at=700),
            "Stale output": book(2, 5, fetched_at=1000),
        }
        diagnostics: dict[str, int] = {}
        result = select_actionable_opportunities(
            [recipe],
            graph,
            books,
            tax_rate=Decimal(0),
            now=1000,
            diagnostics=diagnostics,
        )
        self.assertEqual(result, [])
        self.assertEqual(diagnostics["recipes_considered"], 1)
        self.assertEqual(diagnostics["recipes_without_fresh_path"], 1)
        self.assertEqual(diagnostics["opportunities_found"], 0)

    def test_book_freshness_metrics_distinguish_stale_missing_and_invalid(self) -> None:
        books = {
            "Fresh": book(1, 1, fetched_at=950),
            "Stale": book(1, 1, fetched_at=700),
            "Missing": {"sell_levels": [], "buy_levels": []},
            "Invalid": {"sell_levels": [], "buy_levels": [], "fetched_at": "bad"},
            "Future": {"sell_levels": [], "buy_levels": [], "fetched_at": 1010},
        }
        metrics = book_freshness_metrics(books, now=1000, max_age_seconds=180)
        self.assertEqual(metrics["book_count"], 5)
        self.assertEqual(metrics["stale_count"], 1)
        self.assertEqual(metrics["missing_timestamp_count"], 1)
        self.assertEqual(metrics["invalid_timestamp_count"], 1)
        self.assertEqual(metrics["future_timestamp_count"], 1)
        self.assertEqual(metrics["min_age_seconds"], -10)
        self.assertEqual(metrics["max_age_seconds"], 300)


    def test_stale_expanded_legs_do_not_block_a_fresh_direct_path(self) -> None:
        bar = CraftingRecipe(
            "bar", "Bar", Decimal(1), (RecipeIngredient("Ore", 1),)
        )
        sword = CraftingRecipe(
            "sword", "Sword", Decimal(1), (RecipeIngredient("Bar", 1),)
        )
        graph = validate_recipe_graph([bar, sword])
        books = {
            "Ore": book(1, 1),
            "Bar": book(2, 2),
            "Sword": book(3, 10),
        }
        books["Ore"]["fetched_at"] = 700
        result = select_actionable_opportunities(
            [sword], graph, books, tax_rate=Decimal(0), now=1000
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].path, "direct")

    def test_stale_recipe_books_are_rejected_before_depth_evaluation(self) -> None:
        recipe = CraftingRecipe(
            "stale", "Stale item", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        graph = validate_recipe_graph([recipe])
        books = {"Input": book(1, 1), "Stale item": book(2, 5)}
        for cached_book in books.values():
            cached_book.pop("fetched_at", None)
        with patch(
            "idleclans_market_flipper.crafting_fast_scan.evaluate_depth_path"
        ) as evaluate:
            result = select_actionable_opportunities(
                [recipe], graph, books, tax_rate=Decimal(0), now=1000
            )
        self.assertEqual(result, [])
        evaluate.assert_not_called()

    def test_books_fresh_rejects_missing_invalid_stale_and_future_timestamps(self) -> None:
        self.assertTrue(_books_fresh([], {}, now=1000, max_age_seconds=180))
        self.assertFalse(_books_fresh(["Input"], {}, now=1000, max_age_seconds=180))
        self.assertFalse(
            _books_fresh(
                ["Input"], {"Input": None}, now=1000, max_age_seconds=180
            )
        )
        for fetched_at in (None, "invalid", 700, 1006):
            with self.subTest(fetched_at=fetched_at):
                self.assertFalse(
                    _books_fresh(
                        ["Input"],
                        {"Input": {"fetched_at": fetched_at}},
                        now=1000,
                        max_age_seconds=180,
                    )
                )
        self.assertTrue(
            _books_fresh(
                ["Input"],
                {"Input": {"fetched_at": 820}},
                now=1000,
                max_age_seconds=180,
            )
        )

    def test_invalid_selection_limits_and_too_small_output_batch(self) -> None:
        recipe = CraftingRecipe(
            "bundle", "Arrow bundle", Decimal(1),
            (RecipeIngredient("Wood", 1),), output_qty=2,
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Wood": book(1, 1),
            "Arrow bundle": book(2, 5),
        }
        with self.assertRaises(ValueError):
            select_actionable_opportunities(
                [recipe], graph, books, tax_rate=Decimal(0), top_n=0
            )
        with self.assertRaises(ValueError):
            select_actionable_opportunities(
                [recipe], graph, books, tax_rate=Decimal(0), max_batch=0
            )
        self.assertEqual(
            select_actionable_opportunities(
                [recipe], graph, books, tax_rate=Decimal(0), max_batch=1
            ),
            [],
        )

    def test_instant_craft_sort_uses_net_profit_when_hourly_rate_is_missing(self) -> None:
        recipe = CraftingRecipe(
            "instant", "Instant item", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Input": book(1, 1),
            "Instant item": book(2, 5),
        }
        selected = select_actionable_opportunities(
            [recipe], graph, books, tax_rate=Decimal(0), now=1000
        )
        self.assertEqual(len(selected), 1)
        base = selected[0]
        instant_quote = replace(
            base.quote, gp_per_hour=None, net_profit=Decimal(12)
        )
        richer_instant_quote = replace(
            base.quote, gp_per_hour=None, net_profit=Decimal(20)
        )
        timed_quote = replace(
            base.quote, gp_per_hour=Decimal(50), net_profit=Decimal(10)
        )
        instant = replace(base, quote=instant_quote)
        richer_instant = replace(base, quote=richer_instant_quote)
        timed = replace(base, quote=timed_quote)
        self.assertEqual(
            _quote_score(instant_quote),
            (Decimal("-Infinity"), Decimal(12)),
        )
        self.assertLess(_opportunity_sort_key(richer_instant), _opportunity_sort_key(instant))
        self.assertLess(_opportunity_sort_key(timed), _opportunity_sort_key(instant))

    def test_no_profit_and_non_green_quotes_are_not_actionable(self) -> None:
        recipe = CraftingRecipe(
            "loss", "Loss item", Decimal(1),
            (RecipeIngredient("Input", 1),),
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Input": book(10, 9),
            "Loss item": book(2, 1),
        }
        result = select_actionable_opportunities(
            [recipe], graph, books, tax_rate=Decimal(0), now=1000
        )
        self.assertEqual(result, [])


class ActionableDiscordTests(unittest.TestCase):
    def _opportunity(self, name: str = "Test potion", profit: int = 80) -> ActionableOpportunity:
        recipe = CraftingRecipe(
            f"recipe-{name}", name, Decimal(2),
            (RecipeIngredient("Herb", 2),), output_qty=2,
        )
        graph = validate_recipe_graph([recipe])
        books = {
            "Herb": book(10, 8),
            name: book(30, 50),
        }
        result = select_actionable_opportunities(
            [recipe], graph, books, tax_rate=Decimal(0), now=1000
        )
        self.assertTrue(result)
        if profit != 80:
            quote = replace(result[0].quote, net_profit=Decimal(profit))
            return replace(result[0], quote=quote)
        return result[0]

    def test_one_embed_top_five_has_actionable_steps_and_no_technical_fields(self) -> None:
        opportunities = [
            self._opportunity(f"Potion {index}", 100 - index)
            for index in range(7)
        ]
        payloads = build_actionable_profit_payloads(
            opportunities,
            tax_rate=Decimal("0.01"),
            scan_seconds=3.2,
            top_n=5,
            run_at="2026-11-18T22:00:00+00:00",
        )
        self.assertEqual(len(payloads), 1)
        embeds = payloads[0]["embeds"]
        self.assertEqual(len(embeds), 1)
        self.assertEqual(len(embeds[0]["fields"]), 5)
        self.assertTrue(embeds[0]["title"].startswith("📊 Idle Clans"))
        self.assertIn(
            "Czas przebiegu: 2026-11-18T22:00:00+00:00",
            embeds[0]["description"],
        )
        self.assertIn("Zrób teraz:", embeds[0]["fields"][0]["value"])
        self.assertIn("Wyłóż:", embeds[0]["fields"][0]["value"])
        self.assertIn("Krok po kroku:", embeds[0]["fields"][0]["value"])
        self.assertIn("× Potion 0", embeds[0]["fields"][0]["value"])
        rendered = json.dumps(embeds, ensure_ascii=False)
        for technical in ("bottleneck_side", "zero_buyable_qty", "delta: n/a", "item_id"):
            self.assertNotIn(technical, rendered)

    def test_zero_opportunities_produce_no_discord_payload(self) -> None:
        self.assertEqual(
            build_actionable_profit_payloads(
                [], tax_rate=Decimal(0), scan_seconds=1.0
            ),
            [],
        )

    def test_yellow_and_red_opportunities_are_hidden(self) -> None:
        green = self._opportunity("Green potion")
        yellow = replace(
            green,
            quote=replace(green.quote, flag="YELLOW"),
        )
        red = replace(
            green,
            quote=replace(green.quote, flag="RED"),
        )
        payloads = build_actionable_profit_payloads(
            [green, yellow, red], tax_rate=Decimal(0), scan_seconds=1.0
        )
        self.assertEqual(len(payloads), 1)
        self.assertEqual(len(payloads[0]["embeds"][0]["fields"]), 1)
        self.assertIn("Green potion", payloads[0]["embeds"][0]["fields"][0]["name"])

    def test_top_n_parameter_is_validated(self) -> None:
        for invalid_top_n in (0, 6):
            with self.subTest(top_n=invalid_top_n), self.assertRaises(ValueError):
                build_actionable_profit_payloads(
                    [], tax_rate=Decimal(0), scan_seconds=1.0, top_n=invalid_top_n
                )


if __name__ == "__main__":
    unittest.main()
