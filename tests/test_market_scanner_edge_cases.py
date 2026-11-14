import tempfile
import unittest
from pathlib import Path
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

    def run_scan(self, item_ids, calculated, previous_state, snapshot_writer=None):
        response = MagicMock()
        response.json.return_value = [
            {"itemId": item_id, "lowestSellPrice": 100, "dailyAveragePrice": 150}
            for item_id in item_ids
        ]
        self.session.get.return_value = response
        with patch.object(scanner.requests, "Session", return_value=self.session), \
             patch.object(scanner, "get_market_tax", return_value=10), \
             patch.object(scanner, "get_all_items_catalog", return_value={}), \
             patch.object(scanner, "get_market_volumes", return_value=dict.fromkeys(item_ids, 20)), \
             patch.object(scanner, "get_7d_price_averages", return_value=dict.fromkeys(item_ids, 120)), \
             patch.object(scanner, "init_db"), \
             patch.object(scanner, "save_snapshot_to_db", side_effect=snapshot_writer), \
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

    def test_opportunity_returning_after_empty_scan_keeps_previous_dedup_state(self):
        # Decyzja 1A-A: pusty skan nie resetuje stanu. Ta sama cena po powrocie
        # okazji nie powinna wywołać duplikatu alertu.
        _, save_state, _ = self.run_scan([1], [None], {"1": 100})
        save_state.assert_not_called()
        self.session.post.reset_mock()

        self.run_scan([1], [opportunity(1, 25, buy_price=100)], {"1": 100})

        self.session.post.assert_not_called()

    def test_lower_price_after_empty_scan_triggers_alert_against_preserved_state(self):
        # Stan sprzed pustego skanu nadal pozwala wykryć realny spadek ceny.
        self.run_scan([1], [None], {"1": 100})
        self.session.post.reset_mock()

        self.run_scan([1], [opportunity(1, 25, buy_price=90)], {"1": 100})

        self.session.post.assert_called_once()

    def test_ten_percent_net_profit_increase_triggers_repeat_alert(self):
        self.run_scan(
            [1],
            [opportunity(1, 27.5)],
            {"1": {"buy_price": 100, "profit_raw": 25.0}},
        )

        self.session.post.assert_called_once()

    def test_profit_increase_below_ten_percent_does_not_trigger_alert(self):
        _, save_state, _ = self.run_scan(
            [1],
            [opportunity(1, 27.49)],
            {"1": {"buy_price": 100, "profit_raw": 25.0}},
        )

        self.session.post.assert_not_called()
        saved = save_state.call_args.args[0]
        self.assertEqual(saved["1"]["profit_raw"], 25.0)

    def test_successful_alert_advances_profit_baseline(self):
        _, save_state, _ = self.run_scan(
            [1],
            [opportunity(1, 27.5)],
            {"1": {"buy_price": 100, "profit_raw": 25.0}},
        )

        self.session.post.assert_called_once()
        self.assertEqual(save_state.call_args.args[0]["1"]["profit_raw"], 27.5)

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

    def test_snapshot_database_failure_is_logged_and_contained(self):
        with patch.object(scanner.sqlite3, "connect", side_effect=OSError("disk unavailable")), \
             patch("builtins.print") as log:
            scanner.save_snapshot_to_db(
                [{"itemId": 1, "lowestSellPrice": 100, "dailyAveragePrice": 120}],
                {1: 10},
            )

        self.assertTrue(any("Błąd zapisu do SQLite" in str(call) for call in log.call_args_list))

    def test_snapshot_database_failure_does_not_block_discord_alert(self):
        candidate = opportunity(1, 25)

        def failed_snapshot(*args, **kwargs):
            print("⚠️ Błąd zapisu do SQLite: OSError: disk unavailable")

        with patch("builtins.print") as log:
            self.run_scan([1], [candidate], {}, snapshot_writer=failed_snapshot)

        self.assertTrue(any("Błąd zapisu do SQLite" in str(call) for call in log.call_args_list))
        self.session.post.assert_called_once()
        payload = self.session.post.call_args.kwargs["json"]
        self.assertIn("Item 1", payload["embeds"][0]["fields"][0]["name"])

    def test_state_write_failure_returns_false_and_cleans_temp_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "scanner_state.json"
            temp_path = state_path.with_suffix(".json.tmp")
            with patch.object(scanner, "STATE_FILE", state_path), \
                 patch.object(scanner.os, "replace", side_effect=OSError("replace failed")):
                result = scanner.save_current_state({"1": 100})

            self.assertFalse(result)
            self.assertFalse(temp_path.exists())
            self.assertFalse(state_path.exists())

    def test_webhook_failure_does_not_advance_saved_state(self):
        candidate = opportunity(1, 25)
        self.session.post.return_value.raise_for_status.side_effect = RuntimeError("webhook failed")

        _, save_state, _ = self.run_scan([1], [candidate], {})

        self.session.post.assert_called_once()
        save_state.assert_not_called()

    def test_ranking_uses_raw_profit_in_main_scan_and_discord_payload(self):
        first = opportunity(1, 20.0, volume=20)
        first["profit_raw"] = 20.04
        second = opportunity(2, 20.0, volume=30)
        second["profit_raw"] = 20.03

        self.run_scan([1, 2], [second, first], {})

        payload = self.session.post.call_args.kwargs["json"]
        names = [field["name"] for field in payload["embeds"][0]["fields"]]
        self.assertEqual(names, ["🛒 Item 1", "🛒 Item 2"])


if __name__ == "__main__":
    unittest.main()
