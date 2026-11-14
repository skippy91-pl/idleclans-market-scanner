"""Scenario analysis, monotonicity and offline CLI tests for crafting."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from idleclans_market_flipper.crafting_sensitivity import (
    SensitivityScenario,
    default_sensitivity_scenarios,
    evaluate_recipe_sensitivity,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, RecipeIngredient

ROOT = Path(__file__).resolve().parents[1]


def make_recipe(recipe_id: str = "sample", output: str = "Finished item") -> CraftingRecipe:
    """Build a compact one-input recipe for deterministic fixtures."""
    return CraftingRecipe(recipe_id, output, 2.0, (RecipeIngredient("Raw item", 1),))


def make_snapshot(input_ask: float = 5.0, output_bid: float = 30.0) -> dict:
    """Build a normalized V3 snapshot with both sides for passive quotes."""
    return {
        "Raw item": {
            "sell_levels": [{"price": input_ask, "quantity": 100.0}],
            "buy_levels": [{"price": input_ask - 1, "quantity": 100.0}],
        },
        "Finished item": {
            "sell_levels": [{"price": output_bid + 2, "quantity": 100.0}],
            "buy_levels": [{"price": output_bid, "quantity": 100.0}],
        },
    }


class CraftingSensitivityTests(unittest.TestCase):
    def test_default_scenarios_match_five_fixed_assumptions(self):
        scenarios = default_sensitivity_scenarios()
        self.assertEqual(
            [scenario.name for scenario in scenarios],
            ["base", "inputs_plus_5pct", "inputs_plus_10pct", "output_minus_10pct", "combined_stress"],
        )
        self.assertEqual(
            [(item.input_price_multiplier, item.output_price_multiplier) for item in scenarios],
            [
                (Decimal("1.0"), Decimal("1.0")),
                (Decimal("1.05"), Decimal("1.0")),
                (Decimal("1.10"), Decimal("1.0")),
                (Decimal("1.0"), Decimal("0.90")),
                (Decimal("1.10"), Decimal("0.90")),
            ],
        )

    def test_reports_distinguish_resilient_and_stress_sensitive_opportunities(self):
        robust = evaluate_recipe_sensitivity("sample", {"sample": make_recipe()}, make_snapshot())
        fragile = evaluate_recipe_sensitivity(
            "sample", {"sample": make_recipe()}, make_snapshot(10.0, 11.0)
        )
        self.assertTrue(robust.resilient)
        self.assertGreater(robust.worst_case_net_profit or 0, 0)
        self.assertFalse(fragile.resilient)
        combined = fragile.scenario_results[-1][1].instant
        self.assertLess(combined.net_profit or 0, 0)
        self.assertEqual(fragile.scenario_results[-1][0].name, "combined_stress")

    def test_tax_override_is_applied_and_snapshot_is_not_mutated(self):
        snapshot = make_snapshot()
        snapshot["Raw item"]["sell_levels"].append({"price": "invalid", "quantity": 5.0})
        original = copy.deepcopy(snapshot)
        baseline = SensitivityScenario("base", Decimal("1"), Decimal("1"))
        high_tax = SensitivityScenario(
            "high_tax", Decimal("1"), Decimal("1"), Decimal("0.50")
        )
        report = evaluate_recipe_sensitivity(
            "sample", {"sample": make_recipe()}, snapshot, scenarios=(baseline, high_tax)
        )
        base_profit = report.scenario_results[0][1].instant.net_profit
        taxed_profit = report.scenario_results[1][1].instant.net_profit
        self.assertGreater(base_profit or 0, taxed_profit or 0)
        self.assertEqual(snapshot, original)

    def test_invalid_requests_are_rejected(self):
        recipe = {"sample": make_recipe()}
        snapshot = make_snapshot()
        with self.assertRaisesRegex(ValueError, "at least one"):
            evaluate_recipe_sensitivity("sample", recipe, snapshot, scenarios=())
        with self.assertRaisesRegex(ValueError, "unknown recipe_id"):
            evaluate_recipe_sensitivity("missing", recipe, snapshot)
        bad = SensitivityScenario("bad", Decimal("0"), Decimal("1"))
        invalid = SensitivityScenario("invalid", None, Decimal("1"))
        with self.assertRaisesRegex(ValueError, "input_price_multiplier"):
            evaluate_recipe_sensitivity("sample", recipe, snapshot, scenarios=(bad,))
        with self.assertRaisesRegex(ValueError, "finite positive Decimal"):
            evaluate_recipe_sensitivity("sample", recipe, snapshot, scenarios=(invalid,))
        incomplete = evaluate_recipe_sensitivity("sample", recipe, {})
        self.assertFalse(incomplete.resilient)
        self.assertIsNone(incomplete.worst_case_net_profit)
        self.assertIsNone(incomplete.worst_case_gp_per_hour)

    def test_cli_text_table_and_json_output_use_temporary_offline_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path = root / "recipes.json"
            snapshot_path = root / "snapshot.json"
            recipes_path.write_text(
                json.dumps({"schema_version": 1, "source": "test", "recipes": [{
                    "recipe_id": "sample", "output_name": "Finished item",
                    "craft_time_seconds": 2.0, "inputs": [{"name": "Raw item", "qty": 1}],
                }]}), encoding="utf-8"
            )
            snapshot_path.write_text(json.dumps({"books": make_snapshot()}), encoding="utf-8")
            command = [sys.executable, str(ROOT / "tools/crafting_arbitrage.py"),
                       "--recipes", str(recipes_path), "--snapshot", str(snapshot_path),
                       "--mode", "both", "--sensitivity"]
            table = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertIn("Net profit", table.stdout)
            self.assertIn("combined_stress", table.stdout)
            rendered = subprocess.run(command + ["--json"], capture_output=True, text=True, check=True)
            payload = json.loads(rendered.stdout)
            self.assertEqual(len(payload["ranking"]), 2)
            self.assertEqual(
                [row["scenario"]["name"] for row in payload["sensitivity"]["sample"]["scenarios"]],
                [scenario.name for scenario in default_sensitivity_scenarios()],
            )


PRICE_MULTIPLIER = st.decimals(
    min_value=Decimal("1.00"), max_value=Decimal("3.00"), places=2,
    allow_nan=False, allow_infinity=False,
)
OUTPUT_MULTIPLIER = st.decimals(
    min_value=Decimal("0.10"), max_value=Decimal("1.00"), places=2,
    allow_nan=False, allow_infinity=False,
)


class CraftingSensitivityPropertyTests(unittest.TestCase):
    @settings(max_examples=60, deadline=None)
    @given(multiplier=PRICE_MULTIPLIER)
    def test_higher_input_prices_never_increase_net_profit(self, multiplier: Decimal):
        recipe = {"sample": make_recipe()}
        snapshot = make_snapshot()
        base, stressed = evaluate_recipe_sensitivity(
            "sample", recipe, snapshot,
            scenarios=(
                SensitivityScenario("base", Decimal("1"), Decimal("1")),
                SensitivityScenario("higher_inputs", multiplier, Decimal("1")),
            ),
        ).scenario_results
        self.assertLessEqual(
            stressed[1].instant.net_profit or 0, base[1].instant.net_profit or 0
        )

    @settings(max_examples=60, deadline=None)
    @given(multiplier=OUTPUT_MULTIPLIER)
    def test_lower_output_prices_never_increase_net_profit(self, multiplier: Decimal):
        recipe = {"sample": make_recipe()}
        snapshot = make_snapshot()
        base, stressed = evaluate_recipe_sensitivity(
            "sample", recipe, snapshot,
            scenarios=(
                SensitivityScenario("base", Decimal("1"), Decimal("1")),
                SensitivityScenario("lower_output", Decimal("1"), multiplier),
            ),
        ).scenario_results
        self.assertLessEqual(
            stressed[1].instant.net_profit or 0, base[1].instant.net_profit or 0
        )


if __name__ == "__main__":
    unittest.main()
