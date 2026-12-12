"""Regression checks for the isolated HELM player inventory ledger."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import tools.helm_dashboard as helm_dashboard_module
import tools.helm_inventory as inventory_module
from tools.helm_dashboard_storage import connect_read_only, market_history_status
from tools.helm_inventory import (
    cached_tax,
    decide,
    history_reference,
    init_inventory,
    init_market_cache,
    liquidation_advice,
    load_trade_history,
    normalize_tax,
    parse_trade_history,
    percentiles,
    recipe_catalog,
    replace_item_catalog,
    save_tax,
    save_trade_history,
    seed_recipe_catalog,
    sell_inventory,
    sweep_bids,
    undo_sale,
    upsert_inventory,
)
from tools.market_flipper import persist_helm_market_tax


class InventoryLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.helm_db = Path(self.temporary.name) / "helm.sqlite"
        self.cache_db = Path(self.temporary.name) / "cache.sqlite"
        self.history_db = Path(self.temporary.name) / "market_history.db"
        init_inventory(self.helm_db)
        init_market_cache(self.cache_db)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_tax_normalization_validation_cache_ttl_and_fallback(self) -> None:
        self.assertEqual(normalize_tax(5), Decimal("0.05"))
        self.assertEqual(normalize_tax("100"), Decimal("1"))
        for invalid in (None, "NaN", "Infinity", -1, 101):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_tax(invalid)
        now = datetime(2026, 11, 24, tzinfo=UTC)
        self.assertEqual(cached_tax(self.cache_db, now=now)["rate"], Decimal("0.05"))
        save_tax(self.cache_db, "7.5", now=now)
        self.assertEqual(cached_tax(self.cache_db, now=now + timedelta(seconds=10))["rate"], Decimal("0.075"))
        stale = cached_tax(self.cache_db, now=now + timedelta(hours=2))
        self.assertEqual(stale["source"], "stale_cache")
        self.assertEqual(stale["rate"], Decimal("0.075"))
        self.assertEqual(stale["fallback_reason"], "cache_expired")

    def test_inventory_closes_connections_after_success_and_error(self) -> None:
        connections: list[sqlite3.Connection] = []
        original_connect = inventory_module._connect

        def tracked_connect(path: str | Path) -> sqlite3.Connection:
            connection = original_connect(path)
            connections.append(connection)
            return connection

        with patch.object(inventory_module, "_connect", side_effect=tracked_connect):
            upsert_inventory(self.helm_db, 17, "Pine plank", 10)
            with self.assertRaises(ValueError):
                sell_inventory(self.helm_db, 999, 1, "1", Decimal("0.05"))

        self.assertEqual(len(connections), 2)
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

    def test_flipper_tax_is_synchronized_to_helm_cache_without_inventory(self) -> None:
        report = {"settings": {"sell_tax_percentage": 1.0}}
        persist_helm_market_tax(report, str(self.cache_db))
        tax = cached_tax(self.cache_db)
        self.assertEqual(tax["rate"], Decimal("0.01"))
        self.assertEqual(tax["source"], "api_cache")
        self.assertIsNone(tax["fallback_reason"])

    def test_flipper_report_without_tax_does_not_overwrite_cached_rate(self) -> None:
        now = datetime(2026, 11, 24, tzinfo=UTC)
        save_tax(self.cache_db, "2", now=now)
        persisted = persist_helm_market_tax({"settings": {}}, str(self.cache_db))
        self.assertFalse(persisted)
        tax = cached_tax(self.cache_db, now=now)
        self.assertEqual(tax["rate"], Decimal("0.02"))
        self.assertEqual(tax["source"], "api_cache")

    def test_tax_fallback_reports_missing_and_invalid_cache_reasons(self) -> None:
        now = datetime(2026, 11, 24, tzinfo=UTC)
        missing = cached_tax(self.cache_db, now=now)
        self.assertEqual(missing["source"], "fallback")
        self.assertEqual(missing["fallback_reason"], "cache_missing")
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_market_settings(setting_key,setting_value,fetched_at) "
                "VALUES('sell_tax_rate','NaN',?)",
                (now.isoformat(),),
            )
        invalid = cached_tax(self.cache_db, now=now)
        self.assertEqual(invalid["source"], "fallback")
        self.assertEqual(invalid["fallback_reason"], "cache_invalid")
        self.assertEqual(invalid["rate"], Decimal("0.05"))

    def test_inventory_ledger_and_market_cache_are_separate(self) -> None:
        with sqlite3.connect(self.helm_db) as inventory_db:
            inventory_tables = {row[0] for row in inventory_db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        with sqlite3.connect(self.cache_db) as cache_db:
            cache_tables = {row[0] for row in cache_db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("player_inventory", inventory_tables)
        self.assertIn("player_inventory_sales", inventory_tables)
        self.assertNotIn("helm_market_settings", inventory_tables)
        self.assertIn("helm_market_settings", cache_tables)
        self.assertIn("helm_item_catalog", cache_tables)
        self.assertIn("helm_inventory_books", cache_tables)

    def test_recipe_catalog_fallback_and_atomic_metadata_refresh(self) -> None:
        recipe_path = Path(__file__).resolve().parents[1] / "data" / "crafting_recipes.json"
        fallback = recipe_catalog(recipe_path)
        self.assertTrue(fallback)
        self.assertTrue(any(row["item_name"] == "Chestnut plank" for row in fallback))
        seed_recipe_catalog(self.cache_db, recipe_path)
        with sqlite3.connect(self.cache_db) as connection:
            before = connection.execute("SELECT COUNT(*) FROM helm_item_catalog").fetchone()[0]
        self.assertEqual(replace_item_catalog(self.cache_db, []), 0)
        with sqlite3.connect(self.cache_db) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM helm_item_catalog").fetchone()[0], before)
        self.assertEqual(replace_item_catalog(self.cache_db, [
            {"id": 101, "name": "Spruce Plank", "tradeable": True, "discontinued": False},
        ]), 1)
        with sqlite3.connect(self.cache_db) as connection:
            row = connection.execute("SELECT item_name,tradeable,discontinued FROM helm_item_catalog WHERE item_id=101").fetchone()
        self.assertEqual(row, ("Spruce Plank", 1, 0))

    def test_inventory_alert_requires_timestamped_api_tax(self) -> None:
        self.assertTrue(helm_dashboard_module._inventory_tax_allows_alert({
            "source": "api_cache", "fetched_at": "2026-12-12T12:00:00+00:00",
        }))
        for tax_info in (
            {"source": "api_cache", "fetched_at": None},
            {"source": "stale_cache", "fetched_at": "2026-12-12T11:00:00+00:00"},
            {"source": "fallback", "fetched_at": None},
        ):
            with self.subTest(tax_info=tax_info):
                self.assertFalse(helm_dashboard_module._inventory_tax_allows_alert(tax_info))

    def test_inventory_book_refresh_fetches_missing_and_expired_books_only(self) -> None:
        upsert_inventory(self.helm_db, 17, "Pine plank", 10)
        now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
        calls: list[str] = []

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object) -> object:
            calls.append(path)
            if path == "/api/Items/metadata":
                return [{"id": 17, "name": "Pine plank", "tradeable": True, "discontinued": False}]
            if "/prices/history/" in path:
                return [{"itemId": 17, "timestamp": now.isoformat(),
                         "averagePrice": 105, "tradeVolume": 50,
                         "lowesSellPrice": 100, "highestSellPrice": 110}]
            return {
                "itemId": 17,
                "highestBuyPricesWithVolume": [{"key": "100", "value": "5"}],
                "lowestSellPricesWithVolume": [{"key": "110", "value": "4"}],
            }

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            self.assertEqual(helm_dashboard_module._refresh_inventory_market_data(now=now), 1)
            self.assertEqual(len(calls), 3)
            with sqlite3.connect(self.cache_db) as connection:
                first = connection.execute(
                    "SELECT bids_json,captured_at FROM helm_inventory_books WHERE item_id=17"
                ).fetchone()
            self.assertEqual(first[0], '[{"price": "100", "quantity": "5"}]')
            self.assertEqual(first[1], now.isoformat())
            history = load_trade_history(self.cache_db, 17)
            self.assertEqual(history["status"], "OK")
            self.assertEqual(history["row_count"], 1)

            calls.clear()
            self.assertEqual(
                helm_dashboard_module._refresh_inventory_market_data(
                    now=now + timedelta(seconds=60)
                ),
                0,
            )
            self.assertEqual(calls, [])

            self.assertEqual(
                helm_dashboard_module._refresh_inventory_market_data(
                    now=now + timedelta(seconds=helm_dashboard_module.INVENTORY_BOOK_TTL_SECONDS + 1)
                ),
                1,
            )
            self.assertEqual(len(calls), 2)

    def test_inventory_book_refresh_failure_preserves_last_known_good_cache(self) -> None:
        upsert_inventory(self.helm_db, 18, "Spruce plank", 7)
        captured_at = "2026-11-25T11:00:00+00:00"
        original_bids = '[{"price": "90", "quantity": "3"}]'
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?)",
                (18, original_bids, "[]", captured_at),
            )

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object) -> object:
            if path == "/api/Items/metadata":
                return [{"id": 18, "name": "Spruce plank", "tradeable": True, "discontinued": False}]
            raise OSError("simulated market API outage")

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            refreshed = helm_dashboard_module._refresh_inventory_market_data(
                now=datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
            )
        self.assertEqual(refreshed, 0)
        with sqlite3.connect(self.cache_db) as connection:
            cached = connection.execute(
                "SELECT bids_json,captured_at FROM helm_inventory_books WHERE item_id=18"
            ).fetchone()
        self.assertEqual(cached, (original_bids, captured_at))


    def test_bid_sweep_uses_depth_and_never_invents_liquidity(self) -> None:
        levels = [{"price": "100", "quantity": "2"}, {"price": "80", "quantity": "3"}]
        result = sweep_bids(levels, 4, Decimal("0.05"))
        self.assertEqual(result["q_sellable"], 4)
        self.assertEqual(result["net_proceeds"], Decimal("342.00"))
        self.assertEqual(result["net_average"], Decimal("85.50"))
        shallow = sweep_bids(levels, 9, Decimal("0"))
        self.assertEqual(shallow["q_sellable"], 5)
        empty = sweep_bids([], 9, Decimal("0.05"))
        self.assertEqual(empty["total_bid_qty"], 0)
        self.assertIsNone(empty["net_average"])
        self.assertEqual(empty["net_proceeds"], 0)

    def test_fail_closed_transitions_and_transient_low_data_preserves_hysteresis(self) -> None:
        stats = {"data_quality": "OK", "p50": Decimal("50"), "p60": Decimal("60"),
                 "p75": Decimal("75"), "p85": Decimal("85")}
        strong = decide(quantity=5, levels=[{"price": "90", "quantity": "5"}],
                        stats=stats, tax=Decimal("0"))
        self.assertEqual(strong["signal_state"], "SELL_NOW_STRONG")
        self.assertEqual(strong["q_max"], 5)
        no_bid = decide(quantity=5, levels=[], stats=stats, tax=Decimal("0"))
        self.assertEqual(no_bid["q_max"], 0)
        self.assertEqual(no_bid["signal_state"], "HOLD")
        uncertain = decide(quantity=5, levels=[], stats={**stats, "data_quality": "LOW_CONFIDENCE"},
                            tax=Decimal("0"), previous_state="SELL_NOW", alert_armed=False)
        self.assertEqual(uncertain["signal_state"], "SELL_NOW")
        self.assertFalse(uncertain["alert_armed"])

    def test_percentiles_use_read_only_offer_history_and_quality_sample_count(self) -> None:
        with sqlite3.connect(self.history_db) as connection:
            connection.execute("CREATE TABLE price_history(item_id INTEGER,timestamp TEXT,lowest_sell TEXT)")
            now = datetime(2026, 11, 24, tzinfo=UTC)
            for index in range(12):
                connection.execute("INSERT INTO price_history VALUES(?,?,?)",
                                   (17, (now - timedelta(hours=index)).isoformat(), str(100 + index)))
        result = percentiles(self.history_db, 17, now=now)
        self.assertEqual(result["history_status"], "ok")
        self.assertEqual(result["data_quality"], "LOW_CONFIDENCE")
        self.assertEqual(result["samples"], 12)
        self.assertEqual(result["window_days"], 7)
        self.assertIsInstance(result["p75"], Decimal)

    def test_trade_history_parser_distinguishes_empty_partial_and_error_shapes(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        sample = {"itemId": 17, "timestamp": "2026-12-12T11:30:00Z",
                  "averagePrice": 110, "tradeVolume": 25,
                  "lowesSellPrice": 100, "highestSellPrice": 120}
        parsed = parse_trade_history([sample], 17, available_at=now)
        self.assertEqual(parsed["status"], "OK")
        self.assertEqual(parsed["buckets"][0]["lowest_sell_price"], "100")
        partial = parse_trade_history([sample, {"itemId": 17}], 17, available_at=now)
        self.assertEqual(partial["status"], "PARTIAL")
        self.assertEqual(parse_trade_history([], 17, available_at=now)["status"], "MISSING")
        with self.assertRaises(ValueError):
            parse_trade_history({"17": [sample]}, 17, available_at=now)

    def test_history_cache_is_idempotent_and_reference_is_bucket_mean_not_percentile(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        payload = [
            {"itemId": 17, "timestamp": "2026-12-12T11:00:00Z", "averagePrice": 100,
             "tradeVolume": 1000, "lowesSellPrice": 80, "highestSellPrice": 150},
            {"itemId": 17, "timestamp": "2026-12-12T11:30:00Z", "averagePrice": 10000,
             "tradeVolume": 1, "lowesSellPrice": 9000, "highestSellPrice": 11000},
        ]
        result = parse_trade_history(payload, 17, available_at=now)
        save_trade_history(self.cache_db, result)
        save_trade_history(self.cache_db, result)
        loaded = load_trade_history(self.cache_db, 17)
        self.assertEqual(loaded["row_count"], 2)
        reference = history_reference(loaded, Decimal("0.05"), now=now)
        expected = (Decimal("100") * 1000 + Decimal("10000")) / 1001
        self.assertEqual(reference["historical_bucket_mean_gross_gp"], expected)
        self.assertNotEqual(reference["historical_bucket_mean_gross_gp"], Decimal("10000"))
        self.assertEqual(reference["trade_volume"], Decimal("1001"))

    def test_liquidation_advice_separates_partial_coverage_and_profiles(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        history = parse_trade_history([
            {"itemId": 17, "timestamp": "2026-12-12T11:30:00Z", "averagePrice": 100,
             "tradeVolume": 50, "lowesSellPrice": 110, "highestSellPrice": 130},
        ], 17, available_at=now)
        common = {"quantity": 200, "bids": [{"price": "100", "quantity": "180"}],
                  "asks": [{"price": "115", "quantity": "10"}, {"price": "120", "quantity": "20"}],
                  "tax": Decimal("0.05"), "history": history, "book_status": "fresh",
                  "tradeable": True, "now": now}
        balanced = liquidation_advice(**common, profile="BALANCED")
        patient = liquidation_advice(**common, profile="PATIENT")
        self.assertEqual(balanced["covered_quantity"], 180)
        self.assertEqual(balanced["uncovered_quantity"], 20)
        self.assertEqual(balanced["liquidity_status"], "PARTIAL")
        self.assertEqual(balanced["recommendation"], "REDUCE")
        self.assertEqual(patient["recommendation"], "LIST")
        self.assertEqual(patient["observed_competitive_ask_gp"], Decimal("115"))
        stale_tax = liquidation_advice(**{**common, "tax_status": "STALE"}, profile="FAST CASH")
        self.assertIsNone(stale_tax["quick_liquidation_covered_net_gp"])

    def test_history_cache_accumulates_seven_day_window_and_expires_old_buckets(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        old = parse_trade_history([
            {"itemId": 17, "timestamp": "2026-12-04T11:00:00Z", "averagePrice": 80,
             "tradeVolume": 4},
        ], 17, available_at=now - timedelta(days=7, hours=1))
        recent = parse_trade_history([
            {"itemId": 17, "timestamp": "2026-12-12T11:00:00Z", "averagePrice": 100,
             "tradeVolume": 10},
        ], 17, available_at=now)
        save_trade_history(self.cache_db, old)
        save_trade_history(self.cache_db, recent)
        loaded = load_trade_history(self.cache_db, 17)
        self.assertEqual(len(loaded["buckets"]), 1)
        self.assertEqual(loaded["buckets"][0]["average_price"], "100")

    def test_trend_and_three_way_advice_distinguish_rising_falling_flat_and_warmup(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)

        def make_history(recent_price: int, prior_price: int | None) -> dict[str, Any]:
            rows = [{"itemId": 17, "timestamp": "2026-12-12T11:00:00Z",
                     "averagePrice": recent_price, "tradeVolume": 100}]
            if prior_price is not None:
                rows.append({"itemId": 17, "timestamp": "2026-12-08T11:00:00Z",
                             "averagePrice": prior_price, "tradeVolume": 100})
            return parse_trade_history(rows, 17, available_at=now)

        bid = [{"price": 90, "quantity": 100}]
        common = {"quantity": 100, "bids": bid, "asks": [{"price": 110, "quantity": 100}],
                  "tax": Decimal("0.05"), "book_status": "fresh", "tradeable": True, "now": now}
        rising = liquidation_advice(**common, history=make_history(120, 100))
        falling = liquidation_advice(**common, history=make_history(80, 100))
        flat = liquidation_advice(**common, history=make_history(100, 100))
        warming = liquidation_advice(**common, history=make_history(100, None))
        self.assertEqual(rising["trend_status"], "UP")
        self.assertEqual(rising["recommended_action"], "HOLD")
        self.assertEqual(falling["trend_status"], "DOWN")
        self.assertEqual(falling["recommended_action"], "SELL_NOW")
        self.assertEqual(flat["trend_status"], "FLAT")
        self.assertEqual(flat["recommended_action"], "LIST_AND_WAIT")
        self.assertEqual(warming["trend_status"], "WARMING_UP")
        self.assertEqual(warming["recommended_action"], "LIST_AND_WAIT")
        missing = liquidation_advice(**common, history={"status": "MISSING", "buckets": []})
        self.assertEqual(missing["recommended_action"], "INSUFFICIENT_DATA")

    def test_read_only_connection_encodes_special_path_characters(self) -> None:
        database = Path(self.temporary.name) / "market history #1?.db"
        connection = sqlite3.connect(database)
        try:
            connection.execute("CREATE TABLE sample(value TEXT)")
            connection.execute("INSERT INTO sample(value) VALUES ('readable')")
            connection.commit()
        finally:
            connection.close()
        connection = connect_read_only(database)
        try:
            self.assertEqual(connection.execute("SELECT value FROM sample").fetchone()["value"], "readable")
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("CREATE TABLE forbidden(value TEXT)")
        finally:
            connection.close()

    def test_history_status_exposes_safe_sqlite_diagnostics(self) -> None:
        database = Path(self.temporary.name) / "invalid-history.db"
        database.write_text("not a sqlite database", encoding="utf-8")
        result = market_history_status(database)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["error_type"], "DatabaseError")
        self.assertEqual(result["sqlite_errorname"], "SQLITE_NOTADB")
        self.assertNotIn(str(database), str(result))

    def test_missing_history_is_not_created_and_inventory_fails_closed(self) -> None:
        database = Path(self.temporary.name) / "missing history.db"
        stats = percentiles(database, 17, now=datetime(2026, 11, 24, tzinfo=UTC))
        self.assertFalse(database.exists())
        self.assertEqual(stats["history_status"], "unavailable")
        self.assertEqual(stats["data_quality"], "HISTORY_UNAVAILABLE")
        self.assertIsNone(stats["samples"])
        advice = decide(
            quantity=5,
            levels=[{"price": "200", "quantity": 5}],
            stats=stats,
            tax=Decimal("0.05"),
            previous_state="SELL_NOW",
        )
        self.assertEqual(advice["signal_state"], "HOLD")

    def test_inventory_upsert_sets_exact_quantity_preserves_metadata_and_keeps_sales_separate(self) -> None:
        upsert_inventory(self.helm_db, 91, "Ore", 20)
        with sqlite3.connect(self.helm_db) as connection:
            connection.execute(
                "UPDATE player_inventory SET signal_state='LIMIT_SELL',data_quality='OK',"
                "alert_armed=0,last_alert_at=?,added_at=? WHERE item_id=?",
                ("2026-11-20T10:00:00+00:00", "2026-11-01T10:00:00+00:00", 91),
            )

        sale_id = sell_inventory(self.helm_db, 91, 5, "125.50", Decimal("0.05"))
        upsert_inventory(self.helm_db, 91, "Ore corrected", 12)

        with sqlite3.connect(self.helm_db) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT item_name,quantity,signal_state,data_quality,alert_armed,"
                "last_alert_at,added_at FROM player_inventory WHERE item_id=?",
                (91,),
            ).fetchone()
            sales = connection.execute(
                "SELECT id,quantity_sold,net_total_gp,undone_at "
                "FROM player_inventory_sales WHERE item_id=?",
                (91,),
            ).fetchall()

        self.assertIsNotNone(row)
        self.assertEqual(
            tuple(row),
            (
                "Ore corrected",
                12,
                "LIMIT_SELL",
                "OK",
                0,
                "2026-11-20T10:00:00+00:00",
                "2026-11-01T10:00:00+00:00",
            ),
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(tuple(sales[0]), (sale_id, 5, "125.50", None))

        self.assertTrue(undo_sale(self.helm_db, sale_id))
        with sqlite3.connect(self.helm_db) as connection:
            restored = connection.execute(
                "SELECT quantity FROM player_inventory WHERE item_id=?", (91,)
            ).fetchone()
        self.assertEqual(restored[0], 17)

        upsert_inventory(self.helm_db, 91, "Ore corrected", 0)
        with sqlite3.connect(self.helm_db) as connection:
            removed = connection.execute(
                "SELECT 1 FROM player_inventory WHERE item_id=?", (91,)
            ).fetchone()
            sales_count = connection.execute(
                "SELECT COUNT(*) FROM player_inventory_sales WHERE item_id=?", (91,)
            ).fetchone()[0]
            undone_at = connection.execute(
                "SELECT undone_at FROM player_inventory_sales WHERE id=?", (sale_id,)
            ).fetchone()[0]
        self.assertIsNone(removed)
        self.assertEqual(sales_count, 1)
        self.assertIsNotNone(undone_at)
        self.assertFalse(undo_sale(self.helm_db, sale_id))

    def test_sale_is_atomic_idempotent_and_separate_from_ledger_tables(self) -> None:
        with sqlite3.connect(self.helm_db) as connection:
            connection.execute("CREATE TABLE helm_cycles(cycle_id TEXT PRIMARY KEY)")
            connection.execute("CREATE TABLE helm_buy_tranches(id INTEGER PRIMARY KEY)")
        upsert_inventory(self.helm_db, 9, "Ore", 20)
        sale_id = sell_inventory(self.helm_db, 9, 7, "1234.50", Decimal("0.05"))
        self.assertEqual(undo_sale(self.helm_db, sale_id), True)
        self.assertEqual(undo_sale(self.helm_db, sale_id), False)
        with sqlite3.connect(self.helm_db) as connection:
            quantity = connection.execute("SELECT quantity FROM player_inventory WHERE item_id=9").fetchone()[0]
            cycle_count = connection.execute("SELECT COUNT(*) FROM helm_cycles").fetchone()[0]
            tranche_count = connection.execute("SELECT COUNT(*) FROM helm_buy_tranches").fetchone()[0]
        self.assertEqual(quantity, 20)
        self.assertEqual(cycle_count, 0)
        self.assertEqual(tranche_count, 0)


if __name__ == "__main__":
    unittest.main()
