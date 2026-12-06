from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from idleclans_market_flipper import journal as journal_module
from idleclans_market_flipper.journal import (
    CycleConflictError,
    add_helm_flipper_manual_buy,
    adjust_closed_helm_cycle_cost,
    close_helm_cycle,
    create_helm_cycle,
    edit_closed_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
)


class HelmCostAdjustmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "helm.sqlite"
        init_helm_ledger(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_flipper_cycle(self, cycle_id: str = "flipper-adjustment") -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            account_id="main",
            opportunity_id=f"flipper:{cycle_id}",
            scanner="flipper",
            item_id=100,
            item_name="Flipper adjustment test",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
            started_at="2026-12-01T10:00:00Z",
        )
        add_helm_flipper_manual_buy(
            db_path=self.database,
            cycle_id=cycle_id,
            quantity=2,
            total_cost_gp="100",
            occurred_at="2026-12-01T10:05:00Z",
            reason="Operator-confirmed test BUY.",
            idempotency_key=f"{cycle_id}-buy",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            actual_received_net_gp="80",
            actual_cost_gp="100",
            status="PARTIAL",
            sold_quantity=1,
            closed_at="2026-12-01T11:00:00Z",
        )

    def create_crafting_cycle(
        self,
        cycle_id: str = "crafting-adjustment",
        *,
        ingredient_b_quantity: int = 1,
    ) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            account_id="main",
            opportunity_id=f"crafting:{cycle_id}",
            scanner="crafting",
            item_id=200,
            item_name="Crafting adjustment test",
            quantity=2,
            predicted_cost_gp="120",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
            started_at="2026-12-01T10:00:00Z",
            ingredients=[
                {
                    "item_id": 101,
                    "item_name": "Ingredient A",
                    "required_qty": 2,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "50",
                },
                {
                    "item_id": 102,
                    "item_name": "Ingredient B",
                    "required_qty": 2,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "20",
                },
            ],
        )
        with journal_module._connection(self.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id=?",
                (cycle_id,),
            ).fetchone()
            journal_module._add_helm_cycle_component_buy(
                connection,
                row,
                cycle_id=cycle_id,
                quantity=2,
                total_cost=Decimal("100"),
                ingredient_item_id=101,
                occurred_at="2026-12-01T10:05:00Z",
                recorded_at="2026-12-01T10:06:00Z",
            )
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id=?",
                (cycle_id,),
            ).fetchone()
            journal_module._add_helm_cycle_component_buy(
                connection,
                row,
                cycle_id=cycle_id,
                quantity=ingredient_b_quantity,
                total_cost=Decimal("20"),
                ingredient_item_id=102,
                occurred_at="2026-12-01T10:07:00Z",
                recorded_at="2026-12-01T10:08:00Z",
            )
        close_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            actual_received_net_gp="100",
            actual_cost_gp="120",
            status="PARTIAL",
            sold_quantity=1,
            closed_at="2026-12-01T11:00:00Z",
        )

    def adjustment_rows(self, cycle_id: str) -> list[sqlite3.Row]:
        with journal_module._connection(self.database) as connection:
            return connection.execute(
                """SELECT * FROM helm_cost_adjustments
                   WHERE cycle_id=? ORDER BY rowid""",
                (cycle_id,),
            ).fetchall()


    def append_adjustment_record(
        self,
        cycle_id: str,
        expected_state: str,
        operation_id: str,
        *,
        old_cost: str = "110",
        new_cost: str = "120",
        cost_delta: str = "10",
        old_cogs: str = "55",
        new_cogs: str = "60",
    ) -> None:
        with journal_module._connection(self.database) as connection:
            connection.execute(
                """INSERT INTO helm_cost_adjustments (
                    adjustment_id,cycle_id,created_at_utc,old_actual_cost_gp,
                    new_actual_cost_gp,cost_delta_gp,old_cogs_gp,new_cogs_gp,
                    reason,source,operation_type,operation_id,expected_state
                ) VALUES (?,?,?,?,?,?,?,?,?,?,'CYCLE_ADJUSTMENT',?,?)""",
                (
                    f"adjustment-{operation_id}",
                    cycle_id,
                    "2026-12-01T12:00:00Z",
                    old_cost,
                    new_cost,
                    cost_delta,
                    old_cogs,
                    new_cogs,
                    "Injected integrity test record.",
                    "TEST",
                    operation_id,
                    expected_state,
                ),
            )

    def test_flipper_adjustments_are_append_only_idempotent_and_rebuild_metrics(self) -> None:
        self.create_flipper_cycle()
        with journal_module._connection(self.database) as connection:
            original_buy_rows = [
                tuple(row)
                for row in connection.execute(
                    """SELECT fill_id,quantity,total_cost_gp,event_source,idempotency_key
                       FROM helm_flipper_buy_fills WHERE cycle_id='flipper-adjustment'"""
                ).fetchall()
            ]

        first = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="100",
            new_actual_cost_gp="120",
            reason="Corrected receipt total.",
            idempotency_key="adjustment-1",
        )
        self.assertEqual(first["actual_cost_gp"], "120")
        self.assertEqual(Decimal(first["cogs_gp"]), Decimal("60"))
        self.assertEqual(Decimal(first["realized_profit_gp"]), Decimal("20"))

        second = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="120",
            new_actual_cost_gp="90",
            reason="Second receipt correction.",
            idempotency_key="adjustment-2",
        )
        self.assertEqual(second["actual_cost_gp"], "90")
        self.assertEqual(Decimal(second["cogs_gp"]), Decimal("45"))
        self.assertEqual(Decimal(second["realized_profit_gp"]), Decimal("35"))

        retry = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="100",
            new_actual_cost_gp="120",
            reason="Corrected receipt total.",
            idempotency_key="adjustment-1",
        )
        self.assertEqual(retry["actual_cost_gp"], "90")
        self.assertEqual(len(self.adjustment_rows("flipper-adjustment")), 2)

        with journal_module._connection(self.database) as connection:
            current_buy_rows = [
                tuple(row)
                for row in connection.execute(
                    """SELECT fill_id,quantity,total_cost_gp,event_source,idempotency_key
                       FROM helm_flipper_buy_fills WHERE cycle_id='flipper-adjustment'"""
                ).fetchall()
            ]
        self.assertEqual(current_buy_rows, original_buy_rows)

        with self.assertRaisesRegex(CycleConflictError, "different payload"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="121",
                reason="Changed retry payload.",
                idempotency_key="adjustment-1",
            )
        with self.assertRaisesRegex(CycleConflictError, "expected_actual_cost_gp"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="80",
                reason="Stale compare-and-swap.",
                idempotency_key="adjustment-stale",
            )

    def test_crafting_adjustment_preserves_component_cogs_and_buy_tranches(self) -> None:
        self.create_crafting_cycle()
        with journal_module._connection(self.database) as connection:
            original_tranches = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id='crafting-adjustment'
                       ORDER BY tranche_id"""
                ).fetchall()
            ]
        closed = get_helm_cycle("crafting-adjustment", db_path=self.database)
        self.assertEqual(closed["cogs_gp"], "70")

        adjusted = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="crafting-adjustment",
            expected_actual_cost_gp="120",
            new_actual_cost_gp="100",
            reason="Corrected cycle-wide invoice.",
            idempotency_key="crafting-adjustment-1",
        )
        self.assertEqual(adjusted["actual_cost_gp"], "100")
        self.assertEqual(adjusted["cogs_gp"], "50")
        self.assertEqual(adjusted["realized_profit_gp"], "50")

        with journal_module._connection(self.database) as connection:
            current_tranches = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id='crafting-adjustment'
                       ORDER BY tranche_id"""
                ).fetchall()
            ]
        self.assertEqual(current_tranches, original_tranches)

        edited = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="crafting-adjustment",
            changes={"actual_received_net_gp": "101"},
        )
        self.assertEqual(edited["actual_cost_gp"], "100")
        self.assertEqual(edited["cogs_gp"], "50")
        self.assertEqual(edited["realized_profit_gp"], "51")
        with journal_module._connection(self.database) as connection:
            tranches_after_rejected_edit = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id='crafting-adjustment'
                       ORDER BY tranche_id"""
                ).fetchall()
            ]
        self.assertEqual(tranches_after_rejected_edit, original_tranches)

        with self.assertRaisesRegex(ValueError, "COGS negative"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="crafting-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="0",
                reason="Invalid downward correction.",
                idempotency_key="crafting-adjustment-negative",
            )
        unchanged = get_helm_cycle("crafting-adjustment", db_path=self.database)
        self.assertEqual(unchanged["actual_cost_gp"], "100")
        self.assertEqual(unchanged["cogs_gp"], "50")
        self.assertEqual(len(self.adjustment_rows("crafting-adjustment")), 1)

    def test_legacy_edit_cannot_rescale_crafting_buy_tranches(self) -> None:
        self.create_crafting_cycle()
        before = get_helm_cycle("crafting-adjustment", db_path=self.database)
        with journal_module._connection(self.database) as connection:
            original_tranches = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id=?
                       ORDER BY tranche_id""",
                    ("crafting-adjustment",),
                ).fetchall()
            ]

        with self.assertRaisesRegex(
            CycleConflictError,
            "adjust_closed_helm_cycle_cost",
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="crafting-adjustment",
                changes={"actual_cost_gp": "110"},
            )

        after = get_helm_cycle("crafting-adjustment", db_path=self.database)
        self.assertEqual(after["actual_cost_gp"], before["actual_cost_gp"])
        self.assertEqual(after["cogs_gp"], before["cogs_gp"])
        with journal_module._connection(self.database) as connection:
            current_tranches = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id=?
                       ORDER BY tranche_id""",
                    ("crafting-adjustment",),
                ).fetchall()
            ]
        self.assertEqual(current_tranches, original_tranches)

    def test_legacy_edit_preserves_full_contract_after_cost_adjustments(self) -> None:
        self.create_flipper_cycle()
        adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="100",
            new_actual_cost_gp="110",
            reason="First cycle-wide correction.",
            idempotency_key="flipper-adjustment-guard-1",
        )
        adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="110",
            new_actual_cost_gp="120",
            reason="Second cycle-wide correction.",
            idempotency_key="flipper-adjustment-guard-2",
        )
        before_adjustments = [tuple(row) for row in self.adjustment_rows("flipper-adjustment")]
        with self.assertRaisesRegex(CycleConflictError, "adjust_closed_helm_cycle_cost"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                changes={"actual_cost_gp": "130"},
            )

        with self.assertRaisesRegex(CycleConflictError, "filled_quantity is fixed"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                changes={"filled_quantity": 1},
            )

        edited = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            changes={
                "sold_quantity": 2,
                "actual_received_net_gp": "180",
                "status": "CLOSED_FULL",
            },
        )
        self.assertEqual(edited["actual_cost_gp"], "120")
        self.assertEqual(edited["cogs_gp"], "120")
        self.assertEqual(edited["realized_profit_gp"], "60")
        self.assertEqual(
            [tuple(row) for row in self.adjustment_rows("flipper-adjustment")],
            before_adjustments,
        )

        corrected_again = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="120",
            new_actual_cost_gp="100",
            reason="Final receipt reconciliation.",
            idempotency_key="flipper-adjustment-guard-3",
        )
        self.assertEqual(corrected_again["actual_cost_gp"], "100")
        self.assertEqual(corrected_again["cogs_gp"], "100")
        self.assertEqual(corrected_again["realized_profit_gp"], "80")

    def test_adjusted_cycle_can_be_skipped_and_reclosed_without_losing_cost_history(self) -> None:
        self.create_flipper_cycle()
        adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="100",
            new_actual_cost_gp="120",
            reason="Receipt correction.",
            idempotency_key="flipper-adjustment-skip",
        )
        skipped = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            changes={"status": "SKIPPED"},
        )
        self.assertEqual(skipped["status"], "SKIPPED")
        self.assertEqual(skipped["actual_cost_gp"], "120")
        self.assertIsNone(skipped["cogs_gp"])
        reclosed = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            changes={"status": "CLOSED_PARTIAL"},
        )
        self.assertEqual(reclosed["status"], "CLOSED_PARTIAL")
        self.assertEqual(reclosed["actual_cost_gp"], "120")
        self.assertEqual(Decimal(reclosed["cogs_gp"]), Decimal("60"))
        self.assertEqual(Decimal(reclosed["realized_profit_gp"]), Decimal("20"))

    def test_adjustment_expected_state_is_validated_when_replaying_history(self) -> None:
        self.create_flipper_cycle()
        adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="flipper-adjustment",
            expected_actual_cost_gp="100",
            new_actual_cost_gp="110",
            reason="First correction.",
            idempotency_key="valid-adjustment",
        )
        with journal_module._connection(self.database) as connection:
            connection.execute(
                """INSERT INTO helm_cost_adjustments (
                    adjustment_id,cycle_id,created_at_utc,old_actual_cost_gp,
                    new_actual_cost_gp,cost_delta_gp,old_cogs_gp,new_cogs_gp,
                    reason,source,operation_type,operation_id,expected_state
                ) VALUES (
                    'tampered-adjustment','flipper-adjustment','2026-12-01T12:00:00Z',
                    '110','120','10','55','60','Tampered snapshot','TEST',
                    'CYCLE_ADJUSTMENT','tampered-adjustment','{}'
                )"""
            )
        with self.assertRaisesRegex(RuntimeError, "expected_state"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                changes={"actual_received_net_gp": "81"},
            )

    def test_adjustment_expected_state_rejects_malformed_snapshots(self) -> None:
        cases: list[tuple[str, str, object, type[Exception], str]] = [
            ("invalid-json", "", "{", RuntimeError, "invalid expected_state"),
            ("incomplete", "", "{}", RuntimeError, "incomplete expected_state"),
            ("filled-type", "filled_quantity", "2", RuntimeError, "quantities must be integers"),
            ("filled-mismatch", "filled_quantity", 1, RuntimeError, "BUY quantity is inconsistent"),
            ("max-output", "max_output_quantity", 3, RuntimeError, "output quantity is inconsistent"),
            ("sold-over-output", "sold_quantity", 3, RuntimeError, "sold quantity is inconsistent"),
            ("sell-target", "sell_quantity", "0", RuntimeError, "SELL target is inconsistent"),
            ("bad-status", "status", "SKIPPED", RuntimeError, "status is invalid"),
            ("bad-closed-at", "closed_at", "", RuntimeError, "closed_at is invalid"),
            ("bad-source", "cost_source", "FLIPPER_BUY_FILLS", RuntimeError, "source or phase is inconsistent"),
            ("bad-phase", "phase", "SELL", RuntimeError, "source or phase is inconsistent"),
            ("bad-proceeds", "actual_received_net_gp", "invalid", ValueError, "numeric"),
            ("bad-sell-price", "sell_price_gp", "invalid", ValueError, "numeric"),
        ]
        for name, field, value, exception, message in cases:
            with self.subTest(case=name):
                cycle_id = f"snapshot-{name}"
                self.create_flipper_cycle(cycle_id)
                adjust_closed_helm_cycle_cost(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    expected_actual_cost_gp="100",
                    new_actual_cost_gp="110",
                    reason="Seed a valid adjustment.",
                    idempotency_key=f"{name}-seed",
                )
                if field:
                    snapshot = json.loads(self.adjustment_rows(cycle_id)[0]["expected_state"])
                    snapshot[field] = value
                    expected_state = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
                else:
                    expected_state = value or "{}"
                self.append_adjustment_record(
                    cycle_id,
                    expected_state,
                    f"{name}-tampered",
                )
                with self.assertRaisesRegex(exception, message):
                    edit_closed_helm_cycle(
                        db_path=self.database,
                        cycle_id=cycle_id,
                        changes={"actual_received_net_gp": "81"},
                    )

    def test_adjustment_history_rejects_broken_cost_and_cogs_chains(self) -> None:
        for name, snapshot_cost, new_cogs, message in (
            ("broken-cost", "111", "60", "broken cost/state chain"),
            ("broken-cogs", "110", "61", "does not match its COGS allocation"),
        ):
            with self.subTest(case=name):
                cycle_id = f"chain-{name}"
                self.create_flipper_cycle(cycle_id)
                adjust_closed_helm_cycle_cost(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    expected_actual_cost_gp="100",
                    new_actual_cost_gp="110",
                    reason="Seed a valid adjustment.",
                    idempotency_key=f"{name}-seed",
                )
                snapshot = json.loads(self.adjustment_rows(cycle_id)[0]["expected_state"])
                snapshot["actual_cost_gp"] = snapshot_cost
                snapshot["cogs_gp"] = "55"
                self.append_adjustment_record(
                    cycle_id,
                    json.dumps(snapshot, sort_keys=True, separators=(",", ":")),
                    f"{name}-tampered",
                    new_cogs=new_cogs,
                )
                with self.assertRaisesRegex(RuntimeError, message):
                    edit_closed_helm_cycle(
                        db_path=self.database,
                        cycle_id=cycle_id,
                        changes={"actual_received_net_gp": "81"},
                    )

    def test_adjustment_projection_rejects_corrupted_cycle_state(self) -> None:
        cases = (
            ("missing-cost", "actual_cost_gp", None, "no confirmed actual_cost_gp"),
            ("wrong-cost", "actual_cost_gp", "999", "does not match immutable BUY cost"),
            ("wrong-cogs", "cogs_gp", "999", "does not match source COGS"),
            ("skipped-with-cogs", "status", "SKIPPED", "must not retain realized COGS"),
        )
        for name, field, value, message in cases:
            with self.subTest(case=name):
                cycle_id = f"projection-{name}"
                self.create_flipper_cycle(cycle_id)
                adjust_closed_helm_cycle_cost(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    expected_actual_cost_gp="100",
                    new_actual_cost_gp="110",
                    reason="Seed a valid adjustment.",
                    idempotency_key=f"{name}-seed",
                )
                with journal_module._connection(self.database) as connection:
                    if field == "status":
                        connection.execute(
                            "UPDATE helm_cycles SET status=? WHERE cycle_id=?",
                            (value, cycle_id),
                        )
                    elif field == "actual_cost_gp":
                        connection.execute(
                            "UPDATE helm_cycles SET actual_cost_gp=? WHERE cycle_id=?",
                            (value, cycle_id),
                        )
                    else:
                        connection.execute(
                            "UPDATE helm_cycles SET cogs_gp=? WHERE cycle_id=?",
                            (value, cycle_id),
                        )
                with self.assertRaisesRegex(CycleConflictError, message):
                    edit_closed_helm_cycle(
                        db_path=self.database,
                        cycle_id=cycle_id,
                        changes={"actual_received_net_gp": "81"},
                    )

    def test_buy_source_and_cost_ratio_guards_fail_closed(self) -> None:
        quantity_cycle = "source-quantity-mismatch"
        self.create_flipper_cycle(quantity_cycle)
        with journal_module._connection(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET filled_quantity=1 WHERE cycle_id=?",
                (quantity_cycle,),
            )
        with self.assertRaisesRegex(CycleConflictError, "ledger does not match"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id=quantity_cycle,
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Quantity mismatch.",
                idempotency_key="quantity-mismatch",
            )

        provenance_cycle = "source-provenance-mismatch"
        self.create_flipper_cycle(provenance_cycle)
        with journal_module._connection(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET cost_source='FLIPPER_BUY_FILLS' WHERE cycle_id=?",
                (provenance_cycle,),
            )
        with self.assertRaisesRegex(CycleConflictError, "provenance does not match"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id=provenance_cycle,
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Provenance mismatch.",
                idempotency_key="provenance-mismatch",
            )

        with journal_module._connection(self.database) as connection:
            with self.assertRaisesRegex(ValueError, "without component BUY provenance"):
                journal_module._helm_cycle_cost_source(
                    connection,
                    {"scanner": "crafting", "ingredients_json": None},
                    cycle_id="legacy-crafting",
                )
            with self.assertRaisesRegex(ValueError, "Unsupported HELM scanner"):
                journal_module._helm_cycle_cost_source(
                    connection,
                    {"scanner": "unsupported"},
                    cycle_id="unsupported-scanner",
                )

        with self.assertRaisesRegex(ValueError, "Cycle output quantities are invalid"):
            journal_module._helm_cycle_cost_ratio(
                {"filled_quantity": -1, "sell_units_per_cycle": 1, "sold_quantity": 0}
            )
        with self.assertRaisesRegex(ValueError, "sold_quantity cannot exceed"):
            journal_module._helm_cycle_cost_ratio(
                {"filled_quantity": 2, "sell_units_per_cycle": 1, "sold_quantity": 3}
            )

    def test_adjustment_write_enforces_snapshot_cas_and_update_rowcount(self) -> None:
        cycle_id = "snapshot-cas-mismatch"
        self.create_flipper_cycle(cycle_id)
        with journal_module._connection(self.database) as connection:
            row = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id=?",
                (cycle_id,),
            ).fetchone()
        snapshot_builder = journal_module._helm_cost_adjustment_expected_state
        expected_snapshot = snapshot_builder(
            row,
            sold_quantity=1,
            max_output_quantity=2,
        )
        with (
            patch.object(
                journal_module,
                "_helm_cost_adjustment_expected_state",
                side_effect=[expected_snapshot, {}],
            ),
            self.assertRaisesRegex(CycleConflictError, "expected_state"),
        ):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id=cycle_id,
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="CAS snapshot mismatch.",
                idempotency_key="snapshot-cas-mismatch",
            )
        self.assertEqual(self.adjustment_rows(cycle_id), [])

        ignore_cycle = "adjustment-update-ignored"
        self.create_flipper_cycle(ignore_cycle)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER ignore_adjustment_update
                   BEFORE UPDATE ON helm_cycles
                   WHEN OLD.cycle_id='adjustment-update-ignored'
                   BEGIN SELECT RAISE(IGNORE); END"""
            )
        with self.assertRaisesRegex(CycleConflictError, "changed during cost adjustment"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id=ignore_cycle,
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="CAS update rowcount mismatch.",
                idempotency_key="adjustment-update-ignored",
            )
        self.assertEqual(self.adjustment_rows(ignore_cycle), [])
        self.assertEqual(
            get_helm_cycle(ignore_cycle, db_path=self.database)["actual_cost_gp"],
            "100",
        )

    def test_adjustment_input_and_missing_cycle_guards(self) -> None:
        with self.assertRaisesRegex(ValueError, "cycle_id is required"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id=" ",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Missing cycle.",
                idempotency_key="missing-cycle",
            )
        self.create_flipper_cycle("input-validation")
        with self.assertRaisesRegex(ValueError, "idempotency_key"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="input-validation",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Missing key.",
                idempotency_key=" ",
            )
        with self.assertRaisesRegex(ValueError, "source"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="input-validation",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Missing source.",
                idempotency_key="missing-source",
                source=" ",
            )
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="unknown-cycle",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Unknown cycle.",
                idempotency_key="unknown-cycle",
            )
        create_helm_cycle(
            db_path=self.database,
            cycle_id="active-adjustment",
            account_id="main",
            opportunity_id="flipper:active-adjustment",
            scanner="flipper",
            item_id=100,
            item_name="Active adjustment test",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="0",
        )
        with self.assertRaisesRegex(CycleConflictError, "only for realized"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="active-adjustment",
                expected_actual_cost_gp="10",
                new_actual_cost_gp="11",
                reason="Active cycle.",
                idempotency_key="active-adjustment",
            )
        with self.assertRaisesRegex(CycleConflictError, "actual_cost_gp cannot be cleared"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="input-validation",
                changes={"actual_cost_gp": None},
            )
        with self.assertRaisesRegex(CycleConflictError, "no confirmed actual proceeds"):
            journal_module._helm_cost_adjustment_metrics(
                {"actual_received_net_gp": None},
                new_cogs=Decimal("1"),
            )
        with self.assertRaisesRegex(ValueError, "skip reason must be a string"):
            journal_module.skip_helm_cycle(
                db_path=self.database,
                cycle_id="active-adjustment",
                reason=None,
            )
        with self.assertRaisesRegex(ValueError, "skip reason must contain"):
            journal_module.skip_helm_cycle(
                db_path=self.database,
                cycle_id="active-adjustment",
                reason=" ",
            )
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            get_helm_cycle("missing-cycle", db_path=self.database)

    def test_adjustment_validation_and_audit_insert_failure_roll_back(self) -> None:
        self.create_flipper_cycle()
        with self.assertRaisesRegex(ValueError, "reason must contain"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason=" ",
                idempotency_key="missing-reason",
            )
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="-1",
                reason="Invalid negative cost.",
                idempotency_key="negative-cost",
            )
        with self.assertRaisesRegex(ValueError, "must differ"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="100",
                reason="No-op correction.",
                idempotency_key="no-op",
            )

        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TRIGGER fail_cost_adjustment_insert
                   BEFORE INSERT ON helm_cost_adjustments
                   BEGIN SELECT RAISE(ABORT, 'audit write failed'); END"""
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "audit write failed"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Rollback test.",
                idempotency_key="rollback-adjustment",
            )
        unchanged = get_helm_cycle("flipper-adjustment", db_path=self.database)
        self.assertEqual(unchanged["actual_cost_gp"], "100")
        self.assertEqual(unchanged["cogs_gp"], "50")
        self.assertEqual(self.adjustment_rows("flipper-adjustment"), [])

    def test_unknown_legacy_buy_source_cannot_be_adjusted(self) -> None:
        self.create_flipper_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET cost_source='UNKNOWN'
                   WHERE cycle_id='flipper-adjustment'"""
            )
        with self.assertRaisesRegex(CycleConflictError, "UNKNOWN"):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="flipper-adjustment",
                expected_actual_cost_gp="100",
                new_actual_cost_gp="110",
                reason="Legacy source is not reconciled.",
                idempotency_key="unknown-source",
            )
        self.assertEqual(self.adjustment_rows("flipper-adjustment"), [])


    def test_bilby_183_006_legacy_crafting_edit_can_diverge_before_adjustment(self) -> None:
        self.create_crafting_cycle(ingredient_b_quantity=2)
        original = get_helm_cycle("crafting-adjustment", db_path=self.database)
        self.assertEqual(original["filled_quantity"], 2)
        self.assertEqual(original["quantity"], 2)
        self.assertEqual(self.adjustment_rows("crafting-adjustment"), [])

        # Characterize the existing no-adjustment edit contract identified by Bilby.
        edited = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="crafting-adjustment",
            changes={"filled_quantity": 1},
        )
        self.assertEqual(edited["filled_quantity"], 1)
        self.assertEqual(edited["actual_cost_gp"], "120")
        self.assertEqual(self.adjustment_rows("crafting-adjustment"), [])

        # The first append-only adjustment must reject the quantity/BUY mismatch.
        with self.assertRaisesRegex(
            ValueError,
            "Crafting component BUY quantities do not match the recorded output quantity",
        ):
            adjust_closed_helm_cycle_cost(
                db_path=self.database,
                cycle_id="crafting-adjustment",
                expected_actual_cost_gp="120",
                new_actual_cost_gp="130",
                reason="Verify Bilby BILBY-183-006 fail-closed guard.",
                idempotency_key="bilby-183-006-adjustment",
            )

        unchanged = get_helm_cycle("crafting-adjustment", db_path=self.database)
        self.assertEqual(unchanged["filled_quantity"], 1)
        self.assertEqual(unchanged["actual_cost_gp"], "120")
        self.assertEqual(self.adjustment_rows("crafting-adjustment"), [])



    def test_crafting_multiple_adjustments_rebuild_effective_cost_and_preserve_buy_tranches(self) -> None:
        self.create_crafting_cycle()
        with journal_module._connection(self.database) as connection:
            original_tranches = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id='crafting-adjustment'
                       ORDER BY tranche_id"""
                ).fetchall()
            ]

        first = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="crafting-adjustment",
            expected_actual_cost_gp="120",
            new_actual_cost_gp="100",
            reason="First cycle-wide correction.",
            idempotency_key="crafting-multiple-adjustment-1",
        )
        self.assertEqual(first["actual_cost_gp"], "100")
        self.assertEqual(first["cogs_gp"], "50")

        second = adjust_closed_helm_cycle_cost(
            db_path=self.database,
            cycle_id="crafting-adjustment",
            expected_actual_cost_gp="100",
            new_actual_cost_gp="80",
            reason="Second cycle-wide correction.",
            idempotency_key="crafting-multiple-adjustment-2",
        )
        self.assertEqual(second["actual_cost_gp"], "80")
        self.assertEqual(second["cogs_gp"], "30")
        self.assertEqual(second["realized_profit_gp"], "70")

        adjustments = self.adjustment_rows("crafting-adjustment")
        self.assertEqual(len(adjustments), 2)
        self.assertEqual(
            [
                (
                    Decimal(row["old_actual_cost_gp"]),
                    Decimal(row["new_actual_cost_gp"]),
                    Decimal(row["cost_delta_gp"]),
                    Decimal(row["old_cogs_gp"]),
                    Decimal(row["new_cogs_gp"]),
                )
                for row in adjustments
            ],
            [
                (
                    Decimal("120"),
                    Decimal("100"),
                    Decimal("-20"),
                    Decimal("70"),
                    Decimal("50"),
                ),
                (
                    Decimal("100"),
                    Decimal("80"),
                    Decimal("-20"),
                    Decimal("50"),
                    Decimal("30"),
                ),
            ],
        )

        with journal_module._connection(self.database) as connection:
            current_tranches = [
                tuple(row)
                for row in connection.execute(
                    """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp
                       FROM helm_buy_tranches WHERE cycle_id='crafting-adjustment'
                       ORDER BY tranche_id"""
                ).fetchall()
            ]
        self.assertEqual(current_tranches, original_tranches)


if __name__ == "__main__":
    unittest.main()
