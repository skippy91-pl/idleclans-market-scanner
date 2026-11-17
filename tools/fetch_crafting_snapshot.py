#!/usr/bin/env python3
"""Capture read-only order books required by the Crafting Arbitrage recipe graph."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import json
import sys
import time
import unicodedata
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
from idleclans_market_flipper.core import (
    parse_catalog,
    parse_depth_payload,
    parse_market_settings,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, load_recipes

DEFAULT_OUTPUT_PATH = Path("/tmp/ic_crafting_snapshot.json")  # noqa: S108 - required operator-selected snapshot location
DEFAULT_TIMEOUT_SECONDS = 15
REQUEST_PAUSE_SECONDS = 0.15
BOOK_RETRY_ATTEMPTS = 3
BOOK_RETRY_DELAY_SECONDS = 0.5
RETRYABLE_HTTP_STATUSES = (429, 500, 502, 503, 504)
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


def _required_item_refs(
    recipes: Sequence[CraftingRecipe],
) -> dict[str, int | None]:
    """Return required names and their optional, authoritative game item IDs."""
    refs: dict[str, int | None] = {}

    def add(name: str, item_id: int | None) -> None:
        previous = refs.get(name)
        if name in refs and previous is not None and item_id is not None:
            if previous != item_id:
                raise ValueError(f"Conflicting recipe item IDs for {name}")
        elif name not in refs or previous is None:
            refs[name] = item_id

    for recipe in recipes:
        add(recipe.output_name, recipe.output_item_id)
        for ingredient in recipe.inputs:
            add(ingredient.name, ingredient.item_id)
    return refs


def _normalize_item_name(name: str) -> str:
    """Normalize API labels for a conservative, case-insensitive name fallback."""
    normalized = unicodedata.normalize("NFKC", name).casefold()
    return " ".join(normalized.replace("_", " ").split())


def _resolve_item_ids(
    catalog: dict[int, dict[str, Any]],
    recipes: Sequence[CraftingRecipe],
) -> tuple[dict[str, int], list[str]]:
    """Resolve by explicit numeric ID first, then normalized tradable API name."""
    names_by_key: dict[str, list[int]] = {}
    for item_id, item in catalog.items():
        if item.get("discontinued") is True:
            continue
        name = item.get("name")
        if isinstance(name, str):
            key = _normalize_item_name(name)
            names_by_key.setdefault(key, []).append(item_id)

    ids_by_name: dict[str, int] = {}
    unresolved: list[str] = []
    for name, explicit_item_id in _required_item_refs(recipes).items():
        if explicit_item_id is not None:
            explicit_item = catalog.get(explicit_item_id)
            if (
                explicit_item is not None
                and explicit_item.get("discontinued") is not True
            ):
                ids_by_name[name] = explicit_item_id
                continue

        candidates = names_by_key.get(_normalize_item_name(name), [])
        if len(candidates) == 1:
            ids_by_name[name] = candidates[0]
        else:
            unresolved.append(name)

    return ids_by_name, sorted(unresolved)


def _is_retryable_book_error(exc: MarketApiError) -> bool:
    """Recognize transient HTTP and network failures wrapped by the API client."""
    message = str(exc)
    return (
        "Timeout" in message
        or "ConnectionError" in message
        or any(f"{status} " in message for status in RETRYABLE_HTTP_STATUSES)
    )


def _fetch_books(
    session: requests.Session,
    item_ids: dict[str, int],
    *,
    base_url: str,
    retry_delay_seconds: float = BOOK_RETRY_DELAY_SECONDS,
) -> tuple[dict[str, dict[str, list[dict[str, float]]]], list[str]]:
    """Fetch each book independently, retrying transient failures before skipping."""
    if retry_delay_seconds < 0:
        raise ValueError("retry_delay_seconds cannot be negative.")
    books: dict[str, dict[str, list[dict[str, float]]]] = {}
    failed: list[str] = []
    for index, name in enumerate(sorted(item_ids)):
        if index:
            time.sleep(REQUEST_PAUSE_SECONDS)
        item_id = item_ids[name]
        depth = None
        for attempt in range(1, BOOK_RETRY_ATTEMPTS + 1):
            try:
                payload = get_json(
                    session,
                    base_url=base_url,
                    path=f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
                    timeout=DEFAULT_TIMEOUT_SECONDS,
                    max_attempts=1,
                )
                depth = parse_depth_payload(payload, expected_item_id=item_id)
                break
            except MarketApiError as exc:
                if not _is_retryable_book_error(exc) or attempt == BOOK_RETRY_ATTEMPTS:
                    break
                if retry_delay_seconds:
                    time.sleep(retry_delay_seconds)
            except (TypeError, ValueError):
                break
        if depth is None:
            failed.append(name)
            continue
        books[name] = {
            "sell_levels": depth["sell_levels"],
            "buy_levels": depth["buy_levels"],
        }
    return books, failed


def capture_snapshot(
    recipes: Sequence[CraftingRecipe],
    session: requests.Session,
    *,
    base_url: str = DEFAULT_BASE_URL,
    retry_delay_seconds: float = BOOK_RETRY_DELAY_SECONDS,
) -> dict[str, Any]:
    """Capture all order books needed by the recipe catalogue."""
    settings_timing: dict[str, str] = {}
    settings_payload = get_json(
        session,
        base_url=base_url,
        path="/api/Configuration/market-settings",
        timeout=DEFAULT_TIMEOUT_SECONDS,
        timing=settings_timing,
    )
    settings = parse_market_settings(settings_payload)
    metadata = get_json(
        session,
        base_url=base_url,
        path="/api/Items/metadata",
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )
    catalog = parse_catalog(metadata)
    item_ids, missing = _resolve_item_ids(catalog, recipes)
    if missing:
        print(
            "warning: skipping items missing or not market-eligible in public API metadata: "
            + ", ".join(missing),
            file=sys.stderr,
        )
    if not item_ids:
        raise ValueError("No recipe items are available in public API market metadata.")

    books, failed = _fetch_books(
        session, item_ids, base_url=base_url,
        retry_delay_seconds=retry_delay_seconds,
    )
    if failed:
        print(
            "warning: skipping items whose market books could not be fetched: "
            + ", ".join(failed),
            file=sys.stderr,
        )
    if not books:
        raise ValueError("No market order books could be fetched for recipe items.")

    item_metadata: dict[str, dict[str, Any]] = {}
    for name, item_id in item_ids.items():
        item = catalog[item_id]
        item_metadata[name] = {
            "item_id": item_id,
            "tradeable": item.get("tradeable"),
            "discontinued": item.get("discontinued"),
        }
        if name not in books:
            books[name] = {"sell_levels": [], "buy_levels": []}
        books[name].update(item_metadata[name])

    market_settings = {
        "sellTaxPercentage": settings["sell_tax_percentage"],
        "maxOfferSlotsFree": settings.get("max_offer_slots_free"),
        "maxOfferSlotsPremium": settings.get("max_offer_slots_premium"),
        "fetched_at": settings_timing["response_received_at_utc"],
    }
    return {
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "source": "idleclans_public_api_get_only",
        "market_settings": market_settings,
        "item_metadata": item_metadata,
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
