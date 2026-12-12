import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from idleclans_market_flipper.api import (
    MarketApiError,
    capture_market_flipper_snapshot,
    get_json,
)
from idleclans_market_flipper.core import (
    analyze_order_book,
    parse_activity_summary,
    parse_catalog,
    parse_depth_payload,
    parse_market_settings,
)
from idleclans_market_flipper.journal import (
    append_event,
    build_journal_report,
    create_offer,
    init_journal,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "market_flipper" / "sample_scan.json"


def load_sample():
    with FIXTURE.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def response(payload, status=200):
    obj = Mock()
    obj.status_code = status
    obj.headers = {}
    obj.raise_for_status.return_value = None
    obj.json.return_value = payload
    return obj


class MarketFlipperCoreTests(unittest.TestCase):
    def setUp(self):
        self.sample = load_sample()

    def test_market_settings_validates_tax_and_slot_caps(self):
        parsed = parse_market_settings(self.sample["settings"])
        self.assertEqual(parsed["sell_tax_percentage"], 10.0)
        self.assertEqual(parsed["max_offer_slots_free"], 3)
        self.assertEqual(parsed["max_offer_slots_premium"], 6)
        with self.assertRaises(ValueError):
            parse_market_settings({"sellTaxPercentage": 101})
        with self.assertRaises(ValueError):
            parse_market_settings({})

    def test_catalog_filters_invalid_ids_but_preserves_market_flags(self):
        catalog = parse_catalog(self.sample["metadata"])
        self.assertEqual(catalog[42]["name"], "Synthetic Profitable Item")
        self.assertFalse(catalog[44]["tradeable"])
        self.assertTrue(catalog[45]["discontinued"])
        with self.assertRaises(ValueError):
            parse_catalog([{"id": -1}])
        zero_id_catalog = parse_catalog([{"id": 0, "name": "Spruce log"}])
        self.assertEqual(zero_id_catalog[0]["name"], "Spruce log")

    def test_activity_summary_preserves_raw_value_and_confirmed_item_unit(self):
        activity = parse_activity_summary(self.sample["summary"])
        self.assertEqual(activity[42]["trade_volume_1d_raw"], 24.0)
        self.assertEqual(activity[42]["trade_volume_unit"], "items")
        self.assertEqual(
            parse_activity_summary([{"itemId": 42, "tradeVolume": 3}])[42][
                "trade_volume_1d_raw"
            ],
            3.0,
        )

    def test_depth_parser_normalizes_levels_and_checks_item_id(self):
        parsed = parse_depth_payload(self.sample["depth"]["42"], expected_item_id=42)
        self.assertEqual(parsed["sell_levels"][0], {"price": 120.0, "quantity": 3.0})
        self.assertEqual(parsed["buy_levels"][0], {"price": 100.0, "quantity": 2.0})
        with self.assertRaisesRegex(ValueError, "does not match"):
            parse_depth_payload(self.sample["depth"]["42"], expected_item_id=43)
        with self.assertRaisesRegex(ValueError, "missing offer-level arrays"):
            parse_depth_payload({"itemId": 42}, expected_item_id=42)

    def test_mixed_depth_rows_are_reported_as_incomplete_and_never_valued(self):
        depth = parse_depth_payload(
            {
                "itemId": 99,
                "lowestSellPricesWithVolume": [
                    {"key": 10, "value": 5},
                    {"key": "invalid", "value": 2},
                ],
                "highestBuyPricesWithVolume": [{"key": 12, "value": 5}],
            },
            expected_item_id=99,
        )
        self.assertEqual(depth["depth_status"], "incomplete")
        self.assertEqual(
            depth["level_quality"]["sell"],
            {"input_count": 2, "accepted_count": 1, "rejected_count": 1},
        )
        row = analyze_order_book(
            item_id=99, name="Mixed book", depth=depth,
            sell_tax_percentage=10, quantities=(1,),
        )
        self.assertEqual(row["opportunity_status"], "incomplete_book")
        scenario = row["quantity_scenarios"]["1"]
        self.assertEqual(
            scenario["execution_feasibility"]["liquidity_status"], "incomplete_book"
        )
        self.assertIsNone(scenario["immediate_book_sweep"]["potential_net_pnl_after_tax"])
        self.assertIsNone(scenario["execution_feasibility"]["estimated_net_pnl_after_tax"])
        self.assertIsNone(scenario["priority_passive"]["priority_sell_price"])

    def test_passive_net_profit_and_quantity_coverage_are_distinguished(self):
        depth = parse_depth_payload(self.sample["depth"]["42"], expected_item_id=42)
        row = analyze_order_book(
            item_id=42,
            name="Synthetic Profitable Item",
            depth=depth,
            sell_tax_percentage=10,
            activity=parse_activity_summary(self.sample["summary"])[42],
            quantities=(1, 5),
        )
        self.assertEqual(row["opportunity_status"], "positive_after_tax")
        self.assertEqual(row["spread_pct"], 20.0)
        self.assertAlmostEqual(row["net_profit_per_unit"], 8.0)
        self.assertTrue(row["quantity_scenarios"]["1"]["top_level_covers_quantity"])
        self.assertFalse(row["quantity_scenarios"]["5"]["top_level_covers_quantity"])
        self.assertFalse(row["quantity_scenarios"]["5"]["is_fill_probability"])

    def test_depth_report_preserves_levels_and_immediate_sweep_uses_multiple_levels(
        self,
    ):
        depth = parse_depth_payload(self.sample["depth"]["42"], expected_item_id=42)
        row = analyze_order_book(
            item_id=42,
            name="Synthetic Profitable Item",
            depth=depth,
            sell_tax_percentage=10,
            quantities=(5, 10),
        )
        self.assertEqual(row["visible_ask_depth_quantity_returned"], 8.0)
        self.assertEqual(row["visible_bid_depth_quantity_returned"], 9.0)
        self.assertEqual(len(row["visible_ask_levels"]), 2)
        sweep_5 = row["quantity_scenarios"]["5"]["immediate_book_sweep"]
        self.assertTrue(sweep_5["complete_for_requested_quantity"])
        self.assertAlmostEqual(
            sweep_5["buy_through_asks"]["gross_value_for_visible_fill"], 610.0
        )
        self.assertAlmostEqual(
            sweep_5["sell_through_bids"]["gross_value_for_visible_fill"], 497.0
        )
        self.assertAlmostEqual(sweep_5["potential_net_pnl_after_tax"], -162.7)
        sweep_10 = row["quantity_scenarios"]["10"]["immediate_book_sweep"]
        self.assertFalse(sweep_10["complete_for_requested_quantity"])
        self.assertIsNone(sweep_10["potential_net_pnl_after_tax"])

    def test_same_price_competition_does_not_claim_fifo_or_eta(self):
        depth = parse_depth_payload(self.sample["depth"]["42"], expected_item_id=42)
        row = analyze_order_book(
            item_id=42,
            name="Item",
            depth=depth,
            sell_tax_percentage=10,
            quantities=(1,),
        )
        self.assertEqual(row["queue_pressure"]["buy_same_price_visible_quantity"], 2.0)
        self.assertEqual(row["queue_pressure"]["sell_same_price_visible_quantity"], 3.0)
        self.assertEqual(row["queue_pressure"]["same_price_priority"], "unknown")
        self.assertIsNone(row["queue_pressure"]["eta_estimate"])

    def test_missing_side_produces_incomplete_book_not_zero_profit(self):
        partial = parse_depth_payload(
            {
                "itemId": 99,
                "lowestSellPricesWithVolume": [{"key": 100, "value": 2}],
                "highestBuyPricesWithVolume": [],
            },
            expected_item_id=99,
        )
        row = analyze_order_book(
            item_id=99,
            name="Partial",
            depth=partial,
            sell_tax_percentage=10,
            quantities=(1,),
        )
        self.assertEqual(row["opportunity_status"], "incomplete_book")
        self.assertIsNone(row["net_profit_per_unit"])

    def _priority_row(
        self,
        bid: int,
        ask: int,
        *,
        tax: float = 1,
        ticks: int = 1,
        quantity: int = 1000,
    ):
        depth = {
            "depth_status": "ok",
            "sell_levels": [{"price": float(ask), "quantity": float(quantity)}],
            "buy_levels": [{"price": float(bid), "quantity": float(quantity)}],
        }
        return analyze_order_book(
            item_id=99,
            name="Priority test item",
            depth=depth,
            sell_tax_percentage=tax,
            quantities=(quantity,),
            undercut_ticks=ticks,
        )["quantity_scenarios"][str(quantity)]["priority_passive"]

    def test_priority_passive_wide_spread_prices_capital_and_taxed_profit(self):
        row = self._priority_row(100, 169)
        self.assertTrue(row["viable"])
        self.assertTrue(row["profitable"])
        self.assertEqual(row["priority_buy_price"], 101)
        self.assertEqual(row["priority_sell_price"], 168)
        self.assertEqual(row["required_capital"], 101000)
        self.assertEqual(row["gross_revenue"], 168000)
        self.assertEqual(row["net_revenue_after_tax"], 166320)
        self.assertEqual(row["net_profit"], 65320)
        self.assertAlmostEqual(row["net_roi_pct"], 64.67326732673267)
        self.assertIsNone(row["reason"])

        depth = {
            "depth_status": "ok",
            "sell_levels": [{"price": 169.0, "quantity": 1000.0}],
            "buy_levels": [{"price": 100.0, "quantity": 1000.0}],
        }
        top1 = analyze_order_book(
            item_id=99,
            name="Priority test item",
            depth=depth,
            sell_tax_percentage=1,
            quantities=(1000,),
        )["reference_prices"]
        self.assertEqual(top1["best_bid_price"], 100)
        self.assertEqual(top1["best_ask_price"], 169)
        self.assertEqual(top1["passive_buy_limit_price"], 100)
        self.assertEqual(top1["passive_sell_limit_price"], 169)
        self.assertAlmostEqual(top1["passive_net_profit_per_unit_after_tax"], 67.31)

    def test_priority_passive_rejects_equal_or_crossed_spread(self):
        for ask in (101, 102):
            with self.subTest(ask=ask):
                row = self._priority_row(100, ask)
                self.assertFalse(row["viable"])
                self.assertFalse(row["profitable"])
                self.assertEqual(row["reason"], "spread_too_narrow")
                self.assertIsNone(row["required_capital"])
                self.assertIsNone(row["net_profit"])
                self.assertEqual(row["priority_buy_price"], 101)
                self.assertEqual(row["priority_sell_price"], ask - 1)

    def test_priority_passive_rejects_tiny_spread_and_unprofitable_after_tax(self):
        narrow = self._priority_row(4, 6)
        self.assertFalse(narrow["viable"])
        self.assertEqual(narrow["reason"], "spread_too_narrow")

        taxed = self._priority_row(4, 7, tax=20, quantity=100)
        self.assertTrue(taxed["viable"])
        self.assertFalse(taxed["profitable"])
        self.assertEqual(taxed["priority_buy_price"], 5)
        self.assertEqual(taxed["priority_sell_price"], 6)
        self.assertEqual(taxed["required_capital"], 500)
        self.assertEqual(taxed["gross_revenue"], 600)
        self.assertEqual(taxed["net_profit"], -20)
        self.assertEqual(taxed["net_roi_pct"], -4)
        self.assertEqual(taxed["reason"], "non_positive_after_tax")

    def test_priority_passive_can_be_disabled_and_rejects_invalid_ticks(self):
        disabled = self._priority_row(100, 169, ticks=0)
        self.assertFalse(disabled["viable"])
        self.assertEqual(disabled["reason"], "disabled")
        self.assertIsNone(disabled["net_profit"])
        self.assertIsNone(disabled["net_roi_pct"])

        for ticks in (-1, 1.5, True):
            with (
                self.subTest(ticks=ticks),
                self.assertRaisesRegex(ValueError, "undercut_ticks"),
            ):
                self._priority_row(100, 169, ticks=ticks)

    def test_priority_passive_requires_both_sides_of_the_book(self):
        for sells, buys in (
            ([{"price": 169.0, "quantity": 1000.0}], []),
            ([], [{"price": 100.0, "quantity": 1000.0}]),
        ):
            with self.subTest(sells=bool(sells), buys=bool(buys)):
                depth = {
                    "depth_status": "partial",
                    "sell_levels": sells,
                    "buy_levels": buys,
                }
                row = analyze_order_book(
                    item_id=99,
                    name="Partial item",
                    depth=depth,
                    sell_tax_percentage=1,
                    quantities=(1000,),
                )["quantity_scenarios"]["1000"]["priority_passive"]
                self.assertFalse(row["viable"])
                self.assertEqual(row["reason"], "incomplete_book")
                self.assertIsNone(row["net_profit"])


class MarketFlipperApiTests(unittest.TestCase):
    def test_scan_uses_only_get_endpoints_with_bounded_depth_requests(self):
        sample = load_sample()
        payloads = [
            sample["settings"],
            sample["metadata"],
            sample["summary"],
            sample["depth"]["42"],
            sample["depth"]["43"],
        ]
        session = Mock()
        session.get.side_effect = [response(payload) for payload in payloads]
        with patch("idleclans_market_flipper.api.time.sleep"):
            report = capture_market_flipper_snapshot(
                session,
                limit=2,
                quantities=(1, 5),
                undercut_ticks=2,
                request_pause_seconds=0,
            )
        self.assertEqual(session.get.call_count, 5)
        self.assertEqual(report["candidate_selection"]["selected_count"], 2)
        self.assertEqual([row["item_id"] for row in report["candidates"]], [42, 43])
        self.assertTrue(
            all(
                row["quantity_scenarios"]["1"]["priority_passive"]["undercut_ticks"]
                == 2
                for row in report["candidates"]
            )
        )
        self.assertEqual(report["settings"]["sell_tax_percentage"], 10.0)
        self.assertEqual(
            report["settings"]["sell_tax_source_endpoint"],
            "/api/Configuration/market-settings",
        )
        self.assertEqual(
            report["settings"]["sell_tax_source_field"], "sellTaxPercentage"
        )
        self.assertTrue(report["settings"]["sell_tax_request_started_at_utc"])
        self.assertTrue(report["settings"]["sell_tax_fetched_at_utc"])
        self.assertLessEqual(
            report["settings"]["sell_tax_request_started_at_utc"],
            report["settings"]["sell_tax_fetched_at_utc"],
        )
        self.assertTrue(
            all(call.kwargs.get("timeout") == 15 for call in session.get.call_args_list)
        )
        self.assertIn("item units traded", report["trade_volume_semantics"])
        self.assertTrue(
            all(
                call.args[0].startswith("https://query.idleclans.com/")
                for call in session.get.call_args_list
            )
        )

    def test_scan_excludes_nontradeable_and_discontinued_items_before_depth_fetch(self):
        sample = load_sample()
        session = Mock()
        session.get.side_effect = [
            response(sample["settings"]),
            response(sample["metadata"]),
            response(sample["summary"]),
            response(sample["depth"]["42"]),
            response(sample["depth"]["43"]),
        ]
        with patch("idleclans_market_flipper.api.time.sleep"):
            result = capture_market_flipper_snapshot(
                session, limit=10, quantities=(1,), request_pause_seconds=0
            )
        requested = [
            call.args[0].rsplit("/", 1)[-1] for call in session.get.call_args_list[3:]
        ]
        self.assertEqual(requested, ["42", "43"])
        self.assertNotIn(44, [row["item_id"] for row in result["candidates"]])
        self.assertNotIn(45, [row["item_id"] for row in result["candidates"]])

    def test_transient_429_retries_then_succeeds(self):
        first = response({}, status=429)
        first.raise_for_status.side_effect = requests.HTTPError("429", response=first)
        second = response({"ok": True})
        session = Mock()
        session.get.side_effect = [first, second]
        with patch("idleclans_market_flipper.api.time.sleep") as sleep:
            result = get_json(
                session, base_url="https://example.invalid", path="/probe"
            )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(session.get.call_count, 2)
        sleep.assert_called_once()

    def test_nonretryable_http_error_fails_closed(self):
        bad = response({}, status=404)
        bad.raise_for_status.side_effect = requests.HTTPError("404", response=bad)
        session = Mock()
        session.get.return_value = bad
        with self.assertRaises(MarketApiError):
            get_json(session, base_url="https://example.invalid", path="/missing")
        self.assertEqual(session.get.call_count, 1)


class MarketFlipperJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "market_flipper.db"
        init_journal(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_completed_round_trip_calculates_actual_profit_per_slot_hour(self):
        create_offer(
            db_path=self.db,
            offer_id="buy-1",
            cycle_id="cycle-1",
            item_id=42,
            side="BUY",
            limit_price=100,
            quantity=2,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy-1",
            event_type="PARTIAL_FILL",
            event_at="2026-11-09T10:05:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-100,
        )
        append_event(
            db_path=self.db,
            offer_id="buy-1",
            event_type="COMPLETED",
            event_at="2026-11-09T10:10:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-100,
        )
        create_offer(
            db_path=self.db,
            offer_id="sell-1",
            cycle_id="cycle-1",
            item_id=42,
            side="SELL",
            limit_price=120,
            quantity=2,
            listed_at="2026-11-09T10:10:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="sell-1",
            event_type="COMPLETED",
            event_at="2026-11-09T10:30:00Z",
            fill_quantity_delta=2,
            actual_gold_delta=240,
        )

        report = build_journal_report(self.db)
        cycle = report["cycles"][0]
        self.assertEqual(cycle["status"], "complete")
        self.assertEqual(cycle["realized_net_gold_delta"], 40.0)
        self.assertAlmostEqual(cycle["active_slot_hours"], 0.5)
        self.assertAlmostEqual(cycle["profit_per_slot_hour"], 80.0)

    def test_open_and_unbalanced_cycles_never_get_slot_hour_metric(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="open",
            item_id=1,
            side="BUY",
            limit_price=10,
            quantity=1,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="COMPLETED",
            event_at="2026-11-09T11:00:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-10,
        )
        report = build_journal_report(self.db)
        self.assertEqual(report["cycles"][0]["status"], "not_round_tripped")
        self.assertIsNone(report["cycles"][0]["profit_per_slot_hour"])

    def test_partial_fill_then_cancel_preserves_fill_and_is_terminal(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="cancelled",
            item_id=1,
            side="BUY",
            limit_price=10,
            quantity=3,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="PARTIAL_FILL",
            event_at="2026-11-09T10:10:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-10,
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="CANCELLED",
            event_at="2026-11-09T10:20:00Z",
        )
        cycle = build_journal_report(self.db)["cycles"][0]
        self.assertEqual(cycle["buy_filled_quantity"], 1)
        self.assertEqual(cycle["status"], "not_round_tripped")

    def test_overfill_and_naive_timestamps_are_rejected(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="c",
            item_id=1,
            side="BUY",
            limit_price=10,
            quantity=1,
            listed_at="2026-11-09T10:00:00Z",
        )
        with self.assertRaises(ValueError):
            append_event(
                db_path=self.db,
                offer_id="buy",
                event_type="COMPLETED",
                event_at="2026-11-09T10:10:00Z",
                fill_quantity_delta=2,
                actual_gold_delta=-20,
            )
        with self.assertRaises(ValueError):
            append_event(
                db_path=self.db,
                offer_id="buy",
                event_type="CANCELLED",
                event_at="2026-11-09T10:10:00",
            )

    def test_slot_metric_requires_settlement_for_every_filled_unit(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="partial-settlement",
            item_id=42,
            side="BUY",
            limit_price=100,
            quantity=2,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="PARTIAL_FILL",
            event_at="2026-11-09T10:05:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-100,
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="COMPLETED",
            event_at="2026-11-09T10:10:00Z",
            fill_quantity_delta=1,
        )
        create_offer(
            db_path=self.db,
            offer_id="sell",
            cycle_id="partial-settlement",
            item_id=42,
            side="SELL",
            limit_price=120,
            quantity=2,
            listed_at="2026-11-09T10:10:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="sell",
            event_type="COMPLETED",
            event_at="2026-11-09T10:30:00Z",
            fill_quantity_delta=2,
            actual_gold_delta=240,
        )
        cycle = build_journal_report(self.db)["cycles"][0]
        self.assertEqual(cycle["status"], "settlement_missing")
        self.assertIsNone(cycle["realized_net_gold_delta"])
        self.assertIsNone(cycle["profit_per_slot_hour"])

    def test_collection_total_settlement_cannot_be_double_counted(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="collect-double",
            item_id=42,
            side="BUY",
            limit_price=100,
            quantity=1,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="COMPLETED",
            event_at="2026-11-09T10:10:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-100,
        )
        with self.assertRaisesRegex(
            ValueError, "COLLECTED settlement cannot be combined"
        ):
            append_event(
                db_path=self.db,
                offer_id="buy",
                event_type="COLLECTED",
                event_at="2026-11-09T10:15:00Z",
                actual_gold_delta=-100,
            )

    def test_cycle_with_multiple_item_ids_is_not_reported_as_complete(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="mixed",
            item_id=42,
            side="BUY",
            limit_price=100,
            quantity=1,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="COMPLETED",
            event_at="2026-11-09T10:10:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=-100,
        )
        create_offer(
            db_path=self.db,
            offer_id="sell",
            cycle_id="mixed",
            item_id=43,
            side="SELL",
            limit_price=120,
            quantity=1,
            listed_at="2026-11-09T10:10:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="sell",
            event_type="COMPLETED",
            event_at="2026-11-09T10:20:00Z",
            fill_quantity_delta=1,
            actual_gold_delta=120,
        )
        cycle = build_journal_report(self.db)["cycles"][0]
        self.assertEqual(cycle["status"], "mixed_items")
        self.assertIsNone(cycle["profit_per_slot_hour"])

    def test_collect_event_can_record_actual_settlement_delta_after_close(self):
        create_offer(
            db_path=self.db,
            offer_id="buy",
            cycle_id="collected",
            item_id=1,
            side="BUY",
            limit_price=10,
            quantity=1,
            listed_at="2026-11-09T10:00:00Z",
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="COMPLETED",
            event_at="2026-11-09T10:10:00Z",
            fill_quantity_delta=1,
        )
        append_event(
            db_path=self.db,
            offer_id="buy",
            event_type="COLLECTED",
            event_at="2026-11-09T10:15:00Z",
            actual_gold_delta=-10,
        )
        report = build_journal_report(self.db)
        self.assertEqual(report["cycles"][0]["status"], "not_round_tripped")


if __name__ == "__main__":
    unittest.main()
