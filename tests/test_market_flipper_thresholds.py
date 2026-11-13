import csv
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.thresholds import analyze_snapshots, write_reports


def snapshot(captured, roi=10.0, bid_qty=1200, ask_qty=1200, sweep_complete=True, item_id=42, sweep_pnl_override=None):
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
                "sell_through_bids": {"gross_value_for_visible_fill": (
                    (ask * q + sweep_pnl_override) / (1 - tax / 100)
                    if sweep_pnl_override is not None else bid * q
                )},
            },
        }
    return {
        "path": captured,
        "payload": {
            "captured_at_utc": captured,
            "settings": {
                "sell_tax_percentage": tax,
                "sell_tax_source_endpoint": "/api/Configuration/market-settings",
                "sell_tax_source_field": "sellTaxPercentage",
                "sell_tax_request_started_at_utc": "2026-11-12T18:49:59+00:00",
                "sell_tax_fetched_at_utc": "2026-11-12T18:50:00+00:00",
            },
            "candidates": [{
                "item_id": item_id,
                "name": f"Test item {item_id}",
                "sell_tax_percentage": tax,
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

    def test_malformed_sweep_scenario_is_reported_without_crashing(self):
        data = snapshot("t1")
        data["payload"]["candidates"][0]["quantity_scenarios"]["100"][
            "immediate_book_sweep"
        ] = None

        report = analyze_snapshots([data])
        row = next(
            item for item in report["observations"]
            if item["quantity"] == 100 and item["threshold_pct"] == 5.0
        )

        self.assertTrue(row["passive_valid"])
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

    def test_missing_invalid_non_utc_or_reversed_tax_timestamps_block_snapshot(self):
        invalid_cases = (
            ("sell_tax_request_started_at_utc", None, "2026-11-12T18:50:00Z"),
            ("sell_tax_request_started_at_utc", "2026-11-12T18:49:59", "2026-11-12T18:50:00Z"),
            ("sell_tax_fetched_at_utc", "2026-11-12T18:49:59Z", None),
            ("sell_tax_fetched_at_utc", "2026-11-12T18:49:59Z", "2026-11-12T18:50:00"),
            ("sell_tax_fetched_at_utc", "2026-11-12T18:49:59Z", "2026-11-12T19:50:00+01:00"),
            ("sell_tax_request_started_at_utc", "2026-11-12T18:50:01Z", "2026-11-12T18:50:00Z"),
        )
        for field, request_started, fetched_at in invalid_cases:
            with self.subTest(field=field, request_started=request_started, fetched_at=fetched_at):
                data = snapshot("t1")
                data["payload"]["settings"]["sell_tax_request_started_at_utc"] = request_started
                data["payload"]["settings"]["sell_tax_fetched_at_utc"] = fetched_at
                report = analyze_snapshots([data])
                self.assertEqual(
                    report["errors"],
                    [{"snapshot": 1, "error": "invalid_or_missing_sell_tax_timestamp"}],
                )
                self.assertEqual(report["observations"], [])

    def test_unexpected_tax_source_or_field_blocks_snapshot(self):
        for key, value in (
            ("sell_tax_source_endpoint", "/api/other"),
            ("sell_tax_source_field", "taxPercentage"),
        ):
            with self.subTest(key=key):
                data = snapshot("t1")
                data["payload"]["settings"][key] = value
                report = analyze_snapshots([data])
                self.assertEqual(
                    report["errors"],
                    [{"snapshot": 1, "error": "invalid_or_missing_sell_tax_source"}],
                )
                self.assertEqual(report["observations"], [])

    def test_candidate_tax_must_match_snapshot_settings(self):
        data = snapshot("t1")
        data["payload"]["candidates"][0]["sell_tax_percentage"] = 7.5
        report = analyze_snapshots([data])
        self.assertEqual(
            report["errors"],
            [{"snapshot": 1, "error": "candidate_sell_tax_mismatch", "item_id": 42}],
        )
        self.assertEqual(report["observations"], [])



    def test_rankings_are_unique_by_item_id_and_use_snapshot_medians(self):
        report = analyze_snapshots([
            snapshot("t1", roi=10, item_id=42),
            snapshot("t2", roi=14, item_id=42),
            snapshot("t3", roi=12, item_id=43),
        ], thresholds=(5,), quantities=(100,))
        ranking = report["rankings"]["5% / 100"]["by_roi"]
        ids = [row["item_id"] for row in ranking]
        self.assertEqual(len(ids), len(set(ids)))
        item = next(row for row in ranking if row["item_id"] == 42)
        self.assertEqual(item["qualifying_snapshots"], 2)
        self.assertEqual(item["qualifying_roi_median_pct"], 12)
        self.assertEqual(item["qualifying_roi_min_pct"], 10)
        self.assertEqual(item["qualifying_roi_max_pct"], 14)

    def test_item_aggregate_separates_presence_from_qualification(self):
        report = analyze_snapshots([
            snapshot("t1", roi=25, bid_qty=1000, ask_qty=1000),
            snapshot("t2", roi=25, bid_qty=50, ask_qty=50),
            snapshot("t3", roi=25, bid_qty=1000, ask_qty=1000),
        ], thresholds=(10,), quantities=(100,))
        item = report["item_aggregates"][0]
        self.assertEqual(item["observed_snapshots"], 3)
        self.assertEqual(item["qualifying_snapshots"], 2)
        self.assertFalse(item["qualified_in_all_snapshots"])
        self.assertEqual(item["qualifying_roi_median_pct"], 25)

    def test_sweep_stats_are_deduped_and_include_sign_distribution_and_range(self):
        report = analyze_snapshots([
            snapshot("t1", roi=10, sweep_pnl_override=-10),
            snapshot("t2", roi=10, sweep_pnl_override=0),
            snapshot("t3", roi=10, sweep_pnl_override=10),
        ])
        sweep = next(row for row in report["sweep_summaries"] if row["quantity"] == 100)
        self.assertEqual(sweep["total_observations"], 3)
        self.assertEqual(sweep["complete_observations"], 3)
        self.assertEqual(sweep["positive_pnl_count"], 1)
        self.assertEqual(sweep["zero_pnl_count"], 1)
        self.assertEqual(sweep["negative_pnl_count"], 1)
        self.assertLess(sweep["min_net_profit"], sweep["max_net_profit"])

    def test_non_finite_thresholds_are_rejected(self):
        with self.assertRaises(ValueError):
            analyze_snapshots([snapshot("t1")], thresholds=(float("nan"),))
        with self.assertRaises(ValueError):
            analyze_snapshots([snapshot("t1")], thresholds=(float("inf"),))


if __name__ == "__main__":
    unittest.main()
