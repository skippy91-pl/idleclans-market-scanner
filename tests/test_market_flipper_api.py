"""Boundary and failure-path tests for Market Flipper API and core logic."""

import math
import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

import requests

from idleclans_market_flipper.api import (
    MAX_RETRY_AFTER_SECONDS,
    MarketApiError,
    _retry_after_seconds,
    _retry_delay,
    capture_market_flipper_snapshot,
    get_json,
)
from idleclans_market_flipper.core import (
    _quantity_at_price,
    _sweep_levels,
    analyze_order_book,
    is_number,
    nonnegative_number,
    normalize_offer_levels,
    parse_activity_summary,
    parse_catalog,
    parse_depth_payload,
    parse_market_settings,
    positive_number,
    valid_item_id,
)


def make_response(
    payload=None,
    *,
    status_code=200,
    headers=None,
    json_error=None,
):
    response = Mock()
    response.status_code = status_code
    response.headers = {} if headers is None else headers
    response.raise_for_status.return_value = None
    response.json.return_value = payload
    if json_error is not None:
        response.json.side_effect = json_error
    return response


def make_depth(
    *,
    item_id=1,
    sells=None,
    buys=None,
):
    return {
        "itemId": item_id,
        "lowestSellPricesWithVolume": (
            [{"key": 110, "value": 3}] if sells is None else sells
        ),
        "highestBuyPricesWithVolume": (
            [{"key": 100, "value": 2}] if buys is None else buys
        ),
    }


