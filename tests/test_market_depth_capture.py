import importlib.util
import json
import zipfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import requests

ROOT = Path(__file__).resolve().parents[1]
CAPTURE_PATH = ROOT / "tools" / "capture_market_depth_snapshot.py"
_spec = importlib.util.spec_from_file_location("capture_market_depth_snapshot", CAPTURE_PATH)
capture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(capture)


class MarketDepthCaptureTests(unittest.TestCase):
    def test_retry_after_429_then_success_is_recorded(self):
        session = Mock()
        first = Mock(status_code=429, headers={"Retry-After": "0.01"})
        second = Mock(status_code=200, headers={})
        session.get.side_effect = [first, second]
        manifest = {}
        with patch.object(capture.time, "sleep") as sleep:
            response, started, received = capture.get_with_retry(
                session,
                url="https://example.invalid/market",
                timeout=1,
                manifest=manifest,
                request_key="prices_latest",
            )
        self.assertIs(response, second)
        self.assertTrue(started)
        self.assertTrue(received)
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(
            [row["http_status"] for row in manifest["request_attempts"]["prices_latest"]],
            [429, 200],
        )
        self.assertEqual(sleep.call_count, 1)

    def test_retry_exhaustion_records_network_failures(self):
        session = Mock()
        session.get.side_effect = requests.Timeout("temporary timeout")
        manifest = {}
        with patch.object(capture.time, "sleep"):
            with self.assertRaises(requests.Timeout):
                capture.get_with_retry(
                    session,
                    url="https://example.invalid/market",
                    timeout=1,
                    manifest=manifest,
                    request_key="history",
                    max_attempts=2,
                )
        self.assertEqual(len(manifest["request_attempts"]["history"]), 2)
        self.assertTrue(
            all(item["http_status"] is None for item in manifest["request_attempts"]["history"])
        )

    def test_retry_delay_prefers_bounded_retry_after(self):
        response = Mock(headers={"Retry-After": "99"})
        self.assertEqual(capture.retry_delay_seconds(1, response), 30.0)
        response.headers = {"Retry-After": "0.25"}
        self.assertEqual(capture.retry_delay_seconds(2, response), 0.25)
        response.headers = {}
        self.assertEqual(capture.retry_delay_seconds(3, response), 2.0)

    def test_partial_archive_contains_errors_and_manifest(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            output = Path(temp) / "capture"
            output.mkdir()
            (output / "responses").mkdir()
            (output / "responses" / "earlier.json").write_text('{"ok": true}', encoding="utf-8")
            archive = capture.write_capture_archive(
                output,
                {"capture_started_utc": "2026-10-27T00:00:00+00:00", "files": {}},
                error="RuntimeError: endpoint unavailable",
            )
            self.assertTrue(archive.is_file())
            with zipfile.ZipFile(archive) as z:
                self.assertIsNone(z.testzip())
                names = z.namelist()
                self.assertTrue(any(name.endswith("manifest.json") for name in names))
                self.assertTrue(any(name.endswith("capture_errors.json") for name in names))
                error_name = next(name for name in names if name.endswith("capture_errors.json"))
                payload = json.loads(z.read(error_name))
                self.assertEqual(payload["capture_status"], "partial_failure")

    def test_depth_parser_sorts_sides_and_keeps_price_and_quantity(self):
        payload = {
            "itemId": 946,
            "averagePrice1Day": 120,
            "averagePrice7Days": 110,
            "averagePrice30Days": 105,
            "tradeVolume1Day": 20,
            "lowestSellPricesWithVolume": [
                {"key": 12, "value": 3},
                {"key": 10, "value": 2},
                {"key": 11, "value": 0},
                {"key": "invalid", "value": 5},
            ],
            "highestBuyPricesWithVolume": [
                {"key": 8, "value": 4},
                {"key": 9, "value": 7},
            ],
        }
        result = capture.normalize_depth_payload(payload)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["best_ask_price"], 10.0)
        self.assertEqual(result["best_ask_quantity"], 2.0)
        self.assertEqual(result["best_bid_price"], 9.0)
        self.assertEqual(result["best_bid_quantity"], 7.0)
        self.assertEqual(
            result["sell_levels"],
            [{"price": 10.0, "quantity": 2.0}, {"price": 12.0, "quantity": 3.0}],
        )
        self.assertEqual(
            result["buy_levels"],
            [{"price": 9.0, "quantity": 7.0}, {"price": 8.0, "quantity": 4.0}],
        )

    def test_depth_parser_rejects_missing_offer_arrays(self):
        with self.assertRaisesRegex(ValueError, "missing offer-level arrays"):
            capture.normalize_depth_payload({"itemId": 946})

    def test_depth_parser_rejects_non_object_payload(self):
        with self.assertRaisesRegex(ValueError, "JSON object"):
            capture.normalize_depth_payload([])

    def test_latest_parser_accepts_list_and_object_keyed_by_id(self):
        self.assertEqual(
            capture.parse_latest([{"itemId": 946, "lowestSellPrice": 100, "dailyAveragePrice": 120}])[0]["itemId"],
            946,
        )
        self.assertEqual(
            capture.parse_latest({"946": {"lowestSellPrice": 100, "dailyAveragePrice": 120}})[0]["itemId"],
            946,
        )

    def test_selection_includes_previous_top_five_even_if_not_currently_ranked(self):
        opportunities = [
            {"item_id": 1},
            {"item_id": 2},
            {"item_id": 3},
        ]
        selected, rank_map = capture.select_depth_item_ids(
            opportunities,
            max_depth_requests=2,
            include_item_ids=[946, 367, 446, 54, 226, 2],
        )
        self.assertEqual(selected, [1, 2, 946, 367, 446, 54, 226])
        self.assertEqual(rank_map, {1: 1, 2: 2, 3: 3})

    def test_zero_limit_selects_all_ranked_and_explicit_ids(self):
        opportunities = [{"item_id": 1}, {"item_id": 2}, {"item_id": 3}]
        selected, _ = capture.select_depth_item_ids(
            opportunities,
            max_depth_requests=0,
            include_item_ids=[946],
        )
        self.assertEqual(selected, [1, 2, 3, 946])

    def test_7d_average_is_volume_weighted_and_requires_three_points(self):
        payload = {
            "946": [
                {"averagePrice": 10, "tradeVolume": 1},
                {"averagePrice": 20, "tradeVolume": 3},
                {"averagePrice": 30, "tradeVolume": 2},
            ],
            "367": [
                {"averagePrice": 10, "tradeVolume": 1},
                {"averagePrice": 20, "tradeVolume": 3},
            ],
        }
        averages = capture.parse_7d_averages(payload)
        self.assertAlmostEqual(averages[946], (10 * 1 + 20 * 3 + 30 * 2) / 6)
        self.assertNotIn(367, averages)


if __name__ == "__main__":
    unittest.main()
