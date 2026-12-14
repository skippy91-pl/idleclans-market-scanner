from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper import journal as journal_module
from idleclans_market_flipper.journal import (
    append_event,
    create_helm_cycle,
    create_offer,
    init_helm_ledger,
    init_journal,
)


class JournalGuardCoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "journal.sqlite"
        init_journal(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_offer(
        self,
        offer_id: str,
        *,
        cycle_id: str = "cycle",
        quantity: int = 2,
    ) -> None:
        create_offer(
            db_path=self.database,
            offer_id=offer_id,
            cycle_id=cycle_id,
            item_id=42,
            side="BUY",
            limit_price=10,
            quantity=quantity,
            listed_at="2026-12-01T10:00:00Z",
        )

    def test_journal_rejects_invalid_schema_offer_and_event_inputs(self) -> None:
        future_database = Path(self.temporary.name) / "future.sqlite"
        with sqlite3.connect(future_database) as connection:
            connection.execute("PRAGMA user_version=999")
        with self.assertRaisesRegex(RuntimeError, "newer than this application supports"):
            init_journal(future_database)

        invalid_offers = (
            {"offer_id": "", "cycle_id": "cycle", "item_id": 42, "side": "BUY"},
            {"offer_id": "offer", "cycle_id": "", "item_id": 42, "side": "BUY"},
            {"offer_id": "offer", "cycle_id": "cycle", "item_id": True, "side": "BUY"},
            {"offer_id": "offer", "cycle_id": "cycle", "item_id": 42, "side": "HOLD"},
        )
        for values in invalid_offers:
            with self.subTest(values=values), self.assertRaises(ValueError):
                create_offer(
                    db_path=self.database,
                    limit_price=10,
                    quantity=1,
                    **values,
                )

        self.create_offer("base")
        invalid_events = (
            ("UNKNOWN", None, 0, None, "event_type"),
            ("PRICE_CHANGED", None, 0, None, "PRICE_CHANGED requires"),
            ("PARTIAL_FILL", None, 0, None, "positive fill_quantity_delta"),
            ("CANCELLED", None, 0, 1, "actual_gold_delta is allowed"),
        )
        for event_type, price, quantity, gold_delta, message in invalid_events:
            with self.subTest(event_type=event_type), self.assertRaisesRegex(
                ValueError,
                message,
            ):
                append_event(
                    db_path=self.database,
                    offer_id="base",
                    event_type=event_type,
                    event_at="2026-12-01T10:05:00Z",
                    limit_price=price,
                    fill_quantity_delta=quantity,
                    actual_gold_delta=gold_delta,
                )

        with self.assertRaisesRegex(ValueError, "Unknown offer_id"):
            append_event(
                db_path=self.database,
                offer_id="missing",
                event_type="CANCELLED",
                event_at="2026-12-01T10:05:00Z",
            )
        with self.assertRaisesRegex(ValueError, "must not precede listing"):
            append_event(
                db_path=self.database,
                offer_id="base",
                event_type="CANCELLED",
                event_at="2026-12-01T09:59:00Z",
            )

    def test_journal_rejects_invalid_event_transitions_and_settlement_order(self) -> None:
        self.create_offer("partial-full", quantity=1)
        with self.assertRaisesRegex(ValueError, "Use COMPLETED"):
            append_event(
                db_path=self.database,
                offer_id="partial-full",
                event_type="PARTIAL_FILL",
                event_at="2026-12-01T10:05:00Z",
                fill_quantity_delta=1,
            )

        self.create_offer("completed-partial", quantity=2)
        with self.assertRaisesRegex(ValueError, "COMPLETED must account"):
            append_event(
                db_path=self.database,
                offer_id="completed-partial",
                event_type="COMPLETED",
                event_at="2026-12-01T10:05:00Z",
                fill_quantity_delta=1,
            )

        self.create_offer("cancel-with-fill", quantity=2)
        with self.assertRaisesRegex(ValueError, "CANCELLED cannot change"):
            append_event(
                db_path=self.database,
                offer_id="cancel-with-fill",
                event_type="CANCELLED",
                event_at="2026-12-01T10:05:00Z",
                fill_quantity_delta=1,
            )

        self.create_offer("price-with-fill", quantity=2)
        with self.assertRaisesRegex(ValueError, "PRICE_CHANGED cannot change"):
            append_event(
                db_path=self.database,
                offer_id="price-with-fill",
                event_type="PRICE_CHANGED",
                event_at="2026-12-01T10:05:00Z",
                limit_price=11,
                fill_quantity_delta=1,
            )

        self.create_offer("out-of-order")
        append_event(
            db_path=self.database,
            offer_id="out-of-order",
            event_type="PRICE_CHANGED",
            event_at="2026-12-01T10:10:00Z",
            limit_price=11,
        )
        with self.assertRaisesRegex(ValueError, "must not precede listing"):
            append_event(
                db_path=self.database,
                offer_id="out-of-order",
                event_type="CANCELLED",
                event_at="2026-12-01T10:09:00Z",
            )

        self.create_offer("terminal")
        append_event(
            db_path=self.database,
            offer_id="terminal",
            event_type="CANCELLED",
            event_at="2026-12-01T10:05:00Z",
        )
        with self.assertRaisesRegex(ValueError, "already CANCELLED"):
            append_event(
                db_path=self.database,
                offer_id="terminal",
                event_type="PARTIAL_FILL",
                event_at="2026-12-01T10:06:00Z",
                fill_quantity_delta=1,
            )
        append_event(
            db_path=self.database,
            offer_id="terminal",
            event_type="COLLECTED",
            event_at="2026-12-01T10:07:00Z",
            actual_gold_delta=-10,
        )

        self.create_offer("collected-first")
        append_event(
            db_path=self.database,
            offer_id="collected-first",
            event_type="COLLECTED",
            event_at="2026-12-01T10:05:00Z",
            actual_gold_delta=-10,
        )
        with self.assertRaisesRegex(ValueError, "after a COLLECTED total settlement"):
            append_event(
                db_path=self.database,
                offer_id="collected-first",
                event_type="PARTIAL_FILL",
                event_at="2026-12-01T10:06:00Z",
                fill_quantity_delta=1,
                actual_gold_delta=-10,
            )

    def test_journal_report_helpers_cover_open_zero_fill_and_bad_duration(self) -> None:
        settled, deltas = journal_module._offer_settlement(
            {"filled_quantity": 0},
            [
                {
                    "actual_gold_delta": -10,
                    "event_type": "COLLECTED",
                    "fill_quantity_delta": 0,
                }
            ],
        )
        self.assertTrue(settled)
        self.assertEqual(deltas, [-10.0])

        collected, collected_deltas = journal_module._offer_settlement(
            {"filled_quantity": 1},
            [
                {
                    "actual_gold_delta": 12,
                    "event_type": "COLLECTED",
                    "fill_quantity_delta": 0,
                }
            ],
        )
        self.assertTrue(collected)
        self.assertEqual(collected_deltas, [12.0])

        self.assertEqual(journal_module._cycle_slot_hours([], False), 0.0)
        with self.assertRaisesRegex(RuntimeError, "Negative offer duration"):
            journal_module._cycle_slot_hours(
                [
                    {
                        "offer_id": "negative-duration",
                        "listed_at": "2026-12-01T11:00:00Z",
                        "closed_at": "2026-12-01T10:00:00Z",
                    }
                ],
                True,
            )
        self.assertEqual(
            journal_module._cycle_status(True, False, True, True),
            "open_offers",
        )

        self.create_offer("still-open")
        report = journal_module.build_journal_report(self.database)
        self.assertEqual(report["cycles"][0]["status"], "open_offers")
        self.assertIsNone(report["cycles"][0]["active_slot_hours"])

    def test_helm_schema_readiness_helpers_fail_closed(self) -> None:
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            self.assertFalse(journal_module._helm_flipper_buy_ledger_ready(connection))
            self.assertFalse(journal_module._helm_buy_tranches_schema_is_current(connection))

            connection.execute(
                "CREATE TABLE helm_flipper_buy_fills (fill_id TEXT PRIMARY KEY)"
            )
            self.assertFalse(journal_module._helm_flipper_buy_ledger_ready(connection))
            connection.execute("DROP TABLE helm_flipper_buy_fills")
            connection.execute("CREATE TABLE helm_cycles (cycle_id TEXT PRIMARY KEY)")
            connection.execute(
                """CREATE TABLE helm_flipper_buy_fills (
                    fill_id TEXT PRIMARY KEY,
                    cycle_id TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    total_cost_gp TEXT NOT NULL,
                    occurred_at TEXT,
                    recorded_at TEXT NOT NULL,
                    event_source TEXT NOT NULL,
                    reason TEXT,
                    evidence TEXT,
                    idempotency_key TEXT NOT NULL
                )"""
            )
            self.assertFalse(journal_module._helm_flipper_buy_ledger_ready(connection))

            connection.execute("DROP TABLE helm_flipper_buy_fills")
            connection.execute(
                """CREATE TABLE helm_flipper_buy_fills (
                    fill_id TEXT PRIMARY KEY,
                    cycle_id TEXT NOT NULL REFERENCES helm_cycles(cycle_id),
                    quantity INTEGER NOT NULL,
                    total_cost_gp TEXT NOT NULL,
                    occurred_at TEXT,
                    recorded_at TEXT NOT NULL,
                    event_source TEXT NOT NULL,
                    reason TEXT,
                    evidence TEXT,
                    idempotency_key TEXT NOT NULL
                )"""
            )
            connection.execute(
                "CREATE UNIQUE INDEX wrong_idempotency ON helm_flipper_buy_fills(cycle_id, event_source)"
            )
            self.assertFalse(journal_module._helm_flipper_buy_ledger_ready(connection))
            connection.execute("DROP INDEX wrong_idempotency")
            connection.execute(
                """CREATE UNIQUE INDEX valid_idempotency
                   ON helm_flipper_buy_fills(cycle_id, event_source, idempotency_key)"""
            )
            self.assertFalse(journal_module._helm_flipper_buy_ledger_ready(connection))

            trigger_names = (
                "trg_helm_flipper_buy_fills_flipper_only",
                "trg_helm_flipper_buy_fills_require_reconciliation_evidence",
                "trg_helm_flipper_buy_fills_no_update",
                "trg_helm_flipper_buy_fills_no_delete",
            )
            for name in trigger_names:
                connection.execute(
                    f"CREATE TRIGGER {name} BEFORE INSERT ON helm_flipper_buy_fills BEGIN SELECT 1; END"
                )
            self.assertTrue(journal_module._helm_flipper_buy_ledger_ready(connection))

            connection.execute(
                """CREATE TABLE helm_buy_tranches (
                    tranche_id INTEGER PRIMARY KEY,
                    cycle_id TEXT NOT NULL,
                    ingredient_item_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    total_cost_gp TEXT NOT NULL,
                    bought_at TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    reason TEXT,
                    evidence TEXT,
                    idempotency_key TEXT
                )"""
            )
            self.assertFalse(journal_module._helm_buy_tranches_schema_is_current(connection))
            connection.execute("DROP TABLE helm_buy_tranches")
            connection.execute(
                """CREATE TABLE helm_buy_tranches (
                    tranche_id INTEGER PRIMARY KEY,
                    cycle_id TEXT NOT NULL,
                    ingredient_item_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    total_cost_gp TEXT NOT NULL,
                    bought_at TEXT,
                    recorded_at TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    reason TEXT,
                    evidence TEXT,
                    idempotency_key TEXT
                )"""
            )
            self.assertTrue(journal_module._helm_buy_tranches_schema_is_current(connection))
            self.assertFalse(journal_module._helm_cost_adjustments_ready(connection))
            journal_module._create_helm_cost_adjustments_ledger(connection)
            self.assertTrue(journal_module._helm_cost_adjustments_ready(connection))
            journal_module._create_helm_sell_ledger(connection)
            with self.assertRaisesRegex(
                RuntimeError,
                "invalid cycle reopen audit ledger",
            ):
                journal_module._validate_helm_ledger_integrity(connection)
            journal_module._create_helm_cycle_reopen_ledger(connection)
            self.assertTrue(journal_module._helm_cycle_reopen_ledger_ready(connection))

            connection.execute("DROP TRIGGER trg_helm_cycle_reopen_events_no_update")
            self.assertFalse(journal_module._helm_cycle_reopen_ledger_ready(connection))
            journal_module._create_helm_cycle_reopen_ledger(connection)
            connection.execute("DROP TRIGGER trg_helm_cycle_reopen_events_no_delete")
            self.assertFalse(journal_module._helm_cycle_reopen_ledger_ready(connection))
            journal_module._create_helm_cycle_reopen_ledger(connection)
            self.assertTrue(journal_module._helm_cycle_reopen_ledger_ready(connection))

            connection.execute("DROP TABLE helm_cycle_reopen_events")
            connection.execute(
                """CREATE TABLE helm_cycle_reopen_events (
                    reopen_event_id TEXT PRIMARY KEY,
                    cycle_id TEXT,
                    previous_status TEXT,
                    previous_closed_at TEXT,
                    reopened_at_utc TEXT,
                    previous_phase TEXT,
                    previous_sell_quantity INTEGER,
                    previous_sell_price_gp TEXT,
                    previous_sold_quantity INTEGER,
                    previous_actual_received_net_gp TEXT,
                    previous_actual_cost_gp TEXT,
                    previous_cogs_gp TEXT,
                    previous_realized_profit_gp TEXT,
                    previous_realized_roi_pct TEXT,
                    previous_slot_hours TEXT,
                    previous_realized_gp_per_hour TEXT,
                    previous_forecast_deviation_gp TEXT,
                    previous_forecast_deviation_pct TEXT,
                    reason TEXT
                )"""
            )
            connection.execute(
                """CREATE TRIGGER trg_helm_cycle_reopen_events_no_update
                   BEFORE UPDATE ON helm_cycle_reopen_events BEGIN SELECT 1; END"""
            )
            connection.execute(
                """CREATE TRIGGER trg_helm_cycle_reopen_events_no_delete
                   BEFORE DELETE ON helm_cycle_reopen_events BEGIN SELECT 1; END"""
            )
            self.assertFalse(journal_module._helm_cycle_reopen_ledger_ready(connection))
            connection.execute("DROP TABLE helm_cycle_reopen_events")
            connection.execute(
                "CREATE TABLE helm_cycle_reopen_events (reopen_event_id TEXT PRIMARY KEY)"
            )
            self.assertFalse(journal_module._helm_cycle_reopen_ledger_ready(connection))
            connection.execute("DROP TABLE helm_cycle_reopen_events")
            journal_module._create_helm_cycle_reopen_ledger(connection)
            journal_module._validate_helm_ledger_integrity(connection)

            connection.execute("DROP TRIGGER trg_helm_flipper_buy_fills_no_delete")
            with self.assertRaisesRegex(RuntimeError, "without a valid Flipper BUY ledger"):
                journal_module._validate_helm_ledger_integrity(connection)

            connection.execute(
                """CREATE TRIGGER trg_helm_flipper_buy_fills_no_delete
                   BEFORE INSERT ON helm_flipper_buy_fills BEGIN SELECT 1; END"""
            )
            connection.execute("DROP TABLE helm_buy_tranches")
            connection.execute(
                "CREATE TABLE helm_buy_tranches (tranche_id INTEGER PRIMARY KEY)"
            )
            with self.assertRaisesRegex(RuntimeError, "invalid Crafting BUY tranche ledger"):
                journal_module._validate_helm_ledger_integrity(connection)
        finally:
            connection.close()

    def test_flipper_snapshot_rejects_corrupt_event_rows_and_normalizers_fail_closed(self) -> None:
        init_helm_ledger(self.database)
        for cycle_id in ("invalid-quantity", "invalid-cost", "invalid-source"):
            create_helm_cycle(
                db_path=self.database,
                cycle_id=cycle_id,
                account_id="main",
                opportunity_id=cycle_id,
                scanner="flipper",
                item_id=42,
                item_name="Ledger guard item",
                quantity=2,
                predicted_cost_gp="20",
                predicted_profit_gp="5",
                sell_tax_percentage="5",
                started_at="2026-12-01T10:00:00Z",
            )

        invalid_rows = (
            ("invalid-quantity", 0, "10", "OBSERVED_FILL"),
            ("invalid-cost", 1, "NaN", "OBSERVED_FILL"),
            ("invalid-source", 1, "10", "UNSUPPORTED_SOURCE"),
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute("PRAGMA ignore_check_constraints=ON")
            for cycle_id, quantity, cost, source in invalid_rows:
                connection.execute(
                    """INSERT INTO helm_flipper_buy_fills (
                        fill_id,cycle_id,quantity,total_cost_gp,occurred_at,
                        recorded_at,event_source,reason,evidence,idempotency_key
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        f"bad-{cycle_id}",
                        cycle_id,
                        quantity,
                        cost,
                        "2026-12-01T10:01:00Z",
                        "2026-12-01T10:02:00Z",
                        source,
                        None,
                        None,
                        f"key-{cycle_id}",
                    ),
                )

        expected_errors = (
            ("invalid-quantity", "invalid quantity"),
            ("invalid-cost", "invalid Decimal cost"),
            ("invalid-source", "unsupported event source"),
        )
        for cycle_id, message in expected_errors:
            with (
                journal_module._connection(self.database) as connection,
                self.assertRaisesRegex(RuntimeError, message),
            ):
                journal_module._flipper_buy_ledger_snapshot(connection, cycle_id)

        self.assertEqual(journal_module._flipper_buy_cost_source(set()), "UNKNOWN")
        self.assertEqual(
            journal_module._flipper_buy_cost_source({"MANUAL_ENTRY"}),
            "MANUAL_BUY",
        )
        self.assertEqual(
            journal_module._flipper_buy_cost_source({"OBSERVED_FILL"}),
            "FLIPPER_BUY_FILLS",
        )
        self.assertEqual(
            journal_module._flipper_buy_cost_source(
                {"MANUAL_ENTRY", "OBSERVED_FILL"}
            ),
            "MIXED",
        )
        self.assertTrue(journal_module._normalize_buy_fill_idempotency_key(None))
        with self.assertRaisesRegex(ValueError, "must be a string"):
            journal_module._normalize_buy_fill_idempotency_key(123)
        for value in (" ", "x" * 129):
            with self.subTest(value_length=len(value)), self.assertRaisesRegex(
                ValueError,
                "1..128",
            ):
                journal_module._normalize_buy_fill_idempotency_key(value)


if __name__ == "__main__":
    unittest.main()
