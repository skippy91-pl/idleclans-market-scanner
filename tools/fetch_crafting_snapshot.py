#!/usr/bin/env python3
"""Capture read-only order books required by the Crafting Arbitrage recipe graph."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from idleclans_market_flipper.api import (
    DEFAULT_BASE_URL,
    MarketApiError,
    get_json,
)
from idleclans_market_flipper.core import parse_catalog, parse_depth_payload
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, load_recipes

DEFAULT_OUTPUT_PATH = Path("/tmp/ic_crafting_snapshot.json")  # noqa: S108 - required operator-selected snapshot location
DEFAULT_TIMEOUT_SECONDS = 15
REQUEST_PAUSE_SECONDS = 0.15
USER_AGENT = "IdleClansMarketScanner-CraftingSnapshot/1.0"


def build_parser() -> argparse.ArgumentParser:
    """Build arguments for a one-shot public market snapshot."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--recipes",
        type=Path,
        default=ROOT / "data" / "crafting_recipes.json",
        help="recipe catalogue used to determine the required market items",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="destination JSON file (default: /tmp/ic_crafting_snapshot.json)",
    )
    return parser


def _required_item_names(recipes: Sequence[CraftingRecipe]) -> list[str]:
    """Return all unique recipe outputs and inputs in stable order."""
    names = {recipe.output_name for recipe in recipes}
    names.update(ingredient.name for recipe in recipes for ingredient in recipe.inputs)
    return sorted(names)


def _resolve_item_ids(
    catalog: dict[int, dict[str, Any]],
    required_names: Sequence[str],
) -> dict[str, int]:
    """Resolve every required item name and reject ambiguous or missing names."""
    required = set(required_names)
    ids_by_name: dict[str, int] = {}
    for item_id, item in catalog.items():
        name = item.get("name")
        if not isinstance(name, str) or name not in required:
            continue
        if name in ids_by_name:
            raise ValueError(f"Ambiguous market item name: {name}")
        ids_by_name[name] = item_id

    missing = sorted(required - ids_by_name.keys())
    if missing:
        raise ValueError(
            "Items missing from public API metadata: " + ", ".join(missing)
        )
    return ids_by_name


def _fetch_books(
    session: requests.Session,
    item_ids: dict[str, int],
    *,
    base_url: str,
) -> dict[str, dict[str, list[dict[str, float]]]]:
    """Fetch each required item's normalized ASK and BID levels with GET only."""
    books: dict[str, dict[str, list[dict[str, float]]]] = {}
    for index, name in enumerate(sorted(item_ids)):
        if index:
            time.sleep(REQUEST_PAUSE_SECONDS)
        item_id = item_ids[name]
        payload = get_json(
            session,
            base_url=base_url,
            path=f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
        depth = parse_depth_payload(payload, expected_item_id=item_id)
        books[name] = {
            "sell_levels": depth["sell_levels"],
            "buy_levels": depth["buy_levels"],
        }
    return books


def capture_snapshot(
    recipes: Sequence[CraftingRecipe],
    session: requests.Session,
    *,
    base_url: str = DEFAULT_BASE_URL,
) -> dict[str, Any]:
    """Capture all order books needed by the recipe catalogue."""
    required_names = _required_item_names(recipes)
    metadata = get_json(
        session,
        base_url=base_url,
        path="/api/Items/metadata",
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )
    catalog = parse_catalog(metadata)
    item_ids = _resolve_item_ids(catalog, required_names)
    books = _fetch_books(session, item_ids, base_url=base_url)
    return {
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "source": "idleclans_public_api_get_only",
        "books": books,
    }


def write_snapshot(path: Path, snapshot: dict[str, Any]) -> None:
    """Write a UTF-8 JSON snapshot, creating its parent directory as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    """Capture a snapshot and report failures without leaving a partial success."""
    args = build_parser().parse_args(argv)
    try:
        recipes = load_recipes(args.recipes)
        with requests.Session() as session:
            session.headers["User-Agent"] = USER_AGENT
            snapshot = capture_snapshot(recipes, session)
        write_snapshot(args.output, snapshot)
    except (OSError, MarketApiError, ValueError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"Snapshot saved: {args.output}")
    print(f"Market items captured: {len(snapshot['books'])}")
    print(f"Recipes loaded: {len(recipes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
