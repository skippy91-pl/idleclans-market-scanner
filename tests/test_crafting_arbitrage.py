"""Deterministic and property-based tests for crafting arbitrage valuations."""

import copy
import decimal
import unittest
from typing import Any
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st

from idleclans_market_flipper import crafting_arbitrage
from idleclans_market_flipper.crafting_arbitrage import (
    evaluate_recipe,
    evaluate_recipes,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, RecipeIngredient


def make_recipe(
    recipe_id: str = "sample",
    output_name: str = "Finished item",
    inputs: tuple[RecipeIngredient, ...] = (RecipeIngredient("Raw item", 1),),
    output_qty: int = 1,
    craft_time_seconds: float = 1.0,
    crafting_fee: int = 0,
) -> CraftingRecipe:
    return CraftingRecipe(
        recipe_id, output_name, craft_time_seconds, inputs, output_qty, crafting_fee
    )


def make_book(
    asks: list[tuple[float, float]], bids: list[tuple[float, float]]
) -> dict[str, list[dict[str, float]]]:
    return {
        "sell_levels": [
            {"price": price, "quantity": quantity} for price, quantity in asks
        ],
        "buy_levels": [
            {"price": price, "quantity": quantity} for price, quantity in bids
        ],
    }


class CraftingArbitrageTests(unittest.TestCase):
    def test_v3_uses_shared_aggregate_round_down_tax(self):
        import idleclans_market_flipper.crafting_depth as depth_module

        previous_mode = depth_module.TAX_AGGREGATION_MODE
        previous_rounding = depth_module.TAX_ROUNDING_MODE
        try:
            depth_module.TAX_AGGREGATION_MODE = "aggregate"
            depth_module.TAX_ROUNDING_MODE = decimal.ROUND_DOWN
            values = crafting_arbitrage._metrics(
                decimal.Decimal("100"),
                decimal.Decimal("150"),
                decimal.Decimal("0.01"),
                decimal.Decimal("0"),
                decimal.Decimal("1"),
            )
        finally:
            depth_module.TAX_AGGREGATION_MODE = previous_mode
            depth_module.TAX_ROUNDING_MODE = previous_rounding

        self.assertEqual(values[1], decimal.Decimal("1"))
        self.assertEqual(
            values[1],
            depth_module.tax(decimal.Decimal("150"), decimal.Decimal("0.01")),
        )
        self.assertEqual(values[3], 49.0)

    def test_instant_sweeps_single_and_multiple_levels_for_larger_batches(self):
        recipe = make_recipe(craft_time_seconds=2, crafting_fee=1)
        books = {
            "Raw item": make_book([(8, 1), (10, 3)], [(6, 10)]),
            "Finished item": make_book([(31, 10)], [(30, 2), (27, 2)]),
        }
        one = evaluate_recipe("sample", {"sample": recipe}, books, 1)
        four = evaluate_recipe("sample", {"sample": recipe}, books, 4)
        self.assertTrue(one.instant.feasible)
        self.assertTrue(four.instant.feasible)
        self.assertEqual(one.instant.ingredient_cost, 8.0)
        self.assertEqual(one.instant.gross_revenue, 30.0)
        self.assertEqual(four.instant.ingredient_cost, 38.0)
        self.assertEqual(four.instant.average_buy_price, 9.5)
        self.assertGreater(four.instant.ingredient_cost / 4, one.instant.ingredient_cost)
        self.assertEqual(four.instant.gross_revenue, 114.0)

    def test_multilevel_inputs_and_output_use_all_visible_levels(self):
        recipe = make_recipe(
            inputs=(RecipeIngredient("Ore", 2),), output_qty=2
        )
        books = {
            "Ore": make_book([(3, 2), (5, 2)], [(2, 10)]),
            "Finished item": make_book([(22, 10)], [(20, 2), (18, 2)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, 2)
        self.assertEqual(result.instant.ingredient_cost, 16.0)
        self.assertEqual(result.instant.gross_revenue, 76.0)
        self.assertTrue(result.feasible)

    def test_bottleneck_reports_input_and_maximum_producible_crafts(self):
        recipe = make_recipe(
            inputs=(RecipeIngredient("Oak log", 2), RecipeIngredient("Resin", 1))
        )
        books = {
            "Oak log": make_book([(4, 6)], [(3, 10)]),
            "Resin": make_book([(2, 20)], [(1, 10)]),
            "Finished item": make_book([(100, 20)], [(90, 4)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, 5)
        self.assertEqual(result.max_producible_crafts, 3)
        self.assertEqual(result.bottleneck_item, "Oak log")
        self.assertFalse(result.instant.feasible)
        self.assertIn("Oak log", result.reason or "")

    def test_output_bid_liquidity_can_be_the_bottleneck(self):
        recipe = make_recipe()
        books = {
            "Raw item": make_book([(2, 10)], [(1, 10)]),
            "Finished item": make_book([(20, 10)], [(18, 2)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, 4)
        self.assertEqual(result.max_producible_crafts, 2)
        self.assertEqual(result.bottleneck_item, "Finished item")

    def test_missing_book_and_zero_liquidity_are_infeasible_without_exception(self):
        recipe = make_recipe()
        missing = evaluate_recipe("sample", {"sample": recipe}, {}, 2)
        zero_books: Any = {
            "Raw item": {
                "sell_levels": [
                    {"price": True, "quantity": 1},
                    {"price": "invalid", "quantity": 1},
                    {"price": 5, "quantity": 0},
                ],
                "buy_levels": [],
            },
            "Finished item": make_book([], [(10, 0)]),
        }
        zero = evaluate_recipe("sample", {"sample": recipe}, zero_books, 2)
        self.assertFalse(missing.feasible)
        self.assertFalse(zero.feasible)
        self.assertEqual(missing.max_producible_crafts, 0)
        self.assertEqual(zero.max_producible_crafts, 0)
        self.assertIsNone(missing.net_profit)
        self.assertIsNone(zero.net_profit)

    def test_zero_price_levels_are_ignored_on_both_book_sides(self):
        recipe = make_recipe()
        scenarios = (
            (
                "zero_ask",
                {
                    "Raw item": make_book([(0, 10)], []),
                    "Finished item": make_book([], [(100, 10)]),
                },
            ),
            (
                "zero_bid",
                {
                    "Raw item": make_book([(1, 10)], []),
                    "Finished item": make_book([], [(0, 10)]),
                },
            ),
        )

        for name, books in scenarios:
            with self.subTest(side=name):
                result = evaluate_recipe("sample", {"sample": recipe}, books, 1)
                self.assertFalse(result.feasible)
                self.assertFalse(result.instant.feasible)
                self.assertEqual(result.max_producible_crafts, 0)
                self.assertIsNone(result.net_profit)

        positive_books = {
            "Raw item": make_book([(1, 10)], []),
            "Finished item": make_book([], [(100, 10)]),
        }
        positive = evaluate_recipe(
            "sample", {"sample": recipe}, positive_books, 1
        )
        self.assertTrue(positive.feasible)
        self.assertEqual(positive.instant.ingredient_cost, 1.0)
        self.assertEqual(positive.instant.gross_revenue, 100.0)

    def test_mixed_book_levels_invalidate_v3_valuation_and_expose_counts(self):
        recipe = make_recipe()
        books = {
            "Raw item": {
                "sell_levels": [
                    {"price": 10, "quantity": 5},
                    {"price": "invalid", "quantity": 2},
                ],
                "buy_levels": [{"price": 8, "quantity": 5}],
            },
            "Finished item": make_book([(30, 5)], [(25, 5)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, 1)
        self.assertFalse(result.feasible)
        self.assertFalse(result.instant.feasible)
        self.assertEqual(result.reason, "invalid_book:Raw item")
        self.assertEqual(result.book_quality_status, "incomplete")
        self.assertEqual(
            result.book_level_quality["Raw item"]["sell_levels"],
            {
                "input_count": 2, "accepted_count": 1,
                "rejected_count": 1, "invalid_shape": False,
            },
        )
        self.assertIsNone(result.net_profit)
        self.assertIsNone(result.instant.ingredient_cost)
        self.assertIsNone(result.instant.gross_revenue)

    def test_decimalized_book_preserves_rejections_for_v3_valuation(self):
        from idleclans_market_flipper.crafting_fast_scan import decimalize_book

        recipe = make_recipe()
        books = {
            "Raw item": decimalize_book({
                "sell_levels": [
                    {"price": "10", "quantity": "5"},
                    {"price": "invalid", "quantity": "2"},
                ],
                "buy_levels": [{"price": "8", "quantity": "5"}],
            }),
            "Finished item": make_book([(30, 5)], [(25, 5)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, 1)
        self.assertFalse(result.feasible)
        self.assertEqual(result.reason, "invalid_book:Raw item")
        self.assertEqual(result.book_quality_status, "incomplete")
        self.assertEqual(
            result.book_level_quality["Raw item"]["sell_levels"]["rejected_count"],
            1,
        )

    def test_passive_plus_minus_one_is_profitable_for_wide_spreads(self):
        recipe = make_recipe(crafting_fee=1)
        books = {
            "Raw item": make_book([(20, 20)], [(10, 20)]),
            "Finished item": make_book([(50, 20)], [(30, 20)]),
        }
        result = evaluate_recipe(
            "sample", {"sample": recipe}, books, 1, undercut_ticks=1
        )
        self.assertTrue(result.passive.feasible)
        self.assertEqual(result.passive.average_buy_price, 11.0)
        self.assertEqual(result.passive.sale_price, 49.0)
        self.assertAlmostEqual(result.passive.net_profit or 0, 36.51)

    def test_passive_rejects_spread_crossing_for_component_or_output(self):
        recipe = make_recipe()
        input_cross = {
            "Raw item": make_book([(10, 10)], [(9, 10)]),
            "Finished item": make_book([(50, 10)], [(30, 10)]),
        }
        output_cross = {
            "Raw item": make_book([(20, 10)], [(10, 10)]),
            "Finished item": make_book([(31, 10)], [(30, 10)]),
        }
        first = evaluate_recipe("sample", {"sample": recipe}, input_cross, 1)
        second = evaluate_recipe("sample", {"sample": recipe}, output_cross, 1)
        self.assertFalse(first.passive.feasible)
        self.assertIn("spread_too_narrow:Raw item", first.passive.reason or "")
        self.assertFalse(second.passive.feasible)
        self.assertIn(
            "spread_too_narrow:Finished item", second.passive.reason or ""
        )

    def test_passive_rejects_missing_side(self):
        recipe = make_recipe()
        books = {
            "Raw item": make_book([], [(10, 10)]),
            "Finished item": make_book([(50, 10)], [(30, 10)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books)
        self.assertFalse(result.passive.feasible)
        self.assertIn("missing_book:Raw item", result.passive.reason or "")

    def test_gp_per_hour_uses_recipe_time_and_requested_crafts(self):
        recipe = make_recipe(
            inputs=(RecipeIngredient("Raw item", 2),),
            craft_time_seconds=12,
            crafting_fee=2,
            output_qty=2,
        )
        books = {
            "Raw item": make_book([(5, 6)], [(4, 10)]),
            "Finished item": make_book([(20, 10)], [(15, 6)]),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, 3)
        self.assertAlmostEqual(result.net_profit or 0, 53.1)
        self.assertAlmostEqual(result.gp_per_hour or 0, 5310.0)
        self.assertAlmostEqual(result.roi_pct or 0, 147.5)

    def test_intermediate_expansion_changes_purchased_item_and_cost(self):
        board = make_recipe(
            "board", "Wood board", (RecipeIngredient("Oak log", 2),), output_qty=2
        )
        final = make_recipe(
            "final", "Wooden tool", (RecipeIngredient("Wood board", 3),)
        )
        graph = {"board": board, "final": final}
        books = {
            "Oak log": make_book([(2, 20)], [(1, 20)]),
            "Wood board": make_book([(5, 10)], [(4, 10)]),
            "Wooden tool": make_book([(30, 10)], [(25, 10)]),
        }
        expanded = evaluate_recipe(
            "final", graph, books, 2, expand_intermediates=True
        )
        direct = evaluate_recipe(
            "final", graph, books, 2, expand_intermediates=False
        )
        self.assertEqual(expanded.expanded_instant.ingredient_cost, 12.0)
        self.assertEqual(expanded.direct_instant.ingredient_cost, 30.0)
        self.assertEqual(expanded.best_path, "direct")
        self.assertEqual(expanded.instant.ingredient_cost, 30.0)
        self.assertIsNone(expanded.bottleneck_item)
        self.assertIsNone(direct.bottleneck_item)

    def test_expanded_path_sums_all_intermediate_craft_time_and_fees(self):
        board = make_recipe(
            "board",
            "Wood board",
            (RecipeIngredient("Oak log", 2),),
            output_qty=2,
            craft_time_seconds=5,
            crafting_fee=3,
        )
        final = make_recipe(
            "final",
            "Wooden tool",
            (RecipeIngredient("Wood board", 3),),
            output_qty=2,
            craft_time_seconds=10,
            crafting_fee=7,
        )
        books = {
            "Oak log": make_book([(2, 6)], [(1, 10)]),
            "Wood board": make_book([], [(4, 10)]),
            "Wooden tool": make_book([(25, 10)], [(20, 4)]),
        }

        result = evaluate_recipe(
            "final", {"board": board, "final": final}, books, 2, tax_rate=0.0
        )

        self.assertEqual(result.best_path, "expanded")
        self.assertTrue(result.expanded_instant.feasible)
        self.assertFalse(result.direct_instant.feasible)
        self.assertEqual(result.expanded_instant.ingredient_cost, 12.0)
        self.assertEqual(result.expanded_instant.crafting_fee, 23.0)
        self.assertEqual(result.instant.crafting_fee, 23.0)
        self.assertEqual(result.total_craft_time_seconds, 35.0)
        self.assertAlmostEqual(result.gp_per_hour or 0, 45 * 3600 / 35)

    def test_direct_path_wins_when_its_gp_per_hour_is_higher(self):
        board = make_recipe(
            "board",
            "Wood board",
            (RecipeIngredient("Oak log", 2),),
            output_qty=2,
            craft_time_seconds=5,
            crafting_fee=3,
        )
        final = make_recipe(
            "final",
            "Wooden tool",
            (RecipeIngredient("Wood board", 3),),
            output_qty=2,
            craft_time_seconds=10,
            crafting_fee=1,
        )
        books = {
            "Oak log": make_book([(10, 6)], [(1, 10)]),
            "Wood board": make_book([(5, 6)], [(4, 10)]),
            "Wooden tool": make_book([(25, 10)], [(20, 4)]),
        }

        result = evaluate_recipe("final", {"board": board, "final": final}, books, 2)

        self.assertTrue(result.expanded_instant.feasible)
        self.assertTrue(result.direct_instant.feasible)
        self.assertGreater(
            result.direct_instant.gp_per_hour or 0,
            result.expanded_instant.gp_per_hour or 0,
        )
        self.assertEqual(result.best_path, "direct")
        self.assertEqual(result.total_craft_time_seconds, 20.0)
        self.assertEqual(result.instant.ingredient_cost, 30.0)
        self.assertEqual(result.instant.crafting_fee, 2.0)
        self.assertEqual(result.gp_per_hour, result.direct_instant.gp_per_hour)
        self.assertEqual(result.net_profit, result.direct_instant.net_profit)

    def test_direct_path_wins_when_expanded_raw_leaf_has_no_ask(self):
        board = make_recipe(
            "board", "Wood board", (RecipeIngredient("Oak log", 2),),
            craft_time_seconds=5,
        )
        final = make_recipe(
            "final", "Wooden tool", (RecipeIngredient("Wood board", 1),),
            craft_time_seconds=2,
        )
        books = {
            "Oak log": make_book([], [(1, 10)]),
            "Wood board": make_book([(2, 10)], [(1, 10)]),
            "Wooden tool": make_book([(40, 10)], [(30, 10)]),
        }

        result = evaluate_recipe(
            "final", {"board": board, "final": final}, books, tax_rate=0,
        )

        self.assertFalse(result.expanded_instant.feasible)
        self.assertTrue(result.direct_instant.feasible)
        self.assertGreater(result.direct_instant.net_profit or 0, 0)
        self.assertEqual(result.best_path, "direct")
        self.assertIs(result.instant, result.direct_instant)

    def test_both_paths_infeasible_have_no_best_path_or_total_time(self):
        board = make_recipe("board", "Wood board", (RecipeIngredient("Oak log", 2),))
        final = make_recipe("final", "Wooden tool", (RecipeIngredient("Wood board", 1),))
        result = evaluate_recipe("final", {"board": board, "final": final}, {})

        self.assertFalse(result.expanded_instant.feasible)
        self.assertFalse(result.direct_instant.feasible)
        self.assertIsNone(result.best_path)
        self.assertIsNone(result.total_craft_time_seconds)
        self.assertFalse(result.feasible)

    def test_diamond_dependency_aggregates_shared_intermediate_before_ceil(self):
        shared = make_recipe(
            "shared", "Shared part", (RecipeIngredient("Raw material", 2),),
            output_qty=2, craft_time_seconds=3, crafting_fee=4,
        )
        left = make_recipe(
            "left", "Left part", (RecipeIngredient("Shared part", 1),),
            craft_time_seconds=5, crafting_fee=2,
        )
        right = make_recipe(
            "right", "Right part", (RecipeIngredient("Shared part", 1),),
            craft_time_seconds=7, crafting_fee=3,
        )
        final = make_recipe(
            "final", "Finished item",
            (RecipeIngredient("Left part", 1), RecipeIngredient("Right part", 1)),
            craft_time_seconds=10, crafting_fee=1,
        )
        books = {
            "Raw material": make_book([(3, 2)], [(1, 10)]),
            "Finished item": make_book([(110, 10)], [(100, 10)]),
        }

        result = evaluate_recipe(
            "final", {r.recipe_id: r for r in (shared, left, right, final)},
            books, tax_rate=0,
        )

        self.assertEqual(result.best_path, "expanded")
        self.assertEqual(result.expanded_instant.ingredient_cost, 6.0)
        self.assertEqual(result.expanded_instant.crafting_fee, 10.0)
        self.assertEqual(result.total_craft_time_seconds, 25.0)

    def test_duplicate_intermediate_inputs_are_aggregated_before_ceil(self):
        shared = make_recipe(
            "shared", "Shared part", (RecipeIngredient("Raw material", 2),),
            output_qty=2, craft_time_seconds=3, crafting_fee=4,
        )
        final = make_recipe(
            "final", "Finished item",
            (RecipeIngredient("Shared part", 1), RecipeIngredient("Shared part", 1)),
            craft_time_seconds=1, crafting_fee=1,
        )
        books = {
            "Raw material": make_book([(3, 2)], [(1, 10)]),
            "Finished item": make_book([(40, 10)], [(30, 10)]),
        }

        result = evaluate_recipe(
            "final", {"shared": shared, "final": final}, books, tax_rate=0,
        )

        self.assertTrue(result.expanded_instant.feasible)
        self.assertEqual(result.expanded_instant.ingredient_cost, 6.0)
        self.assertEqual(result.expanded_instant.crafting_fee, 5.0)
        self.assertEqual(result.total_craft_time_seconds, 4.0)

    def test_both_feasible_negative_profit_paths_choose_less_loss(self):
        board = make_recipe(
            "board", "Wood board", (RecipeIngredient("Oak log", 1),),
            craft_time_seconds=0,
        )
        final = make_recipe(
            "final", "Wooden tool", (RecipeIngredient("Wood board", 1),),
            craft_time_seconds=1,
        )
        books = {
            "Oak log": make_book([(30, 10)], [(1, 10)]),
            "Wood board": make_book([(20, 10)], [(1, 10)]),
            "Wooden tool": make_book([(20, 10)], [(10, 10)]),
        }

        result = evaluate_recipe(
            "final", {"board": board, "final": final}, books, tax_rate=0,
        )

        self.assertTrue(result.expanded_instant.feasible)
        self.assertTrue(result.direct_instant.feasible)
        self.assertLess(result.expanded_instant.net_profit or 0, 0)
        self.assertLess(result.direct_instant.net_profit or 0, 0)
        self.assertGreater(
            result.direct_instant.net_profit or 0,
            result.expanded_instant.net_profit or 0,
        )
        self.assertEqual(result.best_path, "direct")

    def test_zero_time_paths_tie_break_by_profit_then_expand_preference(self):
        board = make_recipe(
            "board", "Wood board", (RecipeIngredient("Oak log", 1),),
            craft_time_seconds=0,
        )
        final = make_recipe(
            "final", "Wooden tool", (RecipeIngredient("Wood board", 1),),
            craft_time_seconds=0,
        )
        graph = {"board": board, "final": final}
        equal_books = {
            "Oak log": make_book([(20, 10)], [(1, 10)]),
            "Wood board": make_book([(20, 10)], [(1, 10)]),
            "Wooden tool": make_book([(10, 10)], [(1, 10)]),
        }
        expanded_preferred = evaluate_recipe(
            "final", graph, equal_books, tax_rate=0, expand_intermediates=True,
        )
        direct_preferred = evaluate_recipe(
            "final", graph, equal_books, tax_rate=0, expand_intermediates=False,
        )
        self.assertIsNone(expanded_preferred.expanded_instant.gp_per_hour)
        self.assertIsNone(expanded_preferred.direct_instant.gp_per_hour)
        self.assertEqual(expanded_preferred.best_path, "expanded")
        self.assertEqual(direct_preferred.best_path, "direct")

        less_loss_books = {
            **equal_books,
            "Oak log": make_book([(30, 10)], [(1, 10)]),
        }
        profit_wins = evaluate_recipe(
            "final", graph, less_loss_books, tax_rate=0, expand_intermediates=True,
        )
        self.assertEqual(profit_wins.best_path, "direct")
        self.assertGreater(
            profit_wins.direct_instant.net_profit or 0,
            profit_wins.expanded_instant.net_profit or 0,
        )

    def test_path_mode_forces_evaluate_recipe_and_evaluate_recipes(self):
        board = make_recipe(
            "board", "Wood board", (RecipeIngredient("Oak log", 2),),
            output_qty=2, craft_time_seconds=5, crafting_fee=3,
        )
        final = make_recipe(
            "final", "Wooden tool", (RecipeIngredient("Wood board", 3),),
            output_qty=2, craft_time_seconds=10, crafting_fee=1,
        )
        graph = {"board": board, "final": final}
        books = {
            "Oak log": make_book([(10, 6)], [(1, 10)]),
            "Wood board": make_book([(5, 6)], [(4, 10)]),
            "Wooden tool": make_book([(25, 10)], [(20, 4)]),
        }

        automatic = evaluate_recipe("final", graph, books, 2, tax_rate=0)
        forced_expanded = evaluate_recipe(
            "final", graph, books, 2, tax_rate=0, path_mode="expanded",
        )
        forced_direct = evaluate_recipe(
            "final", graph, books, 2, tax_rate=0, path_mode="direct",
        )

        self.assertEqual(automatic.best_path, "direct")
        self.assertEqual(forced_expanded.best_path, "expanded")
        self.assertIs(forced_expanded.instant, forced_expanded.expanded_instant)
        self.assertIsNone(forced_expanded.direct_instant)
        self.assertEqual(forced_direct.best_path, "direct")
        self.assertIs(forced_direct.instant, forced_direct.direct_instant)
        self.assertIsNone(forced_direct.expanded_instant)

        ranked = evaluate_recipes(
            [board, final], books, 2, tax_rate=0, path_mode="expanded",
        )
        forced_final = next(result for result in ranked if result.recipe_id == "final")
        self.assertEqual(forced_final.best_path, "expanded")
        self.assertIsNone(forced_final.direct_instant)

    def test_recipe_ranking_is_deterministic_and_gp_hour_first(self):
        faster = make_recipe("fast", "Fast item", craft_time_seconds=1)
        slower = make_recipe("slow", "Slow item", craft_time_seconds=10)
        books = {
            "Raw item": make_book([(1, 10)], [(1, 10)]),
            "Fast item": make_book([(20, 10)], [(15, 10)]),
            "Slow item": make_book([(20, 10)], [(15, 10)]),
        }
        ranked = evaluate_recipes([slower, faster], books)
        self.assertEqual([result.recipe_id for result in ranked], ["fast", "slow"])
        self.assertEqual(ranked, evaluate_recipes([slower, faster], books))

    def test_request_validation_and_empty_catalogue(self):
        recipe = make_recipe()
        cases = (
            {"target_crafts": 0},
            {"target_crafts": True},
            {"undercut_ticks": 0},
            {"undercut_ticks": True},
            {"tax_rate": 1.1},
            {"tax_rate": True},
            {"path_mode": "hybrid"},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                evaluate_recipe("sample", {"sample": recipe}, {}, **kwargs)
        with self.assertRaisesRegex(ValueError, "unknown recipe_id"):
            evaluate_recipe("missing", {"sample": recipe}, {})
        self.assertEqual(evaluate_recipes([], {}), [])

    def test_empty_recipe_can_be_feasible_without_input_capital(self):
        recipe = make_recipe(inputs=(), crafting_fee=0)
        books = {"Finished item": make_book([(20, 1)], [(15, 1)])}
        result = evaluate_recipe("sample", {"sample": recipe}, books)
        self.assertTrue(result.feasible)
        self.assertIsNone(result.roi_pct)
        self.assertIsNotNone(result.gp_per_hour)

    def test_invalid_recipe_output_quantity_and_crafting_fee_are_rejected(self):
        invalid_recipes = (
            make_recipe(output_qty=0),
            make_recipe(crafting_fee=-1),
        )
        for recipe in invalid_recipes:
            with self.subTest(recipe=recipe), self.assertRaises(ValueError):
                evaluate_recipe(recipe.recipe_id, {recipe.recipe_id: recipe}, {})

    def test_validated_evaluator_rejects_invalid_recipe_values(self):
        invalid_recipes = (
            (make_recipe(output_qty=0), "output_qty"),
            (make_recipe(output_qty=True), "output_qty"),
            (make_recipe(output_qty="1"), "output_qty"),
            (make_recipe(crafting_fee=-1), "crafting_fee"),
            (make_recipe(crafting_fee=True), "crafting_fee"),
            (make_recipe(crafting_fee="0"), "crafting_fee"),
        )
        for recipe, field_name in invalid_recipes:
            with self.subTest(field=field_name, recipe=recipe), self.assertRaisesRegex(
                ValueError, field_name
            ):
                crafting_arbitrage._evaluate_validated_recipe(
                    recipe.recipe_id,
                    {recipe.recipe_id: recipe},
                    {},
                    1,
                    decimal.Decimal("0.01"),
                    1,
                    True,
                    crafting_arbitrage._EvaluationCache(),
                )

    def test_evaluate_recipes_caches_levels_requirements_and_request_validation(self):
        first = make_recipe("first", "First product")
        second = make_recipe("second", "Second product")
        books = {
            "Raw item": make_book([(2, 37)], [(1, 41)]),
            "First product": make_book([(30, 43)], [(28, 47)]),
            "Second product": make_book([(31, 53)], [(29, 59)]),
        }
        with (
            patch.object(
                crafting_arbitrage,
                "_decimal",
                wraps=crafting_arbitrage._decimal,
            ) as decimal_parser,
            patch.object(
                crafting_arbitrage,
                "expand_recipe_inputs",
                wraps=crafting_arbitrage.expand_recipe_inputs,
            ) as expand_inputs,
            patch.object(
                crafting_arbitrage,
                "_validate_request",
                wraps=crafting_arbitrage._validate_request,
            ) as validate_request,
        ):
            evaluate_recipes([first, second], books, target_crafts=3)

        self.assertEqual(validate_request.call_count, 1)
        expanded_keys = [
            (call.args[0], call.args[2], call.args[3])
            for call in expand_inputs.call_args_list
        ]
        self.assertEqual(len(expanded_keys), len(set(expanded_keys)))
        self.assertEqual(expanded_keys.count(("first", 3, True)), 1)
        self.assertEqual(expanded_keys.count(("second", 3, True)), 1)
        parsed_values = [call.args[0] for call in decimal_parser.call_args_list]
        self.assertEqual(parsed_values.count(2), 1)
        self.assertEqual(parsed_values.count(37), 1)


PRICE = st.integers(min_value=1, max_value=10_000)
BATCH = st.integers(min_value=2, max_value=100)
TAX = st.decimals(
    min_value=decimal.Decimal("0"),
    max_value=decimal.Decimal("1"),
    places=3,
    allow_nan=False,
    allow_infinity=False,
)


class CraftingArbitragePropertyTests(unittest.TestCase):
    @settings(max_examples=75, deadline=None)
    @given(best_ask=PRICE, extra=st.integers(min_value=0, max_value=10_000), batch=BATCH)
    def test_instant_input_cost_is_never_below_best_ask_lower_bound(
        self, best_ask: int, extra: int, batch: int
    ):
        recipe = make_recipe()
        books = {
            "Raw item": make_book(
                [(best_ask + extra, batch), (best_ask, 1)], [(1, 1000)]
            ),
            "Finished item": make_book(
                [(20_000, batch)], [(20_000, batch)]
            ),
        }
        result = evaluate_recipe("sample", {"sample": recipe}, books, batch)
        self.assertTrue(result.instant.feasible)
        self.assertGreaterEqual(
            result.instant.ingredient_cost or 0, batch * best_ask
        )

    @settings(max_examples=75, deadline=None)
    @given(best_ask=PRICE, best_bid=PRICE, batch=st.integers(1, 100), tax_rate=TAX)
    def test_nonnegative_tax_never_increases_net_profit_above_pre_tax_bound(
        self, best_ask: int, best_bid: int, batch: int, tax_rate: decimal.Decimal
    ):
        recipe = make_recipe(crafting_fee=3)
        books = {
            "Raw item": make_book([(best_ask, batch)], [(1, batch)]),
            "Finished item": make_book(
                [(best_bid + 1, batch)], [(best_bid, batch)]
            ),
        }
        result = evaluate_recipe(
            "sample", {"sample": recipe}, books, batch, tax_rate=float(tax_rate)
        )
        quote = result.instant
        self.assertTrue(quote.feasible)
        bound = (
            (quote.gross_revenue or 0)
            - (quote.ingredient_cost or 0)
            - quote.crafting_fee
        )
        self.assertLessEqual(quote.net_profit or 0, bound + 1e-9)

    @settings(max_examples=75, deadline=None)
    @given(best_ask=PRICE, best_bid=PRICE, batch=st.integers(1, 100), tax_rate=TAX)
    def test_identical_frozen_snapshot_produces_identical_valuation(
        self, best_ask: int, best_bid: int, batch: int, tax_rate: decimal.Decimal
    ):
        recipe = make_recipe(craft_time_seconds=3, crafting_fee=2)
        books = {
            "Raw item": make_book([(best_ask, batch)], [(1, batch)]),
            "Finished item": make_book(
                [(best_bid + 1, batch)], [(best_bid, batch)]
            ),
        }
        frozen_snapshot = copy.deepcopy(books)
        first = evaluate_recipe(
            "sample", {"sample": recipe}, frozen_snapshot, batch,
            tax_rate=float(tax_rate),
        )
        second = evaluate_recipe(
            "sample", {"sample": recipe}, frozen_snapshot, batch,
            tax_rate=float(tax_rate),
        )
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
