"""Tests for the immutable crafting recipe model and graph utilities."""

import json
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from idleclans_market_flipper.crafting_arbitrage import evaluate_recipes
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

    def test_loads_verified_full_164_recipe_catalogue(self):
        catalogue_path = ROOT / "data" / "crafting_recipes.json"
        document = json.loads(catalogue_path.read_text(encoding="utf-8"))
        recipes = load_recipes(catalogue_path)
        outputs = [recipe.output_name for recipe in recipes]
        counts = Counter(recipe.skill for recipe in recipes)
        plank_names = [
            "Spruce plank", "Pine plank", "Oak plank", "Maple plank", "Teak plank",
            "Chestnut plank", "Mahogany plank", "Yew plank", "Redwood plank", "Magical plank",
        ]
        bar_names = {
            "Bronze bar", "Iron bar", "Silver bar", "Steel bar", "Gold bar",
            "Platinum bar", "Meteorite bar", "Diamond bar", "Titanium bar",
            "Astronomical bar", "Otherworldly bar",
        }
        potion_names = {
            "Potion of swiftness", "Potion of negotiation", "Potion of resurrection",
            "Potion of forgery", "Potion of great sight", "Potion of trickery",
            "Potion of dark magic", "Potion of pure power", "Potion of ancient knowledge",
            "Dragonfire potion", "Potion of ascension",
        }
        self.assertEqual(document["schema_version"], 1)
        self.assertEqual(
            document["source"],
            "clanlytics_tasks_export_2026-05-26_wiki_crosschecked_2026-11-15",
        )
        self.assertEqual(len(recipes), 164)
        self.assertEqual(
            counts,
            {
                "Carpentry": 11,
                "Smithing": 74,
                "Crafting": 34,
                "Brewing": 11,
                "Cooking": 26,
                "ItemCreation": 8,
            },
        )
        self.assertEqual(outputs[:10], plank_names)
        ignis = next(recipe for recipe in recipes if recipe.recipe_id == "ignis_heartwood")
        self.assertEqual(ignis.output_name, "Ignis heartwood")
        self.assertEqual(ignis.output_qty, 1)
        self.assertEqual(ignis.craft_time_seconds, 131.25)
        self.assertEqual(ignis.crafting_fee, 0)
        self.assertEqual(ignis.base_crafting_fee, 175)
        self.assertEqual(ignis.save_rate, 0.0)
        self.assertEqual(ignis.output_item_id, 913)
        self.assertEqual(
            [(ingredient.name, ingredient.qty, ingredient.item_id) for ingredient in ignis.inputs],
            [("Ignis log", 3, 912)],
        )
        spruce = next(recipe for recipe in recipes if recipe.recipe_id == "spruce_plank")
        self.assertEqual(spruce.output_item_id, 20)
        self.assertEqual(spruce.base_crafting_fee, 50)
        self.assertEqual(
            [(ingredient.name, ingredient.qty, ingredient.item_id) for ingredient in spruce.inputs],
            [("Normal log", 1, 0)],
        )
        basilisk = next(recipe for recipe in recipes if recipe.recipe_id == "basilisk_scale_coat")
        self.assertEqual(basilisk.output_item_id, 834)
        self.assertEqual(basilisk.inputs[0].item_id, 832)
        otherworldly = next(recipe for recipe in recipes if recipe.recipe_id == "otherworldly_bar")
        self.assertEqual(otherworldly.output_item_id, 927)
        self.assertEqual(otherworldly.inputs[0].item_id, 926)
        self.assertEqual({name for name in outputs if name.endswith("bar")}, bar_names)
        self.assertTrue(potion_names.issubset(set(outputs)))
        self.assertIn("Bronze arrow", outputs)
        self.assertIn("Astronomical arrow", outputs)
        self.assertIn("Otherworldly leather trousers", outputs)
        self.assertIn("Beef stew", outputs)
        self.assertIn("Apex meat", outputs)
        self.assertIn("Divine hide buckler", outputs)
        self.assertEqual(len({recipe.recipe_id for recipe in recipes}), 164)
        self.assertEqual(len(set(outputs)), 164)
        self.assertTrue(all(recipe.output_qty > 0 for recipe in recipes))
        self.assertTrue(all(recipe.craft_time_seconds >= 0 for recipe in recipes))
        self.assertEqual(sum(recipe.craft_time_seconds == 0 for recipe in recipes), 18)
        self.assertTrue(all(recipe.output_item_id is not None for recipe in recipes))
        self.assertTrue(
            all(
                ingredient.item_id is not None
                for recipe in recipes
                for ingredient in recipe.inputs
            )
        )
        self.assertTrue(all(recipe.crafting_fee == 0 for recipe in recipes))
        self.assertTrue(all(recipe.base_crafting_fee >= recipe.crafting_fee for recipe in recipes))
        self.assertTrue(all(recipe.save_rate == 0.0 for recipe in recipes))
        self.assertEqual([recipe.craft_time_seconds for recipe in recipes[:10][-2:]], [12.0, 15.0])
        instant_ring = next(recipe for recipe in recipes if recipe.recipe_id == "silver_precision_ring")
        self.assertEqual(instant_ring.craft_time_seconds, 0)
        self.assertEqual(instant_ring.skill, "Smithing")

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
        self.assertIsNone(recipe.output_item_id)
        self.assertEqual(recipe.skill, "unknown")
        self.assertEqual(recipe.base_crafting_fee, 0)
        self.assertIsNone(recipe.inputs[0].item_id)

    def test_loader_parses_optional_item_ids(self):
        document = {
            "schema_version": 1,
            "source": "unit-test",
            "recipes": [
                {
                    "recipe_id": "identified",
                    "output_name": "Identified item",
                    "output_item_id": 88,
                    "craft_time_seconds": 2,
                    "inputs": [{"name": "Raw item", "qty": 2, "item_id": 77}],
                }
            ],
        }
        recipe = load_recipes(self.write_catalogue(document))[0]
        self.assertEqual(recipe.output_item_id, 88)
        self.assertEqual(recipe.inputs[0].item_id, 77)

    def test_loader_rejects_negative_or_non_integer_item_ids(self):
        base_recipe = {
            "recipe_id": "x",
            "output_name": "X",
            "craft_time_seconds": 1,
            "inputs": [{"name": "Raw", "qty": 1}],
        }
        invalid_rows = []
        for value in (-1, True, 1.0, "1"):
            invalid_rows.append({**base_recipe, "output_item_id": value})
            invalid_rows.append(
                {**base_recipe, "inputs": [{"name": "Raw", "qty": 1, "item_id": value}]}
            )
        for row in invalid_rows:
            document = {"schema_version": 1, "source": "unit-test", "recipes": [row]}
            with self.subTest(row=row), self.assertRaises(ValueError):
                load_recipes(self.write_catalogue(document))

    def test_loader_accepts_zero_item_ids(self):
        document = {
            "schema_version": 1,
            "source": "unit-test",
            "recipes": [{
                "recipe_id": "zero_id",
                "output_name": "Zero ID item",
                "output_item_id": 0,
                "craft_time_seconds": 1,
                "inputs": [{"name": "Normal log", "qty": 1, "item_id": 0}],
            }],
        }
        recipe = load_recipes(self.write_catalogue(document))[0]
        self.assertEqual(recipe.output_item_id, 0)
        self.assertEqual(recipe.inputs[0].item_id, 0)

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
            with self.subTest(document=document), self.assertRaises(ValueError):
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
            with self.subTest(row=row), self.assertRaises(ValueError):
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
            {"craft_time_seconds": -0.1},
            {"craft_time_seconds": float("inf")},
            {"base_crafting_fee": -1},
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
            with self.subTest(override=override), self.assertRaises(ValueError):
                load_recipes(self.write_catalogue({**base, "recipes": [row]}))

    def test_loader_accepts_zero_time_recipes(self):
        document = {
            "schema_version": 1,
            "source": "unit-test",
            "recipes": [{
                "recipe_id": "instant",
                "output_name": "Instant item",
                "craft_time_seconds": 0,
                "inputs": [{"name": "Raw item", "qty": 1}],
            }],
        }
        recipe = load_recipes(self.write_catalogue(document))[0]
        self.assertEqual(recipe.craft_time_seconds, 0.0)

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
            replace(valid, craft_time_seconds=-0.1),
            replace(valid, skill=" "),
            replace(valid, base_crafting_fee=-1),
            replace(valid, crafting_fee=-1),
            replace(valid, save_rate=1.0),
            replace(valid, save_rate=-0.1),
            replace(valid, inputs=(RecipeIngredient(" ", 1),)),
            replace(valid, inputs=(RecipeIngredient("Raw", 0),)),
            replace(valid, output_item_id=-1),
            replace(valid, inputs=(RecipeIngredient("Raw", 1, item_id=-1),)),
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


    def test_multicomponent_expansion_and_catalogue_identity_are_valid(self):
        recipes = load_recipes(ROOT / "data" / "crafting_recipes.json")
        graph = validate_recipe_graph(recipes)
        self.assertEqual(
            expand_recipe_inputs("steel_bar", graph),
            {"Iron ore": 2, "Coal ore": 1},
        )
        self.assertEqual(
            expand_recipe_inputs("meteorite_bar", graph),
            {"Meteorite ore": 3, "Coal ore": 6},
        )
        self.assertEqual(
            expand_recipe_inputs("otherworldly_bar", graph),
            {
                "Otherworldly ore": 1,
                "Astronomical ore": 2,
                "Meteorite ore": 10000,
                "Titanium ore": 5000,
            },
        )
        self.assertEqual(
            expand_recipe_inputs("basilisk_scale_coat", graph),
            {"Basilisk scale": 3, "Black leather": 3},
        )
        self.assertEqual(len({recipe.recipe_id for recipe in recipes}), len(recipes))
        self.assertEqual(len({recipe.output_name for recipe in recipes}), len(recipes))
        with self.assertRaisesRegex(ValueError, "unique"):
            validate_recipe_graph([recipes[0], replace(recipes[1], recipe_id=recipes[0].recipe_id)])
        with self.assertRaisesRegex(ValueError, "unique"):
            validate_recipe_graph([recipes[0], replace(recipes[1], output_name=recipes[0].output_name)])

    def test_entire_164_recipe_catalogue_runs_through_evaluate_recipes(self):
        recipes = load_recipes(ROOT / "data" / "crafting_recipes.json")
        outputs = {recipe.output_name for recipe in recipes}
        items = outputs | {
            ingredient.name for recipe in recipes for ingredient in recipe.inputs
        }
        books = {}
        for item in items:
            ask, bid = (20.0, 15.0) if item in outputs else (5.0, 4.0)
            books[item] = {
                "sell_levels": [{"price": ask, "quantity": 1_000_000_000.0}],
                "buy_levels": [{"price": bid, "quantity": 1_000_000_000.0}],
            }
        results = evaluate_recipes(recipes, books)
        self.assertEqual(len(results), 164)
        self.assertEqual({result.recipe_id for result in results}, {r.recipe_id for r in recipes})
        self.assertTrue(all(result.instant.feasible for result in results))



if __name__ == "__main__":
    unittest.main()
