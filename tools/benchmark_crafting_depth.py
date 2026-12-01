#!/usr/bin/env python3
"""Offline comparison of direct and expanded crafting costs across batch sizes."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Mapping, Sequence
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from idleclans_market_flipper.crafting_depth import (  # noqa: E402
    evaluate_depth_path,
    q_max_buy_direct,
)
from idleclans_market_flipper.crafting_recipes import (  # noqa: E402
    CraftingRecipe,
    load_recipes,
)

BATCH_SIZES = (50, 100, 500)
DELTA_THRESHOLD = Decimal("0.02")
GO_THRESHOLD_PCT = Decimal("20")
CSV_FIELDS = (
    "recipe_id",
    "n",
    "direct_feasible",
    "cost_direct",
    "expanded_feasible",
    "cost_expanded",
    "savings_pct",
    "expanded_win",
)


def build_parser() -> argparse.ArgumentParser:
    """Build arguments for a one-snapshot, offline benchmark."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument(
        "--recipes",
        type=Path,
        default=ROOT / "data" / "crafting_recipes.json",
    )
    parser.add_argument("--json", action="store_true", help="emit the full report as JSON")
    parser.add_argument(
        "--json-out",
        type=Path,
        help="write the full report, including every recipe/batch comparison, to JSON",
    )
    parser.add_argument(
        "--csv-out",
        type=Path,
        help="write the complete per-recipe comparison table to CSV",
    )
    return parser


def load_snapshot(path: Path) -> dict[str, Any]:
    """Load and minimally validate the immutable market snapshot."""
    document: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("books"), dict):
        raise ValueError("snapshot must contain an object-valued books field")
    return document


def _direct_feasible(
    recipe: CraftingRecipe,
    books: Mapping[str, Mapping[str, Any]],
    batch_size: int,
) -> bool:
    """Require every direct input to be tradable and fully covered by visible asks."""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")

    for ingredient in recipe.inputs:
        book = books.get(ingredient.name)
        if not isinstance(book, Mapping) or book.get("tradeable") is not True:
            return False
        levels = book.get("sell_levels")
        if (
            not isinstance(levels, Sequence)
            or isinstance(levels, (str, bytes))
            or not levels
        ):
            return False

    try:
        q_max_buy, _ = q_max_buy_direct(recipe, books)
    except ValueError:
        return False
    return q_max_buy >= batch_size


def _decimal_string(value: Decimal | None) -> str | None:
    """Serialize Decimal values without passing through binary floating point."""
    return format(value, "f") if value is not None else None


def _comparison_row(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
    batch_size: int,
    tax_rate: Decimal,
) -> dict[str, Any]:
    """Compare the two complete input baskets and retain only Decimal economics."""
    direct = evaluate_depth_path(
        recipe, graph, books, batch_size, "direct", tax_rate
    )
    expanded = evaluate_depth_path(
        recipe, graph, books, batch_size, "expanded", tax_rate
    )
    direct_feasible = _direct_feasible(recipe, books, batch_size)
    expanded_feasible = expanded.flag != "RED"

    savings_ratio: Decimal | None = None
    if (
        direct.cost_depth is not None
        and expanded.cost_depth is not None
        and direct.cost_depth != 0
    ):
        savings_ratio = (
            direct.cost_depth - expanded.cost_depth
        ) / direct.cost_depth

    expanded_win = (
        direct_feasible
        and expanded_feasible
        and direct.cost_depth is not None
        and expanded.cost_depth is not None
        and savings_ratio is not None
        and savings_ratio >= DELTA_THRESHOLD
    )

    return {
        "recipe_id": recipe.recipe_id,
        "n": batch_size,
        "direct_feasible": direct_feasible,
        "cost_direct": _decimal_string(direct.cost_depth),
        "expanded_feasible": expanded_feasible,
        "cost_expanded": _decimal_string(expanded.cost_depth),
        "savings_pct": (
            _decimal_string(savings_ratio * Decimal("100"))
            if savings_ratio is not None
            else None
        ),
        "expanded_win": expanded_win,
    }


