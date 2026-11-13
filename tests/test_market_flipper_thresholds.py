import csv
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.thresholds import (
    _finite,
    _numeric_summary,
    _parse_utc_timestamp,
    _passive_metrics,
    _sweep_metrics,
    analyze_snapshots,
    load_snapshot,
    render_markdown,
    write_reports,
)


def snapshot(
    captured,
    roi=10.0,
    bid_qty=1200,
    ask_qty=1200,
    sweep_complete=True,
    item_id=42,
    sweep_pnl_override=None,
):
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
                "sell_through_bids": {
                    "gross_value_for_visible_fill": (
                        (ask * q + sweep_pnl_override) / (1 - tax / 100)
                        if sweep_pnl_override is not None
                        else bid * q
                    )
                },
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
            "candidates": [
                {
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
                }
            ],
        },
    }


def attach_feasibility(
    data,
    status,
    covered,
    *,
    requested_quantity=100,
    entry_ratio=1.0,
    exit_ratio=1.0,
    entry_price=110.0,
    exit_price=100.0,
    net_pnl=-1.0,
):
    row = data["payload"]["candidates"][0]
    row["quantity_scenarios"]["100"]["execution_feasibility"] = {
        "requested_quantity": requested_quantity,
        "liquidity_status": status,
        "visible_depth_covers_requested_quantity": covered,
        "entry_fill_estimate": {"visible_fill_ratio": entry_ratio},
        "exit_fill_estimate": {"visible_fill_ratio": exit_ratio},
        "estimated_entry_price": entry_price,
        "estimated_exit_price": exit_price,
        "estimated_net_pnl_after_tax": net_pnl,
    }


class ThresholdAnalysisTests(unittest.TestCase):
    def test_threshold_boundaries_and_quantity_coverage(self):
        report = analyze_snapshots([snapshot("t1", roi=10, bid_qty=500, ask_qty=1000)])
        summaries = {
            (x["threshold_pct"], x["quantity"]): x for x in report["summaries"]
        }
        self.assertEqual(summaries[(5.0, 100)]["candidate_observations"], 1)
        self.assertEqual(summaries[(10.0, 100)]["candidate_observations"], 1)
        self.assertEqual(summaries[(15.0, 100)]["candidate_observations"], 0)
        self.assertEqual(summaries[(5.0, 500)]["candidate_observations"], 1)
        self.assertEqual(summaries[(5.0, 1000)]["candidate_observations"], 0)

    def test_sweep_is_separate_and_taxed(self):
        report = analyze_snapshots([snapshot("t1", roi=10)])
        row = next(
            x
            for x in report["observations"]
            if x["threshold_pct"] == 5 and x["quantity"] == 100
        )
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
            item
            for item in report["observations"]
            if item["quantity"] == 100 and item["threshold_pct"] == 5.0
        )

        self.assertTrue(row["passive_valid"])
        self.assertFalse(row["sweep_valid"])
        self.assertIsNone(row["sweep_net_profit"])

    def test_stability_matches_item_ids_across_snapshots(self):
        report = analyze_snapshots(
            [snapshot("t1", roi=10), snapshot("t2", roi=12), snapshot("t3", roi=8)]
        )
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
        self.assertEqual(
            report["errors"], [{"snapshot": 1, "error": "invalid_or_missing_sell_tax"}]
        )
        self.assertEqual(report["observations"], [])

    def test_missing_invalid_non_utc_or_reversed_tax_timestamps_block_snapshot(self):
        invalid_cases = (
            ("sell_tax_request_started_at_utc", None, "2026-11-12T18:50:00Z"),
            (
                "sell_tax_request_started_at_utc",
                "2026-11-12T18:49:59",
                "2026-11-12T18:50:00Z",
            ),
            ("sell_tax_fetched_at_utc", "2026-11-12T18:49:59Z", None),
            ("sell_tax_fetched_at_utc", "2026-11-12T18:49:59Z", "2026-11-12T18:50:00"),
            (
                "sell_tax_fetched_at_utc",
                "2026-11-12T18:49:59Z",
                "2026-11-12T19:50:00+01:00",
            ),
            (
                "sell_tax_request_started_at_utc",
                "2026-11-12T18:50:01Z",
                "2026-11-12T18:50:00Z",
            ),
        )
        for field, request_started, fetched_at in invalid_cases:
            with self.subTest(
                field=field, request_started=request_started, fetched_at=fetched_at
            ):
                data = snapshot("t1")
                data["payload"]["settings"]["sell_tax_request_started_at_utc"] = (
                    request_started
                )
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
        report = analyze_snapshots(
            [
                snapshot("t1", roi=10, item_id=42),
                snapshot("t2", roi=14, item_id=42),
                snapshot("t3", roi=12, item_id=43),
            ],
            thresholds=(5,),
            quantities=(100,),
        )
        ranking = report["rankings"]["5% / 100"]["by_roi"]
        ids = [row["item_id"] for row in ranking]
        self.assertEqual(len(ids), len(set(ids)))
        item = next(row for row in ranking if row["item_id"] == 42)
        self.assertEqual(item["qualifying_snapshots"], 2)
        self.assertEqual(item["qualifying_roi_median_pct"], 12)
        self.assertEqual(item["qualifying_roi_min_pct"], 10)
        self.assertEqual(item["qualifying_roi_max_pct"], 14)

    def test_item_aggregate_separates_presence_from_qualification(self):
        report = analyze_snapshots(
            [
                snapshot("t1", roi=25, bid_qty=1000, ask_qty=1000),
                snapshot("t2", roi=25, bid_qty=50, ask_qty=50),
                snapshot("t3", roi=25, bid_qty=1000, ask_qty=1000),
            ],
            thresholds=(10,),
            quantities=(100,),
        )
        item = report["item_aggregates"][0]
        self.assertEqual(item["observed_snapshots"], 3)
        self.assertEqual(item["qualifying_snapshots"], 2)
        self.assertFalse(item["qualified_in_all_snapshots"])
        self.assertEqual(item["qualifying_roi_median_pct"], 25)

    def test_sweep_stats_are_deduped_and_include_sign_distribution_and_range(self):
        report = analyze_snapshots(
            [
                snapshot("t1", roi=10, sweep_pnl_override=-10),
                snapshot("t2", roi=10, sweep_pnl_override=0),
                snapshot("t3", roi=10, sweep_pnl_override=10),
            ]
        )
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



