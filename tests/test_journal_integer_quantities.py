from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.journal import append_event, create_offer, init_journal


class JournalIntegerQuantityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "journal.sqlite"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def create_valid_offer(self, quantity: int = 3) -> None:
        create_offer(
            db_path=self.database,
            offer_id="offer-1",
            cycle_id="cycle-1",
            item_id=42,
            side="BUY",
            limit_price=100,
            quantity=quantity,
            listed_at="2026-12-12T10:00:00Z",
        )

    def create_legacy_v1(self, quantity: object, filled: object, delta: object) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.executescript(
                """
                CREATE TABLE offers (
                    offer_id TEXT PRIMARY KEY,
                    cycle_id TEXT NOT NULL,
                    item_id INTEGER NOT NULL CHECK(item_id > 0),
                    side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
                    listed_at TEXT NOT NULL,
                    limit_price REAL NOT NULL CHECK(limit_price > 0),
                    quantity REAL NOT NULL CHECK(quantity > 0),
                    filled_quantity REAL NOT NULL DEFAULT 0 CHECK(filled_quantity >= 0),
                    status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'PARTIAL', 'COMPLETED', 'CANCELLED')),
                    closed_at TEXT,
                    note TEXT
                );
                CREATE TABLE offer_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    offer_id TEXT NOT NULL REFERENCES offers(offer_id) ON DELETE RESTRICT,
                    event_type TEXT NOT NULL CHECK(event_type IN ('LISTED', 'PARTIAL_FILL', 'PRICE_CHANGED', 'CANCELLED', 'COMPLETED', 'COLLECTED')),
                    event_at TEXT NOT NULL,
                    limit_price REAL,
                    fill_quantity_delta REAL NOT NULL DEFAULT 0 CHECK(fill_quantity_delta >= 0),
                    actual_gold_delta REAL,
                    note TEXT
                );
                CREATE INDEX idx_flipper_offers_cycle ON offers(cycle_id);
                CREATE INDEX idx_flipper_events_offer ON offer_events(offer_id, event_at);
                PRAGMA user_version = 1;
                """
            )
            connection.execute(
                """INSERT INTO offers
                   (offer_id, cycle_id, item_id, side, listed_at, limit_price,
                    quantity, filled_quantity, status)
                   VALUES ('offer-1', 'cycle-1', 42, 'BUY',
                           '2026-12-12T10:00:00Z', 100, ?, ?, 'PARTIAL')""",
                (quantity, filled),
            )
            connection.execute(
                """INSERT INTO offer_events
                   (event_id, offer_id, event_type, event_at, limit_price,
                    fill_quantity_delta)
                   VALUES (7, 'offer-1', 'PARTIAL_FILL',
                           '2026-12-12T10:01:00Z', 100, ?)""",
                (delta,),
            )
            connection.execute(
                "UPDATE sqlite_sequence SET seq=99 WHERE name='offer_events'"
            )

    def test_create_offer_rejects_non_integral_or_non_positive_quantities(self) -> None:
        for index, value in enumerate((1.5, 0, -1, True, float("nan"), float("inf"))):
            with self.subTest(value=value), self.assertRaises(ValueError):
                create_offer(
                        db_path=self.database,
                        offer_id=f"offer-{index}",
                        cycle_id="cycle-1",
                        item_id=42,
                        side="BUY",
                        limit_price=100,
                        quantity=value,
                        listed_at="2026-12-12T10:00:00Z",
                    )

    def test_fill_delta_must_be_integral_and_valid_integer_fill_is_preserved(self) -> None:
        self.create_valid_offer()
        for value in (0.5, -1, True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                append_event(
                        db_path=self.database,
                        offer_id="offer-1",
                        event_type="PARTIAL_FILL",
                        event_at="2026-12-12T10:01:00Z",
                        fill_quantity_delta=value,
                    )
        append_event(
            db_path=self.database,
            offer_id="offer-1",
            event_type="PARTIAL_FILL",
            event_at="2026-12-12T10:02:00Z",
            fill_quantity_delta=1,
        )
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT filled_quantity, typeof(filled_quantity) FROM offers"
                ).fetchone(),
                (1, "integer"),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT fill_quantity_delta, typeof(fill_quantity_delta) "
                    "FROM offer_events WHERE event_type='PARTIAL_FILL'"
                ).fetchone(),
                (1, "integer"),
            )

    def test_new_journal_keeps_shared_user_version_and_tracks_its_own_version(self) -> None:
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(
                connection.execute(
                    "SELECT version FROM flipper_journal_schema "
                    "WHERE schema_name='manual_offer_journal'"
                ).fetchone()[0],
                2,
            )

    def test_v1_integral_quantities_migrate_without_changing_event_ids(self) -> None:
        self.create_legacy_v1(3.0, 1.0, 1.0)
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(
                connection.execute(
                    "SELECT version FROM flipper_journal_schema "
                    "WHERE schema_name='manual_offer_journal'"
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT quantity, typeof(quantity), filled_quantity, "
                    "typeof(filled_quantity) FROM offers"
                ).fetchone(),
                (3, "integer", 1, "integer"),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT event_id, fill_quantity_delta, "
                    "typeof(fill_quantity_delta) FROM offer_events"
                ).fetchone(),
                (7, 1, "integer"),
            )
            self.assertEqual(
                connection.execute("PRAGMA foreign_key_check").fetchall(), []
            )
            self.assertEqual(
                connection.execute(
                    """INSERT INTO offer_events
                       (offer_id, event_type, event_at, fill_quantity_delta)
                       VALUES ('offer-1', 'PRICE_CHANGED',
                               '2026-12-12T10:02:00Z', 0)"""
                ).lastrowid,
                100,
            )

    def test_v1_fractional_history_aborts_migration_and_preserves_database(self) -> None:
        self.create_legacy_v1(3.5, 1.5, 0.5)
        with self.assertRaisesRegex(RuntimeError, "fractional"):
            init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(
                connection.execute(
                    "SELECT quantity, filled_quantity FROM offers WHERE offer_id='offer-1'"
                ).fetchone(),
                (3.5, 1.5),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT fill_quantity_delta FROM offer_events WHERE event_id=7"
                ).fetchone()[0],
                0.5,
            )
            self.assertIsNone(
                connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='offers_v2'"
                ).fetchone()
            )


    def test_journal_rejects_a_newer_shared_user_version(self) -> None:
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            connection.execute("PRAGMA user_version = 9")
        with self.assertRaisesRegex(RuntimeError, "user_version 9"):
            init_journal(self.database)

    def test_incomplete_legacy_schema_is_refused(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "CREATE TABLE offers (offer_id TEXT PRIMARY KEY)"
            )
            connection.execute("PRAGMA user_version = 1")
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            init_journal(self.database)

    def test_newer_journal_metadata_version_is_refused(self) -> None:
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE flipper_journal_schema SET version=3 "
                "WHERE schema_name='manual_offer_journal'"
            )
        with self.assertRaisesRegex(RuntimeError, "version 3"):
            init_journal(self.database)

    def test_explicit_v1_journal_metadata_migrates(self) -> None:
        self.create_legacy_v1(3.0, 1.0, 1.0)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TABLE flipper_journal_schema (
                    schema_name TEXT PRIMARY KEY,
                    version INTEGER NOT NULL
                )"""
            )
            connection.execute(
                "INSERT INTO flipper_journal_schema VALUES "
                "('manual_offer_journal', 1)"
            )
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT version FROM flipper_journal_schema "
                    "WHERE schema_name='manual_offer_journal'"
                ).fetchone()[0],
                2,
            )

    def test_v2_metadata_with_missing_journal_table_is_refused(self) -> None:
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TABLE offer_events")
        with self.assertRaisesRegex(RuntimeError, "version 2 is missing"):
            init_journal(self.database)

    def test_migration_refuses_values_outside_sqlite_integer_range(self) -> None:
        too_large = float(9_223_372_036_854_775_807)
        self.create_legacy_v1(too_large, 0.0, 0.0)
        with self.assertRaisesRegex(RuntimeError, "exceeds SQLite INTEGER"):
            init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertIsNone(
                connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='offers_v2'"
                ).fetchone()
            )

    def test_migration_preserves_sequence_when_legacy_events_are_empty(self) -> None:
        self.create_legacy_v1(3.0, 0.0, 0.0)
        with sqlite3.connect(self.database) as connection:
            connection.execute("DELETE FROM offer_events")
        init_journal(self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(
                connection.execute(
                    """INSERT INTO offer_events
                       (offer_id, event_type, event_at, fill_quantity_delta)
                       VALUES ('offer-1', 'PRICE_CHANGED',
                               '2026-12-12T10:02:00Z', 0)"""
                ).lastrowid,
                100,
            )


if __name__ == "__main__":
    unittest.main()