class NumericValidationTests(unittest.TestCase):
    def test_numeric_helpers_reject_bool_text_and_non_finite_values(self):
        for value in (0, 1, 1.5, Decimal("2.5")):
            with self.subTest(value=value):
                self.assertTrue(is_number(value))

        for value in (True, False, "1", None, math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                self.assertFalse(is_number(value))
                self.assertFalse(positive_number(value))
                self.assertFalse(nonnegative_number(value))

        self.assertFalse(positive_number(0))
        self.assertTrue(nonnegative_number(0))
        self.assertFalse(positive_number(-1))
        self.assertFalse(nonnegative_number(-1))

    def test_item_id_normalization_handles_noncanonical_and_unusual_values(self):
        self.assertEqual(valid_item_id(42), 42)
        self.assertEqual(valid_item_id(0), 0)
        self.assertEqual(valid_item_id("0"), 0)
        self.assertEqual(valid_item_id("42"), 42)
        self.assertEqual(valid_item_id(" 42 "), 42)
        self.assertEqual(valid_item_id(Decimal("42")), 42)

        for value in (
            True,
            False,
            None,
            "",
            "abc",
            "042",
            "42.0",
            42.0,
            -1,
            math.inf,
            math.nan,
        ):
            with self.subTest(value=value):
                self.assertIsNone(valid_item_id(value))


class MarketSettingsAndCatalogTests(unittest.TestCase):
    def test_settings_accept_tax_boundaries_and_omit_absent_slot_caps(self):
        self.assertEqual(
            parse_market_settings({"sellTaxPercentage": 0}),
            {"sell_tax_percentage": 0.0},
        )
        self.assertEqual(
            parse_market_settings(
                {
                    "sellTaxPercentage": 100,
                    "maxOfferSlotsFree": 0,
                    "maxOfferSlotsPremium": 6,
                }
            ),
            {
                "sell_tax_percentage": 100.0,
                "max_offer_slots_free": 0,
                "max_offer_slots_premium": 6,
            },
        )

    def test_settings_reject_invalid_payload_tax_and_slot_caps(self):
        for payload in (
            None,
            [],
            "settings",
            {},
            {"sellTaxPercentage": -0.01},
            {"sellTaxPercentage": 100.01},
            {"sellTaxPercentage": True},
            {"sellTaxPercentage": math.nan},
            {"sellTaxPercentage": math.inf},
            {"sellTaxPercentage": "10"},
        ):
            with (
                self.subTest(payload=payload),
                self.assertRaises(ValueError),
            ):
                parse_market_settings(payload)

        for slot_value in (-1, True, 1.5, "3"):
            with (
                self.subTest(slot_value=slot_value),
                self.assertRaises(ValueError),
            ):
                parse_market_settings(
                    {
                        "sellTaxPercentage": 10,
                        "maxOfferSlotsFree": slot_value,
                    }
                )

    def test_catalog_rejects_empty_or_unusable_metadata(self):
        for payload in (None, {}, "items", []):
            with (
                self.subTest(payload=payload),
                self.assertRaises(ValueError),
            ):
                parse_catalog(payload)

        with self.assertRaises(ValueError):
            parse_catalog([None, {}, {"id": True}, {"id": "bad"}])

    def test_catalog_skips_bad_rows_and_uses_fallback_name(self):
        catalog = parse_catalog(
            [
                None,
                "not-an-object",
                {"id": "invalid"},
                {"id": "42", "name": ""},
                {"id": 43, "name": "Known", "tradeable": False},
            ]
        )

        self.assertEqual(catalog[42]["name"], "Item #42")
        self.assertIsNone(catalog[42]["tradeable"])
        self.assertEqual(catalog[43]["name"], "Known")
        self.assertFalse(catalog[43]["tradeable"])
        zero_id_catalog = parse_catalog(
            [{"id": 0, "name": "Spruce log", "tradeable": True, "discontinued": False}]
        )
        self.assertEqual(zero_id_catalog[0]["item_id"], 0)
        self.assertEqual(zero_id_catalog[0]["name"], "Spruce log")


class ActivityAndDepthParsingTests(unittest.TestCase):
    def test_activity_summary_supports_mapping_and_array_with_zero_volume(self):
        mapped = parse_activity_summary(
            {
                "42": {
                    "tradeVolume": 0,
                    "lastTradeTimestamp": "2026-11-13T10:00:00Z",
                    "maxTradePrice": 12,
                },
                "43": {"tradeVolume": 4, "maxTradePrice": 0},
            }
        )
        self.assertEqual(mapped[42]["trade_volume_1d_raw"], 0.0)
        self.assertEqual(mapped[42]["trade_volume_unit"], "items")
        self.assertEqual(mapped[42]["max_trade_price"], 12)
        self.assertIsNone(mapped[43]["max_trade_price"])

        listed = parse_activity_summary([{"itemId": 44, "tradeVolume": Decimal("3.5")}])
        self.assertEqual(listed[44]["trade_volume_1d_raw"], 3.5)
        self.assertEqual(listed[44]["trade_volume_unit"], "items")

        missing_and_zero = parse_activity_summary(
            [{"itemId": 45}, {"itemId": 46, "tradeVolume": 0}]
        )
        self.assertNotIn(45, missing_and_zero)
        self.assertEqual(missing_and_zero[46]["trade_volume_1d_raw"], 0.0)

    def test_activity_summary_skips_malformed_rows_and_rejects_empty_results(self):
        with self.assertRaises(ValueError):
            parse_activity_summary(None)

        for payload in (
            {},
            [],
            [None, "bad", {"itemId": 1, "tradeVolume": True}],
            {"bad": {"tradeVolume": 1}},
            {"1": {"tradeVolume": -1}},
            {"2": {"tradeVolume": math.nan}},
            {"3": {"tradeVolume": "5"}},
            {"4": {"itemId": None, "tradeVolume": 5}},
        ):
            with (
                self.subTest(payload=payload),
                self.assertRaises(ValueError),
            ):
                parse_activity_summary(payload)

        parsed = parse_activity_summary(
            [
                None,
                {"itemId": 0, "tradeVolume": 1},
                {"itemId": 5, "tradeVolume": 2, "maxTradePrice": math.inf},
            ]
        )
        self.assertEqual(parsed[5]["max_trade_price"], None)

    def test_offer_level_normalization_validates_and_sorts_both_sides(self):
        raw = [
            None,
            {"key": 0, "value": 1},
            {"key": 120, "value": 2},
            {"key": 100, "value": 4},
            {"key": 110, "value": -1},
            {"key": True, "value": 1},
            {"key": 105, "value": math.nan},
        ]

        self.assertEqual(
            normalize_offer_levels(raw, side="sell"),
            [
                {"price": 100.0, "quantity": 4.0},
                {"price": 120.0, "quantity": 2.0},
            ],
        )
        self.assertEqual(
            normalize_offer_levels(raw, side="buy"),
            [
                {"price": 120.0, "quantity": 2.0},
                {"price": 100.0, "quantity": 4.0},
            ],
        )
        self.assertEqual(normalize_offer_levels([], side="sell"), [])

    def test_offer_level_normalization_rejects_wrong_or_all_invalid_arrays(self):
        for raw in (None, {}, "offers"):
            with (
                self.subTest(raw=raw),
                self.assertRaises(ValueError),
            ):
                normalize_offer_levels(raw, side="sell")

        for raw in ([None], [{"key": 0, "value": 1}], [{"key": 10, "value": 0}]):
            with (
                self.subTest(raw=raw),
                self.assertRaises(ValueError),
            ):
                normalize_offer_levels(raw, side="buy")

    def test_depth_parser_rejects_invalid_shape_missing_sides_and_wrong_item(self):
        with self.assertRaises(ValueError):
            parse_depth_payload(None, expected_item_id=1)
        with self.assertRaisesRegex(ValueError, "missing offer-level arrays"):
            parse_depth_payload({"itemId": 1}, expected_item_id=1)
        with self.assertRaisesRegex(ValueError, "does not match"):
            parse_depth_payload(make_depth(item_id=2), expected_item_id=1)

        malformed = make_depth(sells="not-an-array")
        with self.assertRaisesRegex(ValueError, "sell offer levels"):
            parse_depth_payload(malformed, expected_item_id=1)

        malformed = make_depth(buys=[{"key": 10, "value": 0}])
        with self.assertRaisesRegex(ValueError, "buy offer levels"):
            parse_depth_payload(malformed, expected_item_id=1)

    def test_depth_parser_distinguishes_empty_partial_and_complete_books(self):
        empty = parse_depth_payload(make_depth(sells=[], buys=[]), expected_item_id=1)
        partial = parse_depth_payload(make_depth(buys=[]), expected_item_id=1)
        complete = parse_depth_payload(make_depth(), expected_item_id=1)
        self.assertEqual(empty["depth_status"], "empty")
        self.assertEqual(partial["depth_status"], "partial")
        self.assertEqual(complete["depth_status"], "ok")
        self.assertEqual(empty["trade_volume_1d_comprehensive_raw"], None)

    def test_depth_parser_keeps_only_valid_optional_metrics(self):
        payload = make_depth()
        payload.update(
            {
                "itemId": "not-an-id",
                "averagePrice1Day": 0,
                "averagePrice7Days": 120,
                "averagePrice30Days": math.inf,
                "tradeVolume1Day": 0,
            }
        )
        parsed = parse_depth_payload(payload, expected_item_id=1)
        self.assertIsNone(parsed["average_price_1d"])
        self.assertEqual(parsed["average_price_7d"], 120)
        self.assertIsNone(parsed["average_price_30d"])
        self.assertEqual(parsed["trade_volume_1d_comprehensive_raw"], 0.0)


class OrderBookEconomicsTests(unittest.TestCase):
    def test_price_quantity_helpers_cover_missing_matching_and_skipped_levels(self):
        levels = [
            {"price": 100.0, "quantity": 2.0},
            {"price": 100.0, "quantity": 3.0},
            {"price": 110.0, "quantity": 4.0},
        ]
        self.assertEqual(_quantity_at_price(levels, None), 0.0)
        self.assertEqual(_quantity_at_price(levels, 100.0), 5.0)
        self.assertEqual(_quantity_at_price(levels, 90.0), 0.0)

        empty_sweep = _sweep_levels([], 2)
        self.assertEqual(empty_sweep["filled_quantity"], 0.0)
        self.assertEqual(empty_sweep["unfilled_quantity"], 2.0)
        self.assertIsNone(empty_sweep["average_price_for_visible_fill"])
        self.assertFalse(empty_sweep["complete_for_requested_quantity"])

        zero_sweep = _sweep_levels(levels, 0)
        self.assertEqual(zero_sweep["filled_quantity"], 0.0)
        self.assertIsNone(zero_sweep["average_price_for_visible_fill"])
        self.assertTrue(zero_sweep["complete_for_requested_quantity"])

    def test_sweep_reports_partial_and_full_fill_with_weighted_average(self):
        levels = [
            {"price": 10.0, "quantity": 1.0},
            {"price": 20.0, "quantity": 2.0},
        ]
        partial = _sweep_levels(levels, 5)
        self.assertEqual(partial["filled_quantity"], 3.0)
        self.assertEqual(partial["unfilled_quantity"], 2.0)
        self.assertFalse(partial["complete_for_requested_quantity"])

        complete = _sweep_levels(levels, 2)
        self.assertEqual(complete["filled_quantity"], 2.0)
        self.assertEqual(complete["average_price_for_visible_fill"], 15.0)
        self.assertTrue(complete["complete_for_requested_quantity"])

    def test_order_book_handles_incomplete_and_empty_sides(self):
        for sells, buys in (
            ([], [{"price": 100.0, "quantity": 1.0}]),
            ([{"price": 110.0, "quantity": 1.0}], []),
            ([], []),
        ):
            with self.subTest(sells=sells, buys=buys):
                row = analyze_order_book(
                    item_id=1,
                    name="Partial",
                    depth={
                        "depth_status": "partial",
                        "sell_levels": sells,
                        "buy_levels": buys,
                    },
                    sell_tax_percentage=10,
                    quantities=(1,),
                )
                self.assertEqual(row["opportunity_status"], "incomplete_book")
                self.assertIsNone(row["spread_pct"])
                self.assertIsNone(row["net_profit_per_unit"])
                self.assertIsNone(
                    row["queue_pressure"]["buy_better_price_quantity_at_best_bid"]
                    if not buys
                    else row["queue_pressure"]["sell_better_price_quantity_at_best_ask"]
                    if not sells
                    else None
                )

    def test_tax_boundaries_and_break_even_do_not_change_selection_semantics(self):
        depth = parse_depth_payload(
            make_depth(
                sells=[{"key": 100, "value": 2}],
                buys=[{"key": 100, "value": 2}],
            ),
            expected_item_id=1,
        )
        no_tax = analyze_order_book(
            item_id=1,
            name="No tax",
            depth=depth,
            sell_tax_percentage=0,
            quantities=(1,),
        )
        full_tax = analyze_order_book(
            item_id=1,
            name="Full tax",
            depth=depth,
            sell_tax_percentage=100,
            quantities=(1,),
        )
        self.assertEqual(no_tax["opportunity_status"], "non_positive_after_tax")
        self.assertEqual(no_tax["net_profit_per_unit"], 0.0)
        self.assertEqual(full_tax["net_profit_per_unit"], -100.0)
        self.assertEqual(full_tax["net_margin_pct"], -100.0)

    def test_order_book_rejects_invalid_tax_and_quantity_scenarios(self):
        depth = parse_depth_payload(make_depth(), expected_item_id=1)
        for tax in (-1, 100.01, True, math.nan, math.inf):
            with (
                self.subTest(tax=tax),
                self.assertRaises(ValueError),
            ):
                analyze_order_book(
                    item_id=1,
                    name="Invalid tax",
                    depth=depth,
                    sell_tax_percentage=tax,
                    quantities=(1,),
                )

        for quantities in ((), (0,), (-1,), (True,), (1.5,)):
            with (
                self.subTest(quantities=quantities),
                self.assertRaises(ValueError),
            ):
                analyze_order_book(
                    item_id=1,
                    name="Invalid quantity",
                    depth=depth,
                    sell_tax_percentage=10,
                    quantities=quantities,
                )


class MarketApiRetryTests(unittest.TestCase):
    def test_retry_after_values_are_parsed_capped_and_fall_back_safely(self):
        self.assertEqual(
            _retry_delay(1, make_response({}, headers={"Retry-After": "2.5"})),
            2.5,
        )
        self.assertEqual(
            _retry_delay(2, make_response({}, headers={"Retry-After": "99"})),
            MAX_RETRY_AFTER_SECONDS,
        )
        self.assertEqual(
            _retry_delay(1, make_response({}, headers={"Retry-After": "-1"})),
            0.5,
        )
        self.assertEqual(
            _retry_delay(1, make_response({}, headers={"Retry-After": "invalid"})),
            0.5,
        )
        response = make_response({})
        response.headers = None
        self.assertEqual(_retry_delay(1, response), 0.5)
        self.assertEqual(_retry_delay(3), 2.0)

    def test_get_json_preserves_retry_metadata_for_scheduler(self):
        response = make_response(
            {}, status_code=429, headers={"Retry-After": "120"}
        )
        response.raise_for_status.side_effect = requests.HTTPError(
            "429", response=response
        )
        session = Mock()
        session.get.return_value = response
        with self.assertRaises(MarketApiError) as raised:
            get_json(
                session,
                base_url="https://example.test",
                path="/limited",
                max_attempts=1,
            )
        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(raised.exception.retry_after_seconds, 120.0)
        self.assertEqual(raised.exception.cause_type, "HTTPError")

    def test_rate_limit_scheduler_can_disable_in_call_retries(self):
        response = make_response(
            {}, status_code=429, headers={"Retry-After": "120"}
        )
        response.raise_for_status.side_effect = requests.HTTPError(
            "429", response=response
        )
        session = Mock()
        session.get.return_value = response

        with self.assertRaises(MarketApiError) as raised:
            get_json(
                session,
                base_url="https://example.test",
                path="/inventory",
                retry_on_rate_limit=False,
            )

        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(raised.exception.retry_after_seconds, 120.0)

    def test_retry_after_parses_http_dates_with_and_without_timezone(self):
        headers = (
            "Tue, 01 Jan 2030 00:00:00 GMT",
            "Tue, 01 Jan 2030 00:00:00",
        )
        for value in headers:
            with self.subTest(retry_after=value):
                response = make_response(headers={"Retry-After": value})
                self.assertGreater(_retry_after_seconds(response), 0)

    def test_get_json_rejects_nonpositive_attempt_count(self):
        session = Mock()
        with self.assertRaisesRegex(ValueError, "max_attempts must be positive"):
            get_json(
                session,
                base_url="https://example.test",
                path="/zero-attempts",
                max_attempts=0,
            )
        session.get.assert_not_called()

    def test_get_json_success_with_and_without_timing(self):
        session = Mock()
        session.get.return_value = make_response({"ok": True})
        timing = {}

        result = get_json(
            session,
            base_url="https://example.invalid/",
            path="/probe",
            timeout=7,
            timing=timing,
        )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(
            session.get.call_args.args[0],
            "https://example.invalid/probe",
        )
        self.assertEqual(session.get.call_args.kwargs["timeout"], 7)
        self.assertLessEqual(
            timing["request_started_at_utc"],
            timing["response_received_at_utc"],
        )

        session.get.return_value = make_response({"without_timing": True})
        self.assertEqual(
            get_json(
                session,
                base_url="https://example.invalid",
                path="probe",
            ),
            {"without_timing": True},
        )

    def test_get_json_retries_connection_and_http_status_failures(self):
        retryable = make_response({}, status_code=503)
        retryable.raise_for_status.side_effect = requests.HTTPError("503")
        session = Mock()
        session.get.side_effect = [
            requests.ConnectionError("offline"),
            retryable,
            make_response({"ok": True}),
        ]

        with patch("idleclans_market_flipper.api.time.sleep") as sleep:
            result = get_json(
                session,
                base_url="https://example.invalid",
                path="/probe",
                max_attempts=3,
            )

        self.assertEqual(result, {"ok": True})
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_get_json_exhausts_retryable_errors_and_does_not_retry_404(self):
        session = Mock()
        session.get.side_effect = requests.Timeout("slow")
        with (
            patch("idleclans_market_flipper.api.time.sleep") as sleep,
            self.assertRaisesRegex(MarketApiError, "Timeout"),
        ):
            get_json(
                session,
                base_url="https://example.invalid",
                path="/slow",
                max_attempts=2,
            )
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(sleep.call_count, 1)

        missing = make_response({}, status_code=404)
        missing.raise_for_status.side_effect = requests.HTTPError(
            "404",
            response=missing,
        )
        session.get.reset_mock()
        session.get.side_effect = None
        session.get.return_value = missing
        with self.assertRaisesRegex(MarketApiError, "HTTPError"):
            get_json(
                session,
                base_url="https://example.invalid",
                path="/missing",
            )
        self.assertEqual(session.get.call_count, 1)

    def test_get_json_rejects_invalid_attempt_count_and_json_values(self):
        session = Mock()
        with self.assertRaises(ValueError):
            get_json(
                session,
                base_url="https://example.invalid",
                path="/invalid",
                max_attempts=0,
            )
        session.get.return_value = make_response(
            json_error=ValueError("malformed JSON")
        )
        with self.assertRaisesRegex(MarketApiError, "invalid JSON"):
            get_json(
                session,
                base_url="https://example.invalid",
                path="/invalid-json",
            )

        session.get.return_value = make_response(
            json_error=TypeError("unexpected payload")
        )
        with self.assertRaisesRegex(MarketApiError, "invalid JSON"):
            get_json(
                session,
                base_url="https://example.invalid",
                path="/invalid-type",
            )
        self.assertEqual(session.get.call_count, 2)


class MarketApiSnapshotTests(unittest.TestCase):
    def test_snapshot_rejects_invalid_limits_and_negative_pause(self):
        session = Mock()
        for limit in (0, 101, True, 1.5):
            with (
                self.subTest(limit=limit),
                self.assertRaises(ValueError),
            ):
                capture_market_flipper_snapshot(session, limit=limit)

        with self.assertRaises(ValueError):
            capture_market_flipper_snapshot(
                session,
                request_pause_seconds=-0.1,
            )
        session.get.assert_not_called()

    def test_snapshot_returns_empty_selection_without_depth_requests(self):
        session = Mock()
        session.get.side_effect = [
            make_response({"sellTaxPercentage": 10}),
            make_response(
                [
                    {"id": 1, "tradeable": False},
                    {"id": 2, "discontinued": True},
                    {"id": 3, "tradeable": True},
                ]
            ),
            make_response(
                {
                    "1": {"tradeVolume": 100},
                    "2": {"tradeVolume": 90},
                }
            ),
        ]

        report = capture_market_flipper_snapshot(
            session,
            limit=10,
            request_pause_seconds=0,
        )

        self.assertEqual(report["candidate_selection"]["selected_count"], 0)
        self.assertEqual(report["candidates"], [])
        self.assertEqual(report["item_errors"], [])
        self.assertEqual(session.get.call_count, 3)

    def test_snapshot_captures_item_errors_and_continues_with_next_candidate(self):
        session = Mock()
        session.get.side_effect = [
            make_response({"sellTaxPercentage": 10}),
            make_response(
                [
                    {"id": 4, "tradeable": None, "discontinued": None},
                    {"id": 5},
                    {"id": 6, "tradeable": False},
                    {"id": 7},
                ]
            ),
            make_response(
                {
                    "4": {"tradeVolume": 1},
                    "5": {"tradeVolume": 0},
                    "6": {"tradeVolume": 100},
                }
            ),
            make_response(make_depth(item_id=99)),
            make_response(make_depth(item_id=5)),
        ]

        with patch("idleclans_market_flipper.api.time.sleep") as sleep:
            report = capture_market_flipper_snapshot(
                session,
                limit=10,
                quantities=(1,),
                request_pause_seconds=0.01,
            )

        self.assertEqual(report["candidate_selection"]["selected_count"], 2)
        self.assertEqual([row["item_id"] for row in report["candidates"]], [5])
        self.assertEqual([row["item_id"] for row in report["item_errors"]], [4])
        self.assertIn("does not match", report["item_errors"][0]["error"])
        sleep.assert_called_once_with(0.01)
        self.assertEqual(session.get.call_count, 5)

    def test_snapshot_continues_after_an_exhausted_item_http_failure(self):
        failed_responses = []
        for _ in range(3):
            failed = make_response({}, status_code=503)
            failed.raise_for_status.side_effect = requests.HTTPError(
                "503",
                response=failed,
            )
            failed_responses.append(failed)

        session = Mock()
        session.get.side_effect = [
            make_response({"sellTaxPercentage": 10}),
            make_response([{"id": 8}, {"id": 9}]),
            make_response(
                {
                    "8": {"tradeVolume": 2},
                    "9": {"tradeVolume": 1},
                }
            ),
            *failed_responses,
            make_response(make_depth(item_id=9)),
        ]

        with patch("idleclans_market_flipper.api.time.sleep"):
            report = capture_market_flipper_snapshot(
                session,
                limit=2,
                quantities=(1,),
                request_pause_seconds=0,
            )

        self.assertEqual([row["item_id"] for row in report["candidates"]], [9])
        self.assertEqual([row["item_id"] for row in report["item_errors"]], [8])
        self.assertIn("MarketApiError", report["item_errors"][0]["error"])
        self.assertEqual(session.get.call_count, 7)


if __name__ == "__main__":
    unittest.main()
