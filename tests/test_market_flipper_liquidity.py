"""Offline tests for Market Flipper visible-depth execution feasibility."""

import json
import unittest
from pathlib import Path

from idleclans_market_flipper.core import analyze_order_book, parse_depth_payload
from idleclans_market_flipper.discord import (
    build_discord_payload,
    eligible_candidates,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "market_flipper" / "liquidity_order_books.json"


def load_fixtures():
    with FIXTURE.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def analyze_frozen_case(name, *, quantities, tax=None):
    fixture = load_fixtures()
    case = fixture["scenarios"][name]
    depth = parse_depth_payload(
        {
            "itemId": case["item_id"],
            "lowestSellPricesWithVolume": case["lowestSellPricesWithVolume"],
            "highestBuyPricesWithVolume": case["highestBuyPricesWithVolume"],
        },
        expected_item_id=case["item_id"],
    )
    row = analyze_order_book(
        item_id=case["item_id"],
        name=name.replace("_", " ").title(),
        depth=depth,
        sell_tax_percentage=(fixture["sell_tax_percentage"] if tax is None else tax),
        quantities=quantities,
    )
    return row


def scan_report(*candidates):
    return {
        "captured_at_utc": "2026-11-13T10:00:00+00:00",
        "settings": {"sell_tax_percentage": 10.0},
        "candidates": list(candidates),
    }


class LiquidityFeasibilityTests(unittest.TestCase):
    def test_full_visible_depth_separates_reference_prices_from_sweep_vwap(self):
        row = analyze_frozen_case("full_book", quantities=(4,))
        scenario = row["quantity_scenarios"]["4"]
        feasibility = scenario["execution_feasibility"]

        self.assertEqual(row["opportunity_status"], "positive_after_tax")
        self.assertEqual(row["reference_prices"]["best_bid_price"], 110.0)
        self.assertEqual(row["reference_prices"]["best_ask_price"], 130.0)
        self.assertEqual(row["reference_prices"]["raw_spread_absolute"], 20.0)
        self.assertAlmostEqual(row["reference_prices"]["raw_spread_pct"], 18.1818181818)
        self.assertAlmostEqual(
            row["reference_prices"]["passive_net_profit_per_unit_after_tax"],
            7.0,
        )

        self.assertFalse(scenario["top_level_covers_quantity"])
        self.assertEqual(
            feasibility["liquidity_status"],
            "sufficient_visible_liquidity",
        )
        self.assertEqual(
            feasibility["opportunity_classification"],
            "positive_reference_with_sufficient_visible_liquidity",
        )
        self.assertTrue(feasibility["visible_depth_covers_requested_quantity"])
        self.assertEqual(
            feasibility["entry_fill_estimate"]["visible_fill_quantity"],
            4.0,
        )
        self.assertEqual(
            feasibility["exit_fill_estimate"]["visible_fill_quantity"],
            4.0,
        )
        self.assertEqual(feasibility["estimated_entry_price"], 135.0)
        self.assertEqual(feasibility["estimated_exit_price"], 106.25)
        self.assertAlmostEqual(
            feasibility["estimated_net_pnl_after_tax"],
            -157.5,
        )
        self.assertFalse(feasibility["is_fill_probability"])
        self.assertFalse(feasibility["is_realized_trade"])

    def test_partial_fill_reports_each_side_and_does_not_invent_full_quantity_pnl(self):
        row = analyze_frozen_case("partial_fill", quantities=(5,))
        feasibility = row["quantity_scenarios"]["5"]["execution_feasibility"]

        self.assertEqual(row["opportunity_status"], "positive_after_tax")
        self.assertEqual(feasibility["liquidity_status"], "liquidity_limited")
        self.assertEqual(
            feasibility["opportunity_classification"],
            "positive_reference_liquidity_limited",
        )
        self.assertEqual(
            feasibility["entry_fill_estimate"]["visible_fill_quantity"],
            2.0,
        )
        self.assertEqual(
            feasibility["entry_fill_estimate"]["unfilled_quantity"],
            3.0,
        )
        self.assertEqual(
            feasibility["entry_fill_estimate"]["visible_fill_ratio"],
            0.4,
        )
        self.assertEqual(
            feasibility["exit_fill_estimate"]["visible_fill_quantity"],
            3.0,
        )
        self.assertEqual(
            feasibility["exit_fill_estimate"]["unfilled_quantity"],
            2.0,
        )
        self.assertEqual(
            feasibility["exit_fill_estimate"]["visible_fill_ratio"],
            0.6,
        )
        self.assertEqual(feasibility["limiting_sides"], ["entry", "exit"])
        self.assertFalse(feasibility["visible_depth_covers_requested_quantity"])
        self.assertIsNone(feasibility["estimated_net_pnl_after_tax"])
        self.assertIsNone(feasibility["estimated_net_margin_pct_after_tax"])

    def test_one_sided_book_marks_missing_entry_side_as_incomplete(self):
        row = analyze_frozen_case("one_sided_book", quantities=(4,))
        feasibility = row["quantity_scenarios"]["4"]["execution_feasibility"]

        self.assertEqual(row["depth_status"], "partial")
        self.assertEqual(row["opportunity_status"], "incomplete_book")
        self.assertEqual(feasibility["liquidity_status"], "incomplete_book")
        self.assertEqual(feasibility["limiting_sides"], ["entry"])
        self.assertEqual(
            feasibility["entry_fill_estimate"]["visible_fill_quantity"],
            0.0,
        )
        self.assertIsNone(feasibility["estimated_entry_price"])
        self.assertEqual(feasibility["estimated_exit_price"], 100.0)
        self.assertIsNone(feasibility["visible_depth_covers_requested_quantity"])
        self.assertIsNone(feasibility["estimated_net_pnl_after_tax"])

    def test_missing_exit_liquidity_is_not_replaced_with_zero_price_or_profit(self):
        row = analyze_frozen_case("no_exit_liquidity", quantities=(4,))
        feasibility = row["quantity_scenarios"]["4"]["execution_feasibility"]

        self.assertEqual(row["depth_status"], "partial")
        self.assertEqual(feasibility["liquidity_status"], "incomplete_book")
        self.assertEqual(feasibility["limiting_sides"], ["exit"])
        self.assertEqual(
            feasibility["entry_fill_estimate"]["visible_fill_quantity"],
            4.0,
        )
        self.assertEqual(
            feasibility["exit_fill_estimate"]["visible_fill_quantity"],
            0.0,
        )
        self.assertEqual(feasibility["estimated_entry_price"], 130.0)
        self.assertIsNone(feasibility["estimated_exit_price"])
        self.assertIsNone(feasibility["estimated_net_pnl_after_tax"])

    def test_empty_book_marks_both_sides_incomplete(self):
        row = analyze_frozen_case("empty_book", quantities=(1,))
        feasibility = row["quantity_scenarios"]["1"]["execution_feasibility"]

        self.assertEqual(row["depth_status"], "empty")
        self.assertEqual(feasibility["liquidity_status"], "incomplete_book")
        self.assertEqual(feasibility["limiting_sides"], ["entry", "exit"])
        self.assertIsNone(feasibility["estimated_entry_price"])
        self.assertIsNone(feasibility["estimated_exit_price"])

    def test_sufficient_liquidity_does_not_turn_non_positive_reference_into_opportunity(
        self,
    ):
        depth = parse_depth_payload(
            {
                "itemId": 906,
                "lowestSellPricesWithVolume": [{"key": 100, "value": 3}],
                "highestBuyPricesWithVolume": [{"key": 100, "value": 3}],
            },
            expected_item_id=906,
        )
        row = analyze_order_book(
            item_id=906,
            name="Break Even",
            depth=depth,
            sell_tax_percentage=10,
            quantities=(1,),
        )
        feasibility = row["quantity_scenarios"]["1"]["execution_feasibility"]

        self.assertEqual(row["opportunity_status"], "non_positive_after_tax")
        self.assertEqual(
            feasibility["liquidity_status"],
            "sufficient_visible_liquidity",
        )
        self.assertEqual(
            feasibility["opportunity_classification"],
            "non_positive_reference_with_sufficient_visible_liquidity",
        )
        self.assertTrue(feasibility["visible_depth_covers_requested_quantity"])
        self.assertLess(feasibility["estimated_net_pnl_after_tax"], 0)


class LiquidityDiscordCompatibilityTests(unittest.TestCase):
    def test_discord_selects_multilevel_coverage_and_warns_about_limited_books(self):
        full = analyze_frozen_case("full_book", quantities=(4,))
        partial = analyze_frozen_case("partial_fill", quantities=(4,))
        missing_exit = analyze_frozen_case("no_exit_liquidity", quantities=(4,))

        report = scan_report(full, partial, missing_exit)
        selected = eligible_candidates(report, quantity=4)
        self.assertEqual([row["item_id"] for row in selected], [901])

        payload = build_discord_payload(report, quantity=4)
        fields = payload["embeds"][0]["fields"]
        self.assertEqual(len(fields), 2)
        self.assertIn("Full Book", fields[0]["name"])
        self.assertIn("Ograniczenie realizacji", fields[1]["name"])
        self.assertIn("Partial Fill", fields[1]["value"])
        self.assertIn("No Exit Liquidity", fields[1]["value"])
        self.assertIn("wejście 2 / 4", fields[1]["value"])
        self.assertIn("wyjście 3 / 4", fields[1]["value"])

    def test_incomplete_book_is_reported_even_without_passive_opportunity_status(self):
        incomplete = analyze_frozen_case("one_sided_book", quantities=(4,))
        payload = build_discord_payload(scan_report(incomplete), quantity=4)
        fields = payload["embeds"][0]["fields"]

        self.assertEqual(fields[0]["name"], "Brak rekomendacji dla tej ilości")
        self.assertEqual(
            fields[1]["name"], "Ograniczenie realizacji — nie są to rekomendacje"
        )
        self.assertIn("niekompletna księga", fields[1]["value"])
        self.assertIn("One Sided Book", fields[1]["value"])

    def test_legacy_discord_report_keeps_top_level_quantity_compatibility(self):
        legacy = {
            "item_id": 907,
            "name": "Legacy Item",
            "opportunity_status": "positive_after_tax",
            "best_bid_price": 95,
            "best_bid_quantity": 4,
            "best_ask_price": 110,
            "best_ask_quantity": 4,
            "net_profit_per_unit": 5,
        }
        payload = build_discord_payload(scan_report(legacy), quantity=4)
        fields = payload["embeds"][0]["fields"]

        self.assertEqual(len(fields), 1)
        self.assertIn("Legacy Item", fields[0]["name"])
        self.assertNotIn("Sweep", str(payload))


if __name__ == "__main__":
    unittest.main()
