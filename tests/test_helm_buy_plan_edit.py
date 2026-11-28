from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.journal import (
    CycleConflictError,
    add_helm_cycle_partial_fill,
    advance_helm_cycle_to_sell,
    create_helm_cycle,
    edit_active_helm_cycle_buy_plan,
)


class ActiveBuyPlanEditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "journal.sqlite"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_flipper_cycle(self) -> dict[str, object]:
        return create_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-cycle",
            account_id="main",
            opportunity_id="flipper:item-1",
            scanner="flipper",
            item_id=1,
            item_name="Item",
            quantity=10,
            predicted_cost_gp="1000.50",
            predicted_profit_gp="250.25",
            sell_tax_percentage="0.05",
            reserved_slots=2,
        )

    def create_crafting_cycle(self) -> dict[str, object]:
        return create_helm_cycle(
            db_path=self.database,
            cycle_id="crafting-cycle",
            account_id="main",
            opportunity_id="crafting:recipe-1",
            scanner="crafting",
            item_id=None,
            item_name="Crafted Item",
            quantity=10,
            predicted_cost_gp="100.00",
            predicted_profit_gp="50.00",
            sell_tax_percentage="0.05",
            reserved_slots=2,
            ingredients=[
                {
                    "item_id": 11,
                    "item_name": "Oak",
                    "required_qty": 20,
                    "qty_per_craft": "2",
                    "est_unit_buy_price_gp": "2.50",
                },
                {
                    "item_id": 12,
                    "item_name": "Resin",
                    "required_qty": 5,
                    "qty_per_craft": "0.5",
                    "est_unit_buy_price_gp": "4.00",
                },
            ],
        )

    def test_flipper_quantity_edit_scales_forecasts_and_preserves_actual_accounting(self) -> None:
        self.create_flipper_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=3,
            total_cost_gp="78.25",
        )

        updated = edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="flipper-cycle",
            expected_quantity=10,
            quantity=5,
        )

        self.assertEqual(updated["quantity"], 5)
        self.assertEqual(updated["filled_quantity"], 3)
        self.assertEqual(updated["predicted_cost_gp"], "500.250")
        self.assertEqual(updated["predicted_profit_gp"], "125.125")
        self.assertEqual(updated["actual_cost_gp"], "78.25")
        self.assertEqual(updated["reserved_slots"], 2)

    def test_crafting_edit_recalculates_requirements_from_decimal_ratio_and_keeps_tranches(self) -> None:
        self.create_crafting_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-cycle",
            quantity=4,
            total_cost_gp="8.00",
            ingredient_item_id=11,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-cycle",
            quantity=1,
            total_cost_gp="4.00",
            ingredient_item_id=12,
        )

        updated = edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="crafting-cycle",
            expected_quantity=10,
            quantity=4,
        )

        ingredients = updated["ingredients"]
        assert isinstance(ingredients, list)
        self.assertEqual([row["required_qty"] for row in ingredients], [8, 2])
        self.assertEqual([row["qty_per_craft"] for row in ingredients], ["2", "0.5"])
        self.assertEqual(updated["filled_quantity"], 2)
        self.assertEqual(updated["actual_cost_gp"], "12.00")
        self.assertEqual(updated["predicted_cost_gp"], "40.000")
        self.assertEqual(updated["predicted_profit_gp"], "20.000")
        self.assertEqual(updated["reserved_slots"], 2)
        raw = updated.get("ingredients_json")
        if raw is not None:
            self.assertEqual(json.loads(str(raw))[0]["required_qty"], 8)

    def test_crafting_edit_rounds_required_units_up_and_rejects_existing_overbuy_atomically(self) -> None:
        self.create_crafting_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-cycle",
            quantity=8,
            total_cost_gp="16.00",
            ingredient_item_id=11,
        )
        before = edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="crafting-cycle",
            expected_quantity=10,
            quantity=10,
        )
        self.assertEqual(before["quantity"], 10)
        with self.assertRaisesRegex(ValueError, "already bought"):
            edit_active_helm_cycle_buy_plan(
                db_path=self.database,
                cycle_id="crafting-cycle",
                expected_quantity=10,
                quantity=3,
            )
        after = edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="crafting-cycle",
            expected_quantity=10,
            quantity=10,
        )
        self.assertEqual(after["quantity"], 10)
        self.assertEqual(after["actual_cost_gp"], "16.00")

    def test_decimal_fractional_requirement_rounds_up_and_keeps_ratio_consistent(self) -> None:
        self.create_crafting_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-cycle",
            quantity=6,
            total_cost_gp="12.00",
            ingredient_item_id=11,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="crafting-cycle",
            quantity=2,
            total_cost_gp="8.00",
            ingredient_item_id=12,
        )

        updated = edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="crafting-cycle",
            expected_quantity=10,
            quantity=3,
        )

        ingredients = updated["ingredients"]
        assert isinstance(ingredients, list)
        self.assertEqual([row["required_qty"] for row in ingredients], [6, 2])
        self.assertEqual(ingredients[1]["qty_per_craft"], "0.6666666666666666666666666667")
        self.assertEqual(updated["filled_quantity"], 3)
        expanded = edit_active_helm_cycle_buy_plan(
            db_path=self.database,
            cycle_id="crafting-cycle",
            expected_quantity=3,
            quantity=6,
        )
        expanded_ingredients = expanded["ingredients"]
        assert isinstance(expanded_ingredients, list)
        self.assertEqual([row["required_qty"] for row in expanded_ingredients], [12, 4])

    def test_quantity_cannot_be_lower_than_completed_buy_and_stale_cas_conflicts(self) -> None:
        self.create_flipper_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=3,
            total_cost_gp="78.25",
        )
        with self.assertRaisesRegex(ValueError, "already filled"):
            edit_active_helm_cycle_buy_plan(
                db_path=self.database,
                cycle_id="flipper-cycle",
                expected_quantity=10,
                quantity=2,
            )
        with self.assertRaises(CycleConflictError):
            edit_active_helm_cycle_buy_plan(
                db_path=self.database,
                cycle_id="flipper-cycle",
                expected_quantity=9,
                quantity=5,
            )

    def test_only_active_buy_cycles_can_be_edited_and_quantity_is_strict_integer(self) -> None:
        self.create_flipper_cycle()
        with self.assertRaises(ValueError):
            edit_active_helm_cycle_buy_plan(
                db_path=self.database,
                cycle_id="flipper-cycle",
                expected_quantity=10,
                quantity=True,  # type: ignore[arg-type]
            )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-cycle",
            quantity=1,
            total_cost_gp="25.00",
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="flipper-cycle",
            sell_price_gp="200",
        )
        with self.assertRaises(CycleConflictError):
            edit_active_helm_cycle_buy_plan(
                db_path=self.database,
                cycle_id="flipper-cycle",
                expected_quantity=10,
                quantity=5,
            )


if __name__ == "__main__":
    unittest.main()
