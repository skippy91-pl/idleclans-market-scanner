"""Regression tests for component-level Crafting BUY accounting in HELM."""

from __future__ import annotations

import sqlite3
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
    _add_helm_cycle_component_buy,
    _connection,
    _parse_cycle_ingredients,
    add_helm_cycle_partial_fill,
    add_helm_cycle_partial_sell,
    advance_helm_cycle_to_sell,
    close_helm_cycle,
    create_helm_cycle,
    get_helm_cycle,
    reconcile_helm_cycle_buy,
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

    def test_legacy_crafting_payload_preserves_recorded_cost_without_confirmed_tranches(self) -> None:
        legacy_cycle = {
            "ingredients": [
                {
                    "item_id": 8,
                    "required_qty": 8,
                    "bought_qty": 0,
                    "realized_buy_cost_gp": "0",
                },
                {
                    "item_id": 36,
                    "required_qty": 12,
                    "bought_qty": 0,
                    "realized_buy_cost_gp": "0",
                },
            ],
            "quantity": 4,
            "filled_quantity": 0,
            "actual_cost_gp": "90",
            "cost_source": "UNKNOWN",
            "buy_tranches": [],
            "sold_quantity": 0,
            "sell_units_per_cycle": 10,
            "sell_tax_percentage": "5",
        }

        payload = _cycle_payload(legacy_cycle)

        self.assertEqual(Decimal(payload["purchases_total_gp"]), Decimal("90"))
        self.assertEqual(Decimal(payload["cogs_consumed_gp"]), Decimal("0"))
        self.assertEqual(Decimal(payload["component_inventory_gp"]), Decimal("90"))
        self.assertEqual(Decimal(payload["finished_goods_inventory_gp"]), Decimal("0"))
        self.assertEqual(Decimal(payload["inventory_left_gp"]), Decimal("90"))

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
        self.assertEqual(Decimal(payload["purchases_total_gp"]), Decimal("135"))
        self.assertEqual(Decimal(payload["cogs_consumed_gp"]), Decimal("104"))
        self.assertEqual(Decimal(payload["component_inventory_gp"]), Decimal("31"))
        self.assertEqual(Decimal(payload["finished_goods_inventory_gp"]), Decimal("104"))
        self.assertEqual(Decimal(payload["inventory_left_gp"]), Decimal("135"))
        self.assertEqual(
            Decimal(payload["break_even_sell_unit_gp"]),
            Decimal("104") / (Decimal("20") * Decimal("0.95")),
        )

        with self.assertRaisesRegex(ValueError, "exceeds the remaining ingredient requirement"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=5,
                total_cost_gp="50",
                ingredient_item_id=8,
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
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("135"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("78"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("172"))
        closed_payload = _cycle_payload(closed)
        self.assertEqual(Decimal(closed_payload["purchases_total_gp"]), Decimal("135"))
        self.assertEqual(Decimal(closed_payload["cogs_consumed_gp"]), Decimal("104"))
        self.assertEqual(Decimal(closed_payload["cogs_sold_gp"]), Decimal("78"))
        self.assertEqual(Decimal(closed_payload["component_inventory_gp"]), Decimal("31"))
        self.assertEqual(Decimal(closed_payload["finished_goods_inventory_gp"]), Decimal("26"))
        self.assertEqual(Decimal(closed_payload["inventory_left_gp"]), Decimal("57"))

    def test_component_close_uses_recorded_tranches_when_cost_cache_is_missing(self) -> None:
        self.create_component_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=8,
            total_cost_gp="88",
            ingredient_item_id=8,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=12,
            total_cost_gp="240",
            ingredient_item_id=36,
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="multi-cycle",
            sell_price_gp="12",
            quantity=40,
        )
        with _connection(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL WHERE cycle_id=?",
                ("multi-cycle",),
            )

        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="multi-cycle",
            actual_received_net_gp="450",
            status="FULL",
            sold_quantity=40,
        )
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("328"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("328"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("122"))

    def test_component_close_rejects_missing_actual_buy_cost(self) -> None:
        self.create_component_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=8,
            total_cost_gp="88",
            ingredient_item_id=8,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=12,
            total_cost_gp="240",
            ingredient_item_id=36,
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="multi-cycle",
            sell_price_gp="12",
            quantity=40,
        )
        with _connection(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL WHERE cycle_id=?",
                ("multi-cycle",),
            )
            connection.execute(
                "DELETE FROM helm_buy_tranches WHERE cycle_id=?",
                ("multi-cycle",),
            )

        with self.assertRaisesRegex(ValueError, "actual component BUY cost is missing"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="multi-cycle",
                actual_received_net_gp="450",
                status="FULL",
                sold_quantity=40,
            )

        with _connection(self.database) as connection:
            row = connection.execute(
                "SELECT status,actual_cost_gp,actual_received_net_gp,closed_at "
                "FROM helm_cycles WHERE cycle_id=?",
                ("multi-cycle",),
            ).fetchone()
        self.assertEqual(row["status"], "ACTIVE")
        self.assertIsNone(row["actual_cost_gp"])
        self.assertIsNone(row["actual_received_net_gp"])
        self.assertIsNone(row["closed_at"])

    def test_component_buy_optimistic_conflict_rolls_back_inserted_tranche(self) -> None:
        self.create_component_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=4,
            total_cost_gp="42",
            ingredient_item_id=8,
        )
        with _connection(self.database) as conn:
            stale_row = conn.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id=?",
                ("multi-cycle",),
            ).fetchone()

        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=6,
            total_cost_gp="60",
            ingredient_item_id=36,
        )
        with self.assertRaisesRegex(ValueError, "Cycle changed while recording the component BUY"), _connection(
            self.database
        ) as conn:
            _add_helm_cycle_component_buy(
                conn,
                stale_row,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost=Decimal("93"),
                ingredient_item_id=36,
                occurred_at=None,
                recorded_at="2026-11-23T12:00:00Z",
            )

        after_conflict = get_helm_cycle("multi-cycle", db_path=self.database)
        progress = {item["item_id"]: item for item in after_conflict["ingredients"]}
        self.assertEqual(after_conflict["filled_quantity"], 2)
        self.assertEqual(Decimal(after_conflict["actual_cost_gp"]), Decimal("102"))
        self.assertEqual(progress[8]["bought_qty"], 4)
        self.assertEqual(progress[36]["bought_qty"], 6)

    def test_auto_partial_sell_allocates_only_sold_share_of_consumed_cogs(self) -> None:
        self.create_component_cycle()
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=4,
            total_cost_gp="42",
            ingredient_item_id=8,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=9,
            total_cost_gp="93",
            ingredient_item_id=36,
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="multi-cycle",
            sell_price_gp="12",
            quantity=15,
            allow_partial=True,
        )
        closed = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=15,
            total_revenue_gp="250",
            sold_at="2026-11-23T12:00:00Z",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("135"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("78"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("172"))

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
        moved = advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="legacy-crafting",
            sell_price_gp="110",
        )
        self.assertEqual(moved["sell_quantity"], 2)

    def test_component_metadata_validation_rejects_invalid_plans(self) -> None:
        valid = {
            "item_id": 8,
            "item_name": "Teak log",
            "required_qty": 4,
            "qty_per_craft": "2",
            "est_unit_buy_price_gp": None,
        }
        invalid_cases = [
            ([None], "Each Crafting ingredient must be an object"),
            ([{**valid, "item_id": True}], "item_id must be a non-negative integer"),
            ([{**valid, "item_id": -1}], "item_id must be a non-negative integer"),
            ([valid, valid], "item_id values must be unique"),
            ([{**valid, "required_qty": True}], "required_qty must be a positive integer"),
            ([{**valid, "required_qty": 0}], "required_qty must be a positive integer"),
            ([{**valid, "item_name": "  "}], "item_name is required"),
            ([{**valid, "qty_per_craft": "0"}], "qty_per_craft must be greater than zero"),
            ([{**valid, "qty_per_craft": "1"}], "ratio does not match"),
            ([{**valid, "est_unit_buy_price_gp": "-1"}], "est_unit_buy_price_gp cannot be negative"),
            ([{**valid, "est_unit_buy_price_gp": "NaN"}], "est_unit_buy_price_gp must be finite"),
        ]
        for index, (ingredients, message) in enumerate(invalid_cases):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, message):
                create_helm_cycle(
                    db_path=self.database,
                    cycle_id=f"invalid-{index}",
                    account_id="main",
                    opportunity_id="crafting:invalid",
                    scanner="crafting",
                    item_id=999,
                    item_name="Invalid product",
                    quantity=2,
                    predicted_cost_gp="10",
                    predicted_profit_gp="1",
                    sell_tax_percentage="5",
                    ingredients=ingredients,
                )

        with self.assertRaisesRegex(ValueError, "shopping list cannot be empty"):
            create_helm_cycle(
                db_path=self.database,
                cycle_id="empty-list",
                account_id="main",
                opportunity_id="crafting:empty",
                scanner="crafting",
                item_id=999,
                item_name="Empty product",
                quantity=2,
                predicted_cost_gp="10",
                predicted_profit_gp="1",
                sell_tax_percentage="5",
                ingredients=[],
            )

        with self.assertRaisesRegex(ValueError, "Only Crafting cycles"):
            create_helm_cycle(
                db_path=self.database,
                cycle_id="flipper-components",
                account_id="main",
                opportunity_id="flipper:invalid",
                scanner="flipper",
                item_id=999,
                item_name="Flipper item",
                quantity=1,
                predicted_cost_gp="10",
                predicted_profit_gp="1",
                sell_tax_percentage="5",
                ingredients=[valid],
            )

        create_helm_cycle(
            db_path=self.database,
            cycle_id="nullable-estimate",
            account_id="main",
            opportunity_id="crafting:nullable",
            scanner="crafting",
            item_id=999,
            item_name="Nullable estimate",
            quantity=2,
            predicted_cost_gp="10",
            predicted_profit_gp="1",
            sell_tax_percentage="5",
            ingredients=[valid],
        )
        self.assertIsNone(get_helm_cycle("nullable-estimate", db_path=self.database)["ingredients"][0]["est_unit_buy_price_gp"])

    def test_component_tranche_validation_and_ingredient_identity(self) -> None:
        self.create_component_cycle()
        for quantity in (True, 0, -1):
            with self.subTest(quantity=quantity), self.assertRaisesRegex(ValueError, "positive integer"):
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id="multi-cycle",
                    quantity=quantity,
                    total_cost_gp="10",
                    ingredient_item_id=8,
                )
        with self.assertRaisesRegex(ValueError, "total_cost_gp must be greater than zero"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost_gp="0",
                ingredient_item_id=8,
            )
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="missing-cycle",
                quantity=1,
                total_cost_gp="10",
                ingredient_item_id=8,
            )
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost_gp="10",
                ingredient_item_id=True,
            )
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost_gp="10",
                ingredient_item_id=-1,
            )
        with self.assertRaisesRegex(ValueError, "not part of this Crafting cycle"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost_gp="10",
                ingredient_item_id=999,
            )

    def test_sell_transition_validation_and_zero_output_protection(self) -> None:
        self.create_component_cycle()
        initial = get_helm_cycle("multi-cycle", db_path=self.database)
        self.assertEqual(_cycle_payload(initial)["available_output_qty"], 0)
        self.assertIsNone(_cycle_payload(initial)["break_even_sell_unit_gp"])

        with self.assertRaisesRegex(ValueError, "allow_partial must be a boolean"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="multi-cycle",
                sell_price_gp="12",
                allow_partial="true",
            )
        with self.assertRaisesRegex(ValueError, "at least one actual BUY fill"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="multi-cycle",
                sell_price_gp="12",
                allow_partial=True,
            )

        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=2,
            total_cost_gp="20",
            ingredient_item_id=8,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=3,
            total_cost_gp="30",
            ingredient_item_id=36,
        )
        for quantity, message in (
            (True, "positive integer"),
            (0, "positive integer"),
            (11, "cannot exceed the actual BUY output"),
        ):
            with self.subTest(quantity=quantity), self.assertRaisesRegex(ValueError, message):
                advance_helm_cycle_to_sell(
                    db_path=self.database,
                    cycle_id="multi-cycle",
                    sell_price_gp="12",
                    quantity=quantity,
                    allow_partial=True,
                )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="multi-cycle",
            sell_price_gp="12",
            allow_partial=True,
        )
        with self.assertRaisesRegex(ValueError, "already in the SELL phase"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="multi-cycle",
                sell_price_gp="12",
                allow_partial=True,
            )
        with self.assertRaisesRegex(ValueError, "BUY phase"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="multi-cycle",
                quantity=1,
                total_cost_gp="10",
                ingredient_item_id=8,
            )

    def test_legacy_partial_buy_and_closed_cycle_guards(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="legacy-guards",
            account_id="main",
            opportunity_id="crafting:legacy-guards",
            scanner="crafting",
            item_id=902,
            item_name="Legacy product",
            quantity=2,
            predicted_cost_gp="20",
            predicted_profit_gp="5",
            sell_tax_percentage="5",
            ingredients=[
                {
                    "item_id": 903,
                    "item_name": "Legacy ingredient",
                    "required_qty": 2,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "10",
                }
            ],
        )
        with self.assertRaisesRegex(ValueError, "remaining ingredient requirement"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="legacy-guards",
                quantity=3,
                total_cost_gp="15",
                ingredient_item_id=903,
            )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="legacy-guards",
            quantity=2,
            total_cost_gp="20",
            ingredient_item_id=903,
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="legacy-guards",
            sell_price_gp="10",
            quantity=2,
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="legacy-guards",
            actual_received_net_gp="0",
            status="FULL",
            sold_quantity=2,
        )
        with self.assertRaisesRegex(ValueError, "ACTIVE cycles"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="legacy-guards",
                quantity=1,
                total_cost_gp="5",
                ingredient_item_id=903,
            )

    def test_component_json_parser_rejects_corrupt_metadata(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid ingredients_json"):
            _parse_cycle_ingredients({"ingredients_json": "{"})
        for value in ("{}", "[]", '"not-a-list"'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "invalid ingredients_json"):
                _parse_cycle_ingredients({"ingredients_json": value})
        self.assertIsNone(_parse_cycle_ingredients({"ingredients_json": None}))

    def test_crafting_reconcile_is_component_scoped_auditable_and_complete_only_when_balanced(self) -> None:
        self.create_component_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=2,actual_cost_gp='90',
                   cost_source='UNKNOWN' WHERE cycle_id='multi-cycle'"""
            )
        common = {
            "db_path": self.database,
            "cycle_id": "multi-cycle",
            "reason": "Reconstructed from archived component purchase receipts.",
            "evidence": "receipt archive bundle 2026-11-23",
        }
        first_arguments = {
            **common,
            "quantity": 4,
            "total_cost_gp": "30",
            "ingredient_item_id": 8,
            "idempotency_key": "craft-reconcile-8",
            "complete": False,
        }
        first = reconcile_helm_cycle_buy(**first_arguments)
        self.assertEqual(first["cost_source"], "UNKNOWN")
        self.assertEqual(first["filled_quantity"], 2)
        with self.assertRaisesRegex(ValueError, "UNKNOWN or incomplete"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="multi-cycle",
                actual_received_net_gp="150",
                actual_cost_gp="90",
                status="FULL",
                closed_at="2026-11-23T12:00:00Z",
            )

        final_arguments = {
            **common,
            "quantity": 6,
            "total_cost_gp": "60",
            "ingredient_item_id": 36,
            "idempotency_key": "craft-reconcile-36",
            "complete": False,
        }
        pending = reconcile_helm_cycle_buy(**final_arguments)
        self.assertEqual(pending["cost_source"], "UNKNOWN")
        self.assertEqual(len(pending["buy_tranches"]), 2)

        final = reconcile_helm_cycle_buy(**{**first_arguments, "complete": True})
        self.assertEqual(final["cost_source"], "CRAFTING_BUY_TRANCHES")
        self.assertEqual(final["actual_cost_gp"], "90")
        self.assertEqual(final["filled_quantity"], 2)
        self.assertEqual(len(final["buy_tranches"]), 2)
        self.assertEqual(
            {tranche["provenance"] for tranche in final["buy_tranches"]},
            {"LEGACY_RECONCILIATION"},
        )
        self.assertTrue(all(tranche["bought_at"] is None for tranche in final["buy_tranches"]))
        self.assertTrue(all(tranche["recorded_at"].endswith("Z") for tranche in final["buy_tranches"]))
        self.assertTrue(all(tranche["reason"] and tranche["evidence"] for tranche in final["buy_tranches"]))
        retried = reconcile_helm_cycle_buy(**{**first_arguments, "complete": True})
        self.assertEqual(retried["cost_source"], "CRAFTING_BUY_TRANCHES")
        self.assertEqual(len(retried["buy_tranches"]), 2)

        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="multi-cycle",
            actual_received_net_gp="150",
            actual_cost_gp="90",
            status="FULL",
            closed_at="2026-11-23T12:00:00Z",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")
        self.assertEqual(closed["actual_cost_gp"], "90")

    def test_crafting_reconcile_rejects_unassigned_component_conflicting_key_and_incomplete_close(self) -> None:
        self.create_component_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=2,actual_cost_gp='90',
                   cost_source='UNKNOWN' WHERE cycle_id='multi-cycle'"""
            )
        common = {
            "db_path": self.database,
            "cycle_id": "multi-cycle",
            "quantity": 1,
            "total_cost_gp": "10",
            "reason": "Reconstructed purchase.",
            "evidence": "archived receipt",
            "idempotency_key": "partial-component",
            "complete": False,
        }
        with self.assertRaisesRegex(ValueError, "not part of this Crafting cycle"):
            reconcile_helm_cycle_buy(**{**common, "ingredient_item_id": 999})
        first = reconcile_helm_cycle_buy(**{**common, "ingredient_item_id": 8})
        self.assertEqual(first["cost_source"], "UNKNOWN")
        with self.assertRaisesRegex(ValueError, "different Crafting reconciliation data"):
            reconcile_helm_cycle_buy(
                **{**common, "ingredient_item_id": 8, "total_cost_gp": "11"}
            )
        with self.assertRaisesRegex(ValueError, "incomplete"):
            reconcile_helm_cycle_buy(
                **{
                    **common,
                    "ingredient_item_id": 36,
                    "idempotency_key": "premature-complete",
                    "complete": True,
                }
            )
        unchanged = get_helm_cycle("multi-cycle", db_path=self.database)
        self.assertEqual(unchanged["cost_source"], "UNKNOWN")
        self.assertEqual(len(unchanged["buy_tranches"]), 1)


    def test_crafting_reconcile_rejects_cost_mismatch_after_quantities_are_complete(self) -> None:
        self.create_component_cycle()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=2,actual_cost_gp='90',
                   cost_source='UNKNOWN' WHERE cycle_id='multi-cycle'"""
            )
        common = {
            "db_path": self.database,
            "cycle_id": "multi-cycle",
            "reason": "Reconstructed from archived receipts.",
            "evidence": "receipt archive set",
        }
        reconcile_helm_cycle_buy(
            **{
                **common,
                "quantity": 4,
                "total_cost_gp": "30",
                "ingredient_item_id": 8,
                "idempotency_key": "craft-mismatch-1",
                "complete": False,
            }
        )
        with self.assertRaisesRegex(ValueError, "tranche costs do not match"):
            reconcile_helm_cycle_buy(
                **{
                    **common,
                    "quantity": 6,
                    "total_cost_gp": "59",
                    "ingredient_item_id": 36,
                    "idempotency_key": "craft-mismatch-2",
                    "complete": True,
                }
            )
        cycle = get_helm_cycle("multi-cycle", db_path=self.database)
        self.assertEqual(cycle["cost_source"], "UNKNOWN")
        self.assertEqual(len(cycle["buy_tranches"]), 1)

    def test_observed_crafting_buy_rejects_invalid_chronology_and_records_both_times(self) -> None:
        self.create_component_cycle()
        for timestamp in (
            "2026-11-23T09:00:00Z",
            "2099-11-23T11:00:00Z",
        ):
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id="multi-cycle",
                    quantity=1,
                    total_cost_gp="10",
                    ingredient_item_id=8,
                    occurred_at=timestamp,
                )
        with _connection(self.database) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM helm_buy_tranches WHERE cycle_id='multi-cycle'"
            ).fetchone()[0]
        self.assertEqual(count, 0)
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="multi-cycle",
            quantity=1,
            total_cost_gp="10",
            ingredient_item_id=8,
            occurred_at="2026-11-23T10:30:00Z",
        )
        cycle = get_helm_cycle("multi-cycle", db_path=self.database)
        tranche = cycle["buy_tranches"][0]
        self.assertEqual(tranche["bought_at"], "2026-11-23T10:30:00Z")
        self.assertTrue(tranche["recorded_at"].endswith("Z"))
        self.assertEqual(tranche["provenance"], "OBSERVED_BUY")



if __name__ == "__main__":
    unittest.main()
