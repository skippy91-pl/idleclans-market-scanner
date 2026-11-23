"""Regression tests for component-level Crafting BUY accounting in HELM."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
)
from idleclans_market_flipper.journal import (
    add_helm_cycle_partial_fill,
    advance_helm_cycle_to_sell,
    close_helm_cycle,
    create_helm_cycle,
    get_helm_cycle,
)
from tools.helm_dashboard import _crafting_shopping_list, _cycle_payload


class CraftingShoppingListTests(unittest.TestCase):
    def test_expanded_dag_lists_raw_leaves_with_depth_weighted_decimal_prices(self) -> None:
        plank = CraftingRecipe(
            recipe_id="teak_plank",
            output_name="Teak plank",
            craft_time_seconds=Decimal("1"),
            inputs=(RecipeIngredient("Teak log", 2, 8),),
            output_qty=4,
            output_item_id=40,
        )
        arrows = CraftingRecipe(
            recipe_id="steel_arrow",
            output_name="Steel arrow",
            craft_time_seconds=Decimal("1"),
            inputs=(
                RecipeIngredient("Teak plank", 3, 40),
                RecipeIngredient("Steel bar", 1, 36),
            ),
            output_qty=10,
            output_item_id=45,
        )
        graph = {plank.recipe_id: plank, arrows.recipe_id: arrows}
        opportunity = {
            "recipe_id": "steel_arrow",
            "path": "expanded",
            "market_books": {
                "Teak log": {
                    "sell_levels": [
                        {"price": "10", "quantity": "2"},
                        {"price": "12", "quantity": "2"},
                    ]
                },
                "Steel bar": {
                    "sell_levels": [{"price": "20", "quantity": "4"}]
                },
            },
        }
        with patch("tools.helm_dashboard._crafting_catalog", return_value=graph):
            shopping = _crafting_shopping_list(opportunity, 2)

        self.assertEqual(
            shopping,
            [
                {
                    "item_id": 36,
                    "item_name": "Steel bar",
                    "required_qty": 2,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "20",
                },
                {
                    "item_id": 8,
                    "item_name": "Teak log",
                    "required_qty": 4,
                    "qty_per_craft": "2",
                    "est_unit_buy_price_gp": "11",
                },
            ],
        )

    def test_direct_path_lists_immediate_inputs_not_expanded_leaves(self) -> None:
        plank = CraftingRecipe(
            recipe_id="plank",
            output_name="Plank",
            craft_time_seconds=Decimal("1"),
            inputs=(RecipeIngredient("Log", 2, 8),),
            output_qty=4,
            output_item_id=40,
        )
        product = CraftingRecipe(
            recipe_id="product",
            output_name="Product",
            craft_time_seconds=Decimal("1"),
            inputs=(RecipeIngredient("Plank", 3, 40),),
            output_item_id=41,
        )
        opportunity = {
            "recipe_id": "product",
            "path": "direct",
            "market_books": {
                "Plank": {"sell_levels": [{"price": "7", "quantity": "9"}]}
            },
        }
        with patch(
            "tools.helm_dashboard._crafting_catalog",
            return_value={plank.recipe_id: plank, product.recipe_id: product},
        ):
            shopping = _crafting_shopping_list(opportunity, 3)

        self.assertEqual(len(shopping), 1)
        self.assertEqual(shopping[0]["item_id"], 40)
        self.assertEqual(shopping[0]["required_qty"], 9)
        self.assertEqual(shopping[0]["est_unit_buy_price_gp"], "7")


class ComponentBuyLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "helm.sqlite"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_component_cycle(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="multi-cycle",
            account_id="main",
            opportunity_id="crafting:multi",
            scanner="crafting",
            item_id=900,
            item_name="Crafted product",
            quantity=4,
            predicted_cost_gp="300",
            predicted_profit_gp="120",
            sell_tax_percentage="5",
            reserved_slots=1,
            started_at="2026-11-23T10:00:00Z",
            sell_units_per_cycle=10,
            ingredients=[
                {
                    "item_id": 8,
                    "item_name": "Teak log",
                    "required_qty": 8,
                    "qty_per_craft": "2",
                    "est_unit_buy_price_gp": "11",
                },
                {
                    "item_id": 36,
                    "item_name": "Steel bar",
                    "required_qty": 12,
                    "qty_per_craft": "3",
                    "est_unit_buy_price_gp": "20",
                },
            ],
        )

    def test_multiple_component_tranches_sum_cogs_and_bound_available_output(self) -> None:
        self.create_component_cycle()
        with self.assertRaisesRegex(ValueError, "ingredient_item_id is required"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost_gp="10",
            )

        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=3,
            total_cost_gp="30",
            ingredient_item_id=8,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=6,
            total_cost_gp="60",
            ingredient_item_id=36,
        )
        partial = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=1,
            total_cost_gp="12",
            ingredient_item_id=8,
        )
        partial = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=3,
            total_cost_gp="33",
            ingredient_item_id=36,
        )

        self.assertEqual(partial["filled_quantity"], 2)
        self.assertEqual(Decimal(partial["actual_cost_gp"]), Decimal("135"))
        progress = {item["item_id"]: item for item in partial["ingredients"]}
        self.assertEqual(progress[8]["bought_qty"], 4)
        self.assertEqual(progress[8]["remaining_qty"], 4)
        self.assertEqual(Decimal(progress[8]["realized_buy_cost_gp"]), Decimal("42"))
        self.assertEqual(Decimal(progress[8]["avg_unit_buy_price_gp"]), Decimal("10.5"))
        self.assertEqual(progress[36]["bought_qty"], 9)
        self.assertEqual(progress[36]["remaining_qty"], 3)

        payload = _cycle_payload(partial)
        self.assertEqual(payload["available_output_qty"], 20)
        self.assertEqual(
            Decimal(payload["break_even_sell_unit_gp"]),
            Decimal("135") / (Decimal("20") * Decimal("0.95")),
        )

        with self.assertRaisesRegex(ValueError, "explicit allow_partial confirmation"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="multi-cycle",
                sell_price_gp="12",
                quantity=15,
            )

        moved = advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="multi-cycle",
            sell_price_gp="12",
            quantity=15,
            allow_partial=True,
        )
        self.assertEqual(moved["phase"], "SELL")
        self.assertEqual(moved["sell_quantity"], 15)

        with self.assertRaisesRegex(ValueError, "must match the sum of recorded ingredient BUY tranches"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="multi-cycle",
                actual_received_net_gp="250",
                actual_cost_gp="136",
                status="FULL",
                sold_quantity=15,
                closed_at="2026-11-23T12:00:00Z",
            )

        with self.assertRaisesRegex(ValueError, "exceeds the remaining ingredient requirement"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=5,
                total_cost_gp="50",
                ingredient_item_id=8,
            )

        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="multi-cycle",
            actual_received_net_gp="250",
            actual_cost_gp="135",
            status="FULL",
            sold_quantity=15,
            closed_at="2026-11-23T12:00:00Z",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("135"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("115"))

    def test_single_ingredient_defaults_id_and_supports_non_one_to_one_ratio(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="single-component",
            account_id="main",
            opportunity_id="crafting:single",
            scanner="crafting",
            item_id=901,
            item_name="Iron arrow",
            quantity=4,
            predicted_cost_gp="100",
            predicted_profit_gp="40",
            sell_tax_percentage="10",
            sell_units_per_cycle=10,
            ingredients=[
                {
                    "item_id": 35,
                    "item_name": "Iron bar",
                    "required_qty": 12,
                    "qty_per_craft": "3",
                    "est_unit_buy_price_gp": "5",
                }
            ],
        )
        partial = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="single-component",
            quantity=6,
            total_cost_gp="30",
        )
        self.assertEqual(partial["filled_quantity"], 2)
        self.assertEqual(partial["ingredients"][0]["bought_qty"], 6)
        self.assertEqual(partial["ingredients"][0]["remaining_qty"], 6)
        moved = advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="single-component",
            sell_price_gp="8",
            allow_partial=True,
        )
        self.assertEqual(moved["sell_quantity"], 20)

    def test_legacy_cycle_without_ingredients_keeps_original_partial_buy_contract(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="legacy-crafting",
            account_id="main",
            opportunity_id="crafting:legacy",
            scanner="crafting",
            item_id=902,
            item_name="Legacy product",
            quantity=5,
            predicted_cost_gp="500",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        updated = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="legacy-crafting",
            quantity=2,
            total_cost_gp="200",
        )
        self.assertEqual(updated["filled_quantity"], 2)
        self.assertEqual(Decimal(updated["actual_cost_gp"]), Decimal("200"))
        self.assertIsNone(updated["ingredients"])
        self.assertEqual(get_helm_cycle("legacy-crafting", db_path=self.database)["filled_quantity"], 2)


if __name__ == "__main__":
    unittest.main()
