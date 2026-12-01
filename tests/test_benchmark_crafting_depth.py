"""Regression tests for the direct-feasible denominator and expanded savings metric."""

from __future__ import annotations

import csv
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
)
from tools.benchmark_crafting_depth import (
    CSV_FIELDS,
    _comparison_row,
    _direct_feasible,
    _metrics,
    write_csv_report,
    write_json_report,
)


def make_book(
    *,
    asks: list[tuple[str, int]] | None = None,
    bids: list[tuple[str, int]] | None = None,
    tradeable: bool = True,
) -> dict[str, object]:
    return {
        "sell_levels": [
            {"price": price, "quantity": quantity}
            for price, quantity in (asks or [])
        ],
        "buy_levels": [
            {"price": price, "quantity": quantity}
            for price, quantity in (bids or [])
        ],
        "tradeable": tradeable,
    }


class DirectFeasibleDenominatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.recipe = CraftingRecipe(
            "finished",
            "Finished",
            Decimal("1"),
            (RecipeIngredient("Bar", 1),),
        )

    def test_bid_only_input_book_is_excluded(self) -> None:
        books = {
            "Bar": make_book(bids=[("10", 500)]),
        }
        self.assertFalse(_direct_feasible(self.recipe, books, 50))

    def test_empty_ask_input_book_is_excluded(self) -> None:
        books = {
            "Bar": make_book(asks=[], bids=[]),
        }
        self.assertFalse(_direct_feasible(self.recipe, books, 50))

    def test_ask_depth_must_cover_the_entire_requested_batch(self) -> None:
        books = {
            "Bar": make_book(asks=[("10", 49)]),
        }
        self.assertFalse(_direct_feasible(self.recipe, books, 50))
        books["Bar"] = make_book(asks=[("10", 50)])
        self.assertTrue(_direct_feasible(self.recipe, books, 50))

    def test_nontradeable_or_unknown_tradeability_is_excluded(self) -> None:
        self.assertFalse(
            _direct_feasible(
                self.recipe,
                {"Bar": make_book(asks=[("10", 100)], tradeable=False)},
                50,
            )
        )
        unknown = {"Bar": {"sell_levels": [{"price": 10, "quantity": 100}]}}
        self.assertFalse(_direct_feasible(self.recipe, unknown, 50))


class ExpandedSavingsMetricTests(unittest.TestCase):
    def setUp(self) -> None:
        self.intermediate = CraftingRecipe(
            "bar",
            "Bar",
            Decimal("1"),
            (RecipeIngredient("Raw", 1),),
        )
        self.finished = CraftingRecipe(
            "finished",
            "Finished",
            Decimal("1"),
            (RecipeIngredient("Bar", 1),),
        )
        self.graph = {
            self.intermediate.recipe_id: self.intermediate,
            self.finished.recipe_id: self.finished,
        }
        self.books = {
            "Raw": make_book(asks=[("98", 100)]),
            "Bar": make_book(asks=[("100", 100)]),
            "Finished": make_book(bids=[("200", 100)]),
        }

    def test_expanded_win_at_exactly_two_percent(self) -> None:
        row = _comparison_row(
            self.finished, self.graph, self.books, 1, Decimal("0.01")
        )
        self.assertTrue(row["direct_feasible"])
        self.assertTrue(row["expanded_feasible"])
        self.assertTrue(row["expanded_win"])
        self.assertEqual(Decimal(row["cost_direct"]), Decimal("100"))
        self.assertEqual(Decimal(row["cost_expanded"]), Decimal("98"))
        self.assertEqual(Decimal(row["savings_pct"]), Decimal("2.00"))

    def test_expanded_win_below_two_percent_is_rejected(self) -> None:
        self.books["Raw"] = make_book(asks=[("98.01", 100)])
        row = _comparison_row(
            self.finished, self.graph, self.books, 1, Decimal("0.01")
        )
        self.assertFalse(row["expanded_win"])
        self.assertEqual(Decimal(row["savings_pct"]), Decimal("1.99"))

    def test_expanded_red_path_cannot_count_as_a_win(self) -> None:
        self.books["Raw"] = make_book(asks=[("98", 0)])
        row = _comparison_row(
            self.finished, self.graph, self.books, 1, Decimal("0.01")
        )
        self.assertTrue(row["direct_feasible"])
        self.assertFalse(row["expanded_feasible"])
        self.assertFalse(row["expanded_win"])

    def test_zero_priced_input_books_are_invalid_without_savings(self) -> None:
        self.books["Bar"] = make_book(asks=[("0", 100)])
        self.books["Raw"] = make_book(asks=[("0", 100)])
        row = _comparison_row(
            self.finished, self.graph, self.books, 1, Decimal("0.01")
        )
        self.assertFalse(row["direct_feasible"])
        self.assertFalse(row["expanded_feasible"])
        self.assertIsNone(row["cost_direct"])
        self.assertIsNone(row["cost_expanded"])
        self.assertIsNone(row["savings_pct"])
        self.assertFalse(row["expanded_win"])

    def test_b_fraction_is_derived_only_from_eligible_recipes(self) -> None:
        rows = [
            {"n": 50, "direct_feasible": True, "expanded_win": True},
            {"n": 50, "direct_feasible": True, "expanded_win": True},
            {"n": 50, "direct_feasible": True, "expanded_win": False},
            {"n": 50, "direct_feasible": False, "expanded_win": True},
        ]
        metrics = _metrics(rows, 50)
        self.assertEqual(metrics["direct_feasible"], 3)
        self.assertEqual(metrics["expanded_wins"], 2)
        self.assertEqual(metrics["B_fraction"], "2/3")
        self.assertEqual(Decimal(metrics["B_pct"]), Decimal("66.66666666666666666666666667"))
        self.assertEqual(metrics["decision"], "GO")

    def test_zero_denominator_is_not_reported_as_zero_percent(self) -> None:
        metrics = _metrics(
            [{"n": 50, "direct_feasible": False, "expanded_win": False}],
            50,
        )
        self.assertIsNone(metrics["B_fraction"])
        self.assertIsNone(metrics["B_pct"])
        self.assertEqual(metrics["decision"], "NOT_EVALUABLE")

    def test_json_and_csv_exports_keep_all_raw_rows_and_named_columns(self) -> None:
        result = {
            "catalogue_recipes": 1,
            "recipe_results": [
                {
                    "recipe_id": "finished",
                    "n": 50,
                    "direct_feasible": True,
                    "cost_direct": "100",
                    "expanded_feasible": True,
                    "cost_expanded": "98",
                    "savings_pct": "2.00",
                    "expanded_win": True,
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            json_path = Path(directory) / "audit.json"
            csv_path = Path(directory) / "audit.csv"
            write_json_report(json_path, result)
            write_csv_report(csv_path, result)
            self.assertIn('"recipe_results"', json_path.read_text(encoding="utf-8"))
            with csv_path.open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(tuple(reader.fieldnames or ()), CSV_FIELDS)
                rows = list(reader)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["recipe_id"], "finished")
            self.assertEqual(rows[0]["expanded_win"], "True")


if __name__ == "__main__":
    unittest.main()
