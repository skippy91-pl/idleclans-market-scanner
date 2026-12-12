import os
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

import market_scanner as scanner
from idleclans_market_flipper.sqlite_utils import connect_sqlite


class ProjectPathTests(unittest.TestCase):
    def test_database_and_state_paths_are_anchored_to_script_directory(self):
        project_dir = Path(scanner.__file__).resolve().parent
        self.assertEqual(scanner.PROJECT_DIR, project_dir)
        self.assertEqual(Path(scanner.DB_FILE), project_dir / "market_history.db")
        self.assertEqual(Path(scanner.STATE_FILE), project_dir / "scanner_state.json")
        self.assertTrue(Path(scanner.DB_FILE).is_absolute())
        self.assertTrue(Path(scanner.STATE_FILE).is_absolute())

    def test_catalog_persistence_updates_shared_cache_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "cache.sqlite"
            scanner.persist_items_catalog({
                42: {"name": "Test plank", "tradeable": True, "discontinued": False},
            }, cache)
            with sqlite3.connect(cache) as connection:
                row = connection.execute(
                    "SELECT item_name,tradeable,discontinued FROM helm_item_catalog WHERE item_id=42"
                ).fetchone()
            self.assertEqual(row, ("Test plank", 1, 0))


class NumberValidationTests(unittest.TestCase):
    def test_positive_number_accepts_positive_finite_values(self):
        self.assertTrue(scanner.is_positive_number(1))
        self.assertTrue(scanner.is_positive_number("2.5"))

    def test_positive_number_rejects_zero_negative_and_non_finite(self):
        for value in (0, -1, "nan", "inf", None, "not-a-number"):
            with self.subTest(value=value):
                self.assertFalse(scanner.is_positive_number(value))

    def test_nonnegative_number_accepts_zero(self):
        self.assertTrue(scanner.is_nonnegative_number(0))
        self.assertTrue(scanner.is_nonnegative_number("3"))

    def test_nonnegative_number_rejects_negative_and_non_finite(self):
        for value in (-1, "-0.1", "nan", "inf", None, "invalid"):
            with self.subTest(value=value):
                self.assertFalse(scanner.is_nonnegative_number(value))


class OpportunityCalculationTests(unittest.TestCase):
    def setUp(self):
        self.item_price = {
            "itemId": 42,
            "lowestSellPrice": 100,
            "dailyAveragePrice": 150,
        }
        self.catalog = {42: {"name": "Test Item"}}
        self.volumes = {42: 20}
        self.averages_7d = {42: 120}

    def calculate(self, **overrides):
        args = {
            "item_price": self.item_price,
            "item_id": 42,
            "catalog": self.catalog,
            "volumes": self.volumes,
            "averages_7d": self.averages_7d,
            "tax_pct": 10,
        }
        args.update(overrides)
        return scanner.calculate_opportunity(**args)

    def test_calculates_profit_after_tax(self):
        result = self.calculate()
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Test Item")
        self.assertEqual(result["buy_price"], 100)
        self.assertEqual(result["profit"], 35.0)
        self.assertEqual(result["margin_pct"], 35.0)
        self.assertTrue(result["is_mega_flip"])

    def test_rejects_missing_or_invalid_price(self):
        for value in (None, 0, -1, "invalid"):
            with self.subTest(value=value):
                item = dict(self.item_price, lowestSellPrice=value)
                self.assertIsNone(self.calculate(item_price=item))

    def test_rejects_minimum_buy_price_below_threshold(self):
        item = dict(self.item_price, lowestSellPrice=49)
        self.assertIsNone(self.calculate(item_price=item))

    def test_rejects_insufficient_volume(self):
        self.assertIsNone(self.calculate(volumes={42: 9}))

    def test_rejects_margin_below_threshold(self):
        item = dict(self.item_price, dailyAveragePrice=117)
        self.assertIsNone(self.calculate(item_price=item))

    def test_accepts_numeric_string_volume(self):
        result = self.calculate(volumes={42: "20"})
        self.assertIsNotNone(result)
        self.assertEqual(result["volume_24h"], 20)

    def test_rejects_invalid_tax_rate(self):
        for tax in (-1, 100.1, "nan", "invalid", None):
            with self.subTest(tax=tax):
                self.assertIsNone(self.calculate(tax_pct=tax))

    def test_accepts_zero_tax_rate(self):
        result = self.calculate(tax_pct=0)
        self.assertIsNotNone(result)
        self.assertEqual(result["profit"], 50.0)

    def test_rejects_missing_seven_day_average(self):
        self.assertIsNone(self.calculate(averages_7d={}))

    def test_rejects_price_spike(self):
        item = dict(self.item_price, dailyAveragePrice=200)
        self.assertIsNone(self.calculate(item_price=item))





