#!/usr/bin/env python3
"""Offline falsification benchmark for multi-batch crafting depth valuation."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from idleclans_market_flipper.crafting_arbitrage import (  # noqa: E402
    CraftingArbitrageResult,
    evaluate_recipes_multi_batch,
)
from idleclans_market_flipper.crafting_recipes import load_recipes  # noqa: E402

BATCH_SIZES = (1, 10, 50, 100, 500)
BENCHMARK_RECIPES = (
    "bronze_bar",
    "mahogany_plank",
    "steel_platebody",
    "astronomical_bar",
    "otherworldly_bar",
    "astronomical_arrow",
    "potion_of_ascension",
    "dragonfire_potion",
    "diamond_arcane_ring",
    "citadel_platebody",
)
DELTA_THRESHOLD_PCT = 2.0
GO_THRESHOLD_PCT = 20.0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument(
        "--recipes",
        type=Path,
        default=ROOT / "data" / "crafting_recipes.json",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


def load_snapshot(path: Path) -> dict[str, Any]:
    document: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("books"), dict):
        raise ValueError("snapshot must contain an object-valued books field")
    return document


def _input_items(result: CraftingArbitrageResult, recipes: dict[str, Any]) -> tuple[str, ...]:
    recipe = recipes[result.recipe_id]
    return tuple(dict.fromkeys(item.name for item in recipe.inputs))


def _direct_tradeable(
    result: CraftingArbitrageResult,
    recipes: dict[str, Any],
    books: dict[str, Any],
) -> bool:
    """Include recipes whose direct inputs have an existing tradable order book.

    A zero-depth ask side is still an existing market book and remains in the
    direct-feasible denominator. Only missing books, non-tradeable items, or
    completely empty HTTP-200 books are excluded. Output bid depth is measured
    separately by S(n), so it is not part of this denominator.
    """
    for item in _input_items(result, recipes):
        book = books.get(item)
        if not isinstance(book, dict) or book.get("tradeable") is False:
            return False
        if not book.get("sell_levels") and not book.get("buy_levels"):
            return False
    return True


def _status(
    result: CraftingArbitrageResult,
    recipes: dict[str, Any],
    books: dict[str, Any],
) -> str:
    for item in _input_items(result, recipes):
        book = books.get(item)
        if book is None or (
            not book.get("sell_levels") and not book.get("buy_levels")
        ):
            return "NO_BOOK"
        if book.get("tradeable") is False:
            return "NO_BOOK"
    return result.direct_flag or "RED"


def _metrics(
    results: list[CraftingArbitrageResult],
    recipes: dict[str, Any],
    books: dict[str, Any],
    batch_size: int,
) -> dict[str, float | int | str | None]:
    eligible = [
        result for result in results
        if _direct_tradeable(result, recipes, books)
    ]
    binding = 0
    deltas: list[float] = []
    yellow_sell = 0

    for result in eligible:
        q_buy = result.direct_q_max_buy or 0
        q_sell = result.direct_q_max_sell or 0
        red_buy = batch_size > q_buy
        delta = result.direct_delta_pct
        if red_buy or (delta is not None and delta >= DELTA_THRESHOLD_PCT):
            binding += 1
        if not red_buy and delta is not None:
            deltas.append(delta)
        if batch_size > q_sell:
            yellow_sell += 1

    denominator = len(eligible)
    b_pct = binding / denominator * 100 if denominator else 0.0
    m_pct = statistics.median(deltas) if deltas else None
    s_pct = yellow_sell / denominator * 100 if denominator else 0.0
    go = b_pct >= GO_THRESHOLD_PCT or (m_pct is not None and m_pct >= DELTA_THRESHOLD_PCT)
    return {
        "n": batch_size,
        "eligible_direct_recipes": denominator,
        "B_pct": b_pct,
        "M_pct": m_pct,
        "S_pct": s_pct,
        "decision": "GO" if go else "NO-GO",
    }


def _benchmark_rows(
    results: list[CraftingArbitrageResult],
    recipes: dict[str, Any],
    books: dict[str, Any],
    batch_size: int,
) -> list[dict[str, Any]]:
    by_id = {result.recipe_id: result for result in results}
    rows: list[dict[str, Any]] = []
    for recipe_id in BENCHMARK_RECIPES:
        result = by_id.get(recipe_id)
        if result is None:
            rows.append({"recipe_id": recipe_id, "status": "MISSING_RECIPE"})
            continue
        rows.append({
            "recipe_id": recipe_id,
            "status": _status(result, recipes, books),
            "flag_direct": result.direct_flag,
            "q_max_buy": result.direct_q_max_buy,
            "q_max_sell": result.direct_q_max_sell,
            "q_max_instant": result.direct_q_max_instant,
            "bottleneck_item": result.direct_bottleneck_item,
            "bottleneck_side": result.direct_bottleneck_side,
            "C_depth": result.direct_depth_cost,
            "C_top1": result.direct_top1_cost,
            "Delta_pct": result.direct_delta_pct,
            "flag_expanded": result.expanded_flag,
            "q_max_buy_expanded": result.expanded_q_max_buy,
            "q_max_sell_expanded": result.expanded_q_max_sell,
            "q_max_instant_expanded": result.expanded_q_max_instant,
            "bottleneck_item_expanded": result.expanded_bottleneck_item,
            "bottleneck_side_expanded": result.expanded_bottleneck_side,
            "C_depth_expanded": result.expanded_depth_cost,
            "C_top1_expanded": result.expanded_top1_cost,
            "Delta_pct_expanded": result.expanded_delta_pct,
            "total_time_direct_seconds": result.direct_total_time_seconds,
            "total_time_expanded_seconds": result.expanded_total_time_seconds,
            "expanded_leaf_requirements": result.expanded_leaf_requirements,
        })
    return rows


def run_benchmark(snapshot_path: Path, recipes_path: Path) -> dict[str, Any]:
    snapshot = load_snapshot(snapshot_path)
    recipes_list = load_recipes(recipes_path)
    recipe_graph = {recipe.recipe_id: recipe for recipe in recipes_list}
    books = snapshot["books"]
    settings = snapshot.get("market_settings", {})
    tax_percent = settings.get("sellTaxPercentage")
    if tax_percent is None:
        raise ValueError("snapshot has no market_settings.sellTaxPercentage")
    tax_rate = Decimal(str(tax_percent)) / Decimal("100")
    evaluations = evaluate_recipes_multi_batch(
        recipes_list, books, BATCH_SIZES, tax_rate=tax_rate
    )
    return {
        "snapshot_captured_at_utc": snapshot.get("captured_at_utc"),
        "market_settings_fetched_at": settings.get("fetched_at"),
        "tax_rate": str(tax_rate),
        "catalogue_recipes": len(recipes_list),
        "benchmark_recipes": {
            str(batch): _benchmark_rows(evaluations[batch], recipe_graph, books, batch)
            for batch in BATCH_SIZES
        },
        "falsification_metrics": [
            _metrics(evaluations[batch], recipe_graph, books, batch)
            for batch in BATCH_SIZES
        ],
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run_benchmark(args.snapshot, args.recipes)
    except (OSError, TypeError, ValueError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print("Crafting depth falsification benchmark (offline, one snapshot)")
    print(
        f"Recipes: {result['catalogue_recipes']} | tax: "
        f"{float(result['tax_rate']) * 100:.2f}% | "
        f"snapshot: {result['snapshot_captured_at_utc']}"
    )
    print("\n10 benchmark recipes (direct path)")
    for batch, rows in result["benchmark_recipes"].items():
        print(f"\nn={batch}")
        for row in rows:
            if "C_depth" not in row:
                print(f"  {row['recipe_id']}: {row['status']}")
                continue
            print(
                f"  {row['recipe_id']}: {row['status']} "
                f"q_buy={row['q_max_buy']} q_instant={row['q_max_instant']} "
                f"bottleneck={row['bottleneck_item']}:{row['bottleneck_side']} "
                f"C_depth={row['C_depth']} C_top1={row['C_top1']} "
                f"Delta={row['Delta_pct']} | "
                f"expanded={row['flag_expanded']} "
                f"q_buy={row['q_max_buy_expanded']} "
                f"q_instant={row['q_max_instant_expanded']} "
                f"bottleneck={row['bottleneck_item_expanded']}:"
                f"{row['bottleneck_side_expanded']} "
                f"Delta={row['Delta_pct_expanded']} "
                f"time={row['total_time_expanded_seconds']}s "
                f"leaves={row['expanded_leaf_requirements']}"
            )
    print("\nCatalog falsification metrics (direct path)")
    print(" n | eligible | B(n) | M(n) | S(n) | verdict")
    for row in result["falsification_metrics"]:
        median_label = "n/a" if row["M_pct"] is None else f"{row['M_pct']:.2f}%"
        print(
            f"{row['n']:>3} | {row['eligible_direct_recipes']:>8} | "
            f"{row['B_pct']:>5.1f}% | {median_label:>7} | "
            f"{row['S_pct']:>5.1f}% | {row['decision']}"
        )
    print("\nGO threshold: B(50) >= 20% OR M(50) >= 2%.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