def _metrics(rows: Sequence[Mapping[str, Any]], batch_size: int) -> dict[str, Any]:
    """Calculate B(n) solely from direct-feasible recipes and expanded wins."""
    batch_rows = [row for row in rows if row["n"] == batch_size]
    eligible = [row for row in batch_rows if row["direct_feasible"] is True]
    denominator = len(eligible)
    wins = sum(row["expanded_win"] is True for row in eligible)

    if denominator:
        fraction = Fraction(wins, denominator)
        ratio = Decimal(wins) / Decimal(denominator)
        percentage = ratio * Decimal("100")
        decision = "GO" if percentage >= GO_THRESHOLD_PCT else "NO-GO"
    else:
        fraction = None
        ratio = None
        percentage = None
        decision = "NOT_EVALUABLE"

    return {
        "n": batch_size,
        "direct_feasible": denominator,
        "expanded_wins": wins,
        "B_fraction": str(fraction) if fraction is not None else None,
        "B_ratio": _decimal_string(ratio),
        "B_pct": _decimal_string(percentage),
        "decision": decision,
    }


def run_benchmark(snapshot_path: Path, recipes_path: Path) -> dict[str, Any]:
    """Evaluate all catalogue recipes at n=50, 100 and 500 on one snapshot."""
    snapshot = load_snapshot(snapshot_path)
    recipes = load_recipes(recipes_path)
    graph = {recipe.recipe_id: recipe for recipe in recipes}
    books = snapshot["books"]

    settings = snapshot.get("market_settings", {})
    tax_percent = settings.get("sellTaxPercentage")
    if tax_percent is None:
        raise ValueError("snapshot has no market_settings.sellTaxPercentage")
    tax_rate = Decimal(str(tax_percent)) / Decimal("100")

    rows = [
        _comparison_row(recipe, graph, books, batch_size, tax_rate)
        for batch_size in BATCH_SIZES
        for recipe in sorted(recipes, key=lambda item: item.recipe_id)
    ]
    return {
        "snapshot_captured_at_utc": snapshot.get("captured_at_utc"),
        "market_settings_fetched_at": settings.get("fetched_at"),
        "tax_rate": str(tax_rate),
        "catalogue_recipes": len(recipes),
        "batch_sizes": list(BATCH_SIZES),
        "delta_threshold_ratio": str(DELTA_THRESHOLD),
        "delta_threshold_pct": str(DELTA_THRESHOLD * Decimal("100")),
        "recipe_results": rows,
        "falsification_metrics": [
            _metrics(rows, batch_size) for batch_size in BATCH_SIZES
        ],
    }


def write_json_report(path: Path, result: dict[str, Any]) -> None:
    """Write the full report as deterministic, UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_csv_report(path: Path, result: dict[str, Any]) -> None:
    """Write every recipe/batch row using the agreed audit columns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(result["recipe_results"])


def main(argv: list[str] | None = None) -> int:
    """Run the offline benchmark and optionally export its complete raw table."""
    args = build_parser().parse_args(argv)
    try:
        result = run_benchmark(args.snapshot, args.recipes)
        if args.json_out is not None:
            write_json_report(args.json_out, result)
        if args.csv_out is not None:
            write_csv_report(args.csv_out, result)
    except (OSError, TypeError, ValueError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print("Crafting depth benchmark: expanded vs direct (one offline snapshot)")
    print(
        f"Recipes: {result['catalogue_recipes']} | tax: "
        f"{Decimal(result['tax_rate']) * Decimal('100')}% | "
        f"snapshot: {result['snapshot_captured_at_utc']}"
    )
    print(f"Delta threshold: {result['delta_threshold_pct']}% savings (expanded vs direct)")
    print("\n n | direct_feasible | expanded_wins | B(n) | verdict")
    for row in result["falsification_metrics"]:
        ratio = row["B_fraction"] or "n/a"
        percentage = (
            f"{row['B_pct']}%" if row["B_pct"] is not None else "n/a"
        )
        print(
            f"{row['n']:>3} | {row['direct_feasible']:>15} | "
            f"{row['expanded_wins']:>13} | {ratio} = {percentage} | "
            f"{row['decision']}"
        )
    if args.json_out is not None:
        print(f"JSON audit data saved: {args.json_out}")
    if args.csv_out is not None:
        print(f"CSV audit data saved: {args.csv_out}")
    print("\nGO threshold: B(50) >= 20%.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
