import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

import market_scanner as scanner


class MarketDepthParserTests(unittest.TestCase):
    def test_parses_and_sorts_top_five_sell_and_buy_levels(self):
        payload = {
            "lowestSellPricesWithVolume": [
                {"key": "110", "value": "3"},
                {"key": 105, "value": 2},
                {"key": 0, "value": 99},
                {"key": 108, "value": "nan"},
            ],
            "highestBuyPricesWithVolume": [
                {"key": 97, "value": 5},
                {"key": 100, "value": 4},
            ],
        }

        result = scanner.parse_market_depth_payload(payload)

        self.assertEqual(result["depth_status"], "ok")
        self.assertEqual(result["top1_sell_price"], 105.0)
        self.assertEqual(result["top1_sell_amount"], 2.0)
        self.assertEqual(result["top1_buy_price"], 100.0)
        self.assertEqual(result["top1_buy_amount"], 4.0)
        self.assertAlmostEqual(result["spread_pct"], (5 / 105) * 100)
        self.assertEqual(result["sell_depth_5_volume"], 5.0)
        self.assertEqual(result["sell_depth_5_cost"], 540.0)
        self.assertEqual(result["buy_depth_5_volume"], 9.0)
        self.assertEqual(result["buy_depth_5_value"], 885.0)

    def test_missing_side_is_partial_and_is_not_fabricated_as_zero(self):
        result = scanner.parse_market_depth_payload({
            "lowestSellPricesWithVolume": [{"key": 120, "value": 2}],
            "highestBuyPricesWithVolume": [],
        })

        self.assertEqual(result["depth_status"], "partial")
        self.assertEqual(result["top1_sell_price"], 120.0)
        self.assertIsNone(result["top1_buy_price"])
        self.assertIsNone(result["spread_pct"])
        self.assertIsNone(result["buy_depth_5_volume"])

    def test_empty_order_book_is_distinct_from_invalid_payload(self):
        empty = scanner.parse_market_depth_payload({
            "lowestSellPricesWithVolume": [],
            "highestBuyPricesWithVolume": [],
        })
        invalid = scanner.parse_market_depth_payload({"unexpected": []})

        self.assertEqual(empty["depth_status"], "empty")
        self.assertEqual(invalid["depth_status"], "invalid_payload")
        self.assertIsNone(empty["top1_sell_price"])
        self.assertIsNone(empty["top1_buy_price"])

    def test_nonempty_but_unparseable_order_levels_are_invalid(self):
        result = scanner.parse_market_depth_payload({
            "lowestSellPricesWithVolume": [{"price": 100, "amount": 10}],
            "highestBuyPricesWithVolume": [],
        })
        self.assertEqual(result["depth_status"], "invalid_payload")

    def test_request_failure_is_recorded_without_fake_quotes(self):
        session = MagicMock()
        session.get.side_effect = requests.Timeout("simulated timeout")

        with patch("idleclans_market_flipper.api.time.sleep"):
            result = scanner.fetch_market_depth_snapshot(session, 42)

        self.assertEqual(result["depth_status"], "request_error")
        self.assertIsNone(result["top1_sell_price"])
        self.assertIsNone(result["top1_buy_price"])
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(
            session.get.call_args.kwargs["timeout"],
            scanner.DEPTH_REQUEST_TIMEOUT_SECONDS,
        )


class MarketDepthSnapshotStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "market_history.db"
        self.previous_db = scanner.DB_FILE
        scanner.DB_FILE = self.db_path
        scanner.init_db()

    def tearDown(self):
        scanner.DB_FILE = self.previous_db
        self.temp.cleanup()

    def test_init_db_adds_separate_table_without_changing_price_history(self):
        with sqlite3.connect(self.db_path) as conn:
            old_columns = [row[1] for row in conn.execute("PRAGMA table_info(price_history)")]
            new_columns = [row[1] for row in conn.execute("PRAGMA table_info(market_depth_snapshots)")]

        self.assertEqual(
            old_columns,
            ["id", "item_id", "timestamp", "lowest_sell", "avg_24h", "volume_24h"],
        )
        self.assertIn("top1_sell_price", new_columns)
        self.assertIn("top1_buy_price", new_columns)
        self.assertIn("sell_depth_5_cost", new_columns)
        self.assertIn("buy_depth_5_value", new_columns)
        self.assertIn("depth_status", new_columns)

    def test_saves_valid_and_missing_depth_values_as_distinct_fields(self):
        scanner.save_market_depth_snapshots([{
            "observed_at_utc": "2026-10-26T00:00:00+00:00",
            "item_id": 42,
            "item_name": "Test item",
            "source_rank": 1,
            "candidate_buy_price": 105.0,
            "avg_24h_price": 150.25,
            "avg_7d_price": 140.75,
            "tax_pct": 1.0,
            "estimated_profit_per_item": 43.7475,
            "estimated_margin_pct": 41.664285714,
            "volume_24h": 25.0,
            "top1_sell_price": 105.0,
            "top1_sell_amount": 2.0,
            "top1_buy_price": None,
            "top1_buy_amount": None,
            "spread_pct": None,
            "sell_depth_5_volume": 2.0,
            "sell_depth_5_cost": 210.0,
            "buy_depth_5_volume": None,
            "buy_depth_5_value": None,
            "depth_status": "partial",
        }])

        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("""
                SELECT item_id, source_rank, candidate_buy_price, top1_sell_price,
                       top1_buy_price, sell_depth_5_cost, buy_depth_5_value, depth_status
                FROM market_depth_snapshots
            """).fetchone()

        self.assertEqual(row, (42, 1, 105.0, 105.0, None, 210.0, None, "partial"))

    def test_empty_batch_does_not_create_rows(self):
        scanner.save_market_depth_snapshots([])
        with sqlite3.connect(self.db_path) as conn:
            count = conn.execute("SELECT COUNT(*) FROM market_depth_snapshots").fetchone()[0]
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
