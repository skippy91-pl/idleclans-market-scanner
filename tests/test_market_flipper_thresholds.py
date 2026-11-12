import csv
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.thresholds import analyze_snapshots, write_reports


def snapshot(captured, roi=10.0, bid_qty=1200, ask_qty=1200, sweep_complete=True):
    bid = 100.0
    tax = 5.0
    ask = (bid * (1 + roi / 100) + bid) / (1 - tax / 100) / 2
    # Explicitly set per-unit net to match requested passive ROI exactly.
    ask = (bid * (1 + roi / 100)) / (1 - tax / 100)
    quantity_scenarios = {}
    for q in (100, 250, 500, 1000):
        quantity_scenarios[str(q)] = {
            "top_level_covers_quantity": min(bid_qty, ask_qty) >= q,
            "immediate_book_sweep": {
                "complete_for_requested_quantity": sweep_complete,
                "buy_through_asks": {"gross_value_for_visible_fill": ask * q},
                "sell_through_bids": {"gross_value_for_visible_fill": bid * q},
            },
        }
    return {
        "path": captured,
        "payload": {
            "captured_at_utc": captured,
            "settings": {"sell_tax_percentage": tax},
            "candidates": [{
                "item_id": 42,
                "name": "Test item",
                "best_bid_price": bid,
                "best_ask_price": ask,
                "best_bid_quantity": bid_qty,
                "best_ask_quantity": ask_qty,
                "net_profit_per_unit": bid * roi / 100,
                "net_margin_pct": roi,
                "quantity_scenarios": quantity_scenarios,
            }],
        },
    }


class ThresholdAnalysisTests(unittest.TestCase):
    def test_threshold_boundaries_and_quantity_coverage(self):
        report = analyze_snapshots([snapshot("t1", roi=10, bid_qty=500, ask_qty=1000)])
        summaries = {(x["threshold_pct"], x["quantity"]): x for x in report["summaries"]}
        self.assertEqual(summaries[(5.0, 100)]["candidate_observations"], 1)
        self.assertEqual(summaries[(10.0, 100)]["candidate_observations"], 1)
        self.assertEqual(summaries[(15.0, 100)]["candidate_observations"], 0)
        self.assertEqual(summaries[(5.0, 500)]["candidate_observations"], 1)
        self.assertEqual(summaries[(5.0, 1000)]["candidate_observations"], 0)

    def test_sweep_is_separate_and_taxed(self):
        report = analyze_snapshots([snapshot("t1", roi=10)])
        row = next(x for x in report["observations"] if x["threshold_pct"] == 5 and x["quantity"] == 100)
        self.assertTrue(row["sweep_valid"])
        self.assertLess(row["sweep_net_profit"], 0)
        self.assertTrue(row["passive_qualifies"])

    def test_incomplete_sweep_is_not_zero(self):
        report = analyze_snapshots([snapshot("t1", sweep_complete=False)])
        row = next(x for x in report["observations"] if x["quantity"] == 100)
        self.assertFalse(row["sweep_valid"])
        self.assertIsNone(row["sweep_net_profit"])

    def test_stability_matches_item_ids_across_snapshots(self):
        report = analyze_snapshots([snapshot("t1", roi=10), snapshot("t2", roi=12), snapshot("t3", roi=8)])
        item = next(x for x in report["stability"] if x["item_id"] == 42)
        self.assertEqual(item["observed_snapshots"], 3)
        self.assertEqual(item["possible_snapshots"], 3)
        self.assertEqual(item["min_roi_pct"], 8)
        self.assertEqual(item["max_roi_pct"], 12)

    def test_report_exports_all_observations_to_csv(self):
        report = analyze_snapshots([snapshot("t1")])
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_reports(report, Path(tmp) / "thresholds")
            self.assertTrue(all(p.exists() for p in paths))
            with paths[2].open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 3 * 4)
            self.assertEqual(len(report["observations"]), 3 * 4)

    def test_invalid_snapshot_tax_is_reported_not_zeroed(self):
        data = snapshot("t1")
        data["payload"]["settings"]["sell_tax_percentage"] = None
        report = analyze_snapshots([data])
        self.assertEqual(report["errors"], [{"snapshot": 1, "error": "invalid_or_missing_sell_tax"}])
        self.assertEqual(report["observations"], [])


if __name__ == "__main__":
    unittest.main()
