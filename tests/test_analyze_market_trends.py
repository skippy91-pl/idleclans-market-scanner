import importlib.util
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

MODULE_PATH = Path(__file__).resolve().parents[1] / "analyze_market_trends.py"
spec = importlib.util.spec_from_file_location("analyze_market_trends", MODULE_PATH)
trend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trend)



class MarketTaxFailClosedTests(unittest.TestCase):
    def test_market_tax_returns_value_from_api(self):
        response = MagicMock()
        response.json.return_value = {"sellTaxPercentage": 7}
        with patch.object(trend.requests, "get", return_value=response):
            self.assertEqual(trend.get_market_tax(), 7.0)

    def test_market_tax_retries_transient_server_error(self):
        unavailable = MagicMock()
        unavailable.status_code = 503
        unavailable.headers = {"Retry-After": "0"}
        unavailable.raise_for_status.side_effect = requests.HTTPError("503")
        success = MagicMock()
        success.status_code = 200
        success.raise_for_status.return_value = None
        success.json.return_value = {"sellTaxPercentage": 7}
        with (
            patch.object(trend.requests, "get", side_effect=[unavailable, success]) as get,
            patch("idleclans_market_flipper.api.time.sleep") as sleep,
        ):
            self.assertEqual(trend.get_market_tax(), 7.0)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(0.0)

    def test_market_tax_does_not_retry_permanent_http_error(self):
        bad_request = MagicMock()
        bad_request.status_code = 400
        bad_request.raise_for_status.side_effect = requests.HTTPError("400")
        with (
            patch.object(trend.requests, "get", return_value=bad_request) as get,
            patch("idleclans_market_flipper.api.time.sleep") as sleep,
        ):
            self.assertIsNone(trend.get_market_tax())
        get.assert_called_once()
        sleep.assert_not_called()

    def test_market_tax_missing_field_returns_none(self):
        response = MagicMock()
        response.json.return_value = {}
        with patch.object(trend.requests, "get", return_value=response):
            self.assertIsNone(trend.get_market_tax())

    def test_market_tax_request_failure_returns_none(self):
        import requests
        with patch.object(trend.requests, "get", side_effect=requests.RequestException("offline")), \
             patch("idleclans_market_flipper.api.time.sleep"):
            self.assertIsNone(trend.get_market_tax())

    def test_analyzer_stops_before_database_or_catalog_when_tax_unknown(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(trend, "get_market_tax", return_value=None))
            init_db = stack.enter_context(patch.object(trend, "init_db"))
            get_item_catalog = stack.enter_context(patch.object(trend, "get_item_catalog"))
            api_get = stack.enter_context(patch.object(trend.requests, "get"))
            api_post = stack.enter_context(patch.object(trend.requests, "post"))
            trend.analyze_market_trends()
        init_db.assert_not_called()
        get_item_catalog.assert_not_called()
        api_get.assert_not_called()
        api_post.assert_not_called()


class ValidationTests(unittest.TestCase):
    def test_finite_number_rejects_nan_infinity_and_bool(self):
        self.assertFalse(trend._finite_number(float("nan")))
        self.assertFalse(trend._finite_number(float("inf")))
        self.assertFalse(trend._finite_number(True))

    def test_finite_number_checks_minimum(self):
        self.assertTrue(trend._finite_number("10", minimum=10))
        self.assertFalse(trend._finite_number("9", minimum=10))

    def test_minimum_volume_falls_back_for_invalid_values(self):
        self.assertEqual(trend._read_min_daily_volume("abc"), 10)
        self.assertEqual(trend._read_min_daily_volume("-1"), 10)
        self.assertEqual(trend._read_min_daily_volume("0"), 0)


