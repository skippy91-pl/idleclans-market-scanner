import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from analyze_market_depth_pilot import analyze_snapshots, evaluate_candidate_trade, load_snapshots


class MarketDepthPilotAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.entry_time = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        self.entry_depth = {
            "status": "ok",
            "sell_levels": [{"price": 100, "quantity": 1}, {"price": 105, "quantity": 2}],
        }

    def test_analyzer_compares_ranks_and_censors_unmatured_entries(self):
        timestamp = "2026-10-27T10:00:00Z"
        payload = {
            "schema_version": 2,
            "metadata": {
                "name": "captured-test",
                "source_type": "captured_api",
                "reference_time_utc": timestamp,
                "endpoint_response_received_utc": {
                    "responses/market_settings.json": "2026-10-27T10:00:01Z",
                    "responses/items_metadata.json": "2026-10-27T10:00:01Z",
                    "responses/prices_latest.json": "2026-10-27T10:00:02Z",
                    "responses/prices_summary_1d.json": "2026-10-27T10:00:02Z",
                    "responses/prices_history_7d.json": "2026-10-27T10:00:02Z",
                },
            },
            "tax_pct": 1.0,
            "policy": {
                "min_profit_margin_pct": 8.0,
                "min_buy_price": 50,
                "min_daily_volume": 10,
                "anti_pump_multiplier": 1.6,
                "mega_flip_margin_pct": 20.0,
                "top_n": 5,
            },
            "items": [{
                "itemId": 1,
                "name": "Test item",
                "lowestSellPrice": 100,
                "dailyAveragePrice": 200,
                "averagePrice7d": 180,
                "tradeVolume": 100,
                "market_depth": {
                    "status": "ok",
                    "item_id": 1,
                    "best_ask_price": 100,
                    "best_ask_quantity": 10,
                    "best_bid_price": 95,
                    "best_bid_quantity": 10,
                    "sell_levels": [{"price": 100, "quantity": 10}],
                    "buy_levels": [{"price": 95, "quantity": 10}],
                    "request_started_utc": "2026-10-27T10:00:03Z",
                    "response_received_utc": "2026-10-27T10:00:04Z",
                },
            }],
        }
        summary, trades, rank_rows = analyze_snapshots([(payload, "a" * 64)])
        self.assertEqual(summary["ranking_comparison"]["snapshots_compared"], 1)
        self.assertEqual(summary["ranking_comparison"]["unchanged_rank"], 1)
        self.assertEqual(len(rank_rows), 1)
        self.assertEqual(len(trades), 3)
        self.assertTrue(all(row["exit_status"] == "observation_window_censored" for row in trades))
        self.assertEqual(summary["quantities"]["1"]["matured_fully_filled_entries"], 0)

    def test_finds_first_profitable_observed_exit_after_tax(self):
        future = [
            (
                datetime(2026, 10, 27, 11, 0, tzinfo=timezone.utc),
                {"status": "ok", "buy_levels": [{"price": 102, "quantity": 3}]},
                1.0,
            ),
            (
                datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc),
                {"status": "ok", "buy_levels": [{"price": 120, "quantity": 3}]},
                1.0,
            ),
        ]
        result = evaluate_candidate_trade(367, self.entry_depth, self.entry_time, future, 2)
        self.assertEqual(result["entry_status"], "fully_filled")
        self.assertEqual(result["exit_status"], "profitable_exit_observed_within_12h")
        self.assertEqual(result["exit_observation_utc"], "2026-10-27T12:00:00Z")
        self.assertGreater(result["profit_after_tax"], 0)
        self.assertEqual(result["full_exit_quantity_observation_count"], 2)

    def test_incomplete_exit_depth_does_not_claim_a_profit(self):
        future = [
            (
                datetime(2026, 10, 27, 11, 0, tzinfo=timezone.utc),
                {"status": "ok", "buy_levels": [{"price": 150, "quantity": 1}]},
                1.0,
            )
        ]
        result = evaluate_candidate_trade(367, self.entry_depth, self.entry_time, future, 2)
        self.assertEqual(result["entry_status"], "fully_filled")
        self.assertEqual(result["exit_status"], "no_full_exit_quantity_observed")
        self.assertIsNone(result["profit_after_tax"])

    def test_insufficient_entry_depth_suppresses_exit_pnl(self):
        depth = {"status": "ok", "sell_levels": [{"price": 100, "quantity": 1}]}
        result = evaluate_candidate_trade(367, depth, self.entry_time, [], 2)
        self.assertEqual(result["entry_status"], "entry_depth_insufficient")
        self.assertEqual(result["exit_status"], "not_evaluated")
        self.assertIsNone(result["entry_gross_value"])

    def test_short_collection_window_is_censored_not_a_failed_exit(self):
        future = [
            (
                datetime(2026, 10, 27, 11, 0, tzinfo=timezone.utc),
                {"status": "ok", "buy_levels": [{"price": 90, "quantity": 3}]},
                1.0,
            )
        ]
        result = evaluate_candidate_trade(
            367,
            self.entry_depth,
            self.entry_time,
            future,
            1,
            analysis_end_time=self.entry_time + timedelta(hours=3),
        )
        self.assertFalse(result["observation_window_complete"])
        self.assertEqual(result["exit_status"], "observation_window_censored")
        self.assertIsNone(result["profit_after_tax"])

    def test_unobserved_future_book_is_unknown_not_a_failed_sale(self):
        result = evaluate_candidate_trade(367, self.entry_depth, self.entry_time, [], 1)
        self.assertEqual(result["exit_status"], "no_future_depth_observation")
        self.assertIsNone(result["profit_after_tax"])


if __name__ == "__main__":
    unittest.main()