class ThresholdFeasibilityAndBoundaryTests(unittest.TestCase):
    def test_new_execution_feasibility_replaces_top1_gate(self):
        sufficient = snapshot("sufficient", roi=10, bid_qty=1, ask_qty=1)
        limited = snapshot("limited", roi=10, bid_qty=1000, ask_qty=1000)
        incomplete = snapshot("incomplete", roi=10, bid_qty=1000, ask_qty=1000)
        unknown = snapshot("unknown", roi=10, bid_qty=1000, ask_qty=1000)

        attach_feasibility(
            sufficient,
            "sufficient_visible_liquidity",
            True,
            requested_quantity=100,
        )
        attach_feasibility(
            limited,
            "liquidity_limited",
            False,
            requested_quantity=100,
        )
        attach_feasibility(
            incomplete,
            "incomplete_book",
            False,
            requested_quantity=100,
        )
        attach_feasibility(
            unknown,
            "not_a_known_status",
            True,
            requested_quantity=100,
        )
        report = analyze_snapshots(
            [sufficient, limited, incomplete, unknown],
            thresholds=(5,),
            quantities=(100,),
        )
        rows = report["observations"]
        self.assertEqual(
            [row["passive_qualifies"] for row in rows],
            [True, False, False, False],
        )
        self.assertFalse(rows[0]["top_level_covers_quantity"])
        self.assertTrue(rows[0]["visible_depth_covers_quantity"])
        self.assertEqual(
            rows[0]["execution_liquidity_status"],
            "sufficient_visible_liquidity",
        )
        summary = report["summaries"][0]["execution_status_counts"]
        self.assertEqual(summary["sufficient_visible_liquidity"], 1)
        self.assertEqual(summary["liquidity_limited"], 1)
        self.assertEqual(summary["incomplete_book"], 1)
        self.assertEqual(summary["unknown"], 1)

    def test_execution_feasibility_quantity_mismatch_fails_closed(self):
        data = snapshot("wrong-size", roi=20, bid_qty=1000, ask_qty=1000)
        attach_feasibility(
            data,
            "sufficient_visible_liquidity",
            True,
            requested_quantity=250,
        )
        report = analyze_snapshots(
            [data],
            thresholds=(5,),
            quantities=(100,),
        )
        self.assertFalse(report["observations"][0]["passive_qualifies"])
        self.assertFalse(report["observations"][0]["visible_depth_covers_quantity"])

    def test_legacy_snapshot_keeps_top1_qualification(self):
        report = analyze_snapshots(
            [snapshot("legacy", roi=10, bid_qty=100, ask_qty=100)],
            thresholds=(5,),
            quantities=(100,),
        )
        row = report["observations"][0]
        self.assertEqual(row["execution_liquidity_status"], "legacy_top1")
        self.assertFalse(row["execution_feasibility_present"])
        self.assertTrue(row["passive_qualifies"])

    def test_execution_fill_details_flow_into_observations_and_aggregates(self):
        data = snapshot("detailed", roi=12, bid_qty=1000, ask_qty=1000)
        attach_feasibility(
            data,
            "sufficient_visible_liquidity",
            True,
            requested_quantity=100,
            entry_ratio=0.9,
            exit_ratio=0.8,
            entry_price=123.5,
            exit_price=140.25,
            net_pnl=321,
        )
        report = analyze_snapshots(
            [data],
            thresholds=(5,),
            quantities=(100,),
        )
        row = report["observations"][0]
        aggregate = report["item_aggregates"][0]
        self.assertEqual(row["entry_visible_fill_ratio"], 0.9)
        self.assertEqual(row["exit_visible_fill_ratio"], 0.8)
        self.assertEqual(row["estimated_entry_price"], 123.5)
        self.assertEqual(row["estimated_exit_price"], 140.25)
        self.assertEqual(row["execution_net_profit"], 321)
        self.assertEqual(
            aggregate["execution_liquidity_by_snapshot"],
            {"1": "sufficient_visible_liquidity"},
        )
        self.assertEqual(
            aggregate["entry_fill_ratio_summary"]["median"],
            0.9,
        )

    def test_execution_payload_malformed_is_not_treated_as_legacy(self):
        data = snapshot("malformed", roi=10)
        data["payload"]["candidates"][0]["quantity_scenarios"]["100"][
            "execution_feasibility"
        ] = None
        report = analyze_snapshots(
            [data],
            thresholds=(5,),
            quantities=(100,),
        )
        row = report["observations"][0]
        self.assertEqual(row["execution_liquidity_status"], "unknown")
        self.assertTrue(row["execution_feasibility_present"])
        self.assertFalse(row["passive_qualifies"])

    def test_numeric_and_timestamp_helpers_cover_invalid_values(self):
        for value in (True, "1", None, float("nan"), float("inf")):
            with self.subTest(value=value):
                self.assertIsNone(_finite(value))
        self.assertEqual(_finite(1.25), 1.25)
        for value in (None, "", "not-a-date", "2026-11-12T18:00:00"):
            with self.subTest(timestamp=value):
                self.assertIsNone(_parse_utc_timestamp(value))
        self.assertIsNone(_parse_utc_timestamp("2026-11-12T18:00:00+01:00"))
        self.assertIsNotNone(_parse_utc_timestamp("2026-11-12T18:00:00Z"))

        self.assertEqual(
            _numeric_summary([]),
            {"count": 0, "median": None, "min": None, "max": None},
        )
        self.assertEqual(
            _numeric_summary([True, "4", None]),
            {"count": 0, "median": None, "min": None, "max": None},
        )
        self.assertEqual(_numeric_summary([1, 3])["median"], 2)

    def test_passive_metric_invalid_inputs_and_legacy_fallback(self):
        invalid = _passive_metrics({}, 100, 5)
        self.assertFalse(invalid["valid"])
        self.assertEqual(invalid["reason"], "missing_passive_inputs")
        fallback = _passive_metrics(
            {
                "best_bid_price": 100,
                "best_ask_price": 120,
                "net_profit_per_unit": 10,
                "net_margin_pct": 10,
                "best_bid_quantity": 100,
                "best_ask_quantity": 50,
            },
            100,
            5,
        )
        self.assertTrue(fallback["valid"])
        self.assertFalse(fallback["top_level_covers_quantity"])
        self.assertFalse(fallback["visible_depth_covers_quantity"])
        malformed = _passive_metrics(
            {
                "best_bid_price": 100,
                "best_ask_price": 120,
                "net_profit_per_unit": 10,
                "net_margin_pct": 10,
                "quantity_scenarios": {
                    "100": {"execution_feasibility": {"liquidity_status": "unknown"}}
                },
            },
            100,
            5,
        )
        self.assertEqual(malformed["execution_liquidity_status"], "unknown")
        self.assertFalse(malformed["visible_depth_covers_quantity"])

    def test_sweep_metric_rejects_every_incomplete_shape_and_bad_value(self):
        self.assertFalse(_sweep_metrics({}, 100, 5)["valid"])
        cases = (
            (
                {"quantity_scenarios": {"100": {"immediate_book_sweep": None}}},
                "incomplete_sweep",
            ),
            (
                {
                    "quantity_scenarios": {
                        "100": {
                            "immediate_book_sweep": {
                                "complete_for_requested_quantity": True
                            }
                        }
                    }
                },
                "missing_sweep_sides",
            ),
            (
                {
                    "quantity_scenarios": {
                        "100": {
                            "immediate_book_sweep": {
                                "complete_for_requested_quantity": True,
                                "buy_through_asks": None,
                                "sell_through_bids": {},
                            }
                        }
                    }
                },
                "missing_sweep_sides",
            ),
            (
                {
                    "quantity_scenarios": {
                        "100": {
                            "immediate_book_sweep": {
                                "complete_for_requested_quantity": True,
                                "buy_through_asks": {"gross_value_for_visible_fill": 0},
                                "sell_through_bids": {
                                    "gross_value_for_visible_fill": 100
                                },
                            }
                        }
                    }
                },
                "missing_sweep_values",
            ),
        )
        for row, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(_sweep_metrics(row, 100, 5)["reason"], reason)

    def test_load_snapshot_validates_io_json_and_report_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.json"
            with self.assertRaisesRegex(ValueError, "Cannot read snapshot"):
                load_snapshot(missing)
            malformed = root / "malformed.json"
            malformed.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Cannot read snapshot"):
                load_snapshot(malformed)
            wrong_shape = root / "wrong.json"
            wrong_shape.write_text('{"candidates": {}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must be a Market Flipper report"):
                load_snapshot(wrong_shape)
            missing_timestamp = root / "timestamp.json"
            missing_timestamp.write_text('{"candidates": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing captured_at_utc"):
                load_snapshot(missing_timestamp)
            valid = root / "valid.json"
            valid.write_text(
                '{"captured_at_utc":"2026-11-12T18:00:00Z","candidates":[]}',
                encoding="utf-8",
            )
            self.assertEqual(load_snapshot(valid)["payload"]["candidates"], [])

    def test_threshold_and_quantity_arguments_reject_empty_duplicate_and_invalid(self):
        base = [snapshot("args")]
        for kwargs in (
            {"thresholds": ()},
            {"thresholds": (-1,)},
            {"thresholds": (True,)},
            {"thresholds": (5, 5)},
            {"quantities": ()},
            {"quantities": (0,)},
            {"quantities": (True,)},
            {"quantities": (100, 100)},
            {"quantities": (100.0,)},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                analyze_snapshots(base, **kwargs)
        with self.assertRaises(ValueError):
            analyze_snapshots([])

    def test_invalid_candidate_rows_are_recorded_and_markdown_renders_errors(self):
        data = snapshot("bad-rows")
        data["payload"]["candidates"] = [
            None,
            {"item_id": True},
            {"item_id": 51, "sell_tax_percentage": 4},
        ]
        report = analyze_snapshots([data], thresholds=(5,), quantities=(100,))
        self.assertEqual(
            [row["error"] for row in report["errors"]],
            [
                "invalid_candidate_row",
                "invalid_candidate_row",
                "candidate_sell_tax_mismatch",
            ],
        )
        markdown = render_markdown(report)
        self.assertIn("Migawka 1: invalid_candidate_row", markdown)
        self.assertIn("## Widoczna wykonalność i płynność", markdown)


if __name__ == "__main__":
    unittest.main()
