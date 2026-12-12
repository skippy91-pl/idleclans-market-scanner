from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.journal import init_journal


class JournalSchemaMetadataEdgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "journal.sqlite"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_existing_legacy_tables_without_version_are_refused(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.execute("CREATE TABLE offers (offer_id TEXT)")
            connection.execute("CREATE TABLE offer_events (event_id INTEGER)")
        with self.assertRaisesRegex(RuntimeError, "without version metadata"):
            init_journal(self.database)

    def test_missing_journal_version_row_is_refused(self) -> None:
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "DELETE FROM flipper_journal_schema "
                "WHERE schema_name='manual_offer_journal'"
            )
        with self.assertRaisesRegex(RuntimeError, "metadata is invalid"):
            init_journal(self.database)


if __name__ == "__main__":
    unittest.main()