class ChartTimezoneTests(unittest.TestCase):
    def test_chart_labels_use_explicit_warsaw_timezone_across_dst(self):
        cases = (
            (datetime(2026, 3, 29, 0, 30, tzinfo=UTC).timestamp(), "03-29 01:30 CET"),
            (datetime(2026, 3, 29, 1, 30, tzinfo=UTC).timestamp(), "03-29 03:30 CEST"),
            (datetime(2026, 10, 25, 0, 30, tzinfo=UTC).timestamp(), "10-25 02:30 CEST"),
            (datetime(2026, 10, 25, 1, 30, tzinfo=UTC).timestamp(), "10-25 02:30 CET"),
        )
        for timestamp, expected in cases:
            with self.subTest(timestamp=timestamp):
                self.assertEqual(trend._format_chart_datetime(timestamp), expected)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "history.db"
        self.old_db = trend.DB_FILE
        self.old_chart = trend.CHART_FILE
        trend.DB_FILE = self.db_path
        trend.CHART_FILE = Path(self.tmp.name) / "chart.png"
        trend.init_db()

    def tearDown(self):
        trend.DB_FILE = self.old_db
        trend.CHART_FILE = self.old_chart
        self.tmp.cleanup()

    def add_snapshot(self, timestamp, item_id, price, volume=20, margin=-5.0):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("""
                INSERT INTO market_snapshots
                (timestamp, item_id, volume, first_price, last_price, avg_24h_price, net_margin_pct)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (timestamp, item_id, volume, price, price, price, margin))
            conn.commit()
        finally:
            conn.close()

    def test_init_db_creates_market_snapshots(self):
        conn = sqlite3.connect(self.db_path)
        try:
            found = conn.execute("""
                SELECT name FROM sqlite_master WHERE type='table' AND name='market_snapshots'
            """).fetchone()
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
            auto_vacuum = conn.execute("PRAGMA auto_vacuum").fetchone()[0]
        finally:
            conn.close()
        self.assertIsNotNone(found)
        self.assertEqual(journal_mode, "wal")
        self.assertEqual(auto_vacuum, 2)

    def test_save_snapshot_skips_invalid_numeric_records(self):
        trend.save_snapshot_to_db([
            {"id": 1, "volume": 10, "first_price": 100, "last_price": 110,
             "avg_24h": 105, "net_margin_pct": 4.5},
            {"id": 2, "volume": float("nan"), "first_price": 100, "last_price": 110,
             "avg_24h": 105, "net_margin_pct": 4.5},
        ])
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute("SELECT item_id FROM market_snapshots").fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [(1,)])

    def test_rsi_returns_none_until_enough_history(self):
        self.add_snapshot(100, 1, 100)
        self.assertIsNone(trend.calculate_rsi(1, periods=2))

    def test_rsi_for_flat_prices_is_neutral(self):
        for timestamp in range(1, 4):
            self.add_snapshot(timestamp, 1, 100)
        self.assertEqual(trend.calculate_rsi(1, periods=2), 50.0)

    def test_rsi_for_only_rising_prices_is_100(self):
        for timestamp, price in enumerate((100, 110, 120), start=1):
            self.add_snapshot(timestamp, 1, price)
        self.assertEqual(trend.calculate_rsi(1, periods=2), 100.0)

    def test_rsi_for_only_falling_prices_is_zero(self):
        for timestamp, price in enumerate((120, 110, 100), start=1):
            self.add_snapshot(timestamp, 1, price)
        self.assertEqual(trend.calculate_rsi(1, periods=2), 0.0)

    def test_delta_guard_sends_on_first_scan(self):
        self.add_snapshot(100, 1, 100)
        self.assertTrue(trend.is_delta_significant([{"id": 1, "last_price": 100}]))

    def test_delta_guard_suppresses_unchanged_top_losers(self):
        self.add_snapshot(100, 1, 100, margin=-5)
        self.add_snapshot(200, 1, 100, margin=-5)
        self.assertFalse(trend.is_delta_significant([{"id": 1, "last_price": 100}]))

    def test_delta_guard_detects_changed_loser_set(self):
        self.add_snapshot(100, 1, 100, margin=-5)
        self.add_snapshot(200, 2, 100, margin=-5)
        self.assertTrue(trend.is_delta_significant([{"id": 2, "last_price": 100}]))

    def test_delta_guard_detects_price_change_over_two_percent(self):
        self.add_snapshot(100, 1, 100, margin=-5)
        self.add_snapshot(200, 1, 103, margin=-5)
        self.assertTrue(trend.is_delta_significant([{"id": 1, "last_price": 103}]))

    def test_delta_guard_detects_when_opportunity_list_becomes_empty(self):
        self.add_snapshot(100, 1, 100, margin=-5)
        self.add_snapshot(200, 1, 100, margin=1)
        self.assertTrue(trend.is_delta_significant([]))

    def test_chart_uses_recent_records_in_chronological_order(self):
        for timestamp in range(1, 61):
            self.add_snapshot(timestamp, 1, timestamp)
        fig = MagicMock()
        ax = MagicMock()
        with patch.object(trend.plt, "subplots", return_value=(fig, ax)):
            self.assertTrue(trend.generate_price_chart(1, "Test item"))
        self.assertEqual(ax.plot.call_args.args[1], list(range(11, 61)))
        self.assertEqual(ax.set_xlabel.call_args.args[0], "Czas (Europe/Warsaw)")
        fig.savefig.assert_called_once()





class AnalyzerApiFailureIsolationTests(unittest.TestCase):
    def test_market_tax_returns_none_for_http_and_invalid_json_responses(self):
        http_response = MagicMock()
        http_response.raise_for_status.side_effect = requests.HTTPError("503")
        invalid_json_response = MagicMock()
        invalid_json_response.raise_for_status.return_value = None
        invalid_json_response.json.side_effect = ValueError("invalid JSON")

        for response in (http_response, invalid_json_response):
            with (
                self.subTest(response=response),
                patch.object(trend.requests, "get", return_value=response),
                patch("idleclans_market_flipper.api.time.sleep"),
            ):
                self.assertIsNone(trend.get_market_tax())

    def test_catalog_network_failure_returns_empty_without_writing_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "items_cache.json"
            with patch.object(trend, "CACHE_FILE", cache_path), \
                 patch.object(trend.os.path, "exists", return_value=False), \
                 patch.object(trend.requests, "get", side_effect=requests.ConnectionError("offline")), \
                 patch("idleclans_market_flipper.api.time.sleep"), \
                 self.assertRaises(trend.MarketApiError):
                trend.get_item_catalog()
            self.assertFalse(cache_path.exists())

    def test_push_is_skipped_when_no_url_is_configured(self):
        with patch.object(trend, "UPTIME_KUMA_PUSH_URL", ""), \
             patch.object(trend.requests, "get") as api_get:
            trend.send_push_to_uptime_kuma()
        api_get.assert_not_called()


class AnalyzerWorkingDirectoryTests(unittest.TestCase):
    def test_database_and_cache_paths_are_absolute_and_project_anchored(self):
        project_dir = Path(trend.__file__).resolve().parent
        self.assertEqual(trend.PROJECT_DIR, project_dir)
        self.assertEqual(Path(trend.DB_FILE), project_dir / "market_history.db")
        self.assertEqual(Path(trend.CACHE_FILE), project_dir / "items_cache.json")
        self.assertEqual(Path(trend.CHART_FILE), project_dir / "top_opportunity_chart.png")
        self.assertTrue(Path(trend.DB_FILE).is_absolute())
        self.assertTrue(Path(trend.CACHE_FILE).is_absolute())
        self.assertTrue(Path(trend.CHART_FILE).is_absolute())

    def test_catalog_cache_reads_from_configured_absolute_path_outside_project_cwd(self):
        with tempfile.TemporaryDirectory() as temp_dir, tempfile.TemporaryDirectory() as other_dir:
            cache_path = Path(temp_dir) / "items_cache.json"
            cache_path.write_text('{"42": "Test Item"}', encoding="utf-8")
            original_cwd = Path.cwd()
            try:
                os.chdir(other_dir)
                with (
                    patch.object(trend, "CACHE_FILE", cache_path),
                    patch.object(trend.time, "time", return_value=cache_path.stat().st_mtime + 1),
                ):
                    self.assertEqual(trend.get_item_catalog(), {42: "Test Item"})
            finally:
                os.chdir(original_cwd)


class DiscordEmbedValidationTests(unittest.TestCase):
    def test_long_field_value_is_split_without_exceeding_discord_field_limit(self):
        lines = [f"przedmiot-{index:03d}-" + ("x" * 180) for index in range(12)]
        embed = trend._prepare_discord_embed({
            "title": "Raport",
            "description": "Test",
            "fields": [{"name": "Sekcja", "value": "\n".join(lines)}],
        })
        self.assertGreater(len(embed["fields"]), 1)
        self.assertTrue(all(trend._discord_text_length(f["value"]) <= 1024 for f in embed["fields"]))
        joined = "\n".join(f["value"] for f in embed["fields"])
        for line in lines:
            self.assertIn(line, joined)

    def test_embed_total_text_is_capped_at_discord_limit(self):
        oversized = {
            "title": "T" * 300,
            "description": "D" * 5000,
            "footer": {"text": "F" * 2500},
            "fields": [
                {"name": "Pole " + str(index), "value": ("wartość " * 200)}
                for index in range(10)
            ],
        }
        embed = trend._prepare_discord_embed(oversized)
        self.assertLessEqual(trend._discord_embed_text_length(embed), 6000)
        self.assertLessEqual(trend._discord_text_length(embed["title"]), 256)
        self.assertLessEqual(trend._discord_text_length(embed["description"]), 4096)
        self.assertLessEqual(trend._discord_text_length(embed["footer"]["text"]), 2048)
        self.assertTrue(all(
            trend._discord_text_length(field["name"]) <= 256
            and trend._discord_text_length(field["value"]) <= 1024
            for field in embed["fields"]
        ))

    def test_http_400_logs_discord_response_body_without_webhook_secret(self):
        response = MagicMock()
        response.status_code = 400
        response.text = '{"message":"Invalid Form Body","errors":{"embeds":"too long"}}'
        response.raise_for_status.side_effect = requests.HTTPError(response=response)

        webhook_url = "https://discord.com/api/webhooks/123456/VERY_SECRET_TOKEN"
        with patch.object(trend, "DISCORD_WEBHOOK_URL", webhook_url), \
             patch.object(trend.requests, "post", return_value=response), \
             patch.object(trend, "CHART_FILE", Path("/tmp/nonexistent-discord-chart.png")), \
             patch("builtins.print") as output:
            result = trend.send_discord_embed({"title": "Test", "fields": []})

        self.assertFalse(result)
        logged = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("Invalid Form Body", logged)
        self.assertIn("400", logged)
        self.assertNotIn(webhook_url, logged)
        self.assertNotIn("VERY_SECRET_TOKEN", logged)




if __name__ == "__main__":
    unittest.main()
