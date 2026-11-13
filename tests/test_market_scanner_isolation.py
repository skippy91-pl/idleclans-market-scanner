import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import market_scanner as scanner


class ScannerFlowIsolationTests(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.session.__enter__.return_value = self.session
        self.session.__exit__.return_value = False
        self.session.post.return_value.raise_for_status.return_value = None
        self.webhook_patches = patch.multiple(
            scanner,
            DISCORD_WEBHOOK_URL="https://example.invalid/webhook",
            UPTIME_KUMA_PUSH_URL="",
        )
        self.webhook_patches.start()
        self.addCleanup(self.webhook_patches.stop)

    def test_critical_market_data_failure_stops_before_writes_and_notifications(self):
        with patch.object(scanner.requests, "Session", return_value=self.session), \
             patch.object(scanner, "get_market_tax", side_effect=RuntimeError("bad tax response")), \
             patch.object(scanner, "init_db") as init_db, \
             patch.object(scanner, "save_snapshot_to_db") as save_snapshot, \
             patch.object(scanner, "save_current_state") as save_state, \
             patch.object(scanner, "send_push_to_uptime_kuma") as send_push:
            scanner.scan_all_market_opportunities()

        init_db.assert_not_called()
        save_snapshot.assert_not_called()
        save_state.assert_not_called()
        send_push.assert_not_called()
        self.session.post.assert_not_called()

    def test_ranking_and_discord_payload_are_built_without_real_side_effects(self):
        response = MagicMock()
        response.json.return_value = [
            {"itemId": 1, "lowestSellPrice": 100, "dailyAveragePrice": 130},
            {"itemId": 2, "lowestSellPrice": 100, "dailyAveragePrice": 140},
            {"itemId": 3, "lowestSellPrice": 100, "dailyAveragePrice": 150},
        ]
        self.session.get.return_value = response

        candidates = [
            {"item_id": 1, "name": "Lower Profit", "buy_price": 100,
             "avg_24h": 130, "avg_7d": 120, "profit": 17.0,
             "margin_pct": 17.0, "volume_24h": 100, "is_mega_flip": False},
            {"item_id": 2, "name": "Highest Profit", "buy_price": 100,
             "avg_24h": 140, "avg_7d": 120, "profit": 26.0,
             "margin_pct": 26.0, "volume_24h": 20, "is_mega_flip": True},
            {"item_id": 3, "name": "Middle Profit", "buy_price": 100,
             "avg_24h": 150, "avg_7d": 120, "profit": 22.0,
             "margin_pct": 22.0, "volume_24h": 30, "is_mega_flip": False},
        ]

        with patch.object(scanner.requests, "Session", return_value=self.session), \
             patch.object(scanner, "get_market_tax", return_value=10), \
             patch.object(scanner, "get_all_items_catalog", return_value={}), \
             patch.object(scanner, "get_market_volumes", return_value={1: 100, 2: 20, 3: 30}), \
             patch.object(scanner, "get_7d_price_averages", return_value={1: 120, 2: 120, 3: 120}), \
             patch.object(scanner, "init_db") as init_db, \
             patch.object(scanner, "save_snapshot_to_db") as save_snapshot, \
             patch.object(scanner, "calculate_opportunity", side_effect=candidates), \
             patch.object(scanner, "load_previous_state", return_value={}), \
             patch.object(scanner, "save_current_state", return_value=True) as save_state, \
             patch.object(scanner, "send_push_to_uptime_kuma") as send_push:
            scanner.scan_all_market_opportunities()

        init_db.assert_called_once_with()
        save_snapshot.assert_called_once()
        self.session.post.assert_called_once()
        save_state.assert_called_once()
        send_push.assert_called_once_with()

        payload = self.session.post.call_args.kwargs["json"]
        names = [field["name"] for field in payload["embeds"][0]["fields"]]
        self.assertEqual(names[0], "🚨 [MEGA FLIP] Highest Profit")
        self.assertEqual(names[1], "🛒 Middle Profit")
        self.assertEqual(names[2], "🛒 Lower Profit")


    def test_each_critical_market_fetch_failure_stops_before_side_effects(self):
        fetchers = {
            "get_market_tax": 10.0,
            "get_all_items_catalog": {42: {"name": "Synthetic Item"}},
            "get_market_volumes": {42: 20},
            "get_7d_price_averages": {42: 120.0},
        }
        stages = (*fetchers.keys(), "latest_prices")

        for failed_stage in stages:
            with self.subTest(failed_stage=failed_stage):
                session = MagicMock()
                session.__enter__.return_value = session
                session.__exit__.return_value = False

                with ExitStack() as stack:
                    stack.enter_context(
                        patch.object(scanner.requests, "Session", return_value=session)
                    )
                    for name, value in fetchers.items():
                        if name == failed_stage:
                            context = patch.object(
                                scanner,
                                name,
                                side_effect=RuntimeError(f"simulated {name} failure"),
                            )
                        else:
                            context = patch.object(scanner, name, return_value=value)
                        stack.enter_context(context)

                    if failed_stage == "latest_prices":
                        session.get.side_effect = RuntimeError(
                            "simulated latest prices failure"
                        )

                    init_db = stack.enter_context(patch.object(scanner, "init_db"))
                    save_snapshot = stack.enter_context(
                        patch.object(scanner, "save_snapshot_to_db")
                    )
                    save_state = stack.enter_context(
                        patch.object(scanner, "save_current_state")
                    )
                    send_push = stack.enter_context(
                        patch.object(scanner, "send_push_to_uptime_kuma")
                    )

                    scanner.scan_all_market_opportunities()

                init_db.assert_not_called()
                save_snapshot.assert_not_called()
                save_state.assert_not_called()
                send_push.assert_not_called()
                session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
