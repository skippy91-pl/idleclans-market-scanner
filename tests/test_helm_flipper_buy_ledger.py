"""Regression tests for the Flipper BUY event ledger and atomic aggregates."""

from __future__ import annotations

import concurrent.futures
import sqlite3
import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from idleclans_market_flipper import journal as journal_module
from idleclans_market_flipper.journal import (
    CycleConflictError,
    add_helm_cycle_partial_fill,
    add_helm_flipper_manual_buy,
    close_helm_cycle,
    create_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
    init_journal,
    reconcile_helm_cycle_buy,
)


class HelmFlipperBuyLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "helm.sqlite"
        init_journal(self.database)
        init_helm_ledger(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_cycle(
        self,
        cycle_id: str = "flipper-cycle",
        *,
        scanner: str = "flipper",
        quantity: int = 10,
        ingredients: list[dict[str, object]] | None = None,
        started_at: str = "2026-12-01T10:00:00Z",
    ) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            account_id="main",
            opportunity_id=f"{scanner}:{cycle_id}",
            scanner=scanner,
            item_id=900,
            item_name="Ledger test item",
            quantity=quantity,
            predicted_cost_gp="1000",
            predicted_profit_gp="100",
            sell_tax_percentage="5",
            started_at=started_at,
            ingredients=ingredients,
        )

    def rows(self, cycle_id: str = "flipper-cycle") -> list[sqlite3.Row]:
        with journal_module._connection(self.database) as connection:
            return connection.execute(
                """SELECT * FROM helm_flipper_buy_fills
                   WHERE cycle_id=? ORDER BY recorded_at,fill_id""",
                (cycle_id,),
            ).fetchall()

    def downgrade_to_legacy_schema(self) -> None:
        """Recreate the pre-provenance schema shape for migration rollback tests."""
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_flipper_only")
            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_no_update")
            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_no_delete")
            connection.execute("DROP TABLE helm_flipper_buy_fills")
            connection.execute("ALTER TABLE helm_cycles DROP COLUMN cost_source")
            connection.execute("DROP TABLE helm_schema_versions")

    def test_empty_database_migrates_to_schema_v7_without_changing_user_version(self) -> None:
        with sqlite3.connect(self.database) as connection:
            user_version = connection.execute("PRAGMA user_version").fetchone()[0]
            ledger_version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            columns = {
                row[1] for row in connection.execute(
                    "PRAGMA table_info(helm_flipper_buy_fills)"
                )
            }
            foreign_keys = connection.execute(
                "PRAGMA foreign_key_list(helm_flipper_buy_fills)"
            ).fetchall()
            reopen_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='helm_cycle_reopen_events'"
            ).fetchone()

        self.assertEqual(user_version, 1)
        self.assertEqual(ledger_version, 7)
        self.assertIsNotNone(reopen_table)
        self.assertTrue(
            {
                "fill_id",
                "cycle_id",
                "quantity",
                "total_cost_gp",
                "occurred_at",
                "recorded_at",
                "event_source",
                "reason",
                "evidence",
                "idempotency_key",
            }.issubset(columns)
        )
        self.assertTrue(any(row[2] == "helm_cycles" for row in foreign_keys))

    def test_migration_preserves_legacy_flipper_aggregates_as_unknown(self) -> None:
        self.create_cycle("legacy-cycle")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=4,actual_cost_gp='40.00'
                   WHERE cycle_id='legacy-cycle'"""
            )
            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_flipper_only")
            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_no_update")
            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_no_delete")
            connection.execute("DROP TABLE helm_flipper_buy_fills")
            connection.execute(
                """UPDATE helm_schema_versions SET version=2
                   WHERE schema_name='helm_ledger'"""
            )
        init_helm_ledger(self.database)

        cycle = get_helm_cycle("legacy-cycle", db_path=self.database)
        self.assertEqual(cycle["filled_quantity"], 4)
        self.assertEqual(cycle["actual_cost_gp"], "40.00")
        self.assertEqual(cycle["cost_source"], "UNKNOWN")
        self.assertEqual(self.rows("legacy-cycle"), [])

        with self.assertRaisesRegex(CycleConflictError, "reconcile"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="legacy-cycle",
                quantity=1,
                total_cost_gp="10",
                idempotency_key="new-fill",
            )
        unchanged = get_helm_cycle("legacy-cycle", db_path=self.database)
        self.assertEqual(unchanged["filled_quantity"], 4)
        self.assertEqual(unchanged["actual_cost_gp"], "40.00")

    def test_legacy_zero_and_null_costs_remain_unknown_without_fill_rows(self) -> None:
        self.create_cycle("legacy-zero")
        self.create_cycle("legacy-null")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=1,actual_cost_gp='0'
                   WHERE cycle_id='legacy-zero'"""
            )
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=1,actual_cost_gp=NULL
                   WHERE cycle_id='legacy-null'"""
            )
        self.downgrade_to_legacy_schema()
        init_helm_ledger(self.database)

        zero_cycle = get_helm_cycle("legacy-zero", db_path=self.database)
        null_cycle = get_helm_cycle("legacy-null", db_path=self.database)
        self.assertEqual(zero_cycle["filled_quantity"], 1)
        self.assertEqual(zero_cycle["actual_cost_gp"], "0")
        self.assertEqual(zero_cycle["cost_source"], "UNKNOWN")
        self.assertEqual(null_cycle["filled_quantity"], 1)
        self.assertIsNone(null_cycle["actual_cost_gp"])
        self.assertEqual(null_cycle["cost_source"], "UNKNOWN")
        self.assertEqual(self.rows("legacy-zero"), [])
        self.assertEqual(self.rows("legacy-null"), [])

    def test_migration_is_idempotent_and_keeps_foreign_key_integrity(self) -> None:
        init_helm_ledger(self.database)
        init_helm_ledger(self.database)
        init_helm_ledger(self.database)
        with sqlite3.connect(self.database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual(version, 6)
        self.assertEqual(integrity, "ok")
        self.assertEqual(foreign_key_errors, [])

    def test_one_fill_creates_one_event_and_updates_exact_aggregates(self) -> None:
        self.create_cycle()
        cycle = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=2,
            total_cost_gp="12.340",
            occurred_at="2026-12-01T11:00:00+01:00",
            idempotency_key="observed-001",
        )

        fills = self.rows()
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]["event_source"], "OBSERVED_FILL")
        self.assertEqual(fills[0]["idempotency_key"], "observed-001")
        self.assertEqual(fills[0]["occurred_at"], "2026-12-01T10:00:00Z")
        self.assertTrue(fills[0]["recorded_at"].endswith("Z"))
        self.assertEqual(cycle["filled_quantity"], 2)
        self.assertEqual(Decimal(cycle["actual_cost_gp"]), Decimal("12.340"))
        self.assertEqual(cycle["cost_source"], "FLIPPER_BUY_FILLS")

    def test_multiple_fills_sum_quantity_and_decimal_cost_without_float(self) -> None:
        self.create_cycle()
        for quantity, cost, key in (
            (2, "0.10", "fill-1"),
            (3, "0.20", "fill-2"),
            (1, "123456789012345.6789", "fill-3"),
        ):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=quantity,
                total_cost_gp=cost,
                idempotency_key=key,
            )

        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        ledger_quantity = sum(int(fill["quantity"]) for fill in self.rows())
        ledger_cost = sum(
            (Decimal(fill["total_cost_gp"]) for fill in self.rows()),
            Decimal("0"),
        )
        self.assertEqual(ledger_quantity, 6)
        self.assertEqual(cycle["filled_quantity"], ledger_quantity)
        self.assertEqual(Decimal(cycle["actual_cost_gp"]), ledger_cost)
        self.assertEqual(ledger_cost, Decimal("123456789012345.9789"))

    def test_zero_cost_is_a_known_fill_not_missing_data(self) -> None:
        self.create_cycle()
        cycle = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=1,
            total_cost_gp="0.00",
            idempotency_key="zero-cost",
        )
        self.assertEqual(cycle["actual_cost_gp"], "0.00")
        self.assertEqual(cycle["filled_quantity"], 1)
        self.assertEqual(cycle["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertEqual(Decimal(self.rows()[0]["total_cost_gp"]), Decimal("0"))

    def test_repeated_idempotency_key_with_same_payload_is_a_safe_retry(self) -> None:
        self.create_cycle()
        payload = {
            "db_path": self.database,
            "cycle_id": "flipper-cycle",
            "quantity": 2,
            "total_cost_gp": "12.50",
            "idempotency_key": "retry-me",
        }
        first = add_helm_cycle_partial_fill(**payload)
        second = add_helm_cycle_partial_fill(**payload)

        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(first["filled_quantity"], second["filled_quantity"])
        self.assertEqual(first["actual_cost_gp"], second["actual_cost_gp"])

    def test_same_idempotency_key_with_different_payload_is_a_conflict(self) -> None:
        self.create_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=2,
            total_cost_gp="12.50",
            idempotency_key="conflict-key",
        )
        with self.assertRaises(CycleConflictError):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=3,
                total_cost_gp="12.50",
                idempotency_key="conflict-key",
            )
        self.assertEqual(len(self.rows()), 1)
        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        self.assertEqual(cycle["filled_quantity"], 2)
        self.assertEqual(cycle["actual_cost_gp"], "12.50")

    def test_retry_after_phase_change_does_not_duplicate_a_committed_fill(self) -> None:
        self.create_cycle()
        payload = {
            "db_path": self.database,
            "cycle_id": "flipper-cycle",
            "quantity": 2,
            "total_cost_gp": "12.50",
            "idempotency_key": "late-retry",
        }
        add_helm_cycle_partial_fill(**payload)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET phase='SELL' WHERE cycle_id='flipper-cycle'"
            )

        add_helm_cycle_partial_fill(**payload)
        self.assertEqual(len(self.rows()), 1)

    def test_failure_after_event_insert_rolls_back_the_event_and_aggregate(self) -> None:
        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER reject_buy_aggregate_update
                   BEFORE UPDATE OF filled_quantity ON helm_cycles
                   WHEN OLD.cycle_id='flipper-cycle'
                   BEGIN SELECT RAISE(ABORT, 'injected aggregate failure'); END"""
            )

        with self.assertRaisesRegex(sqlite3.IntegrityError, "injected aggregate failure"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="10",
                idempotency_key="rollback-event",
            )

        self.assertEqual(self.rows(), [])
        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        self.assertEqual(cycle["filled_quantity"], 0)
        self.assertIsNone(cycle["actual_cost_gp"])
        self.assertEqual(cycle["cost_source"], "UNKNOWN")

    def test_cas_conflict_rolls_back_inserted_event(self) -> None:
        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER ignore_buy_aggregate_update
                   BEFORE UPDATE OF filled_quantity ON helm_cycles
                   WHEN OLD.cycle_id='flipper-cycle'
                   BEGIN SELECT RAISE(IGNORE); END"""
            )

        with self.assertRaisesRegex(CycleConflictError, "changed"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="10",
                idempotency_key="cas-conflict",
            )

        self.assertEqual(self.rows(), [])
        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        self.assertEqual(cycle["filled_quantity"], 0)
        self.assertIsNone(cycle["actual_cost_gp"])

    def test_aggregate_mismatch_is_detected_before_another_fill_is_recorded(self) -> None:
        self.create_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=1,
            total_cost_gp="10",
            idempotency_key="first-fill",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET actual_cost_gp='11'
                   WHERE cycle_id='flipper-cycle'"""
            )

        with self.assertRaisesRegex(RuntimeError, "does not match"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="10",
                idempotency_key="second-fill",
            )
        self.assertEqual(len(self.rows()), 1)

    def test_manual_and_observed_events_derive_mixed_provenance(self) -> None:
        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """INSERT INTO helm_flipper_buy_fills (
                    fill_id,cycle_id,quantity,total_cost_gp,occurred_at,recorded_at,
                    event_source,reason,idempotency_key
                ) VALUES (
                    'manual-1','flipper-cycle',1,'5',
                    '2026-12-01T10:30:00Z','2026-12-01T10:31:00Z',
                    'MANUAL_ENTRY','Operator receipt','manual-key'
                )"""
            )
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=1,actual_cost_gp='5',cost_source='MANUAL_BUY'
                   WHERE cycle_id='flipper-cycle'"""
            )

        cycle = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=2,
            total_cost_gp="7",
            idempotency_key="observed-after-manual",
        )
        self.assertEqual(cycle["filled_quantity"], 3)
        self.assertEqual(Decimal(cycle["actual_cost_gp"]), Decimal("12"))
        self.assertEqual(cycle["cost_source"], "MIXED")
        self.assertEqual(len(self.rows()), 2)

    def test_ledger_enforces_flipper_foreign_key_and_append_only_rows(self) -> None:
        self.create_cycle()
        connection = journal_module._connect(self.database)
        try:
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            connection.execute("BEGIN")
            connection.execute(
                "DROP TRIGGER trg_helm_flipper_buy_fills_flipper_only"
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                connection.execute(
                    """INSERT INTO helm_flipper_buy_fills (
                        fill_id,cycle_id,quantity,total_cost_gp,occurred_at,recorded_at,
                        event_source,reason,idempotency_key
                    ) VALUES ('orphan','missing-cycle',1,'1',
                        '2026-12-01T11:00:00Z','2026-12-01T11:01:00Z',
                        'OBSERVED_FILL',NULL,'orphan')"""
                )
            connection.rollback()
        finally:
            connection.close()

        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=1,
            total_cost_gp="1",
            idempotency_key="immutable",
        )
        with journal_module._connection(self.database) as connection:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                connection.execute(
                    """UPDATE helm_flipper_buy_fills SET total_cost_gp='2'
                       WHERE idempotency_key='immutable'"""
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                connection.execute(
                    "DELETE FROM helm_flipper_buy_fills WHERE idempotency_key='immutable'"
                )

    def test_database_rejects_manual_event_without_reason(self) -> None:
        self.create_cycle()
        with (
            journal_module._connection(self.database) as connection,
            self.assertRaises(sqlite3.IntegrityError),
        ):
            connection.execute(
                """INSERT INTO helm_flipper_buy_fills (
                    fill_id,cycle_id,quantity,total_cost_gp,occurred_at,recorded_at,
                    event_source,reason,idempotency_key
                ) VALUES ('manual-no-reason','flipper-cycle',1,'1',
                    '2026-12-01T11:00:00Z','2026-12-01T11:01:00Z',
                    'MANUAL_ENTRY',NULL,'manual-no-reason')"""
            )

    def test_crafting_rejects_zero_cost_partial_buy(self) -> None:
        self.create_cycle(
            "crafting-zero-cost",
            scanner="crafting",
            quantity=4,
            ingredients=[
                {
                    "item_id": 900,
                    "item_name": "Ingredient",
                    "required_qty": 4,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "10",
                }
            ],
        )

        with self.assertRaisesRegex(ValueError, "greater than zero"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="crafting-zero-cost",
                quantity=1,
                total_cost_gp="0",
                ingredient_item_id=900,
            )

        with journal_module._connection(self.database) as connection:
            tranche_count = connection.execute(
                "SELECT COUNT(*) FROM helm_buy_tranches WHERE cycle_id='crafting-zero-cost'"
            ).fetchone()[0]
        cycle = get_helm_cycle("crafting-zero-cost", db_path=self.database)
        self.assertEqual(tranche_count, 0)
        self.assertEqual(cycle["filled_quantity"], 0)
        self.assertIsNone(cycle["actual_cost_gp"])
        self.assertEqual(cycle["cost_source"], "UNKNOWN")

    def test_concurrent_buy_requests_cannot_overfill_or_diverge_ledger(self) -> None:
        self.create_cycle(quantity=3)
        start_gate = threading.Barrier(2)

        def submit_buy(idempotency_key: str, cost: str) -> dict[str, object]:
            start_gate.wait(timeout=10)
            return add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=2,
                total_cost_gp=cost,
                idempotency_key=idempotency_key,
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = (
                executor.submit(submit_buy, "concurrent-buy-a", "10"),
                executor.submit(submit_buy, "concurrent-buy-b", "20"),
            )
            results: list[dict[str, object]] = []
            errors: list[ValueError] = []
            for future in futures:
                try:
                    results.append(future.result(timeout=40))
                except ValueError as exc:
                    errors.append(exc)

        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.assertRegex(str(errors[0]), "exceeds")
        fills = self.rows()
        self.assertEqual(len(fills), 1)
        self.assertEqual(sum(int(fill["quantity"]) for fill in fills), 2)

        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        ledger_cost = sum(
            (Decimal(fill["total_cost_gp"]) for fill in fills),
            Decimal("0"),
        )
        self.assertEqual(cycle["filled_quantity"], 2)
        self.assertEqual(Decimal(cycle["actual_cost_gp"]), ledger_cost)
        self.assertEqual(cycle["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertIn(Decimal(fills[0]["total_cost_gp"]), {Decimal("10"), Decimal("20")})

    def test_crafting_buys_remain_in_component_tranches(self) -> None:
        self.create_cycle(
            "crafting-cycle",
            scanner="crafting",
            quantity=4,
            ingredients=[
                {
                    "item_id": 900,
                    "item_name": "Ingredient",
                    "required_qty": 4,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "10",
                }
            ],
        )
        cycle = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-cycle",
            quantity=2,
            total_cost_gp="20",
            ingredient_item_id=900,
        )
        with journal_module._connection(self.database) as connection:
            tranche_count = connection.execute(
                "SELECT COUNT(*) FROM helm_buy_tranches WHERE cycle_id='crafting-cycle'"
            ).fetchone()[0]
            flipper_fill_count = connection.execute(
                """SELECT COUNT(*) FROM helm_flipper_buy_fills
                   WHERE cycle_id='crafting-cycle'"""
            ).fetchone()[0]
        self.assertEqual(tranche_count, 1)
        self.assertEqual(flipper_fill_count, 0)
        self.assertEqual(cycle["cost_source"], "CRAFTING_BUY_TRANCHES")

    def test_invalid_quantity_and_decimal_costs_are_rejected(self) -> None:
        self.create_cycle()
        for quantity in (0, -1, True, 1.5):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id="flipper-cycle",
                    quantity=quantity,  # type: ignore[arg-type]
                    total_cost_gp="1",
                )
        for cost in ("invalid", "NaN", "Infinity", "-0.01", "-1"):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id="flipper-cycle",
                    quantity=1,
                    total_cost_gp=cost,
                )
        self.assertEqual(self.rows(), [])

    def test_missing_inactive_and_sell_phase_cycles_cannot_receive_new_fills(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="missing",
                quantity=1,
                total_cost_gp="1",
            )

        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET status='SKIPPED' WHERE cycle_id='flipper-cycle'"
            )
        with self.assertRaisesRegex(ValueError, "ACTIVE"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="1",
            )

        self.create_cycle("sell-phase")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET phase='SELL' WHERE cycle_id='sell-phase'"
            )
        with self.assertRaisesRegex(ValueError, "BUY phase"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="sell-phase",
                quantity=1,
                total_cost_gp="1",
            )

    def test_quantity_limit_is_enforced_without_partial_insert(self) -> None:
        self.create_cycle(quantity=1)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=2,
                total_cost_gp="10",
                idempotency_key="over-limit",
            )
        self.assertEqual(self.rows(), [])

    def test_fill_chronology_rejects_before_cycle_and_future_timestamps(self) -> None:
        self.create_cycle(started_at="2026-12-01T10:00:00Z")
        for timestamp in (
            "2026-12-01T09:59:59Z",
            "2099-01-01T00:00:00Z",
        ):
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id="flipper-cycle",
                    quantity=1,
                    total_cost_gp="1",
                    occurred_at=timestamp,
                    idempotency_key=f"time-{timestamp}",
                )
        self.assertEqual(self.rows(), [])

    def test_concurrent_schema_initialization_is_serialized(self) -> None:
        database = self.database
        barrier = threading.Barrier(4)

        def initialize() -> Path:
            barrier.wait(timeout=10)
            return init_helm_ledger(database)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(initialize) for _ in range(4)]
            self.assertEqual(
                [future.result(timeout=40) for future in futures],
                [database] * 4,
            )

        with sqlite3.connect(database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        self.assertEqual(version, 6)
        self.assertEqual(integrity, "ok")


    def test_manual_buy_records_flipper_entry_and_exact_retry(self) -> None:
        self.create_cycle(quantity=4)
        arguments = {
            "db_path": self.database,
            "cycle_id": "flipper-cycle",
            "quantity": 2,
            "total_cost_gp": "0",
            "occurred_at": "2026-12-01T11:00:00+01:00",
            "reason": "Recovered receipt confirms an operator-entered BUY.",
            "idempotency_key": "manual-buy-001",
        }
        cycle = add_helm_flipper_manual_buy(**arguments)
        retried = add_helm_flipper_manual_buy(**arguments)
        fills = self.rows()

        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]["event_source"], "MANUAL_ENTRY")
        self.assertEqual(fills[0]["occurred_at"], "2026-12-01T10:00:00Z")
        self.assertTrue(fills[0]["recorded_at"].endswith("Z"))
        self.assertEqual(fills[0]["reason"], arguments["reason"])
        self.assertEqual(cycle["filled_quantity"], 2)
        self.assertEqual(retried["filled_quantity"], 2)
        self.assertEqual(cycle["actual_cost_gp"], "0")
        self.assertEqual(cycle["cost_source"], "MANUAL_BUY")

    def test_manual_buy_rejects_invalid_fields_wrong_scanner_and_overfill(self) -> None:
        self.create_cycle(quantity=2)
        invalid_requests = (
            {"quantity": 0, "total_cost_gp": "1", "occurred_at": "2026-12-01T11:00:00Z", "reason": "receipt", "idempotency_key": "bad-qty"},
            {"quantity": 1, "total_cost_gp": "-1", "occurred_at": "2026-12-01T11:00:00Z", "reason": "receipt", "idempotency_key": "bad-cost"},
            {"quantity": 1, "total_cost_gp": "1", "occurred_at": "2026-12-01T11:00:00", "reason": "receipt", "idempotency_key": "bad-time"},
            {"quantity": 1, "total_cost_gp": "1", "occurred_at": "2026-12-01T11:00:00Z", "reason": "  ", "idempotency_key": "bad-reason"},
            {"quantity": 1, "total_cost_gp": "1", "occurred_at": "2026-12-01T11:00:00Z", "reason": "receipt", "idempotency_key": None},
            {"quantity": 1, "total_cost_gp": "1", "occurred_at": "2026-11-30T09:00:00Z", "reason": "receipt", "idempotency_key": "before-start"},
            {"quantity": 1, "total_cost_gp": "1", "occurred_at": "2099-12-01T11:00:00Z", "reason": "receipt", "idempotency_key": "future-time"},
        )
        for request in invalid_requests:
            with self.subTest(request=request), self.assertRaises(ValueError):
                add_helm_flipper_manual_buy(
                    db_path=self.database,
                    cycle_id="flipper-cycle",
                    **request,  # type: ignore[arg-type]
                )
        with self.assertRaisesRegex(ValueError, "remaining cycle quantity"):
            add_helm_flipper_manual_buy(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=3,
                total_cost_gp="1",
                occurred_at="2026-12-01T11:00:00Z",
                reason="receipt",
                idempotency_key="overfill",
            )

        self.create_cycle(
            "crafting-manual",
            scanner="crafting",
            quantity=2,
            ingredients=[{
                "item_id": 900,
                "item_name": "Ingredient",
                "required_qty": 2,
                "qty_per_craft": "1",
                "est_unit_buy_price_gp": "1",
            }],
        )
        with self.assertRaisesRegex(ValueError, "only for Flipper"):
            add_helm_flipper_manual_buy(
                db_path=self.database,
                cycle_id="crafting-manual",
                quantity=1,
                total_cost_gp="1",
                occurred_at="2026-12-01T11:00:00Z",
                reason="receipt",
                idempotency_key="wrong-scanner",
            )
        self.assertEqual(self.rows(), [])

        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET phase='SELL' WHERE cycle_id='flipper-cycle'"
            )
        with self.assertRaisesRegex(ValueError, "during the BUY phase"):
            add_helm_flipper_manual_buy(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="1",
                occurred_at="2026-12-01T11:00:00Z",
                reason="receipt",
                idempotency_key="wrong-phase",
            )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET status='CLOSED_PARTIAL',phase='SELL' WHERE cycle_id='flipper-cycle'"
            )
        with self.assertRaisesRegex(ValueError, "ACTIVE cycles"):
            add_helm_flipper_manual_buy(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="1",
                occurred_at="2026-12-01T11:00:00Z",
                reason="receipt",
                idempotency_key="closed-cycle",
            )

    def test_manual_buy_payload_conflict_does_not_append_second_event(self) -> None:
        self.create_cycle()
        arguments = {
            "db_path": self.database,
            "cycle_id": "flipper-cycle",
            "quantity": 1,
            "total_cost_gp": "10",
            "occurred_at": "2026-12-01T11:00:00Z",
            "reason": "receipt A",
            "idempotency_key": "manual-conflict",
        }
        add_helm_flipper_manual_buy(**arguments)
        with self.assertRaisesRegex(CycleConflictError, "different BUY event data"):
            add_helm_flipper_manual_buy(**{**arguments, "reason": "receipt B"})
        self.assertEqual(len(self.rows()), 1)

    def test_manual_buy_rolls_back_event_when_aggregate_update_fails(self) -> None:
        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER force_manual_buy_failure
                   BEFORE UPDATE OF filled_quantity ON helm_cycles
                   WHEN OLD.cycle_id='flipper-cycle'
                   BEGIN SELECT RAISE(ABORT,'forced manual aggregate failure'); END"""
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "forced manual aggregate failure"):
            add_helm_flipper_manual_buy(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="10",
                occurred_at="2026-12-01T11:00:00Z",
                reason="receipt",
                idempotency_key="manual-rollback",
            )
        self.assertEqual(self.rows(), [])
        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        self.assertEqual(cycle["filled_quantity"], 0)
        self.assertIsNone(cycle["actual_cost_gp"])
        self.assertEqual(cycle["cost_source"], "UNKNOWN")

    def test_flipper_reconcile_partial_remains_unknown_then_finalizes_and_closes(self) -> None:
        self.create_cycle(quantity=5)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=3,actual_cost_gp='15',
                   cost_source='UNKNOWN' WHERE cycle_id='flipper-cycle'"""
            )
        common = {
            "db_path": self.database,
            "cycle_id": "flipper-cycle",
            "reason": "Reconstructed from archived operator receipts.",
            "evidence": "receipt bundle 2026-12-01, pages 2-3",
        }
        partial_args = {
            **common,
            "quantity": 2,
            "total_cost_gp": "5",
            "occurred_at": "2026-11-30T12:00:00Z",
            "idempotency_key": "reconcile-flipper-1",
            "complete": False,
        }
        partial = reconcile_helm_cycle_buy(**partial_args)
        self.assertEqual(partial["cost_source"], "UNKNOWN")
        self.assertEqual(partial["filled_quantity"], 3)
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                """SELECT quantity,total_cost_gp,occurred_at,recorded_at,event_source,
                          reason,evidence,idempotency_key
                   FROM helm_flipper_buy_fills WHERE cycle_id='flipper-cycle'"""
            ).fetchone()
        self.assertEqual(row["event_source"], "LEGACY_RECONCILIATION")
        self.assertEqual(row["occurred_at"], "2026-11-30T12:00:00Z")
        self.assertTrue(row["recorded_at"].endswith("Z"))
        self.assertEqual(row["evidence"], common["evidence"])

        with self.assertRaisesRegex(ValueError, "UNKNOWN or incomplete"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="flipper-cycle",
                actual_received_net_gp="30",
                actual_cost_gp="15",
                status="FULL",
                closed_at="2026-12-01T12:00:00Z",
            )

        second_partial_args = {
            **common,
            "quantity": 1,
            "total_cost_gp": "10",
            "idempotency_key": "reconcile-flipper-2",
            "complete": False,
        }
        second_partial = reconcile_helm_cycle_buy(**second_partial_args)
        self.assertEqual(second_partial["cost_source"], "UNKNOWN")
        self.assertEqual(len(self.rows()), 2)

        final = reconcile_helm_cycle_buy(**{**partial_args, "complete": True})
        self.assertEqual(final["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertEqual(final["actual_cost_gp"], "15")
        self.assertEqual(final["filled_quantity"], 3)
        retried = reconcile_helm_cycle_buy(**{**partial_args, "complete": True})
        self.assertEqual(retried["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertEqual(len(self.rows()), 2)
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-cycle",
            actual_received_net_gp="30",
            actual_cost_gp="15",
            status="FULL",
            closed_at="2026-12-01T12:00:00Z",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")

    def test_flipper_reconcile_promotes_known_zero_but_preserves_null_before_completion(self) -> None:
        self.create_cycle(quantity=2)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=2,actual_cost_gp=NULL,
                   cost_source='UNKNOWN' WHERE cycle_id='flipper-cycle'"""
            )
        cycle = reconcile_helm_cycle_buy(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=2,
            total_cost_gp="0",
            reason="Operator reconstructed a zero-cost acquisition.",
            evidence="archived trade log entry 17",
            idempotency_key="reconcile-zero",
            complete=True,
        )
        self.assertEqual(cycle["actual_cost_gp"], "0")
        self.assertEqual(cycle["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertEqual(cycle["filled_quantity"], 2)
        with journal_module._connection(self.database) as connection:
            event = connection.execute(
                """SELECT occurred_at,recorded_at
                   FROM helm_flipper_buy_fills WHERE cycle_id='flipper-cycle'"""
            ).fetchone()
        self.assertIsNone(event["occurred_at"])
        self.assertTrue(event["recorded_at"].endswith("Z"))

    def test_flipper_reconcile_conflict_and_incomplete_finalization_roll_back(self) -> None:
        self.create_cycle(quantity=3)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=2,actual_cost_gp='10',
                   cost_source='UNKNOWN' WHERE cycle_id='flipper-cycle'"""
            )
        with self.assertRaisesRegex(ValueError, "later than its UTC registration time"):
            reconcile_helm_cycle_buy(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="1",
                occurred_at="2099-12-01T10:00:00Z",
                reason="Historical event time future guard.",
                evidence="future-time test",
                idempotency_key="reconcile-future",
                complete=False,
            )
        self.assertEqual(self.rows(), [])
        base = {
            "db_path": self.database,
            "cycle_id": "flipper-cycle",
            "quantity": 1,
            "total_cost_gp": "4",
            "reason": "Partial history reconstruction.",
            "evidence": "archived report",
            "idempotency_key": "reconcile-idempotency",
            "complete": False,
        }
        reconcile_helm_cycle_buy(**base)
        with self.assertRaisesRegex(CycleConflictError, "different BUY event data"):
            reconcile_helm_cycle_buy(**{**base, "total_cost_gp": "5"})
        with self.assertRaisesRegex(ValueError, "event cost does not match"):
            reconcile_helm_cycle_buy(
                **{
                    **base,
                    "quantity": 1,
                    "total_cost_gp": "4",
                    "idempotency_key": "reconcile-incomplete",
                    "complete": True,
                }
            )
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(
            get_helm_cycle("flipper-cycle", db_path=self.database)["cost_source"],
            "UNKNOWN",
        )

    def test_closed_legacy_flipper_cycle_can_reconcile_without_rewriting_pnl(self) -> None:
        self.create_cycle(quantity=3)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET status='CLOSED_PARTIAL',phase='SELL',closed_at='2026-12-02T12:00:00Z',
                       filled_quantity=2,actual_cost_gp='10',cost_source='UNKNOWN',
                       actual_received_net_gp='20',sold_quantity=1,cogs_gp='5',
                       realized_profit_gp='15'
                   WHERE cycle_id='flipper-cycle'"""
            )
        result = reconcile_helm_cycle_buy(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=2,
            total_cost_gp="10",
            occurred_at="2026-11-30T09:00:00Z",
            reason="Closed-cycle history reconstructed from archived receipts.",
            evidence="receipt archive set 2026-11-30",
            idempotency_key="closed-reconcile-001",
            complete=True,
        )
        self.assertEqual(result["status"], "CLOSED_PARTIAL")
        self.assertEqual(result["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertEqual(result["actual_cost_gp"], "10")
        self.assertEqual(result["realized_profit_gp"], "15")
        self.assertEqual(result["cogs_gp"], "5")
        with journal_module._connection(self.database) as connection:
            event = connection.execute(
                """SELECT occurred_at,recorded_at,event_source
                   FROM helm_flipper_buy_fills WHERE cycle_id='flipper-cycle'"""
            ).fetchone()
        self.assertEqual(event["occurred_at"], "2026-11-30T09:00:00Z")
        self.assertTrue(event["recorded_at"].endswith("Z"))
        self.assertEqual(event["event_source"], "LEGACY_RECONCILIATION")

    def test_closed_legacy_cycle_without_cost_cannot_be_finalized_by_reconcile(self) -> None:
        self.create_cycle(quantity=1)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET status='CLOSED_FULL',phase='SELL',closed_at='2026-12-02T12:00:00Z',
                       filled_quantity=1,actual_cost_gp=NULL,cost_source='UNKNOWN',
                       actual_received_net_gp='20',sold_quantity=1
                   WHERE cycle_id='flipper-cycle'"""
            )
        with self.assertRaisesRegex(ValueError, "closed legacy cycle without a recorded actual cost"):
            reconcile_helm_cycle_buy(
                db_path=self.database,
                cycle_id="flipper-cycle",
                quantity=1,
                total_cost_gp="10",
                reason="Historical BUY reconstruction.",
                evidence="receipt archive set",
                idempotency_key="closed-unknown-cost",
                complete=True,
            )
        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        self.assertEqual(cycle["status"], "CLOSED_FULL")
        self.assertEqual(cycle["cost_source"], "UNKNOWN")
        self.assertIsNone(cycle["actual_cost_gp"])
        self.assertEqual(self.rows(), [])


    def test_concurrent_manual_buys_are_serialized_and_cannot_overfill(self) -> None:
        self.create_cycle(quantity=4)

        def record(key: str) -> dict[str, object] | str:
            try:
                return add_helm_flipper_manual_buy(
                    db_path=self.database,
                    cycle_id="flipper-cycle",
                    quantity=3,
                    total_cost_gp="12",
                    occurred_at="2026-12-01T11:00:00Z",
                    reason="Concurrent operator receipt.",
                    idempotency_key=key,
                )
            except ValueError as exc:
                return str(exc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(record, ["manual-concurrent-1", "manual-concurrent-2"]))
        successes = [result for result in outcomes if isinstance(result, dict)]
        failures = [result for result in outcomes if isinstance(result, str)]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(failures), 1)
        self.assertIn("remaining cycle quantity", failures[0])
        self.assertEqual(len(self.rows()), 1)
        cycle = get_helm_cycle("flipper-cycle", db_path=self.database)
        self.assertEqual(cycle["filled_quantity"], 3)
        self.assertEqual(cycle["actual_cost_gp"], "12")



    def test_flipper_aggregate_validation_rejects_corrupt_ledger_states(self) -> None:
        cases = (
            ("declared_without_events", "FLIPPER_BUY_FILLS", 0, None, "provenance declares", RuntimeError),
            ("legacy_quantity_without_events", "UNKNOWN", 1, None, "reconcile", CycleConflictError),
            ("legacy_cost_without_events", "UNKNOWN", 0, "1", "reconcile", CycleConflictError),
        )
        for cycle_id, source, quantity, cost, message, error_type in cases:
            with self.subTest(case=cycle_id):
                self.create_cycle(cycle_id)
                with sqlite3.connect(self.database) as connection:
                    connection.execute(
                        """UPDATE helm_cycles
                           SET cost_source=?,filled_quantity=?,actual_cost_gp=?
                           WHERE cycle_id=?""",
                        (source, quantity, cost, cycle_id),
                    )
                with journal_module._connection(self.database) as connection:
                    row = connection.execute(
                        "SELECT * FROM helm_cycles WHERE cycle_id=?",
                        (cycle_id,),
                    ).fetchone()
                    with self.assertRaisesRegex(error_type, message):
                        journal_module._validate_flipper_cycle_aggregates(
                            connection,
                            row,
                            cycle_id=cycle_id,
                        )

        populated_cases = (
            ("quantity_mismatch", "2", "10", "FLIPPER_BUY_FILLS", "quantity"),
            ("missing_cost", "1", None, "FLIPPER_BUY_FILLS", "cost"),
            ("invalid_decimal", "1", "not-a-decimal", "FLIPPER_BUY_FILLS", "Decimal"),
            ("wrong_provenance", "1", "10", "MANUAL_BUY", "provenance"),
        )
        for cycle_id, filled_quantity, cost, source, message in populated_cases:
            with self.subTest(case=cycle_id):
                self.create_cycle(cycle_id)
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    quantity=1,
                    total_cost_gp="10",
                    idempotency_key=f"{cycle_id}-fill",
                )
                with sqlite3.connect(self.database) as connection:
                    connection.execute(
                        """UPDATE helm_cycles
                           SET filled_quantity=?,actual_cost_gp=?,cost_source=?
                           WHERE cycle_id=?""",
                        (filled_quantity, cost, source, cycle_id),
                    )
                with journal_module._connection(self.database) as connection:
                    row = connection.execute(
                        "SELECT * FROM helm_cycles WHERE cycle_id=?",
                        (cycle_id,),
                    ).fetchone()
                    with self.assertRaisesRegex(RuntimeError, message):
                        journal_module._validate_flipper_cycle_aggregates(
                            connection,
                            row,
                            cycle_id=cycle_id,
                        )

    def test_v4_migration_rejects_unrecognized_legacy_tranche_schema(self) -> None:
        self.create_cycle("malformed-migration", scanner="crafting")
        self.downgrade_to_legacy_schema()
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TABLE helm_buy_tranches")
            connection.execute(
                """CREATE TABLE helm_buy_tranches (
                    tranche_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL,
                    ingredient_item_id INTEGER NOT NULL,
                    bought_at TEXT
                )"""
            )

        with self.assertRaisesRegex(RuntimeError, "schema is not recognized"):
            init_helm_ledger(self.database)

    def test_current_schema_version_without_cost_source_is_rejected(self) -> None:
        with journal_module._connection(self.database) as connection:
            connection.execute("ALTER TABLE helm_cycles DROP COLUMN cost_source")
            with self.assertRaisesRegex(RuntimeError, "version without cost_source"):
                journal_module._apply_helm_schema_migrations(
                    connection,
                    current_version=journal_module.HELM_SCHEMA_VERSION,
                )

    def test_migration_version_compare_and_swap_conflict_is_rejected(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_schema_versions SET version=3
                   WHERE schema_name='helm_ledger'"""
            )
            connection.execute(
                """CREATE TRIGGER ignore_helm_schema_version_update
                   BEFORE UPDATE OF version ON helm_schema_versions
                   WHEN NEW.schema_name='helm_ledger' AND NEW.version=7
                   BEGIN SELECT RAISE(IGNORE); END"""
            )

        with (
            journal_module._connection(self.database) as connection,
            self.assertRaisesRegex(RuntimeError, "version changed during migration"),
        ):
            journal_module._apply_helm_schema_migrations(
                connection,
                current_version=3,
            )

        with sqlite3.connect(self.database) as connection:
            version = connection.execute(
                """SELECT version FROM helm_schema_versions
                   WHERE schema_name='helm_ledger'"""
            ).fetchone()[0]
        self.assertEqual(version, 3)

    def test_ledger_integrity_validation_rejects_foreign_key_violations(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """INSERT INTO helm_buy_tranches (
                    cycle_id,ingredient_item_id,quantity,total_cost_gp,
                    bought_at,recorded_at,provenance
                ) VALUES ('missing-cycle',900,1,'10',NULL,
                    '2026-12-01T10:00:00Z','OBSERVED_BUY')"""
            )

        with (
            journal_module._connection(self.database) as connection,
            self.assertRaisesRegex(RuntimeError, "foreign-key violations"),
        ):
            journal_module._validate_helm_ledger_integrity(connection)

    def test_crafting_tranche_provenance_rejects_incomplete_records(self) -> None:
        invalid_tranches = (
            {
                "recorded_at": "",
                "provenance": "OBSERVED_BUY",
                "reason": None,
                "evidence": None,
            },
            {
                "recorded_at": "2026-12-01T10:00:00Z",
                "provenance": "UNRECOGNIZED",
                "reason": None,
                "evidence": None,
            },
            {
                "recorded_at": "2026-12-01T10:00:00Z",
                "provenance": "LEGACY_RECONCILIATION",
                "reason": "",
                "evidence": "receipt",
            },
            {
                "recorded_at": "2026-12-01T10:00:00Z",
                "provenance": "LEGACY_RECONCILIATION",
                "reason": "operator confirmation",
                "evidence": " ",
            },
        )
        for tranche in invalid_tranches:
            with self.subTest(tranche=tranche), self.assertRaisesRegex(
                ValueError,
                "provenance is incomplete",
            ):
                journal_module._validate_crafting_tranche_provenance([tranche])

    def test_flipper_close_rejects_missing_or_empty_confirmed_ledger(self) -> None:
        self.create_cycle("close-unknown")
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id='close-unknown'"
            ).fetchone()
            with self.assertRaisesRegex(ValueError, "UNKNOWN or incomplete"):
                journal_module._confirmed_flipper_close_cost(
                    connection,
                    row,
                    cycle_id="close-unknown",
                    supplied_cost=None,
                )

        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET cost_source='MANUAL_BUY'
                   WHERE cycle_id='close-unknown'"""
            )
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id='close-unknown'"
            ).fetchone()
            with self.assertRaisesRegex(ValueError, "actual BUY cost is missing"):
                journal_module._confirmed_flipper_close_cost(
                    connection,
                    row,
                    cycle_id="close-unknown",
                    supplied_cost=None,
                )

        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET actual_cost_gp='0'
                   WHERE cycle_id='close-unknown'"""
            )
        with (
            journal_module._connection(self.database) as connection,
            mock.patch.object(
                journal_module,
                "_validate_flipper_cycle_aggregates",
                return_value=(0, Decimal("0"), set()),
            ),
            self.assertRaisesRegex(ValueError, "without confirmed BUY ledger events"),
        ):
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id='close-unknown'"
            ).fetchone()
            journal_module._confirmed_flipper_close_cost(
                connection,
                row,
                cycle_id="close-unknown",
                supplied_cost=None,
            )

    def test_flipper_reconciliation_compare_and_swap_conflict_rolls_back_event(self) -> None:
        self.create_cycle("flipper-reconcile-cas")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=1,actual_cost_gp='10'
                   WHERE cycle_id='flipper-reconcile-cas'"""
            )
            connection.execute(
                """CREATE TRIGGER ignore_flipper_reconciliation_finalize
                   BEFORE UPDATE OF cost_source ON helm_cycles
                   WHEN OLD.cycle_id='flipper-reconcile-cas'
                   BEGIN SELECT RAISE(IGNORE); END"""
            )

        with self.assertRaisesRegex(CycleConflictError, "finalizing Flipper reconciliation"):
            reconcile_helm_cycle_buy(
                db_path=self.database,
                cycle_id="flipper-reconcile-cas",
                quantity=1,
                total_cost_gp="10",
                reason="Recovered operator ledger",
                evidence="Archived transaction record",
                idempotency_key="flipper-reconcile-cas",
                complete=True,
            )

        self.assertEqual(self.rows("flipper-reconcile-cas"), [])
        cycle = get_helm_cycle("flipper-reconcile-cas", db_path=self.database)
        self.assertEqual(cycle["cost_source"], "UNKNOWN")
        self.assertEqual(cycle["filled_quantity"], 1)

    def test_crafting_reconciliation_compare_and_swap_conflict_rolls_back_tranche(self) -> None:
        self.create_cycle(
            "crafting-reconcile-cas",
            scanner="crafting",
            quantity=1,
            ingredients=[
                {
                    "item_id": 900,
                    "item_name": "Ingredient",
                    "required_qty": 1,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "10",
                }
            ],
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles
                   SET filled_quantity=1,actual_cost_gp='10'
                   WHERE cycle_id='crafting-reconcile-cas'"""
            )
            connection.execute(
                """CREATE TRIGGER ignore_crafting_reconciliation_finalize
                   BEFORE UPDATE OF cost_source ON helm_cycles
                   WHEN OLD.cycle_id='crafting-reconcile-cas'
                   BEGIN SELECT RAISE(IGNORE); END"""
            )

        with self.assertRaisesRegex(CycleConflictError, "finalizing Crafting reconciliation"):
            reconcile_helm_cycle_buy(
                db_path=self.database,
                cycle_id="crafting-reconcile-cas",
                quantity=1,
                total_cost_gp="10",
                ingredient_item_id=900,
                reason="Recovered operator ledger",
                evidence="Archived component receipt",
                idempotency_key="crafting-reconcile-cas",
                complete=True,
            )

        with journal_module._connection(self.database) as connection:
            count = connection.execute(
                """SELECT COUNT(*) FROM helm_buy_tranches
                   WHERE cycle_id='crafting-reconcile-cas'"""
            ).fetchone()[0]
        self.assertEqual(count, 0)
        cycle = get_helm_cycle("crafting-reconcile-cas", db_path=self.database)
        self.assertEqual(cycle["cost_source"], "UNKNOWN")
        self.assertEqual(cycle["filled_quantity"], 1)

    def test_crafting_close_cost_uses_tranches_and_rejects_mismatched_aggregate(self) -> None:
        ingredients = [
            {
                "item_id": 900,
                "item_name": "Ingredient",
                "required_qty": 10,
                "qty_per_craft": "1",
                "est_unit_buy_price_gp": "10",
            }
        ]
        self.create_cycle(
            "crafting-close-missing",
            scanner="crafting",
            ingredients=ingredients,
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET cost_source='CRAFTING_BUY_TRANCHES'
                   WHERE cycle_id='crafting-close-missing'"""
            )
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id='crafting-close-missing'"
            ).fetchone()
            with self.assertRaisesRegex(ValueError, "actual component BUY cost is missing"):
                journal_module._confirmed_crafting_close_cost(
                    connection,
                    row,
                    cycle_id="crafting-close-missing",
                    supplied_cost=None,
                )

        self.create_cycle(
            "crafting-close-mismatch",
            scanner="crafting",
            ingredients=ingredients,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-close-mismatch",
            quantity=1,
            total_cost_gp="10",
            ingredient_item_id=900,
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET actual_cost_gp='11'
                   WHERE cycle_id='crafting-close-mismatch'"""
            )
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id='crafting-close-mismatch'"
            ).fetchone()
            with self.assertRaisesRegex(ValueError, "must match the sum"):
                journal_module._confirmed_crafting_close_cost(
                    connection,
                    row,
                    cycle_id="crafting-close-mismatch",
                    supplied_cost=None,
                )

        self.create_cycle(
            "crafting-close-null-cache",
            scanner="crafting",
            ingredients=ingredients,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-close-null-cache",
            quantity=1,
            total_cost_gp="10",
            ingredient_item_id=900,
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET actual_cost_gp=NULL
                   WHERE cycle_id='crafting-close-null-cache'"""
            )
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id='crafting-close-null-cache'"
            ).fetchone()
            cost, progress = journal_module._confirmed_crafting_close_cost(
                connection,
                row,
                cycle_id="crafting-close-null-cache",
                supplied_cost=None,
            )
        self.assertEqual(cost, Decimal("10"))
        self.assertEqual(progress[900][0], 1)


if __name__ == "__main__":
    unittest.main()
