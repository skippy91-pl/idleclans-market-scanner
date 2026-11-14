"""Tests for the immutable crafting recipe model and graph utilities."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
    expand_recipe_inputs,
    load_recipes,
    validate_recipe_graph,
)

ROOT = Path(__file__).resolve().parents[1]


def make_recipe(
    recipe_id: str = "sample",
    output_name: str = "Sample item",
    inputs: tuple[RecipeIngredient, ...] = (RecipeIngredient("Raw material", 1),),
    output_qty: int = 1,
    craft_time_seconds: float = 1.0,
    crafting_fee: int = 0,
    save_rate: float = 0.0,
) -> CraftingRecipe:
    return CraftingRecipe(
        recipe_id=recipe_id,
        output_name=output_name,
        craft_time_seconds=craft_time_seconds,
        inputs=inputs,
        output_qty=output_qty,
        crafting_fee=crafting_fee,
        save_rate=save_rate,
    )


class CraftingRecipeModelTests(unittest.TestCase):
    def write_catalogue(self, document: Any) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "recipes.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_loads_verified_plank_catalogue(self):
        recipes = load_recipes(ROOT / "data" / "crafting_recipes.json")
        self.assertEqual(
            [recipe.output_name for recipe in recipes],
            [
                "Spruce plank",
                "Pine plank",
                "Oak plank",
                "Maple plank",
                "Teak plank",
                "Chestnut plank",
                "Mahogany plank",
                "Yew plank",
                "Redwood plank",
                "Magical plank",
            ],
        )
        self.assertTrue(all(recipe.output_qty == 1 for recipe in recipes))
        self.assertTrue(all(recipe.crafting_fee == 0 for recipe in recipes))
        self.assertTrue(all(recipe.save_rate == 0.0 for recipe in recipes))
        self.assertEqual([r.craft_time_seconds for r in recipes[-2:]], [12.0, 15.0])

    def test_loader_applies_optional_field_defaults(self):
        document = {
            "schema_version": 1,
            "source": "unit-test",
            "recipes": [
                {
                    "recipe_id": "basic",
                    "output_name": "Basic item",
                    "craft_time_seconds": 2,
                    "inputs": [{"name": "Raw item", "qty": 1}],
                }
            ],
        }
        recipe = load_recipes(self.write_catalogue(document))[0]
        self.assertEqual((recipe.output_qty, recipe.crafting_fee, recipe.save_rate), (1, 0, 0.0))

    def test_loader_rejects_invalid_catalogue_metadata(self):
        base = {"schema_version": 1, "source": "unit-test", "recipes": []}
        cases = [
            {**base, "schema_version": 2},
            {**base, "schema_version": True},
            {**base, "source": " "},
            {**base, "source": 3},
            {**base, "recipes": {}},
            [],
        ]
        for document in cases:
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    load_recipes(self.write_catalogue(document))

    def test_loader_rejects_malformed_recipe_and_ingredient_shapes(self):
        base = {"schema_version": 1, "source": "unit-test", "recipes": []}
        rows = [
            "not-an-object",
            {"recipe_id": "x", "output_name": "X", "craft_time_seconds": 1},
            {
                "recipe_id": "x",
                "output_name": "X",
                "craft_time_seconds": 1,
                "inputs": ["not-an-object"],
            },
            {
                "recipe_id": "x",
                "output_name": "X",
                "craft_time_seconds": 1,
                "inputs": [{"name": " ", "qty": 1}],
            },
            {
                "recipe_id": "x",
                "output_name": "X",
                "craft_time_seconds": 1,
                "inputs": [{"name": "Raw", "qty": 0}],
            },
        ]
        for row in rows:
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    load_recipes(self.write_catalogue({**base, "recipes": [row]}))

    def test_loader_rejects_bad_numeric_fields(self):
        base = {
            "schema_version": 1,
            "source": "unit-test",
            "recipes": [
                {
                    "recipe_id": "x",
                    "output_name": "X",
                    "craft_time_seconds": 1,
                    "inputs": [],
                }
            ],
        }
        overrides = [
            {"output_qty": 0},
            {"output_qty": True},
            {"craft_time_seconds": 0},
            {"craft_time_seconds": "1"},
            {"crafting_fee": -1},
            {"crafting_fee": False},
            {"save_rate": -0.1},
            {"save_rate": 1.0},
            {"save_rate": float("nan")},
            {"save_rate": True},
        ]
        for override in overrides:
            row = {**base["recipes"][0], **override}
            with self.subTest(override=override):
                with self.assertRaises(ValueError):
                    load_recipes(self.write_catalogue({**base, "recipes": [row]}))

    def test_loader_reports_missing_and_invalid_json_files(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "missing.json"
            malformed = Path(folder) / "malformed.json"
            malformed.write_text("{broken", encoding="utf-8")
            for path in (missing, malformed):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    load_recipes(path)

    def test_graph_accepts_shared_dependencies_and_empty_input(self):
        shared = make_recipe("shared", "Shared", (RecipeIngredient("Raw", 1),))
        left = make_recipe("left", "Left", (RecipeIngredient("Shared", 1),))
        right = make_recipe("right", "Right", (RecipeIngredient("Shared", 2),))
        self.assertEqual(validate_recipe_graph([left, right, shared]), {
            "left": left,
            "right": right,
            "shared": shared,
        })
        self.assertEqual(validate_recipe_graph([]), {})

    def test_graph_rejects_duplicate_ids_and_output_names(self):
        first = make_recipe("same", "First")
        duplicate_id = make_recipe("same", "Second")
        duplicate_output = make_recipe("other", "First")
        for recipes in ([first, duplicate_id], [first, duplicate_output]):
            with self.subTest(recipes=recipes), self.assertRaises(ValueError):
                validate_recipe_graph(recipes)

    def test_graph_rejects_cycles(self):
        recipe_a = make_recipe("a", "A", (RecipeIngredient("B", 1),))
        recipe_b = make_recipe("b", "B", (RecipeIngredient("A", 1),))
        with self.assertRaisesRegex(ValueError, "cycle"):
            validate_recipe_graph([recipe_a, recipe_b])

    def test_graph_rejects_invalid_dataclass_values(self):
        valid = make_recipe()
        invalid_recipes = [
            replace(valid, recipe_id=""),
            replace(valid, output_name=" "),
            replace(valid, output_qty=0),
            replace(valid, craft_time_seconds=0),
            replace(valid, crafting_fee=-1),
            replace(valid, save_rate=1.0),
            replace(valid, save_rate=-0.1),
            replace(valid, inputs=(RecipeIngredient(" ", 1),)),
            replace(valid, inputs=(RecipeIngredient("Raw", 0),)),
        ]
        for recipe in invalid_recipes:
            with self.subTest(recipe=recipe), self.assertRaises(ValueError):
                validate_recipe_graph([recipe])

    def test_expands_intermediates_with_output_batch_rounding(self):
        board = make_recipe(
            "board",
            "Wood board",
            (RecipeIngredient("Oak log", 2),),
            output_qty=2,
        )
        final = make_recipe(
            "final",
            "Wooden tool",
            (RecipeIngredient("Wood board", 3), RecipeIngredient("Iron bar", 1)),
        )
        graph = validate_recipe_graph([board, final])
        self.assertEqual(expand_recipe_inputs("final", graph), {"Oak log": 4, "Iron bar": 1})
        self.assertEqual(
            expand_recipe_inputs("final", graph, target_crafts=2),
            {"Oak log": 6, "Iron bar": 2},
        )

    def test_can_leave_intermediate_inputs_unexpanded(self):
        board = make_recipe("board", "Wood board", (RecipeIngredient("Oak log", 2),), output_qty=2)
        final = make_recipe("final", "Wooden tool", (RecipeIngredient("Wood board", 3),))
        graph = validate_recipe_graph([board, final])
        self.assertEqual(
            expand_recipe_inputs("final", graph, expand_intermediates=False),
            {"Wood board": 3},
        )

    def test_expansion_validates_recipe_and_craft_count(self):
        graph = {"sample": make_recipe()}
        with self.assertRaisesRegex(ValueError, "unknown recipe_id"):
            expand_recipe_inputs("missing", graph)
        for count in (0, -1, True, 1.5):
            with self.subTest(count=count), self.assertRaises(ValueError):
                expand_recipe_inputs("sample", graph, target_crafts=count)

    def test_expansion_aggregates_repeated_raw_inputs_and_empty_recipes(self):
        combined = make_recipe(
            "combined",
            "Combined",
            (RecipeIngredient("Dust", 2), RecipeIngredient("Dust", 3)),
        )
        empty = make_recipe("empty", "Empty", ())
        graph = validate_recipe_graph([combined, empty])
        self.assertEqual(expand_recipe_inputs("combined", graph, 2), {"Dust": 10})
        self.assertEqual(expand_recipe_inputs("empty", graph), {})


if __name__ == "__main__":
    unittest.main()
