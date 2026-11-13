import argparse
import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
CLI_PATH = ROOT / "tools" / "market_flipper.py"
SPEC = importlib.util.spec_from_file_location("market_flipper_cli", CLI_PATH)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class MarketFlipperCliTests(unittest.TestCase):
    def test_quantities_parser_accepts_unique_positive_integers(self):
        self.assertEqual(cli.parse_quantities("1,5,10"), (1, 5, 10))

    def test_quantities_parser_rejects_duplicates_and_nonpositive_values(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.parse_quantities("1,1")
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.parse_quantities("0,5")

    def test_cli_runs_as_a_script_without_package_name_collision(self):
        result = subprocess.run(
            [sys.executable, str(CLI_PATH), "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("GET-only scanner", result.stdout)

    def test_discord_is_explicitly_opt_in(self):
        parser = cli.build_parser()
        default_args = parser.parse_args(["scan"])
        enabled_args = parser.parse_args(["scan", "--discord", "--discord-max-items", "5"])
        self.assertFalse(default_args.discord)
        self.assertEqual(default_args.discord_max_items, 5)
        self.assertTrue(enabled_args.discord)
        self.assertEqual(enabled_args.discord_max_items, 5)

    def test_missing_existing_webhook_stops_before_market_api_calls(self):
        webhook_env = "DISCORD_WEBHOOK_URL"
        with patch.dict(os.environ, {webhook_env: ""}):
            with patch.object(cli, "capture_market_flipper_snapshot") as scan:
                result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 2)
        scan.assert_not_called()

    def test_cli_sends_discord_only_when_flag_is_present(self):
        webhook_env = "DISCORD_WEBHOOK_URL"
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        eligible = [{
            "item_id": 42,
            "name": "Synthetic Item",
            "opportunity_status": "positive_after_tax",
            "best_bid_price": 95,
            "best_bid_quantity": 3000,
            "best_ask_price": 110,
            "best_ask_quantity": 3000,
            "net_profit_per_unit": 6.75,
            "notification_reason": "new",
        }]
        fake_session = MagicMock()
        with patch.dict(os.environ, {webhook_env: webhook_url}):
            with patch.object(cli.requests, "Session") as session_factory:
                session_factory.return_value.__enter__.return_value = fake_session
                with patch.object(cli, "capture_market_flipper_snapshot", return_value=report):
                    with patch.object(cli, "write_json"):
                        with patch.object(cli, "prepare_notification_candidates", return_value=eligible):
                            with patch.object(cli, "mark_notifications_sent") as mark_sent:
                                with patch.object(cli, "send_discord_report", return_value={
                                    "eligible_candidate_count": 1, "included_candidate_count": 1, "status": "sent"
                                }) as send:
                                    result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 0)
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs["webhook_url"], webhook_url)
        self.assertEqual(send.call_args.kwargs["report"]["candidates"], eligible)
        mark_sent.assert_called_once()


    def test_discord_change_detection_defaults_are_two_hours_and_five_percent(self):
        args = cli.build_parser().parse_args(["scan", "--discord"])
        self.assertEqual(args.discord_change_threshold_pct, 5.0)
        self.assertEqual(args.discord_cooldown_minutes, 120)
        self.assertTrue(args.discord_state_db.endswith("notifications.db"))

    def test_cli_skips_discord_post_when_there_are_no_changes(self):
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        fake_session = MagicMock()
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": webhook_url}):
            with patch.object(cli.requests, "Session") as session_factory:
                session_factory.return_value.__enter__.return_value = fake_session
                with patch.object(cli, "capture_market_flipper_snapshot", return_value=report):
                    with patch.object(cli, "write_json"):
                        with patch.object(cli, "prepare_notification_candidates", return_value=[]):
                            with patch.object(cli, "send_discord_report") as send:
                                result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 0)
        send.assert_not_called()


    def test_cli_does_not_mark_alert_sent_when_webhook_fails(self):
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        eligible = [{
            "item_id": 42,
            "name": "Synthetic Item",
            "opportunity_status": "positive_after_tax",
            "best_bid_price": 95,
            "best_bid_quantity": 3000,
            "best_ask_price": 110,
            "best_ask_quantity": 3000,
            "net_profit_per_unit": 6.75,
            "notification_reason": "new",
        }]
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": webhook_url}):
            with patch.object(cli.requests, "Session"):
                with patch.object(cli, "capture_market_flipper_snapshot", return_value=report):
                    with patch.object(cli, "write_json"):
                        with patch.object(cli, "prepare_notification_candidates", return_value=eligible):
                            with patch.object(
                                cli, "send_discord_report",
                                side_effect=cli.DiscordDeliveryError("webhook failed"),
                            ):
                                with patch.object(cli, "mark_notifications_sent") as mark_sent:
                                    result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 2)
        mark_sent.assert_not_called()

    def test_parser_exposes_only_scan_and_manual_journal_commands(self):
        parser = cli.build_parser()
        args = parser.parse_args(["scan", "--limit", "5", "--quantities", "1,3"])
        self.assertEqual(args.command, "scan")
        self.assertEqual(args.quantities, (1, 3))
        journal_args = parser.parse_args(["journal", "--db", "test.db", "report"])
        self.assertEqual(journal_args.command, "journal")
        self.assertEqual(journal_args.journal_command, "report")


if __name__ == "__main__":
    unittest.main()
