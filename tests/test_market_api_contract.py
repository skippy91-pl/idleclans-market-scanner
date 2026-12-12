import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

import market_scanner as scanner
from idleclans_market_flipper.core import parse_activity_summary

MODULE_PATH = Path(__file__).resolve().parents[1] / "analyze_market_trends.py"

_spec = importlib.util.spec_from_file_location("analyze_market_trends_contract", MODULE_PATH)
trend = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trend)

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "market_api"


def load_fixture(name):
    with (FIXTURE_DIR / name).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def json_response(payload, status_code=200):
    response = MagicMock()
    response.json.return_value = payload
    response.status_code = status_code
    response.raise_for_status.return_value = None
    return response


class MarketApiConsumerContractTests(unittest.TestCase):
    """Test the client-consumed response shapes using synthetic fixtures only."""

    def test_market_settings_fixture_runs_through_scanner_tax_parser(self):
        session = MagicMock()
        session.get.return_value = json_response(load_fixture("market_settings.json"))

        tax = scanner.get_market_tax(session)

        self.assertEqual(tax, 7.5)
        session.get.assert_called_once_with(
            f"{scanner.BASE_URL}/api/Configuration/market-settings", timeout=10
        )

    def test_metadata_fixture_runs_through_scanner_catalog_parser(self):
        session = MagicMock()
        session.get.return_value = json_response(load_fixture("items_metadata.json"))

        catalog = scanner.get_all_items_catalog(session)

        self.assertEqual(catalog[42]["name"], "Synthetic Item")
        session.get.assert_called_once_with(
            f"{scanner.BASE_URL}/api/Items/metadata", timeout=10
        )

    def test_summary_fixture_runs_through_scanner_volume_parser(self):
        session = MagicMock()
        session.get.return_value = json_response(load_fixture("prices_summary_1d.json"))

        volumes = scanner.get_market_volumes(session)

        self.assertEqual(volumes, {42: 24.0})
        session.get.assert_called_once_with(
            f"{scanner.BASE_URL}/api/PlayerMarket/items/prices/summary?period=1d",
            timeout=15,
        )

    def test_history_fixture_runs_through_scanner_weighted_average_parser(self):
        session = MagicMock()
        session.get.return_value = json_response(load_fixture("prices_history_7d.json"))

        averages = scanner.get_7d_price_averages(session)

        self.assertAlmostEqual(averages[42], 113.3333333333, places=8)
        session.get.assert_called_once_with(
            f"{scanner.BASE_URL}/api/PlayerMarket/items/prices/history?period=7d",
            timeout=15,
        )

    def test_latest_prices_fixture_is_consumed_by_profit_calculation(self):
        rows = load_fixture("prices_latest.json")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        with patch.multiple(
            scanner,
            MIN_PROFIT_MARGIN_PCT=8.0,
            MIN_BUY_PRICE=50,
            MIN_DAILY_VOLUME=10,
            ANTI_PUMP_MULTIPLIER=1.6,
        ):
            opportunity = scanner.calculate_opportunity(
                row,
                item_id=row["itemId"],
                catalog={42: {"name": "Synthetic Item"}},
                volumes={42: 24},
                averages_7d={42: 113.3333333333},
                tax_pct=7.5,
            )

        self.assertIsNotNone(opportunity)
        self.assertEqual(opportunity["buy_price"], 100)
        self.assertAlmostEqual(opportunity["profit_raw"], 34.125, places=8)
        self.assertEqual(opportunity["name"], "Synthetic Item")

    def test_summary_fixture_runs_through_analyzer_consumer(self):
        summary = load_fixture("prices_summary_1d.json")
        response = json_response(summary)

        with patch.object(trend, "get_market_tax", return_value=7.5), \
             patch.object(trend, "init_db") as init_db, \
             patch.object(trend, "get_item_catalog", return_value={42: "Synthetic Item"}), \
             patch.object(trend.requests, "get", return_value=response) as http_get, \
             patch.object(trend, "save_snapshot_to_db") as save_snapshot, \
             patch.object(trend, "is_delta_significant", return_value=False), \
             patch.object(trend, "send_push_to_uptime_kuma") as push:
            trend.analyze_market_trends()

        init_db.assert_called_once_with()
        http_get.assert_called_once_with(
            f"{trend.BASE_URL}/api/PlayerMarket/items/prices/summary?period=1d",
            timeout=10,
        )
        save_snapshot.assert_called_once()
        rows = save_snapshot.call_args.args[0]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 42)
        self.assertEqual(rows[0]["volume"], 24)
        self.assertEqual(rows[0]["first_price"], 100.0)
        self.assertEqual(rows[0]["last_price"], 120.0)
        self.assertEqual(rows[0]["avg_24h"], 110.0)
        self.assertEqual(rows[0]["gross_change_pct"], 20.0)
        self.assertEqual(rows[0]["net_margin_pct"], 11.0)
        push.assert_called_once_with()

    def test_comprehensive_fixture_runs_through_analyzer_depth_parser(self):
        response = json_response(load_fixture("prices_comprehensive_42.json"))

        with patch.object(trend.requests, "get", return_value=response) as http_get:
            depth = trend.get_comprehensive_depth_and_capital(42)

        http_get.assert_called_once_with(
            f"{trend.BASE_URL}/api/PlayerMarket/items/prices/latest/comprehensive/42",
            timeout=5,
        )
        self.assertEqual(depth["top1_sell"], 100)
        self.assertEqual(depth["top1_buy"], 95)
        self.assertEqual(depth["spread_pct"], 5.0)
        self.assertEqual(depth["buyout_cost"], 805)
        self.assertEqual(depth["buyout_volume"], 8)

    def test_comprehensive_parser_returns_none_for_unknown_offer_shape(self):
        response = json_response({
            "itemId": 42,
            "lowestSellPricesWithVolume": [{"price": 100, "amount": 3}],
            "highestBuyPricesWithVolume": [{"price": 95, "amount": 4}],
        })
        with patch.object(trend.requests, "get", return_value=response):
            self.assertIsNone(trend.get_comprehensive_depth_and_capital(42))

    def test_comprehensive_empty_order_book_is_a_valid_zero_result(self):
        response = json_response({
            "itemId": 42,
            "lowestSellPricesWithVolume": [],
            "highestBuyPricesWithVolume": [],
        })
        with patch.object(trend.requests, "get", return_value=response):
            depth = trend.get_comprehensive_depth_and_capital(42)

        self.assertEqual(
            depth,
            {
                "top1_sell": 0,
                "top1_buy": 0,
                "spread_pct": 0.0,
                "buyout_cost": 0,
                "buyout_volume": 0,
            },
        )

    def test_analyzer_comprehensive_timeout_returns_none(self):
        with (
            patch.object(
                trend.requests, "get", side_effect=requests.Timeout("simulated timeout")
            ) as http_get,
            patch("idleclans_market_flipper.api.time.sleep"),
        ):
            depth = trend.get_comprehensive_depth_and_capital(42)

        self.assertIsNone(depth)
        self.assertEqual(http_get.call_count, 3)
        self.assertEqual(http_get.call_args.kwargs["timeout"], 5)

    def test_analyzer_comprehensive_http_errors_return_none(self):
        for status_code in (429, 500, 503):
            with self.subTest(status_code=status_code):
                response = MagicMock(status_code=status_code)
                response.raise_for_status.side_effect = requests.HTTPError(
                    f"simulated HTTP {status_code}", response=response
                )
                with (
                    patch.object(trend.requests, "get", return_value=response) as http_get,
                    patch("idleclans_market_flipper.api.time.sleep"),
                ):
                    self.assertIsNone(trend.get_comprehensive_depth_and_capital(42))
                self.assertEqual(http_get.call_count, 3)

    def test_analyzer_comprehensive_invalid_json_and_payloads_return_none(self):
        invalid_json_response = MagicMock(status_code=200)
        invalid_json_response.json.side_effect = ValueError("simulated invalid JSON")
        with patch.object(trend.requests, "get", return_value=invalid_json_response):
            self.assertIsNone(trend.get_comprehensive_depth_and_capital(42))

        payloads = (
            None,
            [],
            {},
            {"lowestSellPricesWithVolume": "not-a-list", "highestBuyPricesWithVolume": []},
            {"lowestSellPricesWithVolume": [], "highestBuyPricesWithVolume": [{"key": "nan", "value": 4}]},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                response = json_response(payload)
                with patch.object(trend.requests, "get", return_value=response):
                    self.assertIsNone(trend.get_comprehensive_depth_and_capital(42))

    def test_critical_scanner_endpoints_propagate_http_errors(self):
        cases = (
            (scanner.get_all_items_catalog, 10),
            (scanner.get_market_volumes, 15),
            (scanner.get_7d_price_averages, 15),
        )
        for consumer, timeout in cases:
            with self.subTest(consumer=consumer.__name__):
                response = MagicMock()
                response.status_code = 429
                response.headers = {"Retry-After": "0"}
                response.raise_for_status.side_effect = requests.HTTPError(
                    "simulated HTTP 429", response=response
                )
                session = MagicMock()
                session.get.return_value = response

                with (
                    patch("idleclans_market_flipper.api.time.sleep"),
                    self.assertRaisesRegex(scanner.MarketApiError, "HTTPError"),
                ):
                    consumer(session)

                self.assertEqual(session.get.call_count, 3)
                self.assertEqual(session.get.call_args.kwargs["timeout"], timeout)



class MarketOpenApiConsumerContractTests(unittest.TestCase):
    def test_openapi_contract_has_server_operation_ids_and_response_schemas(self):
        contract_path = Path(__file__).resolve().parents[1] / "docs" / "market-api-client-contract.openapi.json"
        with contract_path.open("r", encoding="utf-8") as handle:
            contract = json.load(handle)

        self.assertEqual(contract["servers"][0]["url"], scanner.BASE_URL)
        self.assertIn("consumer-side contract", contract["info"]["description"].lower())
        latest_parameters = contract["paths"]["/api/PlayerMarket/items/prices/latest"]["get"]["parameters"]
        include_average = next(parameter for parameter in latest_parameters if parameter["name"] == "includeAveragePrice")
        self.assertFalse(include_average["schema"]["default"])

        def assert_openapi_30_exclusive_bounds(value):
            if isinstance(value, dict):
                if "exclusiveMinimum" in value:
                    self.assertIsInstance(value["exclusiveMinimum"], bool)
                for nested in value.values():
                    assert_openapi_30_exclusive_bounds(nested)
            elif isinstance(value, list):
                for nested in value:
                    assert_openapi_30_exclusive_bounds(nested)

        assert_openapi_30_exclusive_bounds(contract)
        expected_paths = (
            "/api/Configuration/market-settings",
            "/api/Items/metadata",
            "/api/PlayerMarket/items/prices/latest",
            "/api/PlayerMarket/items/prices/summary",
            "/api/PlayerMarket/items/prices/history",
            "/api/PlayerMarket/items/prices/latest/comprehensive/{itemId}",
        )
        for path in expected_paths:
            with self.subTest(path=path):
                operation = contract["paths"][path]["get"]
                self.assertTrue(operation["operationId"])
                response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
                self.assertTrue(response_schema)

    def test_unverified_upstream_response_schemas_are_marked_explicitly(self):
        contract_path = Path(__file__).resolve().parents[1] / "docs" / "market-api-client-contract.openapi.json"
        with contract_path.open("r", encoding="utf-8") as handle:
            contract = json.load(handle)

        unverified_paths = (
            "/api/PlayerMarket/items/prices/latest",
            "/api/PlayerMarket/items/prices/summary",
            "/api/PlayerMarket/items/prices/history",
            "/api/PlayerMarket/items/prices/latest/comprehensive/{itemId}",
        )
        for path in unverified_paths:
            with self.subTest(path=path):
                response = contract["paths"][path]["get"]["responses"]["200"]
                self.assertIs(response["x-upstream-schema-present"], False)

    def test_synthetic_fixtures_contain_the_consumer_contract_fields(self):
        settings = load_fixture("market_settings.json")
        metadata = load_fixture("items_metadata.json")
        latest = load_fixture("prices_latest.json")
        summary = load_fixture("prices_summary_1d.json")
        history = load_fixture("prices_history_7d.json")
        comprehensive = load_fixture("prices_comprehensive_42.json")

        self.assertIn("sellTaxPercentage", settings)
        self.assertTrue(all("id" in item for item in metadata))
        self.assertTrue(all({"itemId", "lowestSellPrice", "dailyAveragePrice"}.issubset(item) for item in latest))
        self.assertTrue(all(
            {"itemId", "tradeVolume", "lastTradeTimestamp", "maxTradePrice", "prices", "volumes"}.issubset(item)
            for item in summary.values()
        ))
        self.assertTrue(all(
            len(item["prices"]) == len(item["volumes"])
            for item in summary.values()
        ))
        self.assertTrue(all(
            {"averagePrice", "tradeVolume"}.issubset(point)
            for points in history.values()
            for point in points
        ))
        self.assertTrue({"itemId", "lowestSellPricesWithVolume", "highestBuyPricesWithVolume"}.issubset(comprehensive))
        self.assertTrue(all(
            {"key", "value"}.issubset(offer)
            for key in ("lowestSellPricesWithVolume", "highestBuyPricesWithVolume")
            for offer in comprehensive[key]
        ))

    def test_live_summary_sample_volume_matches_sum_of_item_units(self):
        summary = load_fixture("prices_summary_1d_live_sample.json")
        row = summary["0"]
        self.assertEqual(row["itemId"], 0)
        self.assertEqual(row["tradeVolume"], sum(row["volumes"]))
        self.assertEqual(len(row["prices"]), len(row["volumes"]))
        parsed = parse_activity_summary(summary)
        self.assertEqual(parsed[0]["trade_volume_1d_raw"], float(row["tradeVolume"]))
        self.assertEqual(parsed[0]["trade_volume_unit"], "items")


if __name__ == "__main__":
    unittest.main()
