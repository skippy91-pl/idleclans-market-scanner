#!/usr/bin/env python3
"""Offline Crafting Arbitrage V3/V3.1 valuation CLI (no network access)."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from idleclans_market_flipper.crafting_arbitrage import (
    CraftingArbitrageResult,
    CraftingVariantResult,
    OrderBooks,
    evaluate_recipes,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, load_recipes
from idleclans_market_flipper.crafting_sensitivity import (
    RecipeSensitivityReport,
    evaluate_recipe_sensitivity,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the offline crafting valuation arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipes", type=Path, default=ROOT / "data/crafting_recipes.json")
    parser.add_argument("--snapshot", type=Path, required=True, help="JSON order-book snapshot")
    parser.add_argument("--crafts", type=int, default=1)
    parser.add_argument("--tax-rate", default="0.01")
    parser.add_argument("--mode", choices=("instant", "passive", "both"), default="both")
    parser.add_argument("--sensitivity", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser


def _load_snapshot(path: Path) -> OrderBooks:
    """Load either a raw book map or a document containing a books member."""
    document: Any = json.loads(path.read_text(encoding="utf-8"))
    raw = document.get("books", document) if isinstance(document, dict) else None
    if not isinstance(raw, dict):
        raise ValueError("snapshot must be an object or an object with a books map")
    for item, depth in raw.items():
        if not isinstance(item, str) or not isinstance(depth, dict):
            raise ValueError("each snapshot item must map to an order-book object")
        if any(not isinstance(depth.get(side, []), list) for side in ("sell_levels", "buy_levels")):
            raise ValueError(f"invalid order-book levels for {item}")
    return cast(OrderBooks, raw)


def _variants(result: CraftingArbitrageResult, mode: str) -> list[CraftingVariantResult]:
    """Return the requested execution variants in stable order."""
    if mode == "instant":
        return [result.instant]
    if mode == "passive":
        return [result.passive]
    return [result.instant, result.passive]


def _rank_key(row: tuple[CraftingArbitrageResult, CraftingVariantResult]) -> tuple[float, float, str, str]:
    """Rank selected execution variants by GP/hour, profit and stable IDs."""
    result, variant = row
    hourly = variant.gp_per_hour if variant.gp_per_hour is not None else float("-inf")
    profit = variant.net_profit if variant.net_profit is not None else float("-inf")
    return -hourly, -profit, result.recipe_id, variant.mode


def _ranked_rows(
    results: list[CraftingArbitrageResult], mode: str
) -> list[tuple[CraftingArbitrageResult, CraftingVariantResult]]:
    """Flatten and sort recipe valuations for the selected mode."""
    rows = [(result, variant) for result in results for variant in _variants(result, mode)]
    return sorted(rows, key=_rank_key)


def _sensitivity_report(
    result: CraftingArbitrageResult, recipes: list[CraftingRecipe], books: OrderBooks,
    crafts: int, tax_rate: float,
) -> RecipeSensitivityReport:
    """Create the V3.1 scenario report for one recipe."""
    graph = {recipe.recipe_id: recipe for recipe in recipes}
    return evaluate_recipe_sensitivity(result.recipe_id, graph, books, crafts, tax_rate=tax_rate)


def _format_number(value: float | None, suffix: str = "") -> str:
    """Format optional numeric metrics for text output."""
    return f"{value:,.2f}{suffix}" if value is not None else "n/d"


def _text_table(
    rows: list[tuple[CraftingArbitrageResult, CraftingVariantResult]],
    reports: dict[str, RecipeSensitivityReport],
) -> str:
    """Render the ranked valuations as a compact fixed-width table."""
    lines = ["# | Recipe | Mode | Net profit | ROI | GP/h | Max batch | Bottleneck | V3.1"]
    for rank, (result, variant) in enumerate(rows, 1):
        resilient = "yes" if reports.get(result.recipe_id, None) and reports[result.recipe_id].resilient else "no" if reports else "-"
        lines.append(f"{rank} | {result.output_name} | {variant.mode} | {_format_number(variant.net_profit)} | {_format_number(variant.roi_pct, '%')} | {_format_number(variant.gp_per_hour)} | {result.max_producible_crafts} | {result.bottleneck_item or '-'} | {resilient}")
    return "\n".join(lines)


def _report_payload(report: RecipeSensitivityReport) -> dict[str, Any]:
    """Convert scenario pairs to JSON-friendly named result objects."""
    scenarios = [
        {"scenario": asdict(scenario), "valuation": asdict(result)}
        for scenario, result in report.scenario_results
    ]
    return {"recipe_id": report.recipe_id, "output_name": report.output_name,
            "resilient": report.resilient, "worst_case_net_profit": report.worst_case_net_profit,
            "worst_case_gp_per_hour": report.worst_case_gp_per_hour, "scenarios": scenarios}


def _sensitivity_table(reports: dict[str, RecipeSensitivityReport]) -> str:
    """Render every scenario valuation after the recipe ranking."""
    lines = ["\nV3.1 sensitivity scenarios", "Recipe | Scenario | Feasible | Net profit | GP/h"]
    for report in reports.values():
        for scenario, result in report.scenario_results:
            quote = result.instant
            lines.append(f"{report.output_name} | {scenario.name} | {quote.feasible} | {_format_number(quote.net_profit)} | {_format_number(quote.gp_per_hour)}")
    return "\n".join(lines)


def _run(args: argparse.Namespace) -> int:
    """Load offline inputs, evaluate and print the requested report."""
    recipes = load_recipes(args.recipes)
    books = _load_snapshot(args.snapshot)
    tax_rate = float(args.tax_rate)
    results = evaluate_recipes(recipes, books, args.crafts, tax_rate=tax_rate)
    reports = {result.recipe_id: _sensitivity_report(result, recipes, books, args.crafts, tax_rate)
               for result in results} if args.sensitivity else {}
    rows = _ranked_rows(results, args.mode)
    if args.json_output:
        print(json.dumps({"ranking": [_row_payload(item) for item in rows],
                          "sensitivity": {key: _report_payload(value) for key, value in reports.items()}},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(_text_table(rows, reports))
        if reports:
            print(_sensitivity_table(reports))
    return 0


def _row_payload(
    row: tuple[CraftingArbitrageResult, CraftingVariantResult]
) -> dict[str, Any]:
    """Convert one ranked recipe variant into a JSON object."""
    result, variant = row
    return {"recipe_id": result.recipe_id, "output_name": result.output_name,
            "mode": variant.mode, "variant": asdict(variant),
            "max_producible_crafts": result.max_producible_crafts,
            "bottleneck_item": result.bottleneck_item}


def main(argv: list[str] | None = None) -> int:
    """Run the command-line interface and report input failures cleanly."""
    args = build_parser().parse_args(argv)
    try:
        if args.crafts <= 0:
            raise ValueError("--crafts must be a positive integer")
        return _run(args)
    except (OSError, ValueError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
