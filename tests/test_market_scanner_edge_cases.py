import unittest
from unittest.mock import MagicMock, patch

import market_scanner as scanner


def opportunity(item_id, profit, volume=20, buy_price=100):
    return {
        "item_id": item_id,
        "name": f"Item {item_id}",
        "buy_price": buy_price,
        "avg_24h": 150.0,
        "avg_7d": 120.0,
        "profit": profit,
        "margin_pct": 20.0,
        "volume_24h": volume,
        "is_mega_flip": False,
    }


class ScannerEdgeCaseTests(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.session.__enter__.return_value = self.session
        self.session.__exit__.return_value = False
        self.session.post.return_value.raise_for_status.return_value = None
        self.webhook_patch = patch.multiple(
            scanner,
            DISCORD_WEBHOOK_URL="https://example.invalid/webhook",
            UPTIME_KUMA_PUSH_URL="",
        )
        self.webhook_patch.start()
        self.addCleanup(self.webhook_patch.stop)

    def run_scan(self, item_ids, calculated, previous_state):
        response = MagicMock()
        response.json.return_value = [
            {"itemId": item_id, "lowestSellPrice": 100, "dailyAveragePrice": 150}
            for item_id in item_ids
        ]
        self.session.get.return_value = response
        with patch.object(scanner.requests, "Session", return_value=self.session), \
             patch.object(scanner, "get_market_tax", return_value=10), \
             patch.object(scanner, "get_all_items_catalog", return_value={}), \
             patch.object(scanner, "get_market_volumes", return_value={i: 20 for i in item_ids}), \
             patch.object(scanner, "get_7d_price_averages", return_value={i: 120 for i in item_ids}), \
             patch.object(scanner, "init_db"), \
             patch.object(scanner, "save_snapshot_to_db"), \
             patch.object(scanner, "calculate_opportunity", side_effect=calculated), \
             patch.object(scanner, "load_previous_state", return_value=previous_state) as load_state, \
             patch.object(scanner, "save_current_state", return_value=True) as save_state, \
             patch.object(scanner, "send_push_to_uptime_kuma") as push:
            scanner.scan_all_market_opportunities()
        return load_state, save_state, push

    def test_empty_opportunity_set_preserves_state_without_discord_alert(self):
        load_state, save_state, push = self.run_scan(
            [1], [None], {"1": 100}
        )

        load_state.assert_not_called()
        save_state.assert_not_called()
        push.assert_called_once_with()
        self.session.post.assert_not_called()

    def test_opportunity_returning_after_empty_state_is_treated_as_new(self):
        # Existing implementation clears the state when no opportunities qualify.
        self.run_scan([1], [None], {"1": 100})
        self.session.post.reset_mock()

        self.run_scan([1], [opportunity(1, 25)], {})

        self.session.post.assert_called_once()
        payload = self.session.post.call_args.kwargs["json"]
        self.assertIn("Item 1", payload["embeds"][0]["fields"][0]["name"])

    def test_price_change_outside_top_five_does_not_trigger_alert(self):
        candidates = [opportunity(i, 100 - i, volume=20, buy_price=100) for i in range(1, 7)]
        candidates[-1]["buy_price"] = 90
        previous_state = {str(i): 100 for i in range(1, 7)}

        load_state, save_state, _ = self.run_scan(
            list(range(1, 7)), candidates, previous_state
        )

        load_state.assert_called_once_with()
        self.session.post.assert_not_called()
        saved = save_state.call_args.args[0]
        # Pozycja poza top 5 nie może nadpisać ceny bazowej bez alertu.
        self.assertEqual(saved["6"], 100)

    def test_ranking_uses_raw_profit_in_main_scan_and_discord_payload(self):
        first = opportunity(1, 20.0, volume=20)
        first["profit_raw"] = 20.04
        second = opportunity(2, 20.0, volume=30)
        second["profit_raw"] = 20.03

        self.run_scan([1, 2], [second, first], {})

        payload = self.session.post.call_args.kwargs["json"]
        names = [field["name"] for field in payload["embeds"][0]["fields"]]
        self.assertEqual(names, ["🛒 Item 1", "🛒 Item 2"])


        self.assertEqual(first["profit"], 20.0)
        self.assertEqual(second["profit"], 20.0)
        self.assertAlmostEqual(first["profit_raw"], 20.04)
        self.assertAlmostEqual(second["profit_raw"], 20.03)
        ranked = sorted(
            [first, second],
            key=lambda item: (item.get("profit_raw", item["profit"]), item["volume_24h"]),
            reverse=True,
        )
        # Widoczny zysk jest zaokrąglony, ale ranking nadal używa wartości surowej.
        self.assertEqual([item["item_id"] for item in ranked], [1, 2])


if __name__ == "__main__":
    unittest.main()
