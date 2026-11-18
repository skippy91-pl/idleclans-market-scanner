"""Regression tests for the offline crafting depth benchmark denominator."""

import unittest
from types import SimpleNamespace

from tools.benchmark_crafting_depth import _direct_tradeable


class DirectFeasibleDenominatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.result = SimpleNamespace(recipe_id="sample", output_name="Finished item")
        self.recipes = {
            "sample": SimpleNamespace(
                inputs=(SimpleNamespace(name="Input A"), SimpleNamespace(name="Input B"))
            )
        }
        self.valid_books = {
            "Input A": {"tradeable": True, "sell_levels": [{"price": 10, "quantity": 5}]},
            "Input B": {"tradeable": True, "sell_levels": [{"price": 20, "quantity": 5}]},
        }

    def test_tradeable_inputs_with_ask_depth_are_eligible(self) -> None:
        self.assertTrue(
            _direct_tradeable(self.result, self.recipes, self.valid_books)
        )

    def test_missing_book_is_excluded_from_denominator(self) -> None:
        books = dict(self.valid_books)
        del books["Input B"]
        self.assertFalse(_direct_tradeable(self.result, self.recipes, books))

    def test_empty_http_200_book_is_excluded_from_denominator(self) -> None:
        books = dict(self.valid_books)
        books["Input B"] = {"tradeable": True, "sell_levels": [], "buy_levels": []}
        self.assertFalse(_direct_tradeable(self.result, self.recipes, books))

    def test_nontradeable_input_is_excluded_from_denominator(self) -> None:
        books = dict(self.valid_books)
        books["Input B"] = {"tradeable": False, "sell_levels": []}
        self.assertFalse(_direct_tradeable(self.result, self.recipes, books))


if __name__ == "__main__":
    unittest.main()
