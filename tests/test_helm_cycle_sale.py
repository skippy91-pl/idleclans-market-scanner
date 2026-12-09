"""Regression tests for the one-step HELM cycle sale flow."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from idleclans_market_flipper.journal import (
    CycleConflictError,
    add_helm_cycle_partial_fill,
    add_helm_cycle_partial_sell,
    advance_helm_cycle_to_sell,
    create_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
    record_helm_cycle_sale,
)


class HelmCycleSaleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "helm.sqlite"
        init_helm_ledger(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_cycle(self, *, quantity: int = 5, fill_quantity: int = 5) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="sale-cycle",
            account_id="main",
            opportunity_id="flipper:sale-cycle",
            scanner="flipper",
            item_id=900,
            item_name="Sale test item",
            quantity=quantity,
            predicted_cost_gp="500",
            predicted_profit_gp="100",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=fill_quantity,
            total_cost_gp="500",
            idempotency_key="sale-cycle-buy",
        )

    def test_sale_starts_sell_and_auto_closes_when_all_output_is_sold(self) -> None:
        self.create_cycle()
        partial = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=2,
            total_revenue_gp="250",
            idempotency_key="sale-1",
        )
        self.assertEqual(partial["status"], "ACTIVE")
        self.assertEqual(partial["phase"], "SELL")
        self.assertEqual(partial["sold_quantity"], 2)
        self.assertEqual(partial["actual_received_net_gp"], "250")

        closed = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=3,
            total_revenue_gp="375",
            idempotency_key="sale-2",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")
        self.assertEqual(closed["sold_quantity"], 5)
        self.assertEqual(closed["actual_received_net_gp"], "625")
        self.assertEqual(closed["cogs_gp"], "500")
        self.assertEqual(closed["realized_profit_gp"], "125")
        self.assertEqual(Decimal(closed["realized_roi_pct"]), Decimal("25"))

    def test_identical_retry_is_a_noop_even_after_later_sales(self) -> None:
        self.create_cycle()
        first = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=2,
            total_revenue_gp="250",
            idempotency_key="sale-retry",
        )
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=1,
            total_revenue_gp="125",
            idempotency_key="sale-next",
        )
        retried = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=2,
            total_revenue_gp="250",
            idempotency_key="sale-retry",
        )
        self.assertEqual(retried["sold_quantity"], 3)
        self.assertEqual(retried["actual_received_net_gp"], "375")
        self.assertEqual(first["sold_quantity"], 2)

    def test_reused_key_with_different_payload_is_rejected(self) -> None:
        self.create_cycle()
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=1,
            total_revenue_gp="100",
            idempotency_key="sale-conflict",
        )
        with self.assertRaisesRegex(CycleConflictError, "different SELL data"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=2,
                total_revenue_gp="200",
                idempotency_key="sale-conflict",
            )
        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["sold_quantity"], 1)
        self.assertEqual(cycle["actual_received_net_gp"], "100")

    def test_partial_available_output_closes_as_partial_cycle(self) -> None:
        self.create_cycle(quantity=5, fill_quantity=3)
        closed = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=3,
            total_revenue_gp="450",
            idempotency_key="sale-partial-output",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(closed["sold_quantity"], 3)
        self.assertEqual(closed["cogs_gp"], "500")

    def test_unknown_buy_provenance_rejects_sale_without_writing_event(self) -> None:
        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET cost_source='UNKNOWN' WHERE cycle_id='sale-cycle'"
            )
        with self.assertRaisesRegex(ValueError, "UNKNOWN or incomplete"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=5,
                total_revenue_gp="700",
                idempotency_key="sale-unknown-buy",
            )
        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["phase"], "BUY")
        self.assertEqual(cycle["sold_quantity"], 0)
        with sqlite3.connect(self.database) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM helm_sell_fills WHERE cycle_id='sale-cycle'"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_schema_v5_migrates_to_append_only_sell_ledger_v6(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.execute("DROP TRIGGER trg_helm_sell_fills_no_update")
            connection.execute("DROP TRIGGER trg_helm_sell_fills_no_delete")
            connection.execute("DROP TABLE helm_sell_fills")
            connection.execute(
                "UPDATE helm_schema_versions SET version=5 WHERE schema_name='helm_ledger'"
            )

        init_helm_ledger(self.database)

        with sqlite3.connect(self.database) as connection:
            version = connection.execute(
                "SELECT version FROM helm_schema_versions WHERE schema_name='helm_ledger'"
            ).fetchone()[0]
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='helm_sell_fills'"
            ).fetchone()
        self.assertEqual(version, 6)
        self.assertIsNotNone(table)

    def test_sell_projection_failure_rolls_back_event_and_phase_transition(self) -> None:
        self.create_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER fail_sell_projection
                   BEFORE UPDATE OF sold_quantity ON helm_cycles
                   BEGIN
                       SELECT RAISE(ABORT, 'forced SELL projection failure');
                   END"""
            )

        with self.assertRaisesRegex(sqlite3.IntegrityError, "forced SELL projection failure"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=1,
                total_revenue_gp="125",
                idempotency_key="sale-rollback",
            )

        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["phase"], "BUY")
        self.assertEqual(cycle["sold_quantity"], 0)
        with sqlite3.connect(self.database) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM helm_sell_fills WHERE cycle_id='sale-cycle'"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_invalid_sale_inputs_are_rejected_before_opening_a_cycle(self) -> None:
        self.create_cycle()
        with self.assertRaisesRegex(ValueError, "positive integer"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=0,
                total_revenue_gp="100",
                idempotency_key="invalid-quantity",
            )
        with self.assertRaisesRegex(ValueError, "1 to 128 characters"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=1,
                total_revenue_gp="100",
                idempotency_key="",
            )

    def test_sale_rejects_disabled_automatic_phase_transition(self) -> None:
        self.create_cycle()
        with self.assertRaisesRegex(ValueError, "SELL phase"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=1,
                total_revenue_gp="100",
                idempotency_key="manual-transition-required",
                start_sell_if_needed=False,
            )
        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["phase"], "BUY")
        self.assertEqual(cycle["sold_quantity"], 0)

    def test_sale_rejects_quantity_above_available_output(self) -> None:
        self.create_cycle()
        with self.assertRaisesRegex(ValueError, "remaining SELL quantity"):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=6,
                total_revenue_gp="750",
                idempotency_key="oversell",
            )
        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["phase"], "BUY")
        self.assertEqual(cycle["sold_quantity"], 0)

    def test_legacy_partial_sell_retry_is_idempotent_after_cycle_close(self) -> None:
        self.create_cycle()
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="sale-cycle",
            sell_price_gp="125",
            quantity=5,
        )
        first = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="legacy-sale-retry",
        )
        retried = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="legacy-sale-retry",
        )
        self.assertEqual(first["status"], "CLOSED_FULL")
        self.assertEqual(retried["sold_quantity"], 5)
        self.assertEqual(retried["actual_received_net_gp"], "625")

    def test_sell_event_ledger_is_immutable(self) -> None:
        self.create_cycle()
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=1,
            total_revenue_gp="125",
            idempotency_key="sale-immutable",
        )
        with sqlite3.connect(self.database) as connection:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "SELL events are immutable"):
                connection.execute(
                    "UPDATE helm_sell_fills SET total_revenue_gp='1' WHERE idempotency_key='sale-immutable'"
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "SELL events are immutable"):
                connection.execute(
                    "DELETE FROM helm_sell_fills WHERE idempotency_key='sale-immutable'"
                )


if __name__ == "__main__":
    unittest.main()
