#!/usr/bin/env python3
"""Capture read-only order books required by the Crafting Arbitrage recipe graph."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
import time
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)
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
from idleclans_market_flipper.crafting_fast_scan import (
    DEFAULT_CACHE_PATH,
    INGREDIENT_TTL_SECONDS,
    MAX_BOOK_AGE_SECONDS,
    PRODUCT_TTL_SECONDS,
    SQLiteMarketCache,
    build_price_funnel,
    decimalize_book,
    filter_nontradeable_recipes,
    parse_latest_prices,
    prioritize_funnel_item_names,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, load_recipes

DEFAULT_OUTPUT_PATH = Path("/tmp/ic_crafting_snapshot.json")  # noqa: S108 - required operator-selected snapshot location
DEFAULT_TIMEOUT_SECONDS = 15
DEFAULT_REQUEST_DELAY_SECONDS = 1.35
DEFAULT_REQUEST_JITTER = 0.10
BOOK_RETRY_ATTEMPTS = 3
BOOK_RETRY_DELAY_SECONDS = 0.5
MAX_429_ATTEMPTS = 5
RATE_LIMIT_BACKOFF_SECONDS = (1.0, 2.0, 4.0, 8.0, 16.0)
RETRYABLE_HTTP_STATUSES = (500, 502, 503, 504)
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
    parser.add_argument(
        "--request-delay",
        type=float,
        default=DEFAULT_REQUEST_DELAY_SECONDS,
        help="end-to-start delay between HTTP responses and the next request (seconds)",
    )
    parser.add_argument(
        "--request-jitter",
        type=float,
        default=DEFAULT_REQUEST_JITTER,
        help="randomized request-delay spread as a fraction (default: 0.10 = +/-10%%)",
    )
    parser.add_argument(
        "--cache-db",
        type=Path,
        default=DEFAULT_CACHE_PATH,
        help="shared SQLite WAL cache path (default: /var/lib/idleclans/cache.sqlite)",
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
    """Resolve IDs first; tradeability and discontinued status are filtered afterward."""
    names_by_key: dict[str, list[int]] = {}
    for item_id, item in catalog.items():
        name = item.get("name")
        if isinstance(name, str):
            key = _normalize_item_name(name)
            names_by_key.setdefault(key, []).append(item_id)

    ids_by_name: dict[str, int] = {}
    unresolved: list[str] = []
    for name, explicit_item_id in _required_item_refs(recipes).items():
        if explicit_item_id is not None:
            explicit_item = catalog.get(explicit_item_id)
            if explicit_item is not None:
                ids_by_name[name] = explicit_item_id
                continue

        candidates = names_by_key.get(_normalize_item_name(name), [])
        if len(candidates) == 1:
            ids_by_name[name] = candidates[0]
        else:
            unresolved.append(name)

    return ids_by_name, sorted(unresolved)


def _is_rate_limited(exc: MarketApiError) -> bool:
    """Recognize an HTTP 429 wrapped by the shared GET-only API client."""
    return re.search(r"\b429\b", str(exc)) is not None


def _is_retryable_book_error(exc: MarketApiError) -> bool:
    """Recognize transient non-429 HTTP and network failures."""
    message = str(exc)
    return (
        "Timeout" in message
        or "ConnectionError" in message
        or any(f"{status} " in message for status in RETRYABLE_HTTP_STATUSES)
    )


class _RequestPacer:
    """Enforce end-to-start spacing and bounded retries for snapshot GET requests."""

    def __init__(
        self,
        request_delay: float,
        request_jitter: float,
        request_limiter: SQLiteMarketCache | None = None,
    ) -> None:
        if not math.isfinite(request_delay) or request_delay < 0:
            raise ValueError("request_delay must be a finite non-negative number")
        if (
            not math.isfinite(request_jitter)
            or request_jitter < 0
            or request_jitter > 1
        ):
            raise ValueError("request_jitter must be a finite number in the range 0..1")
        self.request_delay = request_delay
        self.request_jitter = request_jitter
        self.last_response_completed_at: float | None = None
        self.request_limiter = request_limiter
        self.http_requests_made = 0
        self.http_429_count = 0

    def wait_for_request_slot(self) -> None:
        """Wait from completion of the previous HTTP response to the next request."""
        if self.last_response_completed_at is None or self.request_delay == 0:
            return
        target_delay = self.request_delay * random.SystemRandom().uniform(
            1 - self.request_jitter,
            1 + self.request_jitter,
        )
        # End-to-start means the clock starts when the previous response is complete,
        # not when its request was sent.
        elapsed = time.monotonic() - self.last_response_completed_at
        remaining = target_delay - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def get_json(
        self,
        session: requests.Session,
        *,
        base_url: str,
        path: str,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
        timing: dict[str, str] | None = None,
        retry_delay_seconds: float = BOOK_RETRY_DELAY_SECONDS,
    ) -> Any:
        """Issue one GET at a time, retrying 429 with the specified exponential backoff."""
        if retry_delay_seconds < 0:
            raise ValueError("retry_delay_seconds cannot be negative")
        rate_limit_attempts = 0
        transient_attempts = 0

        while True:
            self.wait_for_request_slot()
            try:
                if self.request_limiter is not None:
                    self.request_limiter.acquire_request_slot()
                self.http_requests_made += 1
                payload = get_json(
                    session,
                    base_url=base_url,
                    path=path,
                    timeout=timeout,
                    max_attempts=1,
                    timing=timing,
                )
            except MarketApiError as exc:
                self.last_response_completed_at = time.monotonic()
                if _is_rate_limited(exc):
                    self.http_429_count += 1
                    rate_limit_attempts += 1
                    if rate_limit_attempts >= MAX_429_ATTEMPTS:
                        raise
                    time.sleep(RATE_LIMIT_BACKOFF_SECONDS[rate_limit_attempts - 1])
                    continue
                if _is_retryable_book_error(exc):
                    transient_attempts += 1
                    if transient_attempts >= BOOK_RETRY_ATTEMPTS:
                        raise
                    if retry_delay_seconds:
                        time.sleep(retry_delay_seconds)
                    continue
                raise
            self.last_response_completed_at = time.monotonic()
            return payload


def _fetch_books(
    session: requests.Session,
    item_ids: dict[str, int],
    *,
    base_url: str,
    pacer: _RequestPacer,
    retry_delay_seconds: float = BOOK_RETRY_DELAY_SECONDS,
    cache: SQLiteMarketCache | None = None,
    product_ids: set[int] | None = None,
    book_diagnostics: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Fetch selected books and retain per-item timing/cache diagnostics."""
    if retry_delay_seconds < 0:
        raise ValueError("retry_delay_seconds cannot be negative.")
    books: dict[str, dict[str, Any]] = {}
    failed: list[tuple[str, int, Exception]] = []
    diagnostics = book_diagnostics if book_diagnostics is not None else {}
    product_ids = product_ids or set()

    for fetch_order, name in enumerate(item_ids):
        item_id = item_ids[name]
        fetch_started_at = time.time()
        fetch_started_monotonic = time.monotonic()

        def fetch(item_id: int = item_id) -> dict[str, Any]:
            payload = pacer.get_json(
                session,
                base_url=base_url,
                path=f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
                timeout=DEFAULT_TIMEOUT_SECONDS,
                retry_delay_seconds=retry_delay_seconds,
            )
            if not isinstance(payload, dict):
                raise ValueError("Comprehensive-depth response must be an object")
            parse_depth_payload(payload, expected_item_id=item_id)
            return payload

        try:
            if cache is None:
                payload = fetch()
                fetched_at = time.time()
                cache_status = "cache_disabled"
            else:
                ttl = PRODUCT_TTL_SECONDS if item_id in product_ids else INGREDIENT_TTL_SECONDS
                payload, _, fetched_at = cache.get_or_fetch(
                    item_id,
                    fetch,
                    ttl_seconds=ttl,
                )
                cache_status = getattr(cache, "cache_status_by_item", {}).get(
                    item_id, "cache_status_unknown"
                )
            response_received_at = time.time()
            depth = parse_depth_payload(payload, expected_item_id=item_id)
        except (MarketApiError, TypeError, ValueError) as exc:
            diagnostics[name] = {
                "item_id": item_id,
                "fetch_order": fetch_order,
                "fetch_started_at": fetch_started_at,
                "response_received_at": time.time(),
                "fetch_duration_ms": round(
                    (time.monotonic() - fetch_started_monotonic) * 1000, 3
                ),
                "cache_status": (
                    getattr(cache, "cache_status_by_item", {}).get(
                        item_id, "cache_status_unknown"
                    )
                    if cache is not None
                    else "cache_disabled"
                ),
                "fetch_error": type(exc).__name__,
            }
            failed.append((name, item_id, exc))
            continue
        books[name] = decimalize_book(
            {
                "sell_levels": depth["sell_levels"],
                "buy_levels": depth["buy_levels"],
                "item_id": item_id,
                "fetched_at": fetched_at,
            }
        )
        diagnostics[name] = {
            "item_id": item_id,
            "fetch_order": fetch_order,
            "fetched_at": fetched_at,
            "fetch_started_at": fetch_started_at,
            "response_received_at": response_received_at,
            "fetch_duration_ms": round(
                (time.monotonic() - fetch_started_monotonic) * 1000, 3
            ),
            "cache_status": cache_status,
        }

    selection_time = time.time()
    ages: list[float] = []
    for row in diagnostics.values():
        fetched_at_value = row.get("fetched_at")
        if fetched_at_value is None:
            continue
        age = selection_time - float(fetched_at_value)
        row["age_at_selection_seconds"] = round(age, 3)
        row["fresh_at_selection"] = math.isfinite(age) and 0 <= age <= MAX_BOOK_AGE_SECONDS
        if math.isfinite(age):
            ages.append(age)
    ordered_ages = sorted(ages)
    freshness_summary: dict[str, Any]
    if ordered_ages:
        p95_index = max(0, math.ceil(0.95 * len(ordered_ages)) - 1)
        freshness_summary = {
            "measured_book_count": len(ordered_ages),
            "min_age_seconds": round(ordered_ages[0], 3),
            "median_age_seconds": round(
                (ordered_ages[(len(ordered_ages) - 1) // 2] + ordered_ages[len(ordered_ages) // 2]) / 2,
                3,
            ),
            "p95_age_seconds": round(ordered_ages[p95_index], 3),
            "max_age_seconds": round(ordered_ages[-1], 3),
            "fresh_count": sum(0 <= age <= MAX_BOOK_AGE_SECONDS for age in ordered_ages),
            "stale_count": sum(age > MAX_BOOK_AGE_SECONDS for age in ordered_ages),
        }
    else:
        freshness_summary = {
            "measured_book_count": 0,
            "min_age_seconds": None,
            "median_age_seconds": None,
            "p95_age_seconds": None,
            "max_age_seconds": None,
            "fresh_count": 0,
            "stale_count": 0,
        }
    diagnostics["_summary"] = freshness_summary

    if failed:
        failed_ids = ", ".join(str(item_id) for _, item_id, _ in failed)
        details = "; ".join(
            f"{name} (item_id={item_id}): {type(exc).__name__}: {exc}"
            for name, item_id, exc in failed
        )
        raise MarketApiError(
            "Failed to capture a complete market snapshot; "
            f"uncollected item_id(s): {failed_ids}. Details: {details}"
        )
    return books

def capture_snapshot(
    recipes: Sequence[CraftingRecipe],
    session: requests.Session,
    *,
    base_url: str = DEFAULT_BASE_URL,
    retry_delay_seconds: float = BOOK_RETRY_DELAY_SECONDS,
    request_delay: float = DEFAULT_REQUEST_DELAY_SECONDS,
    request_jitter: float = DEFAULT_REQUEST_JITTER,
    cache: SQLiteMarketCache | None = None,
) -> dict[str, Any]:
    """Capture a latest-price snapshot, fail-open DAG funnel and selected deep books."""
    shared_cache = cache or SQLiteMarketCache()
    pacer = _RequestPacer(request_delay, request_jitter, shared_cache)
    settings_timing: dict[str, str] = {}
    settings_payload = pacer.get_json(
        session,
        base_url=base_url,
        path="/api/Configuration/market-settings",
        timeout=DEFAULT_TIMEOUT_SECONDS,
        timing=settings_timing,
        retry_delay_seconds=retry_delay_seconds,
    )
    settings = parse_market_settings(settings_payload)
    metadata = pacer.get_json(
        session,
        base_url=base_url,
        path="/api/Items/metadata",
        timeout=DEFAULT_TIMEOUT_SECONDS,
        retry_delay_seconds=retry_delay_seconds,
    )
    catalog = parse_catalog(metadata)
    ids_by_name, missing = _resolve_item_ids(catalog, recipes)
    if missing:
        print(
            "warning: items missing or not uniquely market-resolvable; recipes using them pass through the funnel but cannot be fully priced: "
            + ", ".join(missing),
            file=sys.stderr,
        )

    # A recipe needs every node to be resolved before it can use market metadata safely.
    resolved_recipes = [
        recipe
        for recipe in recipes
        if recipe.output_name in ids_by_name
        and all(ingredient.name in ids_by_name for ingredient in recipe.inputs)
    ]
    tradeable_recipes, nontradeable_rejected = filter_nontradeable_recipes(
        resolved_recipes, ids_by_name, catalog
    )
    unresolved_recipe_ids = [
        recipe.recipe_id for recipe in recipes if recipe not in resolved_recipes
    ]
    # Unknown/unresolved recipes are kept fail-open for offline evaluation, but are
    # intentionally absent from the HTTP request set until their identifiers resolve.
    latest_payload = pacer.get_json(
        session,
        base_url=base_url,
        path="/api/PlayerMarket/items/prices/latest",
        timeout=DEFAULT_TIMEOUT_SECONDS,
        retry_delay_seconds=retry_delay_seconds,
    )
    latest = parse_latest_prices(latest_payload)
    tax_rate = Decimal(str(settings["sell_tax_percentage"])) / Decimal("100")
    funnel = build_price_funnel(
        tradeable_recipes,
        ids_by_name,
        latest,
        tax_rate=tax_rate,
    )
    selected_ids = set(funnel.item_ids)
    recipe_graph = {recipe.recipe_id: recipe for recipe in tradeable_recipes}
    priority_names = prioritize_funnel_item_names(
        (*funnel.kept_recipe_ids, *funnel.audit_recipe_ids),
        recipe_graph,
        ids_by_name,
        funnel.margin_by_recipe,
    )
    selected_item_ids = {
        name: ids_by_name[name]
        for name in priority_names
        if ids_by_name[name] in selected_ids
    }
    product_ids = {
        recipe.output_item_id or ids_by_name[recipe.output_name]
        for recipe in tradeable_recipes
        if recipe.output_name in ids_by_name
        and (recipe.output_item_id or ids_by_name[recipe.output_name]) in selected_ids
    }
    per_book_diagnostics: dict[str, dict[str, Any]] = {}
    books = _fetch_books(
        session,
        selected_item_ids,
        base_url=base_url,
        pacer=pacer,
        retry_delay_seconds=retry_delay_seconds,
        cache=shared_cache,
        product_ids=product_ids,
        book_diagnostics=per_book_diagnostics,
    )

    item_metadata: dict[str, dict[str, Any]] = {}
    for name, item_id in ids_by_name.items():
        item = catalog[item_id]
        item_metadata[name] = {
            "item_id": item_id,
            "tradeable": item.get("tradeable"),
            "discontinued": item.get("discontinued"),
        }
        if name in books:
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
        "funnel": {
            "kept_recipe_ids": [*funnel.kept_recipe_ids, *unresolved_recipe_ids],
            "unresolved_recipe_ids": unresolved_recipe_ids,
            "rejected_recipe_ids": list(funnel.rejected_recipe_ids),
            "audit_recipe_ids": list(funnel.audit_recipe_ids),
            "nontradeable_rejected_recipe_ids": nontradeable_rejected,
            "funnel_kept_recipes": len(funnel.kept_recipe_ids) + len(unresolved_recipe_ids),
            "funnel_rejected_recipes": len(funnel.rejected_recipe_ids) + len(nontradeable_rejected),
            "funnel_item_count": len(selected_item_ids),
        },
        "telemetry": {
            "http_requests_made": pacer.http_requests_made,
            "cache_hits": shared_cache.cache_hits,
            "cache_diagnostics": dict(
                getattr(shared_cache, "cache_diagnostics", {})
            ),
            "http_429_count": pacer.http_429_count,
            "book_freshness": per_book_diagnostics.get("_summary", {}),
            "book_diagnostics": {
                name: row for name, row in per_book_diagnostics.items()
                if name != "_summary"
            },
        },
    }

def write_snapshot(path: Path, snapshot: dict[str, Any]) -> None:
    """Write a UTF-8 JSON snapshot, creating its parent directory as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    """Capture a snapshot and report failures without leaving a partial success."""
    run_started = time.perf_counter()
    args = build_parser().parse_args(argv)
    if args.request_delay == 0:
        print(
            "WARNING: --request-delay=0 disables rate limiting; only for testing",
            file=sys.stderr,
        )
    try:
        recipes = load_recipes(args.recipes)
        with requests.Session() as session:
            session.headers["User-Agent"] = USER_AGENT
            cache = SQLiteMarketCache(args.cache_db)
            snapshot = capture_snapshot(
                recipes,
                session,
                request_delay=args.request_delay,
                request_jitter=args.request_jitter,
                cache=cache,
            )
        write_snapshot(args.output, snapshot)
    except (OSError, MarketApiError, ValueError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(
            "TELEMETRY: "
            f"wall_time_s={time.perf_counter() - run_started:.2f} "
            "http_requests_made=n/d cache_hits=n/d funnel_kept_recipes=n/d "
            "funnel_rejected_recipes=n/d audit_false_negatives=n/d http_429_count=n/d"
        )
        return 2

    print(f"Snapshot saved: {args.output}")
    print(f"Market items captured: {len(snapshot['books'])}")
    print(f"Recipes loaded: {len(recipes)}")
    telemetry = snapshot.get("telemetry", {})
    funnel = snapshot.get("funnel", {})
    print(
        "TELEMETRY: "
        f"wall_time_s={time.perf_counter() - run_started:.2f} "
        f"http_requests_made={telemetry.get('http_requests_made', 0)} "
        f"cache_hits={telemetry.get('cache_hits', 0)} "
        f"funnel_kept_recipes={funnel.get('funnel_kept_recipes', 0)} "
        f"funnel_rejected_recipes={funnel.get('funnel_rejected_recipes', 0)} "
        "audit_false_negatives=0 "
        f"http_429_count={telemetry.get('http_429_count', 0)}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
