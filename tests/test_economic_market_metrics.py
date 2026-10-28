import math
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from economic_market_metrics import (  # noqa: E402
    _simulate_fill,
    analyze_economic_snapshots,
    parse_utc,
)


class EconomicMarketMetricsTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        self.snapshots = []
        self.ranking_rows = []
        offsets = (0, 1, 6, 8, 13)
        bids = (99.0, 100.0, 110.0, 98.0, 103.0)
        for index, (offset, bid) in enumerate(zip(offsets, bids)):
            at = self.start + timedelta(hours=offset)
            timestamp = at.isoformat().replace("+00:00", "Z")
            digest = str(index + 1) * 64
            payload = {
                "metadata": {
                    "source_type": "captured_api",
                    "reference_time_utc": timestamp,
                    "endpoint_response_received_utc": {},
                },
                "tax_pct": 1.0,
                "items": [{
                    "itemId": 1,
                    "name": "Synthetic item",
                    "tradeVolume": 100,
                    "market_depth": {
                        "item_id": 1,
                        "status": "ok",
                        "request_started_utc": timestamp,
                        "response_received_utc": timestamp,
                        "sell_levels": [{"price": 100.0, "quantity": 2.0}, {"price": 105.0, "quantity": 5.0}],
                        "buy_levels": [{"price": bid, "quantity": 2.0}],
                    },
                }],
            }
            self.snapshots.append((payload, digest))
            self.ranking_rows.append({
                "snapshot_sha256": digest,
                "item_id": 1,
                "name": "Synthetic item",
                "legacy_rank": 1,
                "candidate_rank": 1,
                "decision": "eligible",
            })
        self.trade = {
            "item_id": 1,
            "item_name": "Synthetic item",
            "quantity": 2,
            "candidate_rank": 1,
            "snapshot_reference_time_utc": self.snapshots[0][0]["metadata"]["reference_time_utc"],
            "snapshot_sha256": self.snapshots[0][1],
        }

    def test_fill_is_depth_bounded_and_reports_average_price(self):
        fill = _simulate_fill(
            [{"price": 100, "quantity": 1}, {"price": 105, "quantity": 2}],
            2,
            side="buy",
        )
        self.assertTrue(fill["fully_filled_in_captured_depth"])
        self.assertEqual(fill["gross_value"], 205.0)
        self.assertEqual(fill["average_fill_price"], 102.5)
        partial = _simulate_fill([{"price": 100, "quantity": 1}], 2, side="buy")
        self.assertFalse(partial["fully_filled_in_captured_depth"])
        self.assertEqual(partial["remaining_quantity"], 1.0)

    def test_reports_negative_and_positive_exit_magnitudes_by_horizon(self):
        report = analyze_economic_snapshots(
            self.snapshots,
            [self.trade],
            self.ranking_rows,
            quantities=(2,),
            horizons_hours=(1, 6, 12),
            exit_shocks_pct=(1.0, 3.0, 5.0),
        )
        by_horizon = report["outcomes_by_quantity_and_horizon"]
        one_hour = by_horizon["q2_h1"]
        six_hours = by_horizon["q2_h6"]
        twelve_hours = by_horizon["q2_h12"]
        self.assertEqual(one_hour["candidate_entries"], 1)
        self.assertEqual(one_hour["matured_entries_with_any_full_exit"], 1)
        self.assertEqual(one_hour["matured_entries_with_profitable_full_exit"], 0)
        self.assertEqual(one_hour["median_best_profit_after_tax_when_full_exit_observed"], -2.0)
        self.assertEqual(six_hours["matured_entries_with_profitable_full_exit"], 1)
        self.assertEqual(six_hours["median_time_to_first_profitable_exit_hours"], 6.0)
        self.assertGreater(six_hours["median_best_capital_velocity_per_hour"], 0)
        self.assertTrue(twelve_hours["matured_fully_filled_entries"] == 1)
        self.assertEqual(report["validation"]["independent_holdout"], "not_run_insufficient_temporal_coverage")

    def test_price_shocks_reduce_exit_value_and_no_tick_is_invented(self):
        report = analyze_economic_snapshots(
            self.snapshots,
            [self.trade],
            self.ranking_rows,
            quantities=(2,),
            horizons_hours=(6,),
            exit_shocks_pct=(1.0, 3.0, 5.0),
        )
        row = report["_horizon_rows"][0]
        self.assertGreater(row["shock_1_full_exit_observations"], 0)
        self.assertGreater(row["shock_1_best_profit_after_tax"], row["shock_3_best_profit_after_tax"])
        self.assertGreater(row["shock_3_best_profit_after_tax"], row["shock_5_best_profit_after_tax"])
        self.assertIn("minimum price tick", report["limitations"][-1])

    def test_invalid_values_and_missing_future_books_are_handled(self):
        self.assertIsNone(parse_utc("2026-10-27T10:00:00"))
        with self.assertRaises(ValueError):
            _simulate_fill([{"price": float("nan"), "quantity": 1}], 1, side="buy")
        broken_trade = dict(self.trade, snapshot_sha256="x" * 64)
        report = analyze_economic_snapshots(
            self.snapshots,
            [broken_trade],
            self.ranking_rows,
            quantities=(2,),
            horizons_hours=(6,),
        )
        self.assertEqual(report["candidate_entry_rows_by_quantity"]["2"], 0)

    def test_too_few_points_are_not_presented_as_reliable_risk_metrics(self):
        one_snapshot = self.snapshots[:1]
        one_rank = self.ranking_rows[:1]
        report = analyze_economic_snapshots(
            one_snapshot,
            [self.trade],
            one_rank,
            quantities=(2,),
            horizons_hours=(1,),
        )
        risk = report["price_risk_rows"][0]
        self.assertEqual(risk["valid_book_points"], 1)
        self.assertEqual(risk["risk_metrics_status"], "insufficient_points")
        self.assertIsNone(risk["max_observed_bid_drawdown_pct"])

    def test_irregular_price_series_produces_unannualized_risk_metrics(self):
        report = analyze_economic_snapshots(
            self.snapshots,
            [self.trade],
            self.ranking_rows,
            quantities=(2,),
            horizons_hours=(12,),
        )
        risk = report["price_risk_rows"][0]
        self.assertEqual(risk["valid_book_points"], 5)
        self.assertIsNotNone(risk["sampled_bid_return_stdev_pct"])
        self.assertGreater(risk["max_observed_bid_drawdown_pct"], 0)
        self.assertIn("irregularly spaced", risk["method_note"])


if __name__ == "__main__":
    unittest.main()
