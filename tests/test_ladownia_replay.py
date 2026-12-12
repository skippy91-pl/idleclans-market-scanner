Warning: content was declared with const; use let for reassignable variables.
"""Offline replay and property checks for the HELM inventory advisor."""

from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from hypothesis import given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from tools.helm_inventory import init_inventory, sell_inventory, undo_sale, upsert_inventory
from tools.replay_ladownia import replay_manifest


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests" / "fixtures" / "ladownia_replay" / "manifest.json"


class LadowniaReplayTests(unittest.TestCase):
    def test_manifest_verifies_synthetic_sources_and_reports_only_defined_metrics(self) -> None:
        report = replay_manifest(MANIFEST)
        self.assertEqual(report["source_type"], "synthetic")
        self.assertEqual(report["scenario_count"], 13)
        self.assertIsNone(report["metrics"]["prediction_accuracy"])
        self.assertEqual(sum(report["metrics"]["data_status_counts"].values()), 13)
        self.assertTrue(any("different measures" in row for row in report["limitations"]))

    def test_replay_is_deterministic_for_identical_fixture_bytes(self) -> None:
        first = replay_manifest(MANIFEST)
        second = replay_manifest(MANIFEST)
        self.assertEqual(first["trace_sha256"], second["trace_sha256"])
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))

    def test_partial_depth_zero_missing_and_no_lookahead_are_explicit(self) -> None:
        report = replay_manifest(MANIFEST)
        by_id = {row["scenario_id"]: row["candidate"] for row in report["scenarios"]}
        partial = by_id["F2-partial-bid-coverage"]
        self.assertEqual(partial["covered_quantity"], 180)
        self.assertEqual(partial["uncovered_quantity"], 320)
        self.assertEqual(partial["liquidity_status"], "PARTIAL")
        missing = by_id["F4-history-missing"]
        zero = by_id["F4-zero-volume-is-not-missing"]
        self.assertEqual(missing["history_status"], "MISSING")
        self.assertEqual(zero["history_status"], "OK")
        self.assertEqual(zero["trade_volume_1d"], "0")
        lookahead = by_id["F8-no-lookahead"]
        self.assertEqual(lookahead["history_sample_count"], 1)
        self.assertEqual(lookahead["trade_volume_1d"], "100")
        self.assertEqual(lookahead["estimated_patient_net_gp"], "950.00")

    def test_bucket_average_candidate_does_not_inherit_ask_percentile(self) -> None:
        report = replay_manifest(MANIFEST)
        item = next(row for row in report["scenarios"]
                    if row["scenario_id"] == "F7-bucket-average-not-trade-percentile")
        self.assertEqual(item["baseline"]["ask_p75_reference_gp"], "10000")
        self.assertEqual(item["candidate"]["historical_bucket_mean_gross_gp"], "109.8901098901098901098901099")
        self.assertIsNone(item["candidate"].get("p75"))

    @given(
        quantity=st.integers(min_value=0, max_value=10000),
        bid_quantity=st.integers(min_value=0, max_value=10000),
        tax=st.decimals(min_value=0, max_value=1, places=3, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=80, deadline=None)
    def test_sweep_coverage_and_net_proceeds_properties(self, quantity, bid_quantity, tax):
        from tools.helm_inventory import liquidation_advice

        result = liquidation_advice(
            quantity=quantity, bids=[{"price": "100", "quantity": bid_quantity}],
            tax=Decimal(tax), history={"status": "MISSING", "buckets": []},
            profile="FAST CASH", book_status="fresh", now=None,
        )
        self.assertLessEqual(result["covered_quantity"], quantity)
        self.assertGreaterEqual(result["covered_quantity"], 0)
        if result["quick_liquidation_covered_net_gp"] is not None:
            self.assertLessEqual(
                result["quick_liquidation_covered_net_gp"],
                Decimal(result["covered_quantity"]) * Decimal("100"),
            )

    @given(
        quantity=st.integers(min_value=1, max_value=1000),
        bid_price=st.integers(min_value=1, max_value=10000),
        bid_quantity=st.integers(min_value=1, max_value=1000),
        low_tax=st.decimals(min_value=Decimal("0"), max_value=Decimal("0.99"), places=2),
        increment=st.decimals(min_value=Decimal("0"), max_value=Decimal("0.01"), places=2),
    )
    @settings(max_examples=80, deadline=None)
    def test_higher_tax_never_increases_quick_liquidation_value(
        self, quantity, bid_price, bid_quantity, low_tax, increment
    ):
        from tools.helm_inventory import liquidation_advice

        high_tax = min(Decimal("1"), Decimal(low_tax) + Decimal(increment))
        kwargs = {"quantity": quantity, "bids": [{"price": bid_price, "quantity": bid_quantity}],
                  "history": {"status": "MISSING", "buckets": []},
                  "profile": "FAST CASH", "book_status": "fresh"}
        low = liquidation_advice(**kwargs, tax=Decimal(low_tax))
        high = liquidation_advice(**kwargs, tax=high_tax)
        self.assertLessEqual(high["quick_liquidation_covered_net_gp"], low["quick_liquidation_covered_net_gp"])


class InventoryLedgerMachine(RuleBasedStateMachine):
    """Exercise correction, partial sale and Undo in isolated temporary storage."""

    def __init__(self):
        super().__init__()
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "helm.sqlite"
        init_inventory(self.db_path)
        self.quantity = 0
        self.sales: list[dict[str, object]] = []

    @rule(quantity=st.integers(min_value=0, max_value=100))
    def correct_quantity(self, quantity):
        upsert_inventory(self.db_path, 42, "Single aggregate", quantity)
        self.quantity = quantity

    @precondition(lambda self: self.quantity > 0)
    @rule(offset=st.integers(min_value=0, max_value=99))
    def sell_part(self, offset):
        quantity = min(self.quantity, 1 + offset)
        sale_id = sell_inventory(self.db_path, 42, quantity, "0", Decimal("0.05"))
        self.quantity -= quantity
        self.sales.append({"id": sale_id, "quantity": quantity, "undone": False})

    @precondition(lambda self: any(not sale["undone"] for sale in self.sales))
    @rule(index=st.integers(min_value=0, max_value=100))
    def undo_sale_once(self, index):
        open_sales = [sale for sale in self.sales if not sale["undone"]]
        sale = open_sales[index % len(open_sales)]
        assert undo_sale(self.db_path, int(sale["id"]))
        self.quantity += int(sale["quantity"])
        sale["undone"] = True
        assert not undo_sale(self.db_path, int(sale["id"]))

    @invariant()
    def quantity_matches_aggregate_row(self):
        import sqlite3

        with sqlite3.connect(self.db_path) as connection:
            row = connection.execute(
                "SELECT quantity FROM player_inventory WHERE item_id=42"
            ).fetchone()
            prohibited = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND "
                "(name LIKE '%lot%' OR name LIKE '%source%' OR name LIKE '%origin%')"
            ).fetchall()
        assert (int(row[0]) if row else 0) == self.quantity
        assert prohibited == []

    def teardown(self):
        self.temp.cleanup()


TestInventoryLedgerMachine = InventoryLedgerMachine.TestCase
TestInventoryLedgerMachine.settings = settings(max_examples=30, stateful_step_count=20, deadline=None)
