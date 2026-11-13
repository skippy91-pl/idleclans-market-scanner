import argparse
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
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
        for value in ("1,1", "0,5", "-1,5", "not-a-number", ""):
            with (
                self.subTest(value=value),
                self.assertRaises(argparse.ArgumentTypeError),
            ):
                cli.parse_quantities(value)

    def test_discord_quantity_parser_accepts_only_positive_integer(self):
        self.assertEqual(cli.parse_positive_quantity("250"), 250)
        for value in ("0", "-1", "1.5", "not-a-number", ""):
            with (
                self.subTest(value=value),
                self.assertRaises(argparse.ArgumentTypeError),
            ):
                cli.parse_positive_quantity(value)

    def test_undercut_ticks_parser_accepts_nonnegative_integers(self):
        self.assertEqual(cli.parse_nonnegative_ticks("0"), 0)
        self.assertEqual(cli.parse_nonnegative_ticks("2"), 2)
        for value in ("-1", "1.5", "not-a-number", ""):
            with (
                self.subTest(value=value),
                self.assertRaises(argparse.ArgumentTypeError),
            ):
                cli.parse_nonnegative_ticks(value)

    def test_write_json_prints_when_output_is_not_supplied(self):
        with patch("builtins.print") as printed:
            cli.write_json({"item_id": 42}, None)
        self.assertEqual(printed.call_count, 1)
        self.assertEqual(json.loads(printed.call_args.args[0]), {"item_id": 42})

    def test_write_json_creates_parent_and_writes_utf8_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "nested" / "scan.json"
            with patch("builtins.print") as printed:
                cli.write_json({"name": "Łódź"}, str(output))
            self.assertEqual(
                json.loads(output.read_text(encoding="utf-8")), {"name": "Łódź"}
            )
            self.assertTrue(output.read_text(encoding="utf-8").endswith("\n"))
            printed.assert_called_once()

    def test_cli_runs_as_a_script_without_package_name_collision(self):
        result = subprocess.run(
            [sys.executable, str(CLI_PATH), "scan", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("scan", result.stdout)
        self.assertIn("--discord-quantity DISCORD_QUANTITY", result.stdout)
        self.assertIn("--undercut-ticks UNDERCUT_TICKS", result.stdout)

    def test_discord_is_explicitly_opt_in_and_defaults_to_1000(self):
        parser = cli.build_parser()
        default_args = parser.parse_args(["scan"])
        enabled_args = parser.parse_args(
            [
                "scan",
                "--discord",
                "--discord-max-items",
                "5",
                "--discord-quantity",
                "250",
                "--undercut-ticks",
                "2",
            ]
        )
        self.assertFalse(default_args.discord)
        self.assertEqual(default_args.discord_max_items, 5)
        self.assertEqual(
            default_args.discord_quantity, cli.DEFAULT_RECOMMENDATION_QUANTITY
        )
        self.assertEqual(default_args.undercut_ticks, 1)
        self.assertTrue(enabled_args.discord)
        self.assertEqual(enabled_args.discord_max_items, 5)
        self.assertEqual(enabled_args.discord_quantity, 250)
        self.assertEqual(enabled_args.undercut_ticks, 2)

    def test_invalid_discord_quantity_is_rejected_by_argparse(self):
        with self.assertRaises(SystemExit) as raised:
            cli.main(["scan", "--discord-quantity", "0"])
        self.assertEqual(raised.exception.code, 2)

    def test_missing_existing_webhook_stops_before_market_api_calls(self):
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": ""}):
            with patch.object(cli, "capture_market_flipper_snapshot") as scan:
                result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 2)
        scan.assert_not_called()

    def test_scan_without_discord_preserves_requested_quantities(self):
        report = {"candidates": [], "settings": {}}
        fake_session = MagicMock()
        with patch.object(cli.requests, "Session") as session_factory:
            session_factory.return_value.__enter__.return_value = fake_session
            with patch.object(
                cli, "capture_market_flipper_snapshot", return_value=report
            ) as scan:
                with patch.object(cli, "write_json") as write:
                    result = cli.main(
                        [
                            "scan",
                            "--limit",
                            "5",
                            "--quantities",
                            "2,4",
                            "--undercut-ticks",
                            "0",
                        ]
                    )
        self.assertEqual(result, 0)
        scan.assert_called_once_with(
            fake_session,
            base_url=cli.DEFAULT_BASE_URL,
            limit=5,
            quantities=(2, 4),
            undercut_ticks=0,
            timeout=15,
        )
        write.assert_called_once_with(report, None)

    def test_custom_discord_quantity_flows_through_capture_state_and_delivery(self):
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        eligible = [
            {
                "item_id": 42,
                "name": "Synthetic Item",
                "opportunity_status": "positive_after_tax",
                "best_bid_price": 95,
                "best_bid_quantity": 3000,
                "best_ask_price": 110,
                "best_ask_quantity": 3000,
                "net_profit_per_unit": 6.75,
                "notification_reason": "new",
                "_notification_quantity": 250,
            }
        ]
        fake_session = MagicMock()
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": webhook_url}):
            with patch.object(cli.requests, "Session") as session_factory:
                session_factory.return_value.__enter__.return_value = fake_session
                with patch.object(
                    cli, "capture_market_flipper_snapshot", return_value=report
                ) as scan:
                    with patch.object(cli, "write_json"):
                        with patch.object(
                            cli,
                            "prepare_notification_candidates",
                            return_value=eligible,
                        ) as prepare:
                            with patch.object(
                                cli, "mark_notifications_sent"
                            ) as mark_sent:
                                with patch.object(
                                    cli,
                                    "send_discord_report",
                                    return_value={
                                        "eligible_candidate_count": 1,
                                        "included_candidate_count": 1,
                                        "status": "sent",
                                    },
                                ) as send:
                                    result = cli.main(
                                        [
                                            "scan",
                                            "--discord",
                                            "--discord-quantity",
                                            "250",
                                            "--undercut-ticks",
                                            "2",
                                            "--quantities",
                                            "1,5",
                                        ]
                                    )
        self.assertEqual(result, 0)
        scan.assert_called_once()
        self.assertEqual(scan.call_args.kwargs["quantities"], (1, 5, 250))
        self.assertEqual(scan.call_args.kwargs["undercut_ticks"], 2)
        prepare.assert_called_once()
        self.assertEqual(prepare.call_args.kwargs["quantity"], 250)
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs["quantity"], 250)
        self.assertEqual(send.call_args.kwargs["undercut_ticks"], 2)
        self.assertEqual(send.call_args.kwargs["report"]["candidates"], eligible)
        mark_sent.assert_called_once_with(
            str(cli.DEFAULT_NOTIFICATION_DB_PATH), eligible
        )

    def test_default_discord_quantity_is_added_to_snapshot_exactly_once(self):
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        fake_session = MagicMock()
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": webhook_url}):
            with patch.object(cli.requests, "Session") as session_factory:
                session_factory.return_value.__enter__.return_value = fake_session
                with patch.object(
                    cli, "capture_market_flipper_snapshot", return_value=report
                ) as scan:
                    with patch.object(cli, "write_json"):
                        with patch.object(
                            cli, "prepare_notification_candidates", return_value=[]
                        ):
                            result = cli.main(
                                [
                                    "scan",
                                    "--discord",
                                    "--quantities",
                                    "1,5,1000",
                                ]
                            )
        self.assertEqual(result, 0)
        self.assertEqual(scan.call_args.kwargs["quantities"], (1, 5, 1000))

    def test_discord_change_detection_defaults_are_two_hours_and_five_percent(self):
        args = cli.build_parser().parse_args(["scan", "--discord"])
        self.assertEqual(args.discord_change_threshold_pct, 5.0)
        self.assertEqual(args.discord_cooldown_minutes, 120)
        self.assertEqual(args.discord_quantity, 1000)
        self.assertTrue(args.discord_state_db.endswith("notifications.db"))

    def test_cli_skips_discord_post_when_there_are_no_changes(self):
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        fake_session = MagicMock()
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": webhook_url}):
            with patch.object(cli.requests, "Session") as session_factory:
                session_factory.return_value.__enter__.return_value = fake_session
                with patch.object(
                    cli, "capture_market_flipper_snapshot", return_value=report
                ):
                    with patch.object(cli, "write_json"):
                        with patch.object(
                            cli, "prepare_notification_candidates", return_value=[]
                        ):
                            with patch.object(cli, "send_discord_report") as send:
                                result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 0)
        send.assert_not_called()

    def test_cli_does_not_mark_alert_sent_when_webhook_fails(self):
        webhook_url = "https://discord.com/api/webhooks/123456/token"
        report = {"candidates": [], "settings": {}}
        eligible = [
            {
                "item_id": 42,
                "name": "Synthetic Item",
                "opportunity_status": "positive_after_tax",
                "best_bid_price": 95,
                "best_bid_quantity": 3000,
                "best_ask_price": 110,
                "best_ask_quantity": 3000,
                "net_profit_per_unit": 6.75,
                "notification_reason": "new",
                "_notification_quantity": 1000,
            }
        ]
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": webhook_url}):
            with patch.object(cli.requests, "Session"):
                with patch.object(
                    cli, "capture_market_flipper_snapshot", return_value=report
                ):
                    with patch.object(cli, "write_json"):
                        with patch.object(
                            cli,
                            "prepare_notification_candidates",
                            return_value=eligible,
                        ):
                            with patch.object(
                                cli,
                                "send_discord_report",
                                side_effect=cli.DiscordDeliveryError("webhook failed"),
                            ):
                                with patch.object(
                                    cli, "mark_notifications_sent"
                                ) as mark_sent:
                                    result = cli.main(["scan", "--discord"])
        self.assertEqual(result, 2)
        mark_sent.assert_not_called()

    def test_scan_validation_rejects_invalid_values_before_api_call(self):
        invalid_args = (
            ["--timeout", "0"],
            ["--discord-max-items", "11"],
            ["--discord-change-threshold-pct", "0"],
            ["--discord-change-threshold-pct", "nan"],
            ["--discord-cooldown-minutes", "-1"],
            ["--discord-cooldown-minutes", "inf"],
            ["--undercut-ticks", "-1"],
            ["--undercut-ticks", "1.5"],
        )
        for extra in invalid_args:
            with self.subTest(extra=extra):
                with patch.object(cli, "capture_market_flipper_snapshot") as scan:
                    with self.assertRaises(SystemExit) as raised:
                        cli.main(["scan", *extra])
                self.assertEqual(raised.exception.code, 2)
                scan.assert_not_called()

    def test_scan_catches_market_api_error_and_returns_two(self):
        with patch.object(
            cli,
            "capture_market_flipper_snapshot",
            side_effect=cli.MarketApiError("offline"),
        ):
            with patch("builtins.print") as printed:
                result = cli.main(["scan"])
        self.assertEqual(result, 2)
        self.assertIn("Błąd: MarketApiError", printed.call_args.args[0])

    def test_scan_catches_output_os_error_and_returns_two(self):
        with patch.object(
            cli, "capture_market_flipper_snapshot", return_value={"candidates": []}
        ):
            with patch.object(cli, "write_json", side_effect=OSError("disk full")):
                with patch("builtins.print") as printed:
                    result = cli.main(["scan"])
        self.assertEqual(result, 2)
        self.assertIn("Błąd: OSError", printed.call_args.args[0])

    def test_journal_init_invokes_schema_initializer(self):
        with patch.object(cli, "init_journal", return_value=Path("journal.db")) as init:
            with patch("builtins.print") as printed:
                result = cli.main(["journal", "init"])
        self.assertEqual(result, 0)
        init.assert_called_once_with(str(cli.DEFAULT_DB_PATH))
        printed.assert_called_once()

    def test_journal_add_offer_passes_manual_offer_fields(self):
        with patch.object(cli, "create_offer") as add:
            with patch("builtins.print"):
                result = cli.main(
                    [
                        "journal",
                        "add-offer",
                        "--offer-id",
                        "buy-001",
                        "--cycle-id",
                        "cycle-001",
                        "--item-id",
                        "42",
                        "--side",
                        "BUY",
                        "--price",
                        "100",
                        "--quantity",
                        "2",
                        "--listed-at",
                        "2026-11-13T12:00:00+00:00",
                        "--note",
                        "manual",
                    ]
                )
        self.assertEqual(result, 0)
        self.assertEqual(add.call_args.kwargs["offer_id"], "buy-001")
        self.assertEqual(add.call_args.kwargs["item_id"], 42)
        self.assertEqual(add.call_args.kwargs["limit_price"], 100.0)
        self.assertEqual(add.call_args.kwargs["quantity"], 2.0)

    def test_journal_event_passes_actual_fill_and_gold_delta(self):
        with patch.object(cli, "append_event") as append:
            with patch("builtins.print"):
                result = cli.main(
                    [
                        "journal",
                        "event",
                        "--offer-id",
                        "buy-001",
                        "--type",
                        "PARTIAL_FILL",
                        "--fill-quantity",
                        "1",
                        "--actual-gold-delta",
                        "-100",
                        "--price",
                        "100",
                        "--note",
                        "manual fill",
                    ]
                )
        self.assertEqual(result, 0)
        self.assertEqual(append.call_args.kwargs["event_type"], "PARTIAL_FILL")
        self.assertEqual(append.call_args.kwargs["fill_quantity_delta"], 1.0)
        self.assertEqual(append.call_args.kwargs["actual_gold_delta"], -100.0)

    def test_journal_report_writes_json_summary(self):
        summary = {"cycles": []}
        with patch.object(cli, "build_journal_report", return_value=summary) as report:
            with patch.object(cli, "write_json") as write:
                result = cli.main(["journal", "report"])
        self.assertEqual(result, 0)
        report.assert_called_once_with(str(cli.DEFAULT_DB_PATH))
        write.assert_called_once_with(summary, None)

    def test_journal_runtime_or_sqlite_error_returns_two(self):
        with patch.object(cli, "init_journal", side_effect=sqlite3.Error("db locked")):
            with patch("builtins.print") as printed:
                result = cli.main(["journal", "init"])
        self.assertEqual(result, 2)
        self.assertIn("Błąd: Error", printed.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
