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
    adjust_closed_helm_cycle_cost,
    advance_helm_cycle_to_sell,
    create_helm_cycle,
    edit_active_helm_cycle_buy_plan,
    get_helm_cycle,
    init_helm_ledger,
    record_helm_cycle_sale,
    reopen_helm_cycle,
)


class HelmCycleSaleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "helm.sqlite"
        init_helm_ledger(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_cycle(
        self,
        *,
        quantity: int = 5,
        fill_quantity: int = 5,
        started_at: str | None = None,
    ) -> None:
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
            started_at=started_at,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=fill_quantity,
            total_cost_gp="500",
            occurred_at=started_at,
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

    def test_schema_v5_migrates_to_append_only_sell_and_reopen_ledgers_v7(self) -> None:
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
            reopen_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='helm_cycle_reopen_events'"
            ).fetchone()
        self.assertEqual(version, 7)
        self.assertIsNotNone(table)
        self.assertIsNotNone(reopen_table)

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

    def test_reopen_preserves_transaction_history_and_allows_more_buy_and_sell(self) -> None:
        self.create_cycle(
            quantity=5,
            fill_quantity=5,
            started_at="2026-12-01T08:00:00Z",
        )
        closed = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-reopen",
            sold_at="2026-12-01T09:00:00Z",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")
        self.assertEqual(closed["slot_hours"], "1")

        reopened = reopen_helm_cycle(
            db_path=self.database,
            cycle_id="sale-cycle",
            reopened_at="2026-12-02T10:00:00Z",
        )
        self.assertEqual(reopened["status"], "ACTIVE")
        self.assertEqual(reopened["phase"], "BUY")
        self.assertIsNone(reopened["closed_at"])
        self.assertIsNone(reopened["sell_quantity"])
        self.assertEqual(reopened["filled_quantity"], 5)
        self.assertEqual(reopened["sold_quantity"], 5)
        self.assertEqual(reopened["actual_received_net_gp"], "625")
        self.assertEqual(reopened["actual_cost_gp"], "500")
        self.assertIsNone(reopened["cogs_gp"])
        self.assertIsNone(reopened["realized_profit_gp"])
        self.assertIsNone(reopened["slot_hours"])

        edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="sale-cycle",
            expected_quantity=5,
            quantity=7,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=2,
            total_cost_gp="200",
            occurred_at="2026-12-02T10:15:00Z",
            idempotency_key="buy-after-reopen",
        )
        final = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=2,
            total_revenue_gp="250",
            idempotency_key="sale-after-reopen",
            sold_at="2026-12-02T11:00:00Z",
        )
        self.assertEqual(final["status"], "CLOSED_FULL")
        self.assertEqual(final["filled_quantity"], 7)
        self.assertEqual(final["sold_quantity"], 7)
        self.assertEqual(final["actual_received_net_gp"], "875")
        self.assertEqual(final["actual_cost_gp"], "700")
        self.assertEqual(final["cogs_gp"], "700")
        self.assertEqual(final["realized_profit_gp"], "175")
        self.assertEqual(Decimal(final["slot_hours"]), Decimal("2"))

        with sqlite3.connect(self.database) as connection:
            sell_count = connection.execute(
                "SELECT COUNT(*) FROM helm_sell_fills WHERE cycle_id='sale-cycle'"
            ).fetchone()[0]
            reopen_rows = connection.execute(
                "SELECT previous_status,previous_sold_quantity,previous_actual_received_net_gp "
                "FROM helm_cycle_reopen_events WHERE cycle_id='sale-cycle'"
            ).fetchall()
        self.assertEqual(sell_count, 2)
        self.assertEqual(
            [tuple(row) for row in reopen_rows],
            [("CLOSED_FULL", 5, "625")],
        )

    def test_reopen_rejects_cycles_with_cost_adjustments_and_skipped_cycles(self) -> None:
        self.create_cycle()
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-adjustment",
        )
        adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="sale-cycle",
            expected_actual_cost_gp="500",
            new_actual_cost_gp="550",
            reason="Test cost adjustment",
            idempotency_key="adjust-before-reopen",
        )
        with self.assertRaisesRegex(CycleConflictError, "adjustments cannot be reopened"):
            reopen_helm_cycle(db_path=self.database, cycle_id="sale-cycle")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET status='SKIPPED' WHERE cycle_id='sale-cycle'"
            )
        with self.assertRaisesRegex(CycleConflictError, "Only CLOSED_FULL or CLOSED_PARTIAL"):
            reopen_helm_cycle(db_path=self.database, cycle_id="sale-cycle")

    def test_reopen_rejects_pre_close_timestamp_and_missing_closed_at(self) -> None:
        self.create_cycle(
            started_at="2026-12-01T08:00:00Z",
        )
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-invalid-reopen",
            sold_at="2026-12-01T09:00:00Z",
        )

        with self.assertRaisesRegex(ValueError, "reopened_at cannot precede closed_at"):
            reopen_helm_cycle(
                db_path=self.database,
                cycle_id="sale-cycle",
                reopened_at="2026-12-01T08:59:59Z",
            )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET closed_at=NULL WHERE cycle_id='sale-cycle'"
            )
        with self.assertRaisesRegex(CycleConflictError, "missing closed_at"):
            reopen_helm_cycle(db_path=self.database, cycle_id="sale-cycle")

    def test_reopened_cycle_keeps_unknown_slot_hours_unknown(self) -> None:
        self.create_cycle(
            quantity=5,
            fill_quantity=5,
            started_at="2026-12-01T08:00:00Z",
        )
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-unknown-slot-reopen",
            sold_at="2026-12-01T09:00:00Z",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET slot_hours=NULL WHERE cycle_id='sale-cycle'"
            )

        reopen_helm_cycle(
            db_path=self.database,
            cycle_id="sale-cycle",
            reopened_at="2026-12-02T10:00:00Z",
        )
        edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="sale-cycle",
            expected_quantity=5,
            quantity=6,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=1,
            total_cost_gp="100",
            occurred_at="2026-12-02T10:15:00Z",
            idempotency_key="buy-after-unknown-slot-reopen",
        )
        closed = record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=1,
            total_revenue_gp="125",
            idempotency_key="sell-after-unknown-slot-reopen",
            sold_at="2026-12-02T11:00:00Z",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")
        self.assertIsNone(closed["slot_hours"])
        self.assertIsNone(closed["realized_gp_per_hour"])

    def test_sell_before_latest_reopen_timestamp_rolls_back(self) -> None:
        self.create_cycle(
            quantity=2,
            fill_quantity=2,
            started_at="2026-12-01T08:00:00Z",
        )
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=2,
            total_revenue_gp="250",
            idempotency_key="sale-before-clock-guard",
            sold_at="2026-12-01T09:00:00Z",
        )
        reopen_helm_cycle(
            db_path=self.database,
            cycle_id="sale-cycle",
            reopened_at="2026-12-02T10:00:00Z",
        )
        edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="sale-cycle",
            expected_quantity=2,
            quantity=3,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=1,
            total_cost_gp="100",
            occurred_at="2026-12-02T10:15:00Z",
            idempotency_key="buy-after-clock-guard",
        )
        with self.assertRaisesRegex(
            ValueError,
            "closed_at cannot precede the latest cycle reopen timestamp",
        ):
            record_helm_cycle_sale(
                db_path=self.database,
                cycle_id="sale-cycle",
                quantity=1,
                total_revenue_gp="125",
                idempotency_key="sell-before-reopen-clock",
                sold_at="2026-12-02T09:59:59Z",
            )
        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["status"], "ACTIVE")
        self.assertEqual(cycle["sold_quantity"], 2)

    def test_reopen_compare_and_swap_conflict_rolls_back_audit_event(self) -> None:
        self.create_cycle()
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-reopen-cas-conflict",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER ignore_cycle_reopen_projection
                   BEFORE UPDATE OF status ON helm_cycles
                   WHEN OLD.cycle_id='sale-cycle'
                   BEGIN SELECT RAISE(IGNORE); END"""
            )

        with self.assertRaisesRegex(
            CycleConflictError,
            "Cycle changed while reopening",
        ):
            reopen_helm_cycle(db_path=self.database, cycle_id="sale-cycle")

        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["status"], "CLOSED_FULL")
        with sqlite3.connect(self.database) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM helm_cycle_reopen_events WHERE cycle_id='sale-cycle'"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_reopen_rolls_back_audit_event_when_cycle_projection_update_fails(self) -> None:
        self.create_cycle()
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-reopen-rollback",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER fail_cycle_reopen_projection
                   BEFORE UPDATE OF status ON helm_cycles
                   WHEN OLD.cycle_id='sale-cycle'
                   BEGIN SELECT RAISE(ABORT, 'forced reopen projection failure'); END"""
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "forced reopen projection failure"):
            reopen_helm_cycle(db_path=self.database, cycle_id="sale-cycle")
        cycle = get_helm_cycle("sale-cycle", db_path=self.database)
        self.assertEqual(cycle["status"], "CLOSED_FULL")
        with sqlite3.connect(self.database) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM helm_cycle_reopen_events WHERE cycle_id='sale-cycle'"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_reopen_event_ledger_is_immutable(self) -> None:
        self.create_cycle()
        record_helm_cycle_sale(
            db_path=self.database,
            cycle_id="sale-cycle",
            quantity=5,
            total_revenue_gp="625",
            idempotency_key="sale-before-reopen-immutable",
        )
        reopen_helm_cycle(db_path=self.database, cycle_id="sale-cycle")
        with sqlite3.connect(self.database) as connection:
            event_id = connection.execute(
                "SELECT reopen_event_id FROM helm_cycle_reopen_events WHERE cycle_id='sale-cycle'"
            ).fetchone()[0]
            with self.assertRaisesRegex(sqlite3.IntegrityError, "reopen events are immutable"):
                connection.execute(
                    "UPDATE helm_cycle_reopen_events SET reason='rewritten' WHERE reopen_event_id=?",
                    (event_id,),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "reopen events are immutable"):
                connection.execute(
                    "DELETE FROM helm_cycle_reopen_events WHERE reopen_event_id=?",
                    (event_id,),
                )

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
