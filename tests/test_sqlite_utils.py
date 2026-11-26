import multiprocessing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from idleclans_market_flipper import sqlite_utils
from idleclans_market_flipper.sqlite_utils import (
    connect_sqlite,
    market_history_db_path,
    reclaim_incremental_space,
)


def _open_database_during_migration(database, start_event, results):
    """Spawn target: open and validate one legacy database after a shared start."""
    start_event.wait(timeout=30)
    connection = None
    try:
        connection = connect_sqlite(Path(database))
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        auto_vacuum = connection.execute("PRAGMA auto_vacuum").fetchone()[0]
        results.put(("ok", integrity, auto_vacuum))
    except BaseException as exc:  # pass child-process failures back to the test
        results.put(("error", repr(exc), None))
    finally:
        if connection is not None:
            connection.close()


class SQLiteConnectionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "market.db"

    def tearDown(self):
        self.temp.cleanup()

    def test_market_history_path_defaults_to_project_directory(self):
        with patch.dict("os.environ", {"MARKET_HISTORY_DB_PATH": ""}):
            self.assertEqual(
                market_history_db_path(self.database.parent),
                self.database.parent.resolve() / "market_history.db",
            )

    def test_market_history_path_uses_absolute_environment_override(self):
        target = self.database.parent / "shared" / "market_history.db"
        with patch.dict("os.environ", {"MARKET_HISTORY_DB_PATH": str(target)}):
            self.assertEqual(market_history_db_path(self.database.parent), target.resolve())

    def test_market_history_path_resolves_relative_override_from_project_directory(self):
        target = self.database.parent / "shared" / "market_history.db"
        with patch.dict("os.environ", {"MARKET_HISTORY_DB_PATH": "shared/market_history.db"}):
            self.assertEqual(market_history_db_path(self.database.parent), target.resolve())

    def test_connection_enforces_wal_incremental_vacuum_and_cache_policy(self):
        with connect_sqlite(self.database) as connection:
            self.assertEqual(
                connection.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                "wal",
            )
            self.assertEqual(connection.execute("PRAGMA synchronous").fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA cache_size").fetchone()[0], -65536)
            self.assertEqual(connection.execute("PRAGMA busy_timeout").fetchone()[0], 30000)
            self.assertEqual(connection.execute("PRAGMA auto_vacuum").fetchone()[0], 2)
            self.assertTrue(reclaim_incremental_space(connection))

    def test_existing_database_migration_preserves_existing_rows(self):
        with sqlite3.connect(self.database) as connection:
            connection.execute("CREATE TABLE preserved (value TEXT NOT NULL)")
            connection.execute("INSERT INTO preserved VALUES ('keep-me')")

        with connect_sqlite(self.database) as connection:
            self.assertEqual(
                connection.execute("SELECT value FROM preserved").fetchall(),
                [("keep-me",)],
            )
            self.assertEqual(connection.execute("PRAGMA auto_vacuum").fetchone()[0], 2)
            self.assertEqual(
                connection.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                "wal",
            )

    def test_concurrent_processes_serialize_legacy_database_migration(self):
        if sqlite_utils.fcntl is None:
            self.skipTest("fcntl.flock is unavailable on this platform")

        legacy_connection = sqlite3.connect(self.database)
        try:
            legacy_connection.execute("CREATE TABLE preserved (value INTEGER NOT NULL)")
            legacy_connection.executemany(
                "INSERT INTO preserved VALUES (?)",
                [(value,) for value in range(250)],
            )
            self.assertEqual(
                legacy_connection.execute("PRAGMA auto_vacuum").fetchone()[0],
                0,
            )
            legacy_connection.commit()
        finally:
            legacy_connection.close()

        context = multiprocessing.get_context("spawn")
        start_event = context.Event()
        results = context.Queue()
        processes = [
            context.Process(
                target=_open_database_during_migration,
                args=(str(self.database), start_event, results),
            )
            for _ in range(2)
        ]

        try:
            for process in processes:
                process.start()
            start_event.set()

            outcomes = [results.get(timeout=60) for _ in processes]
            for process in processes:
                process.join(timeout=60)
                self.assertFalse(process.is_alive(), "migrator process did not finish")
                self.assertEqual(process.exitcode, 0)

            self.assertEqual(outcomes, [("ok", "ok", 2), ("ok", "ok", 2)])
            with connect_sqlite(self.database) as connection:
                self.assertEqual(
                    connection.execute("PRAGMA integrity_check").fetchone()[0],
                    "ok",
                )
                self.assertEqual(connection.execute("PRAGMA auto_vacuum").fetchone()[0], 2)
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM preserved").fetchone()[0],
                    250,
                )
        finally:
            for process in processes:
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=10)
            results.close()
            results.join_thread()

    def test_incomplete_wal_checkpoint_retries_then_returns_false(self):
        checkpoint_cursor = MagicMock()
        checkpoint_cursor.fetchone.return_value = (1, 12, 7)
        connection = MagicMock()
        connection.execute.side_effect = [MagicMock(), checkpoint_cursor, checkpoint_cursor, checkpoint_cursor]

        with patch("idleclans_market_flipper.sqlite_utils.time.sleep") as sleep:
            result = reclaim_incremental_space(
                connection,
                max_retries=3,
                sleep=0.1,
            )

        self.assertFalse(result)
        self.assertEqual(connection.execute.call_count, 4)
        self.assertEqual(sleep.call_count, 2)

    def test_incremental_vacuum_operational_error_returns_false(self):
        connection = MagicMock()
        connection.execute.side_effect = sqlite3.OperationalError("database is locked")

        self.assertFalse(reclaim_incremental_space(connection))
        connection.execute.assert_called_once_with("PRAGMA incremental_vacuum(5000)")


if __name__ == "__main__":
    unittest.main()
