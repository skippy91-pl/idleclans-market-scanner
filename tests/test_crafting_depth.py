"""Regression tests for Decimal book sweeps, liquidity limits, and flags."""

from __future__ import annotations

import json
import random
import tempfile
import unittest
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, getcontext
from pathlib import Path
from typing import Any

from idleclans_market_flipper import crafting_arbitrage
from idleclans_market_flipper.crafting_arbitrage import (
    evaluate_recipes_multi_batch,
)
from idleclans_market_flipper.crafting_depth import (
    MAX_UNBOUNDED_CRAFTS,
    _as_decimal,
    _bid_level_proceeds,
    _book_levels,
    _book_reason,
    _profit_metrics,
    _top1_cost,
    _well_defined,
    classify_flag,
    compute_gp_per_hour,
    cost_and_fill,
    evaluate_depth_path,
    q_max_buy_direct,
    q_max_buy_expanded,
    q_max_sell,
    revenue_instant,
    tax,
)
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
    _expanded_recipe_plan,
    load_recipes,
    validate_recipe_graph,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "data" / "crafting_recipes.json"


def make_book(
    asks: list[tuple[int, int]] | None = None,
    bids: list[tuple[int, int]] | None = None,
    *,
    tradeable: bool | None = True,
) -> dict[str, object]:
    """Build a normalized book with optional item metadata."""
    book: dict[str, object] = {
        "sell_levels": [
            {"price": price, "quantity": quantity}
            for price, quantity in (asks if asks is not None else [(10, 10_000)])
        ],
        "buy_levels": [
            {"price": price, "quantity": quantity}
            for price, quantity in (bids if bids is not None else [(20, 10_000)])
        ],
    }
    if tradeable is not None:
        book["tradeable"] = tradeable
    return book


def sample_recipe(
    *,
    output_qty: int = 1,
    craft_time: Decimal = Decimal("2"),
    inputs: tuple[RecipeIngredient, ...] | None = None,
) -> CraftingRecipe:
    return CraftingRecipe(
        "sample",
        "Finished",
        craft_time,
        inputs or (RecipeIngredient("Raw", 2),),
        output_qty=output_qty,
        crafting_fee=Decimal("1.5"),
    )


