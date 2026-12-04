"""Regression tests for the Flipper BUY event ledger and atomic aggregates."""

from __future__ import annotations

import concurrent.futures
import sqlite3
import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path

from idleclans_market_flipper import journal as journal_module
from idleclans_market_flipper.journal import (
    CycleConflictError,
    add_helm_cycle_partial_fill,
    create_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
    init_journal,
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

    def test_empty_database_migrates_to_schema_v3_without_changing_user_version(self) -> None:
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

        self.assertEqual(user_version, 1)
        self.assertEqual(ledger_version, 3)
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
        self.assertEqual(version, 3)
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
        self.assertEqual(version, 3)
        self.assertEqual(integrity, "ok")


if __name__ == "__main__":
    unittest.main()