class MarketApiFailureTests(unittest.TestCase):
    def response(self, payload=None, *, json_error=None):
        response = MagicMock()
        response.raise_for_status.return_value = None
        if json_error is not None:
            response.json.side_effect = json_error
        else:
            response.json.return_value = payload
        return response

    def test_market_tax_propagates_network_failure(self):
        with (
            requests.Session() as session,
            patch.object(session, "get", side_effect=requests.ConnectionError("offline")),
            self.assertRaises(scanner.MarketApiError),
            patch("idleclans_market_flipper.api.time.sleep"),
        ):
            scanner.get_market_tax(session)

    def test_market_tax_retries_rate_limit_then_returns_valid_data(self):
        limited = self.response({"error": "rate limited"})
        limited.status_code = 429
        limited.headers = {"Retry-After": "0"}
        limited.raise_for_status.side_effect = requests.HTTPError("429")
        success = self.response({"sellTaxPercentage": 1})
        with (
            requests.Session() as session,
            patch.object(session, "get", side_effect=[limited, success]) as get,
            patch("idleclans_market_flipper.api.time.sleep") as sleep,
        ):
            self.assertEqual(scanner.get_market_tax(session), 1.0)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(0.0)

    def test_market_tax_does_not_retry_permanent_http_error(self):
        bad_request = self.response()
        bad_request.status_code = 400
        bad_request.raise_for_status.side_effect = requests.HTTPError("400")
        with (
            requests.Session() as session,
            patch.object(session, "get", return_value=bad_request) as get,
            patch("idleclans_market_flipper.api.time.sleep") as sleep,
            self.assertRaises(scanner.MarketApiError),
        ):
            scanner.get_market_tax(session)
        get.assert_called_once()
        sleep.assert_not_called()

    def test_market_tax_rejects_invalid_json(self):
        response = self.response(json_error=ValueError("invalid JSON"))
        with (
            requests.Session() as session,
            patch.object(session, "get", return_value=response),
            self.assertRaises(scanner.MarketApiError),
        ):
            scanner.get_market_tax(session)

    def test_catalog_rejects_non_list_and_empty_responses(self):
        for payload in ({"items": []}, []):
            with (
                self.subTest(payload=payload),
                requests.Session() as session,
                patch.object(session, "get", return_value=self.response(payload)),
                self.assertRaises(RuntimeError),
            ):
                scanner.get_all_items_catalog(session)

    def test_catalog_rejects_list_without_valid_ids(self):
        with (
            requests.Session() as session,
            patch.object(session, "get", return_value=self.response([{"id": "bad"}])),
            self.assertRaises(RuntimeError),
        ):
            scanner.get_all_items_catalog(session)

    def test_volumes_rejects_unknown_format_and_empty_valid_data(self):
        for payload in ("unexpected", {}):
            with (
                self.subTest(payload=payload),
                requests.Session() as session,
                patch.object(session, "get", return_value=self.response(payload)),
                self.assertRaises(RuntimeError),
            ):
                scanner.get_market_volumes(session)

    def test_history_rejects_unknown_format_and_insufficient_points(self):
        cases = (
            "unexpected",
            {"42": [{"averagePrice": 100, "tradeVolume": 1}]},
        )
        for payload in cases:
            with (
                self.subTest(payload=payload),
                requests.Session() as session,
                patch.object(session, "get", return_value=self.response(payload)),
                self.assertRaises(RuntimeError),
            ):
                scanner.get_7d_price_averages(session)


class StatePathIsolationTests(unittest.TestCase):
    def test_load_and_save_state_work_from_an_unrelated_working_directory(self):
        original_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as project_dir, tempfile.TemporaryDirectory() as other_dir:
            state_path = Path(project_dir) / "scanner_state.json"
            expected = {"42": 123}
            with patch.object(scanner, "STATE_FILE", state_path):
                try:
                    os.chdir(other_dir)
                    self.assertTrue(scanner.save_current_state(expected))
                    self.assertEqual(scanner.load_previous_state(), expected)
                    self.assertFalse((Path(other_dir) / "scanner_state.json").exists())
                finally:
                    os.chdir(original_cwd)


class SnapshotPersistenceMaintenanceTests(unittest.TestCase):
    def test_failed_reclamation_does_not_report_successful_insert_as_write_error(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "market.db"
            old_timestamp = (datetime.now(UTC) - timedelta(days=45)).isoformat()
            with connect_sqlite(database) as connection:
                connection.execute("""
                    CREATE TABLE price_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        item_id INTEGER NOT NULL,
                        timestamp DATETIME,
                        lowest_sell INTEGER,
                        avg_24h REAL,
                        volume_24h INTEGER
                    )
                """)
                connection.execute(
                    "INSERT INTO price_history (item_id, timestamp) VALUES (?, ?)",
                    (7, old_timestamp),
                )

            with (
                patch.object(scanner, "DB_FILE", database),
                patch.object(scanner, "reclaim_incremental_space", return_value=False) as reclaim,
                patch("builtins.print") as output,
            ):
                scanner.save_snapshot_to_db(
                    [{"itemId": 42, "lowestSellPrice": 100, "dailyAveragePrice": 150}],
                    {42: 20},
                )

            reclaim.assert_called_once()
            printed = " ".join(str(call.args[0]) for call in output.call_args_list)
            self.assertIn("Zapisano migawkę rynku: 1 rekordów.", printed)
            self.assertNotIn("Błąd zapisu do SQLite", printed)

            with connect_sqlite(database) as connection:
                rows = connection.execute(
                    "SELECT item_id FROM price_history ORDER BY id"
                ).fetchall()
            self.assertEqual(rows, [(42,)])

    def test_init_db_skips_reclamation_when_retention_deletes_no_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(scanner, "DB_FILE", Path(directory) / "market.db"),
                patch.object(scanner, "reclaim_incremental_space") as reclaim,
            ):
                scanner.init_db()

            reclaim.assert_not_called()


if __name__ == "__main__":
    unittest.main()