class DecimalConfigurationTests(unittest.TestCase):
    def test_global_decimal_context_is_configured(self) -> None:
        self.assertEqual(getcontext().prec, 28)
        self.assertEqual(getcontext().rounding, ROUND_HALF_EVEN)
        self.assertEqual(len(str(Decimal(1) / Decimal(3)).split(".")[1]), 28)

    def test_recipe_time_and_fee_load_as_decimal(self) -> None:
        document = {
            "schema_version": 1,
            "source": "decimal-test",
            "recipes": [{
                "recipe_id": "fractional",
                "output_name": "Fractional product",
                "craft_time_seconds": 131.25,
                "crafting_fee": 2.75,
                "inputs": [{"name": "Raw", "qty": 1}],
            }],
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "recipes.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            recipe = load_recipes(path)[0]
        self.assertEqual(recipe.craft_time_seconds, Decimal("131.25"))
        self.assertEqual(recipe.crafting_fee, Decimal("2.75"))
        self.assertIsInstance(recipe.craft_time_seconds, Decimal)
        self.assertIsInstance(recipe.crafting_fee, Decimal)


class DecimalSweepTests(unittest.TestCase):
    def setUp(self) -> None:
        self.recipe = sample_recipe()
        self.graph = {"sample": self.recipe}

    def test_cost_sweep_full_fill_across_multiple_ask_levels(self) -> None:
        books = {"Raw": make_book([(3, 5), (4, 7)])}
        cost, fill = cost_and_fill("Raw", 8, books)
        self.assertEqual(cost, Decimal("27"))
        self.assertEqual(fill, 8)

    def test_cost_sweep_partial_fill_returns_available_cost_and_fill(self) -> None:
        books = {"Raw": make_book([(3, 5), (4, 7)])}
        cost, fill = cost_and_fill("Raw", 20, books)
        self.assertEqual(cost, Decimal("43"))
        self.assertEqual(fill, 12)

    def test_cost_sweep_zero_q(self) -> None:
        self.assertEqual(cost_and_fill("Raw", 0, {}), (Decimal("0"), 0))

    def test_revenue_instant_full_and_partial_fill(self) -> None:
        books = {"Finished": make_book(bids=[(20, 2), (18, 3)])}
        full, gross, sold = revenue_instant(self.recipe, 4, books)
        self.assertEqual(full, Decimal("76"))
        self.assertEqual(gross, Decimal("76"))
        self.assertEqual(sold, 4)
        full, gross, sold = revenue_instant(self.recipe, 7, books)
        self.assertIsNone(full)
        self.assertEqual(gross, Decimal("94"))
        self.assertEqual(sold, 5)

    def test_tax_aggregate_and_per_level(self) -> None:
        levels = (Decimal("50.5"), Decimal("50.5"))
        self.assertEqual(tax(sum(levels), Decimal("0.01")), Decimal("1"))
        self.assertEqual(
            tax(levels, Decimal("0.01"), mode="per_level", rounding=ROUND_HALF_UP),
            Decimal("2"),
        )

    def test_tax_defaults_match_observed_game_rounding(self) -> None:
        self.assertEqual(tax(Decimal("147"), Decimal("0.01")), Decimal("1"))
        self.assertEqual(tax(Decimal("150"), Decimal("0.01")), Decimal("1"))
        self.assertEqual(
            tax((Decimal("50"), Decimal("50"), Decimal("50")), Decimal("0.01")),
            Decimal("1"),
        )
        self.assertEqual(
            tax(
                (Decimal("50"), Decimal("50"), Decimal("50")),
                Decimal("0.01"),
                mode="per_level",
            ),
            Decimal("0"),
        )

    def test_tax_rounding_mode_can_be_overridden(self) -> None:
        self.assertEqual(
            tax(Decimal("1.55"), Decimal("1"), rounding=ROUND_HALF_UP),
            Decimal("2"),
        )
        self.assertEqual(
            tax(Decimal("1.55"), Decimal("1"), rounding=ROUND_DOWN),
            Decimal("1"),
        )

    def test_tax_module_defaults_are_configurable(self) -> None:
        original = crafting_arbitrage.tax
        self.assertTrue(callable(original))
        import idleclans_market_flipper.crafting_depth as depth

        previous_mode = depth.TAX_AGGREGATION_MODE
        previous_rounding = depth.TAX_ROUNDING_MODE
        try:
            depth.TAX_AGGREGATION_MODE = "per_level"
            depth.TAX_ROUNDING_MODE = ROUND_DOWN
            self.assertEqual(
                tax((Decimal("50.5"), Decimal("50.5")), Decimal("0.01")),
                Decimal("0"),
            )
        finally:
            depth.TAX_AGGREGATION_MODE = previous_mode
            depth.TAX_ROUNDING_MODE = previous_rounding


class LiquidityAndFlagTests(unittest.TestCase):
    def setUp(self) -> None:
        self.recipe = sample_recipe()
        self.graph = {"sample": self.recipe}

    def test_qmax_buy_direct_linear_and_bottleneck(self) -> None:
        books = {
            "Raw": make_book(asks=[(10, 19)]),
            "Finished": make_book(),
        }
        self.assertEqual(q_max_buy_direct(self.recipe, books), (9, "Raw"))

    def test_qmax_buy_direct_selects_tightest_of_multiple_inputs(self) -> None:
        recipe = sample_recipe(
            inputs=(RecipeIngredient("Raw", 2), RecipeIngredient("Ore", 1))
        )
        books = {
            "Raw": make_book(asks=[(10, 100)]),
            "Ore": make_book(asks=[(10, 7)]),
        }
        self.assertEqual(q_max_buy_direct(recipe, books), (7, "Ore"))

    def test_qmax_sell_honors_output_qty_one_thousand(self) -> None:
        arrow = sample_recipe(output_qty=1000, inputs=(RecipeIngredient("Iron bar", 1),))
        books = {
            "Iron bar": make_book(),
            "Finished": make_book(bids=[(20, 1500)]),
        }
        self.assertEqual(q_max_sell(arrow, books), 1)

    def test_arrow_is_green_for_one_and_yellow_for_two_actions(self) -> None:
        arrow = sample_recipe(output_qty=1000, inputs=(RecipeIngredient("Iron bar", 1),))
        graph = {"sample": arrow}
        books = {
            "Iron bar": make_book(asks=[(10, 100)]),
            "Finished": make_book(bids=[(20, 1500)]),
        }
        one = evaluate_depth_path(arrow, graph, books, 1, "direct", Decimal("0.01"))
        two = evaluate_depth_path(arrow, graph, books, 2, "direct", Decimal("0.01"))
        self.assertEqual(one.flag, "GREEN")
        self.assertEqual(one.q_max_sell, 1)
        self.assertEqual(two.flag, "YELLOW")
        self.assertIsNone(two.net_profit)
        self.assertIsNotNone(two.net_profit_instant)
        self.assertEqual(two.sold, 1500)

    def test_no_book_http_200_empty_arrays_is_red(self) -> None:
        books = {
            "Raw": make_book(asks=[], bids=[]),
            "Finished": make_book(),
        }
        result = evaluate_depth_path(
            self.recipe, self.graph, books, 1, "direct", Decimal("0.01")
        )
        self.assertEqual(result.flag, "RED")
        self.assertEqual(result.reason, "no_book:Raw")
        self.assertIsNone(result.net_profit)

    def test_nontradeable_input_is_red_and_explicit(self) -> None:
        books = {
            "Raw": make_book(asks=[], bids=[], tradeable=False),
            "Finished": make_book(),
        }
        result = evaluate_depth_path(
            self.recipe, self.graph, books, 1, "direct", Decimal("0.01")
        )
        self.assertEqual(result.flag, "RED")
        self.assertEqual(result.reason, "nontradeable:Raw")
        self.assertEqual(result.q_max_buy, 0)
        self.assertIsNone(result.net_profit)

    def test_red_when_buy_depth_is_insufficient(self) -> None:
        books = {
            "Raw": make_book(asks=[(10, 1)]),
            "Finished": make_book(),
        }
        result = evaluate_depth_path(
            self.recipe, self.graph, books, 1, "direct", Decimal("0.01")
        )
        self.assertEqual(result.flag, "RED")
        self.assertIsNone(result.net_profit)

    def test_zero_false_green_equivalence_for_one_thousand_random_batches(self) -> None:
        books = {
            "Raw": make_book(asks=[(10, 37)]),
            "Finished": make_book(bids=[(20, 23)]),
        }
        rng = random.Random(7701)
        q_buy, _ = q_max_buy_direct(self.recipe, books)
        q_sell = q_max_sell(self.recipe, books)
        for q in (rng.randint(1, 100_000) for _ in range(1000)):
            via_predicates = (
                "RED" if q > q_buy else "YELLOW" if q > q_sell else "GREEN"
            )
            via_qmax = classify_flag(
                self.recipe, q, books, G=self.graph, path="direct"
            )
            self.assertEqual(via_qmax, via_predicates)
            full_quote = evaluate_depth_path(
                self.recipe, self.graph, books, q, "direct", Decimal("0.01")
            )
            self.assertEqual(full_quote.flag, via_predicates)
            if via_predicates == "GREEN":
                self.assertLessEqual(q, min(q_buy, q_sell))

    def test_sell_side_is_bottleneck_when_sell_capacity_is_lower(self) -> None:
        books = {
            "Raw": make_book(asks=[(10, 1000)]),
            "Finished": make_book(bids=[(20, 1)]),
        }
        quote = evaluate_depth_path(
            self.recipe, self.graph, books, 1, "direct", Decimal("0.01")
        )
        self.assertLess(quote.q_max_sell, quote.q_max_buy)
        self.assertEqual(quote.bottleneck_side, "sell")
        self.assertEqual(quote.bottleneck_item, self.recipe.output_name)

    def test_gp_per_hour_uses_decimal_intermediate_before_float_conversion(self) -> None:
        profit = Decimal("1.234567890123456789")
        total_time = Decimal("7.25")
        hourly, status = compute_gp_per_hour(profit, total_time)
        expected = float(Decimal(profit) * Decimal(3600) / Decimal(total_time))
        self.assertEqual(status, "ok")
        self.assertEqual(hourly, expected)

    def test_qmax_expanded_binary_search_and_intermediate_output_yield(self) -> None:
        intermediate = CraftingRecipe(
            "intermediate",
            "Intermediate",
            Decimal("1"),
            (RecipeIngredient("Ore", 1),),
            output_qty=3,
        )
        root = CraftingRecipe(
            "root",
            "Finished",
            Decimal("2"),
            (RecipeIngredient("Intermediate", 2),),
        )
        graph = {"intermediate": intermediate, "root": root}
        books = {
            "Ore": make_book(asks=[(10, 5)]),
            "Finished": make_book(),
        }
        self.assertEqual(q_max_buy_expanded(root, graph, books), (7, "Ore"))



class CraftingDepthBoundaryTests(unittest.TestCase):
    def test_mixed_book_levels_report_quality_and_never_emit_zero_valuation(self) -> None:
        recipe = sample_recipe()
        books = {
            "Raw": {
                "sell_levels": [
                    {"price": 10, "quantity": 5},
                    {"price": 11, "quantity": -2},
                ],
                "buy_levels": [{"price": 8, "quantity": 5}],
            },
            "Finished": make_book(),
        }
        quote = evaluate_depth_path(
            recipe, {"sample": recipe}, books, 1, "direct", Decimal("0.01")
        )
        self.assertEqual(quote.flag, "RED")
        self.assertEqual(quote.reason, "invalid_book:Raw")
        self.assertEqual(
            quote.book_level_quality["Raw"]["sell_levels"],
            {
                "input_count": 2, "accepted_count": 1,
                "rejected_count": 1, "invalid_shape": False,
            },
        )
        self.assertIsNone(quote.gross_instant)
        self.assertIsNone(quote.sold)
        self.assertIsNone(quote.net_profit)

    def test_decimalized_book_preserves_rejections_for_v31_valuation(self) -> None:
        from idleclans_market_flipper.crafting_fast_scan import decimalize_book

        recipe = sample_recipe()
        books = {
            "Raw": decimalize_book({
                "sell_levels": [
                    {"price": "10", "quantity": "5"},
                    {"price": "11", "quantity": "-2"},
                ],
                "buy_levels": [{"price": "8", "quantity": "5"}],
            }),
            "Finished": make_book(),
        }
        quote = evaluate_depth_path(
            recipe, {"sample": recipe}, books, 1, "direct", Decimal("0.01")
        )
        self.assertEqual(quote.reason, "invalid_book:Raw")
        self.assertEqual(quote.book_level_quality["Raw"]["sell_levels"]["rejected_count"], 1)
        self.assertIsNone(quote.gross_instant)

    def test_decimal_and_book_level_invalid_inputs_are_rejected(self) -> None:
        for value in (True, "not-a-number", Decimal("-1"), Decimal("NaN")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _as_decimal(value, "test")

        self.assertEqual(_book_levels("Missing", {}, "sell_levels"), ())
        for side in ("sell_levels", "buy_levels"):
            for price in (
                Decimal("0"),
                Decimal("-1"),
                True,
                "not-a-number",
                Decimal("NaN"),
                Decimal("Infinity"),
            ):
                with self.subTest(side=side, price=price), self.assertRaises(
                    ValueError
                ):
                    _book_levels(
                        "Raw",
                        {"Raw": {side: [{"price": price, "quantity": 1}]}},
                        side,
                    )

        with self.assertRaises(ValueError):
            _book_levels(
                "Raw", {"Raw": {"sell_levels": [{"price": 1, "quantity": 0}]}},
                "sell_levels",
            )
        with self.assertRaises(ValueError):
            _book_levels("Raw", {"Raw": {"sell_levels": "invalid"}}, "sell_levels")
        with self.assertRaises(ValueError):
            _book_levels("Raw", {"Raw": {"sell_levels": [None]}}, "sell_levels")
        with self.assertRaises(ValueError):
            _book_levels(
                "Raw",
                {"Raw": {"sell_levels": [{"price": "NaN", "quantity": 1}]}},
                "sell_levels",
            )
        with self.assertRaises(ValueError):
            _book_levels(
                "Raw",
                {"Raw": {"sell_levels": [{"price": 1, "quantity": 0.5}]}},
                "sell_levels",
            )
        self.assertEqual(
            _well_defined(
                ("Raw",),
                {"Raw": {"sell_levels": [{"price": 1, "quantity": 0}]}},
            ),
            "invalid_book:Raw",
        )

    def test_zero_price_ask_and_bid_return_red_without_profit_metrics(self) -> None:
        recipe = sample_recipe()
        graph = {recipe.recipe_id: recipe}
        scenarios = (
            (
                "zero_ask",
                {
                    "Raw": make_book(asks=[(0, 100)]),
                    "Finished": make_book(bids=[(200, 100)]),
                },
            ),
            (
                "zero_bid",
                {
                    "Raw": make_book(asks=[(10, 100)]),
                    "Finished": make_book(bids=[(0, 100)]),
                },
            ),
        )

        for name, books in scenarios:
            with self.subTest(side=name):
                quote = evaluate_depth_path(
                    recipe, graph, books, 1, "direct", Decimal("0.01")
                )
                self.assertEqual(quote.flag, "RED")
                self.assertTrue((quote.reason or "").startswith("invalid_book:"))
                self.assertIsNone(quote.net_profit)
                self.assertIsNone(quote.net_profit_instant)
                self.assertIsNone(quote.cost_depth)
                self.assertIsNone(quote.cost_top1)
                self.assertIsNone(quote.gp_per_hour)

    def test_missing_nontradeable_empty_and_invalid_books_are_distinct(self) -> None:
        self.assertEqual(_book_reason(("Raw",), {}), "no_book:Raw")
        self.assertEqual(
            _book_reason(
                ("Raw",),
                {"Raw": {"tradeable": False, "sell_levels": [], "buy_levels": []}},
            ),
            "nontradeable:Raw",
        )
        self.assertEqual(
            _book_reason(
                ("Raw",),
                {"Raw": {"tradeable": True, "sell_levels": [], "buy_levels": []}},
            ),
            "no_book:Raw",
        )
        for side in ("sell_levels", "buy_levels"):
            self.assertEqual(
                _well_defined(
                    ("Raw",),
                    {"Raw": {side: [{"price": 0, "quantity": 1}]}},
                ),
                "invalid_book:Raw",
            )
        self.assertEqual(
            _well_defined(
                ("Raw",),
                {
                    "Raw": {
                        "sell_levels": [{"price": -1, "quantity": 1}],
                        "buy_levels": [],
                    }
                },
            ),
            "invalid_book:Raw",
        )

        recipe = sample_recipe()
        graph = {"sample": recipe}
        missing = {"Finished": make_book()}
        self.assertEqual(classify_flag(recipe, 1, missing, G=graph), "RED")
        invalid = {
            "Raw": {
                "sell_levels": [{"price": -1, "quantity": 1}],
                "buy_levels": [],
            },
            "Finished": make_book(),
        }
        self.assertEqual(classify_flag(recipe, 1, invalid, G=graph), "RED")

    def test_public_sweep_and_time_argument_validation(self) -> None:
        with self.assertRaises(ValueError):
            cost_and_fill("Raw", -1, {})
        with self.assertRaises(ValueError):
            revenue_instant("Finished", True, {})
        self.assertEqual(revenue_instant("Finished", 0, {}), (Decimal("0"), Decimal("0"), 0))
        with self.assertRaises(ValueError):
            evaluate_depth_path(
                sample_recipe(),
                {"sample": sample_recipe()},
                {},
                0,
                "direct",
                Decimal("0.01"),
            )
        with self.assertRaises(ValueError):
            compute_gp_per_hour(Decimal("1"), Decimal("-1"))

    def test_tax_validation_and_invalid_aggregation_mode(self) -> None:
        for rate in (True, "bad", Decimal("-0.01"), Decimal("NaN")):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                tax(Decimal("100"), rate)
        with self.assertRaises(ValueError):
            tax(Decimal("100"), Decimal("1.01"))
        with self.assertRaises(ValueError):
            tax(Decimal("100"), Decimal("0.01"), mode="unknown")

    def test_empty_input_recipe_has_unbounded_buy_limits(self) -> None:
        recipe = CraftingRecipe(
            "bare",
            "Bare product",
            Decimal("0"),
            (),
            output_qty=1,
            crafting_fee=Decimal("0"),
        )
        graph = {"bare": recipe}
        self.assertEqual(
            q_max_buy_direct(recipe, {}),
            (MAX_UNBOUNDED_CRAFTS, None),
        )
        self.assertEqual(
            q_max_buy_expanded(recipe, graph, {}),
            (MAX_UNBOUNDED_CRAFTS, None),
        )

    def test_top_one_missing_book_bid_sweep_and_zero_capital_metrics(self) -> None:
        self.assertIsNone(_top1_cost({"Raw": 1}, {}))
        books = {"Finished": make_book(bids=[(50, 1), (45, 2)])}
        self.assertEqual(
            _bid_level_proceeds("Finished", 3, books),
            (Decimal("50"), Decimal("90")),
        )
        roi, hourly, status = _profit_metrics(
            Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")
        )
        self.assertIsNone(roi)
        self.assertIsNone(hourly)
        self.assertEqual(status, "instant_craft")
        self.assertEqual(
            _profit_metrics(None, Decimal("0"), Decimal("0"), Decimal("1")),
            (None, None, None),
        )

    def test_per_level_tax_mode_is_used_by_path_evaluator(self) -> None:
        import idleclans_market_flipper.crafting_depth as depth_module

        recipe = sample_recipe(output_qty=2, inputs=(RecipeIngredient("Raw", 2),))
        books = {
            "Raw": make_book(asks=[(10, 4)]),
            "Finished": make_book(bids=[(50, 1), (50, 1)]),
        }
        old_mode = depth_module.TAX_AGGREGATION_MODE
        old_rounding = depth_module.TAX_ROUNDING_MODE
        try:
            depth_module.TAX_AGGREGATION_MODE = "per_level"
            depth_module.TAX_ROUNDING_MODE = ROUND_HALF_UP
            result = evaluate_depth_path(
                recipe,
                {"sample": recipe},
                books,
                1,
                "direct",
                Decimal("0.01"),
            )
        finally:
            depth_module.TAX_AGGREGATION_MODE = old_mode
            depth_module.TAX_ROUNDING_MODE = old_rounding
        self.assertEqual(result.net_profit_instant, Decimal("76.5"))
        self.assertEqual(result.flag, "GREEN")

class RecipeGraphVectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.recipes = load_recipes(CATALOGUE)
        cls.graph = validate_recipe_graph(cls.recipes)

    def test_potion_of_ascension_three_level_dag_expands_raw_serpent_leaf(self) -> None:
        counts, leaves = _expanded_recipe_plan(
            "potion_of_ascension", self.graph, 1
        )
        self.assertIn("potion_of_ascension", counts)
        self.assertIn("raw sea serpent", {name.casefold() for name in leaves})
        self.assertTrue(any("obsidian" in name.casefold() for name in leaves))

    def test_otherworldly_platebody_diamond_aggregates_shared_leaf_demand(self) -> None:
        counts, leaves = _expanded_recipe_plan(
            "otherworldly_platebody", self.graph, 1
        )
        self.assertGreaterEqual(len(counts), 3)
        expected: dict[str, int] = {}
        by_output = {recipe.output_name: recipe for recipe in self.graph.values()}
        for recipe_id, crafts in counts.items():
            for ingredient in self.graph[recipe_id].inputs:
                if ingredient.name not in by_output:
                    expected[ingredient.name] = (
                        expected.get(ingredient.name, 0) + ingredient.qty * crafts
                    )
        self.assertEqual(leaves, expected)

    def test_silver_precision_ring_expanded_time_is_fifteen_but_direct_is_instant(self) -> None:
        books: dict[str, Any] = {}
        for recipe in self.recipes:
            books[recipe.output_name] = make_book()
            for ingredient in recipe.inputs:
                books.setdefault(ingredient.name, make_book())
        recipe = self.graph["silver_precision_ring"]
        direct = evaluate_depth_path(
            recipe, self.graph, books, 1, "direct", Decimal("0.01")
        )
        expanded = evaluate_depth_path(
            recipe, self.graph, books, 1, "expanded", Decimal("0.01")
        )
        self.assertEqual(direct.total_time, Decimal("0"))
        self.assertEqual(direct.gp_per_hour_status, "instant_craft")
        self.assertIsNone(direct.gp_per_hour)
        self.assertEqual(expanded.total_time, Decimal("15"))
        self.assertEqual(expanded.gp_per_hour_status, "ok")
        self.assertIsNotNone(expanded.gp_per_hour)
        self.assertEqual(compute_gp_per_hour(Decimal("5"), Decimal("0")), (None, "instant_craft"))

    def test_expanded_qmax_is_available_for_potion_and_diamond_dags(self) -> None:
        books: dict[str, Any] = {}
        for recipe in self.recipes:
            books[recipe.output_name] = make_book(
                asks=[(10, 100_000)], bids=[(20, 100_000)]
            )
            for ingredient in recipe.inputs:
                books.setdefault(
                    ingredient.name,
                    make_book(asks=[(10, 100_000)], bids=[(20, 100_000)]),
                )
        for recipe_id in ("potion_of_ascension", "otherworldly_platebody"):
            with self.subTest(recipe_id=recipe_id):
                q_max, bottleneck = q_max_buy_expanded(
                    self.graph[recipe_id], self.graph, books
                )
                self.assertGreater(q_max, 0)
                self.assertIsNotNone(bottleneck)

    def test_citadel_platebody_component_nontradeable_is_red(self) -> None:
        books: dict[str, object] = {}
        for recipe in self.recipes:
            books[recipe.output_name] = make_book()
            for ingredient in recipe.inputs:
                books.setdefault(ingredient.name, make_book())
        component = "Citadel platebody component"
        books[component] = make_book(asks=[], bids=[], tradeable=False)
        result = evaluate_depth_path(
            self.graph["citadel_platebody"],
            self.graph,
            books,
            1,
            "direct",
            Decimal("0.01"),
        )
        self.assertEqual(result.flag, "RED")
        self.assertEqual(result.reason, f"nontradeable:{component}")
        self.assertEqual(result.q_max_buy, 0)
        self.assertIsNone(result.net_profit)
        self.assertIsNone(result.gp_per_hour)


class MultiBatchCompatibilityTests(unittest.TestCase):
    def test_multi_batch_grid_reuses_snapshot_and_adds_path_diagnostics(self) -> None:
        recipe = sample_recipe()
        books = {
            "Raw": make_book(asks=[(10, 100)]),
            "Finished": make_book(bids=[(20, 100)]),
        }
        results = evaluate_recipes_multi_batch(
            [recipe], books, (1, 10, 50), tax_rate=Decimal("0.01")
        )
        self.assertEqual(set(results), {1, 10, 50})
        for batch in (1, 10, 50):
            row = results[batch][0]
            self.assertEqual(row.target_crafts, batch)
            self.assertIn(row.flag, {"GREEN", "YELLOW", "RED"})
            self.assertIsNotNone(row.direct_flag)
            self.assertIsNotNone(row.expanded_flag)
            self.assertIsNotNone(row.direct_q_max_buy)
            self.assertIsNotNone(row.direct_q_max_instant)
            self.assertIsNotNone(row.direct_bottleneck_item)
            self.assertIsNotNone(row.direct_total_time_seconds)
            self.assertIsNotNone(row.expanded_total_time_seconds)
            self.assertEqual(row.expanded_leaf_requirements, {"Raw": batch * 2})

    def test_multi_batch_public_result_enforces_yellow_and_red_profit_contracts(self) -> None:
        recipe = sample_recipe()

        yellow_books = {
            "Raw": make_book(asks=[(10, 100)]),
            "Finished": make_book(bids=[(20, 1)]),
        }
        yellow = evaluate_recipes_multi_batch(
            [recipe], yellow_books, (2,), tax_rate=Decimal("0.01")
        )[2][0]
        self.assertEqual(yellow.flag, "YELLOW")
        self.assertIsNone(yellow.net_profit)
        self.assertIsNotNone(yellow.net_profit_instant)

        red_books = {
            "Raw": make_book(asks=[(10, 1)]),
            "Finished": make_book(bids=[(20, 100)]),
        }
        red = evaluate_recipes_multi_batch(
            [recipe], red_books, (1,), tax_rate=Decimal("0.01")
        )[1][0]
        self.assertEqual(red.flag, "RED")
        self.assertIsNone(red.best_path)
        self.assertIsNone(red.net_profit)
        self.assertIsNone(red.gp_per_hour)

    def test_legacy_result_has_new_optional_fields_defaulted_to_none(self) -> None:
        recipe = sample_recipe()
        books = {
            "Raw": make_book(),
            "Finished": make_book(),
        }
        result = crafting_arbitrage.evaluate_recipe(
            "sample", {"sample": recipe}, books
        )
        self.assertIsNone(result.flag)
        self.assertIsNone(result.gp_per_hour_status)
        self.assertIsNone(result.bottleneck_side)
        self.assertIsNone(result.q_max_buy)
        self.assertIsNone(result.q_max_instant)
        self.assertIsNone(result.expanded_total_time_seconds)
        self.assertIsNone(result.expanded_leaf_requirements)

    def test_multi_batch_rejects_invalid_sizes(self) -> None:
        recipe = sample_recipe()
        with self.assertRaises(ValueError):
            evaluate_recipes_multi_batch([recipe], {}, ())
        with self.assertRaises(ValueError):
            evaluate_recipes_multi_batch([recipe], {}, (1, 0))
        with self.assertRaises(ValueError):
            evaluate_recipes_multi_batch([recipe], {}, (1, 1))


if __name__ == "__main__":
    unittest.main()
