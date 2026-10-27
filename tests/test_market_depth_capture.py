import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CAPTURE_PATH = ROOT / "tools" / "capture_market_depth_snapshot.py"
_spec = importlib.util.spec_from_file_location("capture_market_depth_snapshot", CAPTURE_PATH)
capture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(capture)


class MarketDepthCaptureTests(unittest.TestCase):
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
