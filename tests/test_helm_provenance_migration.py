"""Regression tests for HELM cost-source schema migration."""

from __future__ import annotations

import concurrent.futures
import contextlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from idleclans_market_flipper import journal as journal_module
from idleclans_market_flipper.journal import (
    add_helm_cycle_partial_fill,
    create_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
    init_journal,
)


class HelmCostSourceMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "helm-journal.sqlite"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_cycle(self, cycle_id: str, scanner: str) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            account_id="main",
            opportunity_id=f"{scanner}:{cycle_id}",
            scanner=scanner,
            item_id=900,
            item_name="Migration fixture",
            quantity=5,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )

    def downgrade_to_legacy_schema(self) -> None:
        """Recreate the v3 schema shape before the v4 provenance migration."""
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TABLE helm_buy_tranches")
            connection.execute(
                """CREATE TABLE helm_buy_tranches (
                    tranche_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL
                        REFERENCES helm_cycles(cycle_id) ON DELETE CASCADE,
                    ingredient_item_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    total_cost_gp TEXT NOT NULL,
                    bought_at TEXT NOT NULL
                )"""
            )
            connection.execute("ALTER TABLE helm_cycles DROP COLUMN cost_source")
            connection.execute("DROP TABLE helm_schema_versions")

    def test_new_and_legacy_journal_schema_versions_are_separate(self) -> None:
        init_journal(self.database)
        init_helm_ledger(self.database)
        init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            user_version = connection.execute("PRAGMA user_version").fetchone()[0]
            ledger_version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            columns = {
                row[1]: row
                for row in connection.execute("PRAGMA table_info(helm_cycles)")
            }

        self.assertEqual(user_version, 1)
        self.assertEqual(ledger_version, 6)
        self.assertEqual(columns["cost_source"][2], "TEXT")
        self.assertEqual(columns["cost_source"][3], 1)
        self.assertEqual(columns["cost_source"][4], "'UNKNOWN'")

        self.create_cycle("new-flipper", "flipper")
        self.assertEqual(
            get_helm_cycle("new-flipper", db_path=self.database)["cost_source"],
            "UNKNOWN",
        )

    def test_new_crafting_cycle_gets_provenance_from_recorded_tranche(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="new-crafting",
            account_id="main",
            opportunity_id="crafting:new",
            scanner="crafting",
            item_id=901,
            item_name="Crafted product",
            quantity=5,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            ingredients=[
                {
                    "item_id": 900,
                    "item_name": "Ingredient",
                    "required_qty": 5,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "10",
                }
            ],
        )
        self.assertEqual(
            get_helm_cycle("new-crafting", db_path=self.database)["cost_source"],
            "UNKNOWN",
        )

        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="new-crafting",
            quantity=2,
            total_cost_gp="20",
            ingredient_item_id=900,
        )

        cycle = get_helm_cycle("new-crafting", db_path=self.database)
        self.assertEqual(cycle["cost_source"], "CRAFTING_BUY_TRANCHES")
        self.assertEqual(cycle["actual_cost_gp"], "20")

    def test_legacy_backfill_requires_provenance_evidence_and_exact_sum(self) -> None:
        cycle_specs = (
            ("craft-valid", "crafting"),
            ("craft-mismatch", "crafting"),
            ("craft-no-tranches", "crafting"),
            ("craft-null-cost", "crafting"),
            ("craft-zero-valid", "crafting"),
            ("craft-zero-unproven", "crafting"),
            ("craft-invalid-cost", "crafting"),
            ("craft-invalid-tranche", "crafting"),
            ("flipper-legacy", "flipper"),
        )
        for cycle_id, scanner in cycle_specs:
            self.create_cycle(cycle_id, scanner)

        self.downgrade_to_legacy_schema()
        with sqlite3.connect(self.database) as connection:
            connection.executemany(
                "UPDATE helm_cycles SET actual_cost_gp=? WHERE cycle_id=?",
                [
                    ("20", "craft-valid"),
                    ("21", "craft-mismatch"),
                    ("15", "craft-no-tranches"),
                    (None, "craft-null-cost"),
                    ("0", "craft-zero-valid"),
                    ("0", "craft-zero-unproven"),
                    ("not-a-number", "craft-invalid-cost"),
                    ("4", "craft-invalid-tranche"),
                    ("100", "flipper-legacy"),
                ],
            )
            connection.execute(
                "UPDATE helm_cycles SET filled_quantity=2 WHERE cycle_id='flipper-legacy'"
            )
            connection.executemany(
                """INSERT INTO helm_buy_tranches
                   (cycle_id,ingredient_item_id,quantity,total_cost_gp,bought_at)
                   VALUES (?,900,1,?,'2026-12-01T10:00:00Z')""",
                [
                    ("craft-valid", "12.5"),
                    ("craft-valid", "7.5"),
                    ("craft-mismatch", "20"),
                    ("craft-null-cost", "0"),
                    ("craft-zero-valid", "0"),
                    ("craft-invalid-cost", "5"),
                    ("craft-invalid-tranche", "not-a-number"),
                    ("craft-invalid-tranche", "4"),
                ],
            )

        init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            sources = dict(
                connection.execute(
                    "SELECT cycle_id,cost_source FROM helm_cycles"
                ).fetchall()
            )
            costs = dict(
                connection.execute(
                    "SELECT cycle_id,actual_cost_gp FROM helm_cycles"
                ).fetchall()
            )

        self.assertEqual(sources["craft-valid"], "CRAFTING_BUY_TRANCHES")
        self.assertEqual(sources["craft-zero-valid"], "CRAFTING_BUY_TRANCHES")
        for cycle_id in (
            "craft-mismatch",
            "craft-no-tranches",
            "craft-null-cost",
            "craft-zero-unproven",
            "craft-invalid-cost",
            "craft-invalid-tranche",
            "flipper-legacy",
        ):
            self.assertEqual(sources[cycle_id], "UNKNOWN", cycle_id)
        self.assertIsNone(costs["craft-null-cost"])
        self.assertEqual(costs["craft-zero-valid"], "0")
        self.assertEqual(costs["craft-zero-unproven"], "0")
        self.assertEqual(costs["flipper-legacy"], "100")

    def test_backfill_is_idempotent_and_preserves_existing_source(self) -> None:
        self.create_cycle("craft-once", "crafting")
        self.downgrade_to_legacy_schema()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp='10' WHERE cycle_id='craft-once'"
            )
            connection.execute(
                """INSERT INTO helm_buy_tranches
                   (cycle_id,ingredient_item_id,quantity,total_cost_gp,bought_at)
                   VALUES ('craft-once',900,1,'10','2026-12-01T10:00:00Z')"""
            )

        init_helm_ledger(self.database)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET cost_source='CRAFTING_BUY_TRANCHES' WHERE cycle_id='craft-once'"
            )
        init_helm_ledger(self.database)
        init_helm_ledger(self.database)

        self.assertEqual(
            get_helm_cycle("craft-once", db_path=self.database)["cost_source"],
            "CRAFTING_BUY_TRANCHES",
        )
        with sqlite3.connect(self.database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
        self.assertEqual(version, 6)

    def test_unknown_cost_source_is_rejected_by_schema_constraint(self) -> None:
        self.create_cycle("constraint-cycle", "flipper")
        with (
            self.assertRaises(sqlite3.IntegrityError),
            sqlite3.connect(self.database) as connection,
        ):
            connection.execute(
                """UPDATE helm_cycles SET cost_source='UNDECLARED'
                   WHERE cycle_id='constraint-cycle'"""
            )

    def test_future_helm_schema_version_is_rejected_without_downgrade(self) -> None:
        init_helm_ledger(self.database)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_schema_versions SET version=99
                   WHERE schema_name='helm_ledger'"""
            )

        with self.assertRaisesRegex(RuntimeError, "newer than this application supports"):
            init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            column_names = {
                row[1] for row in connection.execute("PRAGMA table_info(helm_cycles)")
            }
        self.assertEqual(version, 99)
        self.assertIn("cost_source", column_names)

    def test_migration_preserves_foreign_key_and_database_integrity(self) -> None:
        self.create_cycle("craft-integrity", "crafting")
        self.downgrade_to_legacy_schema()
        init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()

        self.assertEqual(integrity, "ok")
        self.assertEqual(foreign_key_errors, [])


    def test_current_ledger_init_uses_preflight_without_writer_lock(self) -> None:
        init_helm_ledger(self.database)
        statements: list[str] = []
        original_connection = journal_module._connection

        @contextlib.contextmanager
        def tracking_connection(db_path: str | Path):
            with original_connection(db_path) as connection:
                class ConnectionProxy:
                    def execute(self, statement: str, parameters: tuple[object, ...] = ()):
                        statements.append(statement)
                        return connection.execute(statement, parameters)

                yield ConnectionProxy()

        with mock.patch.object(journal_module, "_connection", tracking_connection):
            init_helm_ledger(self.database)

        self.assertFalse(
            any(statement.strip().upper() == "BEGIN IMMEDIATE" for statement in statements),
            statements,
        )

    def test_migration_rolls_back_schema_and_metadata_on_backfill_failure(self) -> None:
        self.create_cycle("rollback-cycle", "crafting")
        self.downgrade_to_legacy_schema()

        with (
            mock.patch.object(
                journal_module,
                "_backfill_helm_crafting_cost_sources",
                side_effect=RuntimeError("forced backfill failure"),
            ),
            self.assertRaisesRegex(RuntimeError, "forced backfill failure"),
        ):
            init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(helm_cycles)")
            }
            metadata_table = connection.execute(
                """SELECT 1 FROM sqlite_master
                   WHERE type='table' AND name='helm_schema_versions'"""
            ).fetchone()
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()

        self.assertNotIn("cost_source", columns)
        self.assertIsNone(metadata_table)
        self.assertEqual(integrity, "ok")
        self.assertEqual(foreign_key_errors, [])

    def test_invalid_helm_schema_version_metadata_is_rejected_without_changes(self) -> None:
        init_helm_ledger(self.database)
        invalid_versions = (
            ("text", "abc", "text"),
            ("null", None, "null"),
            ("real_below_current", 1.7, "real"),
            ("real_current", 2.7, "real"),
        )

        for case_name, invalid_value, storage_class in invalid_versions:
            with self.subTest(case=case_name):
                with sqlite3.connect(self.database) as connection:
                    connection.execute("DROP TABLE helm_schema_versions")
                    connection.execute(
                        """CREATE TABLE helm_schema_versions (
                               schema_name TEXT PRIMARY KEY,
                               version
                           )"""
                    )
                    connection.execute(
                        """INSERT INTO helm_schema_versions (schema_name, version)
                           VALUES ('helm_ledger', ?)""",
                        (invalid_value,),
                    )

                with self.assertRaisesRegex(RuntimeError, "version is invalid"):
                    init_helm_ledger(self.database)

                with sqlite3.connect(self.database) as connection:
                    stored_version = connection.execute(
                        """SELECT version, typeof(version)
                           FROM helm_schema_versions
                           WHERE schema_name='helm_ledger'"""
                    ).fetchone()
                    columns = {
                        row[1]
                        for row in connection.execute("PRAGMA table_info(helm_cycles)")
                    }
                    integrity = connection.execute(
                        "PRAGMA integrity_check"
                    ).fetchone()[0]

                self.assertEqual(stored_version[0], invalid_value)
                self.assertEqual(stored_version[1], storage_class)
                self.assertIn("cost_source", columns)
                self.assertEqual(integrity, "ok")

    def test_concurrent_legacy_initialization_is_serialized(self) -> None:
        self.create_cycle("parallel-init", "crafting")
        self.downgrade_to_legacy_schema()
        barrier = threading.Barrier(2)

        def initialize_ledger() -> Path:
            barrier.wait(timeout=10)
            return init_helm_ledger(self.database)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(initialize_ledger),
                executor.submit(initialize_ledger),
            ]
            results = [future.result(timeout=40) for future in futures]

        self.assertEqual(results, [self.database, self.database])
        with sqlite3.connect(self.database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(helm_cycles)")
            }
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()

        self.assertEqual(version, 6)
        self.assertIn("cost_source", columns)
        self.assertEqual(integrity, "ok")
        self.assertEqual(foreign_key_errors, [])


    def test_v4_migration_separates_historical_event_time_from_record_time(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="craft-migration-v4",
            account_id="main",
            opportunity_id="crafting:migration-v4",
            scanner="crafting",
            item_id=901,
            item_name="Crafted product",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            ingredients=[
                {
                    "item_id": 900,
                    "item_name": "Ingredient",
                    "required_qty": 4,
                    "qty_per_craft": "2",
                    "est_unit_buy_price_gp": "25",
                }
            ],
        )
        create_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-migration-v4",
            account_id="main",
            opportunity_id="flipper:migration-v4",
            scanner="flipper",
            item_id=902,
            item_name="Flipper migration item",
            quantity=2,
            predicted_cost_gp="20",
            predicted_profit_gp="10",
            sell_tax_percentage="0",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TABLE helm_flipper_buy_fills")
            connection.execute(
                """CREATE TABLE helm_flipper_buy_fills (
                    fill_id TEXT PRIMARY KEY NOT NULL,
                    cycle_id TEXT NOT NULL REFERENCES helm_cycles(cycle_id) ON DELETE RESTRICT,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    total_cost_gp TEXT NOT NULL,
                    occurred_at TEXT,
                    recorded_at TEXT NOT NULL,
                    event_source TEXT NOT NULL,
                    reason TEXT,
                    idempotency_key TEXT NOT NULL,
                    UNIQUE(cycle_id,event_source,idempotency_key)
                )"""
            )
            connection.execute(
                """INSERT INTO helm_flipper_buy_fills (
                    fill_id,cycle_id,quantity,total_cost_gp,occurred_at,
                    recorded_at,event_source,reason,idempotency_key
                ) VALUES (
                    'legacy-fill','flipper-migration-v4',1,'10',
                    '2026-12-01T10:30:00Z','2026-12-01T10:31:00Z',
                    'OBSERVED_FILL',NULL,'legacy-fill-key'
                )"""
            )
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=1,actual_cost_gp='10',cost_source='FLIPPER_BUY_FILLS'
                   WHERE cycle_id='flipper-migration-v4'"""
            )
            connection.execute("DROP TABLE helm_buy_tranches")
            connection.execute(
                """CREATE TABLE helm_buy_tranches (
                    tranche_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL
                        REFERENCES helm_cycles(cycle_id) ON DELETE CASCADE,
                    ingredient_item_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    total_cost_gp TEXT NOT NULL,
                    bought_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """INSERT INTO helm_buy_tranches
                   (cycle_id,ingredient_item_id,quantity,total_cost_gp,bought_at)
                   VALUES ('craft-migration-v4',900,2,'37.50','2026-12-01T10:00:00Z')"""
            )
            connection.execute(
                """UPDATE helm_schema_versions SET version=3
                   WHERE schema_name='helm_ledger'"""
            )
        init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            tranche = connection.execute(
                """SELECT tranche_id,quantity,total_cost_gp,bought_at,recorded_at,
                          provenance,reason,evidence,idempotency_key
                   FROM helm_buy_tranches WHERE cycle_id='craft-migration-v4'"""
            ).fetchone()
            event = connection.execute(
                """SELECT fill_id,quantity,total_cost_gp,occurred_at,recorded_at,
                          event_source,reason,evidence,idempotency_key
                   FROM helm_flipper_buy_fills WHERE cycle_id='flipper-migration-v4'"""
            ).fetchone()
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()

        self.assertEqual(version, 6)
        self.assertEqual(tranche[0], 1)
        self.assertEqual(tranche[1], 2)
        self.assertEqual(tranche[2], "37.50")
        self.assertIsNone(tranche[3])
        self.assertEqual(tranche[4], "2026-12-01T10:00:00Z")
        self.assertEqual(tranche[5], "OBSERVED_BUY")
        self.assertIsNone(tranche[6])
        self.assertIsNone(tranche[7])
        self.assertIsNone(tranche[8])
        self.assertEqual(integrity, "ok")
        self.assertEqual(foreign_key_errors, [])
        self.assertEqual(event[0], "legacy-fill")
        self.assertEqual(event[1], 1)
        self.assertEqual(event[2], "10")
        self.assertEqual(event[3], "2026-12-01T10:30:00Z")
        self.assertEqual(event[4], "2026-12-01T10:31:00Z")
        self.assertEqual(event[5], "OBSERVED_FILL")
        self.assertIsNone(event[6])
        self.assertIsNone(event[7])
        self.assertEqual(event[8], "legacy-fill-key")
        with sqlite3.connect(self.database) as connection, self.assertRaisesRegex(
            sqlite3.IntegrityError, "requires evidence"
        ):
            connection.execute(
                    """INSERT INTO helm_flipper_buy_fills (
                        fill_id,cycle_id,quantity,total_cost_gp,occurred_at,recorded_at,
                        event_source,reason,evidence,idempotency_key
                    ) VALUES (
                        'missing-evidence','flipper-migration-v4',1,'1',NULL,
                        '2026-12-04T20:00:00Z','LEGACY_RECONCILIATION',
                        'reconstructed',NULL,'missing-evidence'
                    )"""
                )



    def test_cost_adjustment_ledger_migrates_from_v4_and_is_append_only(self) -> None:
        self.create_cycle("adjustment-cycle", "flipper")
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TRIGGER trg_helm_cost_adjustments_no_update")
            connection.execute("DROP TRIGGER trg_helm_cost_adjustments_no_delete")
            connection.execute("DROP TABLE helm_cost_adjustments")
            connection.execute(
                """UPDATE helm_schema_versions SET version=4
                   WHERE schema_name='helm_ledger'"""
            )

        init_helm_ledger(self.database)
        init_helm_ledger(self.database)

        with journal_module._connection(self.database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            columns = {
                str(row["name"])
                for row in connection.execute(
                    "PRAGMA table_info(helm_cost_adjustments)"
                ).fetchall()
            }
            foreign_keys = connection.execute(
                "PRAGMA foreign_key_list(helm_cost_adjustments)"
            ).fetchall()
            connection.execute(
                """INSERT INTO helm_cost_adjustments (
                    adjustment_id,cycle_id,created_at_utc,old_actual_cost_gp,
                    new_actual_cost_gp,cost_delta_gp,old_cogs_gp,new_cogs_gp,
                    reason,source,operation_type,operation_id,expected_state
                ) VALUES (
                    'adjustment-1','adjustment-cycle','2026-12-05T12:00:00Z',
                    '100','120','20','50','60','invoice correction','OPERATOR',
                    'CYCLE_ADJUSTMENT','operation-1','{}'
                )"""
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                connection.execute(
                    """UPDATE helm_cost_adjustments SET reason='rewritten'
                       WHERE adjustment_id='adjustment-1'"""
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                connection.execute(
                    "DELETE FROM helm_cost_adjustments WHERE adjustment_id='adjustment-1'"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """INSERT INTO helm_cost_adjustments (
                        adjustment_id,cycle_id,created_at_utc,old_actual_cost_gp,
                        new_actual_cost_gp,cost_delta_gp,old_cogs_gp,new_cogs_gp,
                        reason,source,operation_type,operation_id,expected_state
                    ) VALUES (
                        'adjustment-2','adjustment-cycle','2026-12-05T12:01:00Z',
                        '120','130','10','60','65','retry collision','OPERATOR',
                        'CYCLE_ADJUSTMENT','operation-1','{}'
                    )"""
                )
            count = connection.execute(
                "SELECT COUNT(*) FROM helm_cost_adjustments"
            ).fetchone()[0]
            ledger_ready = journal_module._helm_cost_adjustments_ready(connection)

        self.assertEqual(version, 6)
        self.assertTrue(
            {
                "adjustment_id",
                "cycle_id",
                "created_at_utc",
                "old_actual_cost_gp",
                "new_actual_cost_gp",
                "cost_delta_gp",
                "old_cogs_gp",
                "new_cogs_gp",
                "reason",
                "source",
                "operation_type",
                "operation_id",
                "expected_state",
            }.issubset(columns)
        )
        self.assertTrue(
            any(
                row["table"] == "helm_cycles"
                and row["from"] == "cycle_id"
                and row["on_delete"] == "RESTRICT"
                for row in foreign_keys
            )
        )
        self.assertEqual(count, 1)
        self.assertTrue(ledger_ready)


if __name__ == "__main__":
    unittest.main()
