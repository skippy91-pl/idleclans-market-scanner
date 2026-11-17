import sqlite3
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.sqlite_utils import (
    connect_sqlite,
    reclaim_incremental_space,
)


class SQLiteConnectionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "market.db"

    def tearDown(self):
        self.temp.cleanup()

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
            reclaim_incremental_space(connection)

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


if __name__ == "__main__":
    unittest.main()
