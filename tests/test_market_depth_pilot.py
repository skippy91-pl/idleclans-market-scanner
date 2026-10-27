import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from analyze_market_depth_pilot import evaluate_candidate_trade, load_snapshots


class MarketDepthPilotAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.entry_time = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        self.entry_depth = {
            "status": "ok",
            "sell_levels": [{"price": 100, "quantity": 1}, {"price": 105, "quantity": 2}],
        }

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
