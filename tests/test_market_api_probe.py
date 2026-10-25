import importlib.util
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "probe_market_api_contract.py"
spec = importlib.util.spec_from_file_location("probe_market_api_contract", MODULE_PATH)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class MarketApiProbeHelperTests(unittest.TestCase):
    def test_summary_shape_includes_nested_price_sample_types(self):
        payload = {
            "42": {
                "tradeVolume": 24,
                "prices": [100, 110, 120],
            }
        }

        summary = probe.summarize_payload(payload)

        self.assertEqual(summary["type"], "object")
        self.assertIn("42", summary["keys"])
        first = summary["first_entry"]
        self.assertEqual(first["key"], "42")
        self.assertEqual(first["fields"]["tradeVolume"]["sample"], 24)
        self.assertEqual(first["fields"]["prices"]["count"], 3)
        self.assertEqual(first["fields"]["prices"]["first_values"], [100, 110, 120])

    def test_large_scalar_arrays_are_summarized_without_full_dump(self):
        summary = probe.summarize_payload(list(range(10_000)))

        self.assertEqual(summary["type"], "array")
        self.assertEqual(summary["count"], 10_000)
        self.assertEqual(summary["first_values"], [0, 1, 2, 3, 4])

    def test_infer_item_id_from_latest_list(self):
        self.assertEqual(
            probe.infer_item_id([{"itemId": 17}, {"itemId": 29}]),
            17,
        )

    def test_probe_endpoint_reports_json_shape_without_printing_full_payload(self):
        response = MagicMock()
        response.status_code = 200
        response.ok = True
        response.headers = {"Content-Type": "application/json"}
        response.json.return_value = [{"itemId": 42, "lowestSellPrice": 100}]

        session = MagicMock()
        session.get.return_value = response

        record, payload = probe.probe_endpoint(
            session,
            "prices_latest",
            "https://example.invalid",
            "/api/PlayerMarket/items/prices/latest?includeAveragePrice=true",
            12,
        )

        self.assertEqual(record["result"], "ok")
        self.assertEqual(record["http_status"], 200)
        self.assertEqual(record["payload_shape"]["first_item"]["keys"], ["itemId", "lowestSellPrice"])
        self.assertEqual(payload[0]["itemId"], 42)
        session.get.assert_called_once_with(
            "https://example.invalid/api/PlayerMarket/items/prices/latest?includeAveragePrice=true",
            timeout=12,
        )

    def test_probe_endpoint_captures_network_errors(self):
        session = MagicMock()
        session.get.side_effect = requests.Timeout("timed out")

        record, payload = probe.probe_endpoint(
            session,
            "prices_summary_1d",
            "https://example.invalid",
            "/api/PlayerMarket/items/prices/summary?period=1d",
            5,
        )

        self.assertEqual(record["result"], "request_error")
        self.assertIn("Timeout", record["error"])
        self.assertIsNone(payload)


if __name__ == "__main__":
    unittest.main()
