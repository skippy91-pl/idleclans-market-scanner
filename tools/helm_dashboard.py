"""FastAPI app for the private, passive HELM dashboard."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import math
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import AsyncIterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from idleclans_market_flipper.api import DEFAULT_BASE_URL, MarketApiError, get_json
from idleclans_market_flipper.crafting_depth import PathMode, evaluate_depth_path
from idleclans_market_flipper.crafting_fast_scan import SQLiteMarketCache
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    expand_recipe_inputs,
    load_recipes,
)
from idleclans_market_flipper.discord import validate_webhook_url
from idleclans_market_flipper.journal import (
    CycleConflictError,
    add_helm_cycle_partial_fill,
    add_helm_cycle_partial_sell,
    add_helm_flipper_manual_buy,
    adjust_closed_helm_cycle_cost,
    advance_helm_cycle_to_sell,
    close_helm_cycle,
    create_helm_cycle,
    edit_active_helm_cycle_buy_plan,
    edit_closed_helm_cycle,
    init_helm_ledger,
    list_helm_cycles,
    reconcile_helm_cycle_buy,
    record_helm_cycle_sale,
    reopen_helm_cycle,
    skip_helm_cycle,
)
from tools.helm_dashboard_storage import (
    ACCOUNT_DEFAULTS,
    DEFAULT_CACHE_DB_PATH,
    DEFAULT_HELM_DB_PATH,
    DEFAULT_JOURNAL_DB_PATH,
    DEFAULT_MARKET_HISTORY_DB_PATH,
    cache_telemetry,
    connect_read_only,
    init_helm_storage,
    latest_opportunities,
    list_accounts,
    market_history_status,
    recent_scan_runs,
    systemd_unit_status,
    update_account,
    update_scan_run_metrics,
)
from tools.helm_inventory import (
    TRADE_HISTORY_TTL_SECONDS,
    cached_tax,
    init_inventory,
    init_market_cache,
    load_inventory_refresh_states,
    mark_inventory_refresh_in_progress,
    save_inventory_refresh_state,
    sell_inventory,
    undo_sale,
    upsert_inventory,
)
from tools.helm_inventory import decimal_value as inventory_decimal
from tools.helm_inventory import liquidation_advice as inventory_liquidation_advice
from tools.helm_inventory import load_trade_history as inventory_load_trade_history
from tools.helm_inventory import parse_trade_history as inventory_parse_trade_history
from tools.helm_inventory import replace_item_catalog as inventory_replace_item_catalog
from tools.helm_inventory import save_trade_history as inventory_save_trade_history
from tools.helm_inventory import seed_recipe_catalog as inventory_seed_recipe_catalog

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE_PATH = str(DEFAULT_CACHE_DB_PATH)
DEFAULT_HELM_PATH = str(DEFAULT_HELM_DB_PATH)
DEFAULT_JOURNAL_PATH = str(DEFAULT_JOURNAL_DB_PATH)
DEFAULT_HISTORY_PATH = str(DEFAULT_MARKET_HISTORY_DB_PATH)
ANALYTICS_TIMEZONE = ZoneInfo("Europe/Warsaw")
INVENTORY_BOOK_TTL_SECONDS = 300
INVENTORY_REFRESH_INTERVAL_SECONDS = 60
INVENTORY_REFRESH_BATCH_SIZE = 4
INVENTORY_REFRESH_LAST_METRICS: dict[str, Any] = {
    "last_run_at": None, "duration_seconds": None, "pending": 0,
    "refreshed": 0, "skipped_backoff": 0, "failed": 0,
    "batch_size": 0, "batch_limit": INVENTORY_REFRESH_BATCH_SIZE,
}
_inventory_market_refresh_lock = threading.Lock()
_inventory_alert_queue_lock = threading.Lock()
_pending_inventory_alerts: deque[int] = deque()
_pending_inventory_alert_ids: set[int] = set()
TAILSCALE_IPV4 = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_IPV6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")



@lru_cache(maxsize=1)
def _crafting_catalog() -> dict[str, CraftingRecipe]:
    recipes = load_recipes(ROOT / "data" / "crafting_recipes.json")
    return {recipe.recipe_id: recipe for recipe in recipes}



def _crafting_optimal_candidates(
    opportunity: dict[str, Any],
    recipe: CraftingRecipe,
    graph: dict[str, CraftingRecipe],
    max_quantity: int,
) -> set[int]:
    """Return craft counts at every exact input/output market-depth breakpoint.

    Book depths are expressed in item units, not craft counts. Map each cumulative
    book boundary back to the first craft count whose recipe demand reaches it.
    This also handles the ceil steps in expanded recipe plans without scanning
    every possible craft count.
    """
    if max_quantity < 1:
        return set()

    books = opportunity.get("market_books")
    if not isinstance(books, dict):
        return {1, max_quantity}
    path = cast(PathMode, opportunity.get("path"))
    candidates = {1, max_quantity}
    requirements_cache: dict[int, dict[str, int]] = {}

    def requirements_at(crafts: int) -> dict[str, int]:
        cached = requirements_cache.get(crafts)
        if cached is None:
            cached = expand_recipe_inputs(
                recipe.recipe_id,
                graph,
                crafts,
                expand_intermediates=path == "expanded",
            )
            requirements_cache[crafts] = cached
        return cached

    def add_crossing_candidates(required_at: Any) -> None:
        cumulative = 0
        for level in depth_levels:
            amount = _decimal(level.get("quantity"), "crafting book quantity")
            units = int(amount)
            if amount != Decimal(units) or units < 0:
                raise ValueError("crafting book quantities must be non-negative integers")
            cumulative += units
            for threshold in (cumulative, cumulative + 1):
                if threshold < 1 or required_at(max_quantity) < threshold:
                    continue
                low, high = 1, max_quantity
                while low < high:
                    middle = (low + high) // 2
                    if required_at(middle) >= threshold:
                        high = middle
                    else:
                        low = middle + 1
                candidates.add(low)
                if low > 1:
                    candidates.add(low - 1)

    input_items = requirements_at(1)
    for item in input_items:
        book = books.get(item)
        if not isinstance(book, dict):
            continue
        depth_levels = sorted(
            book.get("sell_levels", []),
            key=lambda row: _positive_decimal(row.get("price"), "crafting ask price"),
        )
        if depth_levels:
            add_crossing_candidates(
                lambda crafts, name=item: requirements_at(crafts).get(name, 0),
            )

    output_book = books.get(recipe.output_name)
    if isinstance(output_book, dict):
        depth_levels = sorted(
            output_book.get("buy_levels", []),
            key=lambda row: _positive_decimal(row.get("price"), "crafting bid price"),
            reverse=True,
        )
        if depth_levels:
            add_crossing_candidates(
                lambda crafts: crafts * recipe.output_qty,
            )
    return candidates



def _crafting_shopping_list(
    opportunity: dict[str, Any],
    target_crafts: int,
) -> list[dict[str, Any]]:
    """Resolve the selected recipe path into priced raw leaf requirements."""
    if isinstance(target_crafts, bool) or not isinstance(target_crafts, int) or target_crafts < 1:
        raise ValueError("target_crafts must be a positive integer")
    recipe_id = str(opportunity.get("recipe_id", ""))
    path = opportunity.get("path")
    if path not in {"direct", "expanded"}:
        raise ValueError("Crafting opportunity has no supported recipe path.")
    graph = _crafting_catalog()
    recipe = graph.get(recipe_id)
    if recipe is None:
        raise ValueError("Crafting opportunity recipe is unavailable.")
    expanded = path == "expanded"
    requirements = expand_recipe_inputs(
        recipe_id,
        graph,
        target_crafts,
        expand_intermediates=expanded,
    )
    by_output = {entry.output_name: entry for entry in graph.values()}
    leaf_ids: dict[int, str] = {}

    def collect_leaves(current: CraftingRecipe) -> None:
        for ingredient in current.inputs:
            child = by_output.get(ingredient.name) if expanded else None
            if child is not None:
                collect_leaves(child)
            else:
                if ingredient.item_id is None:
                    raise ValueError(f"Crafting ingredient {ingredient.name} has no item_id.")
                leaf_ids.setdefault(ingredient.item_id, ingredient.name)

    collect_leaves(recipe)
    books = opportunity.get("market_books")
    if not isinstance(books, dict):
        books = {}
    shopping_list: list[dict[str, Any]] = []
    for item_id, item_name in sorted(leaf_ids.items(), key=lambda pair: (pair[1].casefold(), pair[0])):
        required_qty = int(requirements.get(item_name, 0))
        if required_qty < 1:
            continue
        book = books.get(item_name)
        levels = book.get("sell_levels", []) if isinstance(book, dict) else []
        normalized: list[tuple[Decimal, int]] = []
        if isinstance(levels, list):
            for level in levels:
                if not isinstance(level, dict):
                    continue
                price = _positive_decimal(level.get("price"), f"{item_name} ask price")
                quantity = _decimal(level.get("quantity"), f"{item_name} ask quantity")
                if quantity != quantity.to_integral_value():
                    raise ValueError(f"{item_name} ask quantities must be integers.")
                if int(quantity) > 0:
                    normalized.append((price, int(quantity)))
        normalized.sort(key=lambda level: level[0])
        remaining = required_qty
        total_cost = Decimal("0")
        for price, available in normalized:
            taken = min(remaining, available)
            total_cost += price * taken
            remaining -= taken
            if remaining == 0:
                break
        estimated_unit_price = (
            total_cost / Decimal(required_qty) if remaining == 0 else None
        )
        shopping_list.append({
            "item_id": item_id,
            "item_name": item_name,
            "required_qty": required_qty,
            "qty_per_craft": str(Decimal(required_qty) / Decimal(target_crafts)),
            "est_unit_buy_price_gp": (
                str(estimated_unit_price) if estimated_unit_price is not None else None
            ),
        })
    if not shopping_list:
        raise ValueError("Selected Crafting recipe path has no purchaseable leaf ingredients.")
    return shopping_list


def _crafting_quote(
    opportunity: dict[str, Any],
    quantity: int,
) -> tuple[Decimal, Decimal] | None:
    recipe_id = str(opportunity.get("recipe_id", ""))
    path = opportunity.get("path")
    books = opportunity.get("market_books")
    if not isinstance(books, dict) or path not in {"direct", "expanded"}:
        return None
    graph = _crafting_catalog()
    recipe = graph.get(recipe_id)
    if recipe is None:
        return None
    rate = _decimal(opportunity.get("sell_tax_percentage"), "sell tax") / Decimal("100")
    quote = evaluate_depth_path(recipe, graph, books, quantity, cast(PathMode, path), rate)
    if quote.flag != "GREEN" or quote.cost_depth is None or quote.net_profit is None:
        return None
    return quote.cost_depth + quote.fee, quote.net_profit


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite decimal value")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal value") from exc
    if not number.is_finite():
        raise ValueError(f"{field} must be finite")
    return number


def _positive_decimal(value: object, field: str) -> Decimal:
    number = _decimal(value, field)
    if number <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return number


def _in_tailnet(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return parsed in (TAILSCALE_IPV4 if parsed.version == 4 else TAILSCALE_IPV6)


def _safe_json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _safe_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(item) for item in value]
    return value


def _depth_units(levels: list[dict[str, Any]]) -> int:
    total = 0
    for level in levels:
        amount = _decimal(level.get("quantity"), "book quantity")
        units = int(amount)
        if amount != Decimal(units) or units < 0:
            raise ValueError("order-book quantities must be non-negative integers")
        total += units
    return total


def _book_value(
    levels: list[dict[str, Any]],
    quantity: int,
    *,
    reverse_price: bool,
) -> Decimal | None:
    """Value a quantity against one side of the visible order book."""
    remaining = quantity
    total = Decimal("0")
    for level in sorted(
        levels,
        key=lambda row: _positive_decimal(row.get("price"), "price"),
        reverse=reverse_price,
    ):
        price = _positive_decimal(level.get("price"), "price")
        units_value = _decimal(level.get("quantity"), "quantity")
        units = int(units_value)
        if units_value != Decimal(units) or units < 0:
            raise ValueError("order-book quantities must be non-negative integers")
        taken = min(remaining, units)
        total += price * taken
        remaining -= taken
        if remaining == 0:
            return total
    return total if remaining == 0 else None


def _flipper_quote(
    bids: list[dict[str, Any]],
    asks: list[dict[str, Any]],
    quantity: int,
    tax_percentage: Decimal,
) -> tuple[Decimal, Decimal, Decimal] | None:
    """Quote a passive flip: buy at BID, sell at ASK, then tax the sale."""
    invested = _book_value(bids, quantity, reverse_price=True)
    gross_revenue = _book_value(asks, quantity, reverse_price=False)
    if invested is None or gross_revenue is None:
        return None
    net_revenue = gross_revenue * (Decimal("1") - tax_percentage / Decimal("100"))
    return invested, net_revenue, net_revenue - invested


def _max_flipper_qty(
    bids: list[dict[str, Any]],
    asks: list[dict[str, Any]],
    budget: Decimal,
    tax_percentage: Decimal,
) -> dict[str, Any]:
    bid_depth = _depth_units(bids)
    ask_depth = _depth_units(asks)
    high = min(bid_depth, ask_depth)
    low = 0
    best: tuple[int, Decimal, Decimal, Decimal] | None = None
    while low <= high:
        middle = (low + high) // 2
        if middle == 0:
            low = 1
            continue
        quote = _flipper_quote(bids, asks, middle, tax_percentage)
        if quote is None:
            high = middle - 1
            continue
        invested, net_revenue, profit = quote
        if invested <= budget:
            best = (middle, invested, net_revenue, profit)
            low = middle + 1
        else:
            high = middle - 1
    if best is None:
        return {
            "max_qty": 0,
            "invested_gp": "0",
            "net_profit_gp": "0",
            "net_revenue_gp": "0",
        }
    quantity, invested, net_revenue, profit = best
    return {
        "max_qty": quantity,
        "invested_gp": str(invested),
        "net_profit_gp": str(profit),
        "net_revenue_gp": str(net_revenue),
    }


def _daily_trade_volume(opportunity: dict[str, Any]) -> Decimal | None:
    """Return a non-negative 24h volume only when its unit is item quantity."""
    if opportunity.get("trade_volume_unit") != "items":
        return None
    for key in ("trade_volume_1d_raw", "volume_24h"):
        value = opportunity.get(key)
        if value is None:
            continue
        try:
            volume = _decimal(value, "daily trade volume")
        except ValueError:
            continue
        if volume >= 0:
            return volume
    return None


def _flipper_cycle_qty_cap(
    bids: list[dict[str, Any]],
    asks: list[dict[str, Any]],
    budget_qty: int,
    daily_volume: Decimal | None,
) -> int:
    """Cap one cycle to budget, top-two book depth and 15% of daily item units."""
    limits = [
        max(0, budget_qty),
        _depth_units(bids[:2]),
        _depth_units(asks[:2]),
    ]
    if daily_volume is not None and daily_volume > 0:
        limits.append(max(1, int(daily_volume * Decimal("0.15"))))
    return min(limits)


def _optimal_flipper_quote(
    bids: list[dict[str, Any]],
    asks: list[dict[str, Any]],
    max_qty: int,
    tax_percentage: Decimal,
    *,
    daily_volume: Decimal | None = None,
) -> tuple[int, Decimal, Decimal, Decimal] | None:
    """Find the most profitable passive volume using at most two levels per side.

    The cycle is capped by the account budget, cumulative liquidity in the first
    two BID and ASK levels, and (when available) 15% of raw 24h trade volume.
    Buy-side BID levels are considered from highest to lowest and sell-side ASK
    levels from lowest to highest. The quote is advisory and does not predict fills.
    """
    top_bids = bids[:2]
    top_asks = asks[:2]
    max_qty = _flipper_cycle_qty_cap(top_bids, top_asks, max_qty, daily_volume)
    if max_qty < 1:
        return None

    candidates = {1, max_qty}
    for levels, reverse_price in ((top_bids, True), (top_asks, False)):
        cumulative = 0
        ordered = sorted(
            levels,
            key=lambda row: _positive_decimal(row.get("price"), "price"),
            reverse=reverse_price,
        )
        for level in ordered:
            amount = _decimal(level.get("quantity"), "quantity")
            units = int(amount)
            if amount != Decimal(units) or units < 0:
                raise ValueError("order-book quantities must be non-negative integers")
            cumulative += units
            for candidate in (cumulative, cumulative + 1):
                if 1 <= candidate <= max_qty:
                    candidates.add(candidate)

    best: tuple[int, Decimal, Decimal, Decimal] | None = None
    for quantity in sorted(candidates):
        quote = _flipper_quote(top_bids, top_asks, quantity, tax_percentage)
        if quote is None:
            continue
        invested, net_revenue, profit = quote
        if profit <= 0:
            continue
        if (
            best is None
            or profit > best[3]
            or (profit == best[3] and quantity > best[0])
        ):
            best = (quantity, invested, net_revenue, profit)
    return best


def calculate_c_lite(
    opportunity: dict[str, Any],
    account: dict[str, Any],
    *,
    occupied_slots: int = 0,
) -> dict[str, Any]:
    """Calculate an advisory budget/depth sizing from the saved scanner snapshot."""
    budget = _decimal(account["budget_gp"], "account budget")
    max_slots = int(account.get("max_slots", account.get("free_slots", 0)))
    account_occupied = int(account.get("occupied_slots") or 0)
    occupied = max(0, account_occupied, int(occupied_slots))
    free_slots = max(0, max_slots - occupied)
    base: dict[str, Any] = {
        "account_id": account["account_id"],
        "budget_gp": str(budget),
        "free_slots": free_slots,
        "max_qty": 0,
        "optimal_qty": 0,
        "max_invested_gp": "0",
        "max_net_profit_gp": "0",
        "max_net_revenue_gp": "0",
        "optimal_invested_gp": "0",
        "optimal_net_profit_gp": "0",
        "optimal_net_revenue_gp": "0",
        "invested_gp": "0",
        "net_profit_gp": "0",
        "net_revenue_gp": "0",
        "sizable": False,
        "profitable": False,
        "buy_unit_cost_gp": None,
        "sell_unit_price_gp": None,
    }
    if free_slots < 1 or budget <= 0:
        return base

    scanner = opportunity.get("scanner")
    tax_percentage = _decimal(
        opportunity.get("sell_tax_percentage", opportunity.get("tax_percentage", "0")),
        "sell tax percentage",
    )
    if not Decimal("0") <= tax_percentage <= Decimal("100"):
        return base

    if scanner == "crafting":
        scanner_max = max(0, int(opportunity.get("max_qty", 0)))
        low = 0
        high = scanner_max
        best: tuple[int, Decimal, Decimal] | None = None
        while low <= high:
            middle = (low + high) // 2
            if middle < 1:
                low = 1
                continue
            quote = _crafting_quote(opportunity, middle)
            if quote is None:
                high = middle - 1
                continue
            invested, profit = quote
            if invested <= budget:
                best = (middle, invested, profit)
                low = middle + 1
            else:
                high = middle - 1
        if best is None:
            return base
        quantity, max_invested, max_profit = best
        recipe = _crafting_catalog().get(str(opportunity.get("recipe_id", "")))
        if recipe is None:
            return base
        candidates = _crafting_optimal_candidates(
            opportunity, recipe, _crafting_catalog(), quantity
        )
        optimal: tuple[int, Decimal, Decimal] | None = None
        for candidate_quantity in sorted(candidates):
            quote = _crafting_quote(opportunity, candidate_quantity)
            if quote is None:
                continue
            candidate_invested, candidate_profit = quote
            if candidate_invested > budget or candidate_profit <= 0:
                continue
            if (
                optimal is None
                or candidate_profit > optimal[2]
                or (
                    candidate_profit == optimal[2]
                    and candidate_quantity > optimal[0]
                )
            ):
                optimal = (candidate_quantity, candidate_invested, candidate_profit)

        optimal_qty = optimal[0] if optimal is not None else 0
        optimal_invested = optimal[1] if optimal is not None else Decimal("0")
        optimal_profit = optimal[2] if optimal is not None else Decimal("0")
        optimal_revenue = optimal_invested + optimal_profit
        max_revenue = max_invested + max_profit
        return {
            **base,
            "max_qty": quantity,
            "optimal_qty": optimal_qty,
            "quantity_kind": "crafts",
            "output_qty": int(opportunity.get("output_qty_each", 1)),
            "buy_unit_cost_gp": (
                str(optimal_invested / Decimal(optimal_qty * int(opportunity.get("output_qty_each", 1))))
                if optimal_qty > 0
                else None
            ),
            "sell_unit_price_gp": (
                str(_predicted_sell_unit_price(opportunity, optimal_qty))
                if optimal_qty > 0 and _predicted_sell_unit_price(opportunity, optimal_qty) is not None
                else None
            ),
            "max_invested_gp": str(max_invested),
            "max_net_profit_gp": str(max_profit),
            "max_net_revenue_gp": str(max_revenue),
            "optimal_invested_gp": str(optimal_invested),
            "optimal_net_profit_gp": str(optimal_profit),
            "optimal_net_revenue_gp": str(optimal_revenue),
            "invested_gp": str(optimal_invested),
            "net_profit_gp": str(optimal_profit),
            "net_revenue_gp": str(optimal_revenue),
            "sizable": quantity > 0,
            "profitable": optimal is not None,
        }

    asks = opportunity.get("visible_ask_levels")
    bids = opportunity.get("visible_bid_levels")
    if isinstance(asks, list) and isinstance(bids, list):
        sized = _max_flipper_qty(bids, asks, budget, tax_percentage)
        daily_volume = _daily_trade_volume(opportunity)
        top_bids = bids[:2]
        top_asks = asks[:2]
        max_quantity = _flipper_cycle_qty_cap(
            top_bids, top_asks, int(sized["max_qty"]), daily_volume
        )
        max_quote = (
            _flipper_quote(top_bids, top_asks, max_quantity, tax_percentage)
            if max_quantity > 0
            else None
        )
        max_cost = max_quote[0] if max_quote is not None else Decimal("0")
        max_revenue = max_quote[1] if max_quote is not None else Decimal("0")
        max_profit = max_quote[2] if max_quote is not None else Decimal("0")
        optimal_sweep = _optimal_flipper_quote(
            top_bids,
            top_asks,
            max_quantity,
            tax_percentage,
            daily_volume=daily_volume,
        )
        optimal_quantity = optimal_sweep[0] if optimal_sweep is not None else 0
        optimal_cost = optimal_sweep[1] if optimal_sweep is not None else Decimal("0")
        optimal_revenue = optimal_sweep[2] if optimal_sweep is not None else Decimal("0")
        optimal_profit = optimal_sweep[3] if optimal_sweep is not None else Decimal("0")
        # Both displayed quotes are volume-weighted; ASK is gross before sell tax.
        buy_total = (
            _book_value(top_bids, optimal_quantity, reverse_price=True)
            if optimal_quantity > 0
            else None
        )
        sell_total = (
            _book_value(top_asks, optimal_quantity, reverse_price=False)
            if optimal_quantity > 0
            else None
        )
        buy_unit_price = (
            str(buy_total / Decimal(optimal_quantity))
            if buy_total is not None
            else None
        )
        sell_unit_price = (
            str(sell_total / Decimal(optimal_quantity))
            if sell_total is not None
            else None
        )
        return {
            **base,
            "max_qty": max_quantity,
            "optimal_qty": optimal_quantity,
            "quantity_kind": "units",
            "max_invested_gp": str(max_cost),
            "max_net_profit_gp": str(max_profit),
            "max_net_revenue_gp": str(max_revenue),
            "optimal_invested_gp": str(optimal_cost),
            "optimal_net_profit_gp": str(optimal_profit),
            "optimal_net_revenue_gp": str(optimal_revenue),
            "invested_gp": str(optimal_cost),
            "net_profit_gp": str(optimal_profit),
            "net_revenue_gp": str(optimal_revenue),
            "buy_unit_price_gp": buy_unit_price,
            "buy_unit_cost_gp": buy_unit_price,
            "sell_unit_price_gp": sell_unit_price,
            "sizable": max_quantity > 0,
            "profitable": optimal_sweep is not None,
        }

    unit_cost = _positive_decimal(opportunity.get("unit_cost_gp"), "unit market cost")
    unit_profit = _decimal(opportunity.get("unit_net_profit_gp"), "unit market profit")
    scanner_max = max(0, int(opportunity.get("max_qty", 0)))
    quantity = min(scanner_max, int(budget // unit_cost))
    if quantity < 1:
        return base
    invested = unit_cost * quantity
    profit = unit_profit * quantity
    optimal_quantity = quantity if profit > 0 else 0
    optimal_invested = invested if optimal_quantity else Decimal("0")
    optimal_profit = profit if optimal_quantity else Decimal("0")
    optimal_revenue = optimal_invested + optimal_profit
    return {
        **base,
        "max_qty": quantity,
        "optimal_qty": optimal_quantity,
        "quantity_kind": "units",
        "max_invested_gp": str(invested),
        "max_net_profit_gp": str(profit),
        "max_net_revenue_gp": str(invested + profit),
        "optimal_invested_gp": str(optimal_invested),
        "optimal_net_profit_gp": str(optimal_profit),
        "optimal_net_revenue_gp": str(optimal_revenue),
        "invested_gp": str(optimal_invested),
        "net_profit_gp": str(optimal_profit),
        "net_revenue_gp": str(optimal_revenue),
        "sizable": quantity > 0,
        "profitable": optimal_quantity > 0,
    }


class AccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    max_slots: int | None = Field(default=None, ge=1, le=100, strict=True)
    free_slots: int | None = Field(
        default=None,
        ge=0,
        strict=True,
        deprecated=True,
        description="Legacy compatibility field; ignored because free slots are derived from active cycles.",
    )


class OpportunityQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: str = Field(min_length=1, max_length=200)
    account_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(gt=0, strict=True)


class CycleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: str = Field(min_length=1, max_length=200)
    account_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(gt=0, strict=True)
    reserved_slots: int = Field(default=1, gt=0, strict=True)


class CycleClose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actual_received_net_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    actual_cost_gp: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    status: Literal["FULL", "PARTIAL"]
    sold_quantity: int | None = Field(default=None, ge=0, strict=True)


class CycleClosedEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filled_quantity: int | None = Field(default=None, ge=0, strict=True)
    actual_cost_gp: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    sold_quantity: int | None = Field(default=None, ge=0, strict=True)
    sell_quantity: int | None = Field(default=None, ge=0, strict=True)
    actual_received_net_gp: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    sell_price_gp: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    closed_at: str | None = Field(default=None, min_length=1, max_length=64)
    status: Literal["CLOSED_FULL", "CLOSED_PARTIAL", "SKIPPED"] | None = None

    @field_validator("closed_at")
    @staticmethod
    def validate_closed_at_iso8601(value: str | None) -> str | None:
        if value is None:
            return value
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("closed_at must be a valid ISO-8601 date-time.") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("closed_at must include a timezone offset.")
        return value


class CycleCostAdjustment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_actual_cost_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    new_actual_cost_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    reason: str = Field(min_length=1, max_length=1000)
    idempotency_key: str = Field(min_length=1, max_length=128)
    source: str = Field(default="OPERATOR", min_length=1, max_length=64)

    @field_validator("reason", "idempotency_key", "source")
    @staticmethod
    def validate_nonempty_adjustment_fields(value: str) -> str:
        if not value.strip():
            raise ValueError("This field must not be empty.")
        return value


class CycleBuyPlanEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_quantity: int = Field(gt=0, strict=True)
    quantity: int = Field(gt=0, strict=True)


class PartialFill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(gt=0, strict=True)
    total_cost_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    ingredient_item_id: int | None = Field(default=None, ge=0, strict=True)
    occurred_at: str | None = Field(default=None, min_length=1, max_length=64)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ManualBuy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(gt=0, strict=True)
    total_cost_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    occurred_at: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=1000)
    idempotency_key: str = Field(min_length=1, max_length=128)

    @field_validator("occurred_at")
    @staticmethod
    def validate_occurred_at_iso8601(value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("occurred_at must be a valid ISO-8601 date-time.") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone offset.")
        return value

    @field_validator("reason", "idempotency_key")
    @staticmethod
    def validate_nonempty_operator_fields(value: str) -> str:
        if not value.strip():
            raise ValueError("This field must not be empty.")
        return value


class ReconcileBuy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(gt=0, strict=True)
    total_cost_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    ingredient_item_id: int | None = Field(default=None, ge=0, strict=True)
    occurred_at: str | None = Field(default=None, min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=2000)
    idempotency_key: str = Field(min_length=1, max_length=128)
    complete: bool = Field(strict=True)

    @field_validator("occurred_at")
    @staticmethod
    def validate_optional_occurred_at_iso8601(value: str | None) -> str | None:
        if value is None:
            return value
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("occurred_at must be a valid ISO-8601 date-time.") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone offset.")
        return value

    @field_validator("reason", "evidence", "idempotency_key")
    @staticmethod
    def validate_nonempty_reconciliation_fields(value: str) -> str:
        if not value.strip():
            raise ValueError("This field must not be empty.")
        return value


class PartialSell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(gt=0, strict=True)
    total_revenue_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class CycleSale(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(gt=0, strict=True)
    total_revenue_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    idempotency_key: str = Field(min_length=1, max_length=128)

    @field_validator("idempotency_key")
    @staticmethod
    def validate_sale_idempotency_key(value: str) -> str:
        if not value.strip():
            raise ValueError("idempotency_key must not be empty.")
        return value


class CycleSell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(gt=0, strict=True)
    sell_price_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    allow_partial: bool = False


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scanners: list[str] = Field(default_factory=lambda: ["crafting", "flipper"])


class InventoryUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: int = Field(ge=0, strict=True)
    item_name: str = Field(min_length=1, max_length=200)
    quantity: int = Field(ge=0, strict=True)


class InventorySale(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: int = Field(ge=0, strict=True)
    quantity_sold: int = Field(gt=0, strict=True)
    net_total_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")


class InventoryUndoSale(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sale_id: int = Field(gt=0, strict=True)


@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        await initialize_helm_databases()
        yield
    finally:
        await stop_inventory_refresh_tasks()


app = FastAPI(
    title="HELM",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="helm-scan")
_refresh_lock = threading.Lock()
_refresh_state: dict[str, Any] = {
    "state": "idle",
    "job_id": None,
    "started_at": None,
    "finished_at": None,
    "message": None,
    "scanners": [],
    "completed_scanners": [],
    "cooldown_until": None,
}
_refresh_future: Future[dict[str, Any]] | None = None
_refresh_last_started_monotonic: float | None = None
REFRESH_COOLDOWN_SECONDS = 60


def _refresh_monotonic_now() -> float:
    """Isolate monotonic time for deterministic cooldown tests."""
    return time.monotonic()


def _predicted_sell_unit_price(
    opportunity: dict[str, Any],
    quantity: int,
) -> Decimal | None:
    """Return the visible gross unit SELL price, or None when depth is unavailable."""
    if opportunity.get("scanner") == "crafting":
        books = opportunity.get("market_books")
        output_name = str(opportunity.get("output_name") or opportunity.get("name") or "")
        output_book = books.get(output_name) if isinstance(books, dict) else None
        if not isinstance(output_book, dict):
            return None
        output_qty = opportunity.get("output_qty_each", 1)
        output_units_value = _decimal(output_qty, "crafting output quantity")
        output_units = int(output_units_value)
        if output_units_value != Decimal(output_units) or output_units < 1:
            return None
        sell_quantity = quantity * output_units
        levels = output_book.get("buy_levels")
        if not isinstance(levels, list):
            return None
        gross = _book_value(levels, sell_quantity, reverse_price=True)
        return gross / Decimal(sell_quantity) if gross is not None else None

    asks = opportunity.get("visible_ask_levels")
    if not isinstance(asks, list):
        return None
    gross = _book_value(asks, quantity, reverse_price=False)
    return gross / Decimal(quantity) if gross is not None else None


@app.middleware("http")
async def tailnet_only(request: Request, call_next: Any) -> Any:
    client_host = request.client.host if request.client is not None else ""
    if not _in_tailnet(client_host):
        return JSONResponse(status_code=403, content={"detail": "Tailscale network required"})
    return await call_next(request)



def process_rss_mb() -> str | None:
    """Return the current Linux process RSS in MiB without adding a dependency."""
    try:
        resident_pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        rss_mib = Decimal(resident_pages * page_size) / Decimal(1024 * 1024)
        return str(rss_mib.quantize(Decimal("0.1")))
    except (OSError, IndexError, ValueError, TypeError):
        return None


def _paths() -> tuple[str, str, str, str]:
    return (
        os.getenv("HELM_DB_PATH", DEFAULT_HELM_PATH),
        os.getenv("HELM_JOURNAL_DB_PATH", DEFAULT_JOURNAL_PATH),
        os.getenv("IDLECLANS_CACHE_DB", DEFAULT_CACHE_PATH),
        os.getenv("MARKET_HISTORY_DB_PATH", DEFAULT_HISTORY_PATH),
    )


def _analytics_datetime(value: object) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _analytics_local_date(value: object) -> date:
    """Return the Europe/Warsaw calendar date for a UTC ledger timestamp."""
    return _analytics_datetime(value).astimezone(ANALYTICS_TIMEZONE).date()


def _analytics_elapsed_hours(started_at: object, closed_at: object) -> Decimal:
    elapsed = _analytics_datetime(closed_at) - _analytics_datetime(started_at)
    seconds = (
        Decimal(elapsed.days * 86400 + elapsed.seconds)
        + Decimal(elapsed.microseconds) / Decimal("1000000")
    )
    if seconds < 0:
        raise ValueError("Ledger contains a cycle closed before it started")
    return seconds / Decimal("3600")


def _analytics_empty_group() -> dict[str, Any]:
    return {
        "cost": Decimal("0"),
        "revenue": Decimal("0"),
        "profit": Decimal("0"),
        "roi_cost": Decimal("0"),
        "roi_profit": Decimal("0"),
        "roi_eligible_cycles_count": 0,
        "zero_cogs_cycles_count": 0,
        "forecast": Decimal("0"),
        "slot_hours": Decimal("0"),
        "slot_hours_profit": Decimal("0"),
        "slot_hours_eligible_cycles_count": 0,
        "slot_hours_missing_cycles_count": 0,
        "cycle_hours": Decimal("0"),
        "cycles_count": 0,
        "wins": 0,
        "total_qty": 0,
        "total_closed_count": 0,
        "total_net_proceeds": Decimal("0"),
        "costed_net_proceeds": Decimal("0"),
        "uncosted_net_proceeds": Decimal("0"),
        "uncosted_cycles_count": 0,
        "missing_proceeds_count": 0,
    }


def _analytics_add_closed_cycle(
    group: dict[str, Any],
    *,
    revenue: Decimal | None,
    costed: bool,
) -> None:
    group["total_closed_count"] += 1
    if revenue is None:
        group["missing_proceeds_count"] += 1
        return
    group["total_net_proceeds"] += revenue
    if costed:
        group["costed_net_proceeds"] += revenue
    else:
        group["uncosted_net_proceeds"] += revenue
        group["uncosted_cycles_count"] += 1


def _analytics_add_cycle(
    group: dict[str, Any],
    *,
    cost: Decimal,
    revenue: Decimal,
    profit: Decimal,
    forecast: Decimal,
    slot_hours: Decimal | None,
    cycle_hours: Decimal,
    quantity: int,
) -> None:
    group["cost"] += cost
    group["revenue"] += revenue
    group["profit"] += profit
    group["forecast"] += forecast
    if slot_hours is None:
        group["slot_hours_missing_cycles_count"] += 1
    else:
        group["slot_hours"] += slot_hours
        group["slot_hours_profit"] += profit
        group["slot_hours_eligible_cycles_count"] += 1
    group["cycle_hours"] += cycle_hours
    group["cycles_count"] += 1
    group["wins"] += int(profit > 0)
    group["total_qty"] += quantity


def _analytics_add_roi_cycle(
    group: dict[str, Any],
    *,
    cost: Decimal,
    profit: Decimal,
) -> None:
    """Track ROI only where a positive realized COGS denominator exists."""
    if cost > 0:
        group["roi_cost"] += cost
        group["roi_profit"] += profit
        group["roi_eligible_cycles_count"] += 1
    else:
        group["zero_cogs_cycles_count"] += 1


def _analytics_percent(numerator: Decimal, denominator: Decimal) -> str | None:
    if denominator == 0:
        return None
    return str((numerator / denominator * Decimal("100")).quantize(Decimal("0.01")))


def _analytics_gp_per_slot_hour(group: dict[str, Any]) -> str | None:
    slot_hours = group["slot_hours"]
    if slot_hours <= 0:
        return None
    return str((group["slot_hours_profit"] / slot_hours).quantize(Decimal("0.01")))


def _analytics_group_result(
    group: dict[str, Any], *, include_roi: bool = True
) -> dict[str, Any]:
    result = {
        "net_profit_gp": str(group["profit"]),
        "cycles_count": group["cycles_count"],
        "costed_cycles_count": group["cycles_count"],
        "roi_eligible_cycles_count": group["roi_eligible_cycles_count"],
        "zero_cogs_cycles_count": group["zero_cogs_cycles_count"],
        "uncosted_cycles_count": group["uncosted_cycles_count"],
        "missing_proceeds_count": group["missing_proceeds_count"],
        "total_closed_count": group["total_closed_count"],
        "total_net_proceeds_gp": str(group["total_net_proceeds"]),
        "costed_net_proceeds_gp": str(group["costed_net_proceeds"]),
        "uncosted_net_proceeds_gp": str(group["uncosted_net_proceeds"]),
        "avg_gp_per_slot_hour": _analytics_gp_per_slot_hour(group),
        "slot_hours_eligible_cycles_count": group["slot_hours_eligible_cycles_count"],
        "slot_hours_missing_cycles_count": group["slot_hours_missing_cycles_count"],
        "gp_per_slot_hour_sample_complete": (
            group["cycles_count"] > 0 and group["slot_hours_missing_cycles_count"] == 0
        ),
    }
    if include_roi:
        result["weighted_roi_pct"] = _analytics_percent(
            group["roi_profit"], group["roi_cost"]
        )
    return result


def _normalize_analytics_account_id(value: object) -> str | None:
    """Map legacy account identifiers and display labels to the three HELM accounts."""
    token = "".join(character for character in str(value).casefold() if character.isalnum())
    aliases = {
        "main": "main",
        "account1": "main",
        "konto1": "main",
        "alt1": "alt1",
        "account2": "alt1",
        "konto2": "alt1",
        "alt2": "alt2",
        "account3": "alt2",
        "konto3": "alt2",
    }
    canonical = aliases.get(token)
    if canonical is not None:
        return canonical
    for prefix, canonical in aliases.items():
        if prefix.startswith(("konto", "account", "alt")) and token.startswith(prefix):
            suffix = token[len(prefix):]
            if suffix and not suffix[0].isdigit():
                return canonical
    return None


def _canonical_analytics_accounts(
    accounts: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Expose exactly the three configured accounts, ignoring legacy duplicate rows."""
    configured_labels = {
        account_id: label for account_id, label, _ in ACCOUNT_DEFAULTS
    }
    for account in accounts:
        account_id = str(account.get("account_id", ""))
        if account_id in configured_labels:
            configured_labels[account_id] = str(account.get("label", configured_labels[account_id]))
    return [
        {"account_id": account_id, "label": configured_labels[account_id]}
        for account_id, _, _ in ACCOUNT_DEFAULTS
    ]


def _build_analytics(
    *,
    rows: list[sqlite3.Row],
    accounts: list[dict[str, Any]],
    period: str,
    account_id: str,
) -> dict[str, Any]:
    now = datetime.now(UTC).astimezone(ANALYTICS_TIMEZONE)
    today = now.date()
    period_days = {"7d": 7, "30d": 30, "90d": 90}
    if period == "all":
        event_dates = [
            _analytics_local_date(row["closed_at"])
            for row in rows
            if row["status"] in {"CLOSED_FULL", "CLOSED_PARTIAL"}
            and row["closed_at"]
            and (account_id == "all" or _normalize_analytics_account_id(row["account_id"]) == account_id)
        ]
        start_date = min(event_dates) if event_dates else None
    else:
        start_date = today - timedelta(days=period_days[period] - 1)

    def in_window(value: object) -> bool:
        day = _analytics_local_date(value)
        return (period == "all" or start_date is None or day >= start_date) and day <= today

    totals = _analytics_empty_group()
    source_groups = {
        "CRAFTING": _analytics_empty_group(),
        "FLIPPER": _analytics_empty_group(),
    }
    account_groups = {
        account["account_id"]: _analytics_empty_group() for account in accounts
    }
    item_groups: dict[tuple[int | None, str], dict[str, Any]] = {}
    daily: dict[str, dict[str, Any]] = {}
    operational_counts = {
        "open_count": 0,
        "skipped_count": 0,
        "forecast_only_count": 0,
    }

    for row in rows:
        account_key = _normalize_analytics_account_id(row["account_id"])
        if account_id != "all" and account_key != account_id:
            continue
        status = str(row["status"])
        if status == "ACTIVE":
            if in_window(row["started_at"]):
                operational_counts["open_count"] += 1
            continue
        if status == "SKIPPED":
            if in_window(row["closed_at"] or row["started_at"]):
                operational_counts["skipped_count"] += 1
            continue
        if status not in {"CLOSED_FULL", "CLOSED_PARTIAL"} or not row["closed_at"]:
            continue
        closed_at = _analytics_datetime(row["closed_at"])
        closed_date = closed_at.astimezone(ANALYTICS_TIMEZONE).date()
        if start_date is not None and closed_date < start_date:
            continue
        if closed_date > today or (period != "all" and not in_window(row["closed_at"])):
            continue

        row_keys = row.keys()
        cogs_value = row["cogs_gp"] if "cogs_gp" in row_keys else None
        revenue_value = row["actual_received_net_gp"]
        revenue = (
            _decimal(revenue_value, "ledger actual proceeds")
            if revenue_value is not None
            else None
        )
        cost = (
            _decimal(cogs_value, "ledger actual COGS")
            if cogs_value is not None
            else None
        )
        if cost is not None and cost < 0:
            raise ValueError("ledger actual COGS cannot be negative")
        costed = cost is not None and revenue is not None

        item_id = int(row["item_id"]) if row["item_id"] is not None else None
        item_name = str(row["item_name"])
        item_group = item_groups.setdefault(
            (item_id, item_name),
            _analytics_empty_group(),
        )
        source_group = source_groups.get(str(row["scanner"]).upper())
        account_group = account_groups.get(account_key) if account_key is not None else None
        for group in (totals, source_group, account_group, item_group):
            if group is not None:
                _analytics_add_closed_cycle(group, revenue=revenue, costed=costed)

        day_key = closed_date.isoformat()
        day_values = daily.setdefault(
            day_key,
            {
                "daily_net_gp": Decimal("0"),
                "daily_expected_gp": Decimal("0"),
                "cycles_count": 0,
                "daily_net_proceeds_gp": Decimal("0"),
                "daily_costed_net_proceeds_gp": Decimal("0"),
                "daily_uncosted_net_proceeds_gp": Decimal("0"),
                "total_closed_count": 0,
                "costed_cycles_count": 0,
                "uncosted_cycles_count": 0,
                "missing_proceeds_count": 0,
            },
        )
        day_values["total_closed_count"] += 1
        if revenue is None:
            day_values["missing_proceeds_count"] += 1
        else:
            day_values["daily_net_proceeds_gp"] += revenue
            if costed:
                day_values["daily_costed_net_proceeds_gp"] += revenue
            else:
                day_values["daily_uncosted_net_proceeds_gp"] += revenue
                day_values["uncosted_cycles_count"] += 1

        if cost is None or revenue is None:
            continue
        profit = revenue - cost
        forecast = _decimal(row["predicted_profit_gp"], "ledger predicted profit")
        slot_hours = (
            _decimal(row["slot_hours"], "ledger slot hours")
            if row["slot_hours"] is not None
            else None
        )
        cycle_hours = _analytics_elapsed_hours(row["started_at"], row["closed_at"])
        quantity = int(row["quantity"])
        _analytics_add_cycle(
            totals,
            cost=cost,
            revenue=revenue,
            profit=profit,
            forecast=forecast,
            slot_hours=slot_hours,
            cycle_hours=cycle_hours,
            quantity=quantity,
        )
        if source_group is not None:
            _analytics_add_cycle(
                source_group,
                cost=cost,
                revenue=revenue,
                profit=profit,
                forecast=forecast,
                slot_hours=slot_hours,
                cycle_hours=cycle_hours,
                quantity=quantity,
            )
        if account_group is not None:
            _analytics_add_cycle(
                account_group,
                cost=cost,
                revenue=revenue,
                profit=profit,
                forecast=forecast,
                slot_hours=slot_hours,
                cycle_hours=cycle_hours,
                quantity=quantity,
            )
        _analytics_add_cycle(
            item_group,
            cost=cost,
            revenue=revenue,
            profit=profit,
            forecast=forecast,
            slot_hours=slot_hours,
            cycle_hours=cycle_hours,
            quantity=quantity,
        )
        for group in (totals, source_group, account_group, item_group):
            if group is not None:
                _analytics_add_roi_cycle(group, cost=cost, profit=profit)
        day_values["daily_net_gp"] += profit
        day_values["daily_expected_gp"] += forecast
        day_values["cycles_count"] += 1
        day_values["costed_cycles_count"] += 1

    if period == "all":
        series_dates = (
            [
                start_date + timedelta(days=offset)
                for offset in range((today - start_date).days + 1)
            ]
            if start_date is not None and totals["total_closed_count"] > 0
            else []
        )
    elif start_date is None:
        series_dates = []
    else:
        series_dates = [
            start_date + timedelta(days=offset)
            for offset in range(period_days[period])
        ]

    daily_series: list[dict[str, Any]] = []
    cumulative_net = Decimal("0")
    cumulative_expected = Decimal("0")
    cumulative_net_proceeds = Decimal("0")
    cumulative_costed_net_proceeds = Decimal("0")
    cumulative_uncosted_net_proceeds = Decimal("0")
    for day in series_dates:
        values = daily.get(day.isoformat(), {})
        daily_net = values.get("daily_net_gp", Decimal("0"))
        daily_expected = values.get("daily_expected_gp", Decimal("0"))
        daily_proceeds = values.get("daily_net_proceeds_gp", Decimal("0"))
        daily_costed_proceeds = values.get("daily_costed_net_proceeds_gp", Decimal("0"))
        daily_uncosted_proceeds = values.get("daily_uncosted_net_proceeds_gp", Decimal("0"))
        cumulative_net += daily_net
        cumulative_expected += daily_expected
        cumulative_net_proceeds += daily_proceeds
        cumulative_costed_net_proceeds += daily_costed_proceeds
        cumulative_uncosted_net_proceeds += daily_uncosted_proceeds
        daily_series.append(
            {
                "date": day.isoformat(),
                "daily_net_gp": str(daily_net),
                "cumulative_net_gp": str(cumulative_net),
                "cumulative_expected_gp": str(cumulative_expected),
                "cycles_count": values.get("cycles_count", 0),
                "daily_net_proceeds_gp": str(daily_proceeds),
                "cumulative_net_proceeds_gp": str(cumulative_net_proceeds),
                "daily_costed_net_proceeds_gp": str(daily_costed_proceeds),
                "cumulative_costed_net_proceeds_gp": str(cumulative_costed_net_proceeds),
                "daily_uncosted_net_proceeds_gp": str(daily_uncosted_proceeds),
                "cumulative_uncosted_net_proceeds_gp": str(cumulative_uncosted_net_proceeds),
                "total_closed_count": values.get("total_closed_count", 0),
                "costed_cycles_count": values.get("costed_cycles_count", 0),
                "uncosted_cycles_count": values.get("uncosted_cycles_count", 0),
                "missing_proceeds_count": values.get("missing_proceeds_count", 0),
            }
        )

    by_account: list[dict[str, Any]] = []
    labels = {account["account_id"]: account["label"] for account in accounts}
    for key, group in account_groups.items():
        by_account.append(
            {
                "account_id": key,
                "label": labels.get(key, key),
                **_analytics_group_result(group, include_roi=False),
            }
        )

    top_items: list[dict[str, Any]] = []
    for (item_id, item_name), group in item_groups.items():
        top_items.append(
            {
                "item_id": item_id,
                "item_name": item_name,
                "total_qty": group["total_qty"],
                **_analytics_group_result(group),
            }
        )
    top_items.sort(
        key=lambda item: (
            -Decimal(item["net_profit_gp"]),
            str(item["item_name"]).casefold(),
            item["item_id"] if item["item_id"] is not None else -1,
        )
    )

    operational_counts["forecast_only_count"] = totals["uncosted_cycles_count"]
    return {
        "period": period,
        "account_id": account_id,
        "kpi": {
            "total_net_profit_gp": str(totals["profit"]),
            "total_cost_gp": str(totals["cost"]),
            "total_revenue_gp": str(totals["revenue"]),
            "total_net_proceeds_gp": str(totals["total_net_proceeds"]),
            "costed_net_proceeds_gp": str(totals["costed_net_proceeds"]),
            "uncosted_net_proceeds_gp": str(totals["uncosted_net_proceeds"]),
            "weighted_roi_pct": _analytics_percent(
                totals["roi_profit"], totals["roi_cost"]
            ),
            "roi_eligible_cycles_count": totals["roi_eligible_cycles_count"],
            "zero_cogs_cycles_count": totals["zero_cogs_cycles_count"],
            "avg_gp_per_slot_hour": _analytics_gp_per_slot_hour(totals),
            "slot_hours_eligible_cycles_count": totals["slot_hours_eligible_cycles_count"],
            "slot_hours_missing_cycles_count": totals["slot_hours_missing_cycles_count"],
            "gp_per_slot_hour_sample_complete": (
                totals["cycles_count"] > 0 and totals["slot_hours_missing_cycles_count"] == 0
            ),
            "avg_cycle_hours": (
                str((totals["cycle_hours"] / Decimal(totals["cycles_count"])).quantize(Decimal("0.01")))
                if totals["cycles_count"]
                else None
            ),
            "closed_count": totals["cycles_count"],
            "costed_cycles_count": totals["cycles_count"],
            "uncosted_cycles_count": totals["uncosted_cycles_count"],
            "missing_proceeds_count": totals["missing_proceeds_count"],
            "total_closed_count": totals["total_closed_count"],
            "cost_coverage_by_count_pct": _analytics_percent(
                Decimal(totals["cycles_count"]),
                Decimal(totals["total_closed_count"]),
            ),
            "cost_coverage_by_proceeds_pct": _analytics_percent(
                totals["costed_net_proceeds"],
                totals["total_net_proceeds"],
            ),
            "win_rate_pct": _analytics_percent(
                Decimal(totals["wins"]), Decimal(totals["cycles_count"])
            ),
            "forecast_accuracy_pct": _analytics_percent(
                totals["profit"], totals["forecast"]
            ),
        },
        "operational_counts": operational_counts,
        "daily_series": daily_series,
        "by_source": {
            key: _analytics_group_result(group)
            for key, group in source_groups.items()
        },
        "by_account": by_account,
        "top_items": top_items,
    }


async def initialize_helm_databases() -> None:
    """Create dashboard storage and apply additive ledger migrations before serving."""
    helm_db, journal_db, cache_db, _ = _paths()
    init_helm_storage(helm_db)
    init_inventory(helm_db)
    init_market_cache(cache_db)
    init_helm_ledger(journal_db)
    inventory_seed_recipe_catalog(cache_db, ROOT / "data" / "crafting_recipes.json")
    app.state.inventory_catalog_refresh_task = asyncio.create_task(
        asyncio.to_thread(_refresh_inventory_catalog)
    )
    app.state.inventory_market_refresh_task = asyncio.create_task(
        _inventory_market_refresh_loop()
    )


async def stop_inventory_refresh_tasks() -> None:
    for task_name in (
        "inventory_catalog_refresh_task",
        "inventory_market_refresh_task",
    ):
        task = getattr(app.state, task_name, None)
        if task is None:
            continue
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        setattr(app.state, task_name, None)


def _refresh_inventory_catalog() -> int:
    """Fetch catalog once in the background; dashboard GET handlers stay offline."""
    _, _, cache_db, _ = _paths()
    try:
        with requests.Session() as session:
            metadata = get_json(
                session,
                base_url=DEFAULT_BASE_URL,
                path="/api/Items/metadata",
                request_limiter=SQLiteMarketCache(cache_db),
            )
            return inventory_replace_item_catalog(cache_db, metadata)
    except (MarketApiError, OSError, sqlite3.Error, ValueError):
        return 0


def _compact_gp(value: Decimal) -> str:
    """Format a Decimal GP balance for the compact fleet header."""
    for threshold, suffix in (
        (Decimal("1000000"), "M"),
        (Decimal("1000"), "k"),
    ):
        if value >= threshold:
            scaled = (value / threshold).quantize(Decimal("0.1"))
            return format(scaled, "f").rstrip("0").rstrip(".") + suffix
    return format(value.normalize(), "f") if value else "0"


def _fleet_accounts(
    accounts: list[dict[str, Any]],
    cycles: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Derive occupied and available slots from ACTIVE ledger reservations."""
    reserved_by_account: dict[str, int] = {}
    locked_cost_by_account: dict[str, Decimal] = {}
    _, journal_db, _, _ = _paths()
    try:
        uri = f"file:{Path(journal_db).expanduser().as_posix()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            reservations = connection.execute(
                "SELECT account_id,SUM(reserved_slots) FROM helm_cycles "
                "WHERE status='ACTIVE' GROUP BY account_id"
            ).fetchall()
            active_rows = connection.execute(
                "SELECT account_id,actual_cost_gp,actual_received_net_gp "
                "FROM helm_cycles WHERE status='ACTIVE'"
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="HELM slot ledger is unavailable") from exc
    reserved_by_account.update({str(row[0]): int(row[1] or 0) for row in reservations})
    for cycle in active_rows:
        account_id = str(cycle[0])
        actual_cost = _decimal(cycle[1], "active filled cost") if cycle[1] is not None else Decimal("0")
        actual_received = _decimal(cycle[2], "active received net") if cycle[2] is not None else Decimal("0")
        locked_cost_by_account[account_id] = locked_cost_by_account.get(account_id, Decimal("0")) + max(
            Decimal("0"), actual_cost - actual_received
        )

    result: list[dict[str, Any]] = []
    for account in accounts:
        account_id = str(account["account_id"])
        max_slots = int(account["max_slots"])
        occupied_slots = reserved_by_account.get(account_id, 0)
        available_slots = max(0, max_slots - occupied_slots)
        configured_budget = _decimal(account["budget_gp"], "account budget")
        locked_cost = locked_cost_by_account.get(account_id, Decimal("0"))
        free_budget = max(Decimal("0"), configured_budget - locked_cost)
        result.append(
            {
                **account,
                "occupied_slots": occupied_slots,
                "available_slots": available_slots,
                "free_slots": available_slots,
                "free_budget_gp": str(free_budget),
                "free_budget_label": _compact_gp(free_budget),
            }
        )
    return result, reserved_by_account


def _cycle_payload(cycle: dict[str, Any]) -> dict[str, Any]:
    """Expose purchases, consumed COGS, sold COGS, and remaining inventory."""
    result = dict(cycle)
    filled_quantity = int(result.get("filled_quantity") or 0)
    actual_cost_value = result.get("actual_cost_gp")
    ingredient_cycle = isinstance(result.get("ingredients"), list)
    result["phase"] = str(result.get("phase") or "BUY")
    result["phase_changed_at"] = result.get("phase_changed_at") or result.get("started_at")
    sold_quantity = int(result.get("sold_quantity") or 0)
    result["sold_quantity"] = sold_quantity
    result["buy_unit_price_gp"] = None
    result["sell_unit_price_gp"] = None
    result["break_even_sell_unit_gp"] = None
    result["cogs_total_gp"] = (
        str(_decimal(actual_cost_value, "actual BUY cost"))
        if actual_cost_value is not None
        else ("0" if ingredient_cycle else None)
    )
    sell_units_per_cycle = max(1, int(result.get("sell_units_per_cycle") or 1))
    available_output = filled_quantity * sell_units_per_cycle
    result["available_output_qty"] = available_output
    result["expected_output_qty"] = available_output
    actual_received_value = result.get("actual_received_net_gp")
    if actual_received_value is not None and sold_quantity > 0:
        actual_received = _decimal(actual_received_value, "actual received net")
        result["sell_unit_price_gp"] = str(actual_received / Decimal(sold_quantity))

    purchases_total: Decimal | None = None
    if ingredient_cycle and result.get("cost_source") == "CRAFTING_BUY_TRANCHES":
        tranche_rows = result.get("buy_tranches") or []
        purchases_total = sum(
            (
                _decimal(
                    tranche["total_cost_gp"],
                    "actual component BUY tranche cost",
                )
                for tranche in tranche_rows
            ),
            Decimal("0"),
        )
    else:
        purchases_total = (
            _decimal(actual_cost_value, "actual BUY cost")
            if actual_cost_value is not None
            else None
        )
    if purchases_total is not None and purchases_total < 0:
        raise ValueError("actual BUY cost cannot be negative.")
    cogs_consumed: Decimal | None = purchases_total
    component_inventory = Decimal("0")
    if ingredient_cycle:
        planned_crafts = int(result.get("quantity") or 0)
        if planned_crafts < 1 or filled_quantity < 0 or filled_quantity > planned_crafts:
            raise ValueError("Crafting cycle has invalid planned or produced craft quantity.")
        cogs_consumed = Decimal("0")
        for ingredient in result.get("ingredients") or []:
            required_qty = int(ingredient["required_qty"])
            bought_qty = int(ingredient.get("bought_qty") or 0)
            bought_cost = _decimal(
                ingredient.get("realized_buy_cost_gp", "0"),
                "ingredient realized BUY cost",
            )
            if bought_cost < 0:
                raise ValueError("ingredient realized BUY cost cannot be negative.")
            consumed_qty = (
                Decimal(required_qty) * Decimal(filled_quantity) / Decimal(planned_crafts)
            )
            if consumed_qty == 0:
                continue
            if bought_qty <= 0 or consumed_qty > Decimal(bought_qty):
                raise ValueError("Recorded ingredient BUY quantities do not cover produced Crafting output.")
            cogs_consumed += bought_cost * consumed_qty / Decimal(bought_qty)
        if purchases_total is None:
            purchases_total = Decimal("0")
        component_inventory = purchases_total - cogs_consumed

    if not ingredient_cycle and purchases_total is None:
        cogs_consumed = None
    stored_cogs_sold = result.get("cogs_gp")
    if stored_cogs_sold is not None:
        cogs_sold = _decimal(stored_cogs_sold, "sold COGS")
        if cogs_sold < 0:
            raise ValueError("sold COGS cannot be negative.")
    elif cogs_consumed is not None and available_output > 0:
        bounded_sold = min(max(sold_quantity, 0), available_output)
        cogs_sold = cogs_consumed * Decimal(bounded_sold) / Decimal(available_output)
    elif cogs_consumed is not None:
        cogs_sold = Decimal("0")
    else:
        cogs_sold = None

    finished_goods_inventory = (
        cogs_consumed - cogs_sold
        if ingredient_cycle and cogs_consumed is not None and cogs_sold is not None
        else Decimal("0")
    )
    inventory_left = (
        purchases_total - cogs_sold
        if purchases_total is not None and cogs_sold is not None
        else None
    )
    result["purchases_total_gp"] = str(purchases_total) if purchases_total is not None else None
    result["cogs_consumed_gp"] = str(cogs_consumed) if cogs_consumed is not None else None
    result["cogs_sold_gp"] = str(cogs_sold) if cogs_sold is not None else None
    result["component_inventory_gp"] = str(component_inventory) if ingredient_cycle else None
    result["finished_goods_inventory_gp"] = (
        str(finished_goods_inventory) if ingredient_cycle else None
    )
    result["inventory_left_gp"] = str(inventory_left) if inventory_left is not None else None

    if purchases_total is None:
        return result
    actual_cost = purchases_total
    if not ingredient_cycle and filled_quantity > 0:
        result["buy_unit_price_gp"] = str(actual_cost / Decimal(filled_quantity))
    denominator = int(result["expected_output_qty"])
    tax = _decimal(result.get("sell_tax_percentage", "0"), "sell tax percentage") / Decimal("100")
    break_even_cost = cogs_consumed if ingredient_cycle else actual_cost
    if denominator > 0 and tax < Decimal("1") and break_even_cost is not None:
        break_even = break_even_cost / (Decimal(denominator) * (Decimal("1") - tax))
        result["break_even_sell_unit_gp"] = str(break_even)
    return result


def _latest_scan_at(scan_runs: list[dict[str, Any]]) -> str | None:
    timestamps: list[tuple[datetime, str]] = []
    for run in scan_runs:
        raw = run.get("captured_at")
        if not isinstance(raw, str):
            continue
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            continue
        timestamps.append((parsed.astimezone(UTC), raw))
    return max(timestamps, key=lambda item: item[0])[1] if timestamps else None


def _opportunities_with_sizing(
    fleet_accounts: list[dict[str, Any]] | None = None,
    reserved_by_account: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    helm_db, journal_db, _, _ = _paths()
    if fleet_accounts is None or reserved_by_account is None:
        fleet_accounts, reserved_by_account = _fleet_accounts(
            list_accounts(helm_db),
            list_helm_cycles(journal_db, limit=200),
        )
    opportunities = latest_opportunities(helm_db)
    sized: list[dict[str, Any]] = []
    for row in opportunities:
        row_sizing = {
            account["account_id"]: calculate_c_lite(
                row,
                {**account, "budget_gp": account["free_budget_gp"]},
                occupied_slots=reserved_by_account.get(account["account_id"], 0),
            )
            for account in fleet_accounts
        }
        sized.append({**row, "sizing": row_sizing})
    return sized


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    page = ROOT / "tools" / "helm.html"
    if not page.is_file():
        raise HTTPException(status_code=503, detail="HELM interface is not installed")
    return HTMLResponse(page.read_text(encoding="utf-8"))


@app.get("/api/dashboard")
async def dashboard() -> dict[str, Any]:
    helm_db, journal_db, cache_db, history_db = _paths()
    cycles = list_helm_cycles(journal_db, limit=200)
    fleet_accounts, reserved_by_account = _fleet_accounts(
        list_accounts(helm_db),
        cycles,
    )
    scan_runs = recent_scan_runs(helm_db, limit=10)
    return _safe_json(
        {
            "accounts": fleet_accounts,
            "opportunities": _opportunities_with_sizing(
                fleet_accounts,
                reserved_by_account,
            ),
            "cycles": [_cycle_payload(cycle) for cycle in cycles[:50]],
            "scan_runs": scan_runs,
            "last_scan_at": _latest_scan_at(scan_runs),
            "cache": cache_telemetry(cache_db),
            "market_history": market_history_status(history_db),
            "services": systemd_unit_status(),
            "refresh": _refresh_status_payload(),
            "process_rss_mb": process_rss_mb(),
            "process_rss_target_mb": 60,
        }
    )



def _inventory_payload(*, profile: str = "BALANCED") -> dict[str, Any]:
    helm_db, journal_db, cache_db, _ = _paths()
    tax_info = cached_tax(cache_db)
    try:
        with sqlite3.connect(f"file:{Path(helm_db).expanduser().as_posix()}?mode=ro", uri=True) as connection:
            connection.row_factory = sqlite3.Row
            items = connection.execute(
                "SELECT * FROM player_inventory ORDER BY item_name COLLATE NOCASE"
            ).fetchall()
            sales = connection.execute(
                "SELECT net_total_gp FROM player_inventory_sales WHERE undone_at IS NULL"
            ).fetchall()
        cache_uri = f"file:{Path(cache_db).expanduser().as_posix()}?mode=ro"
        with sqlite3.connect(cache_uri, uri=True) as connection:
            connection.row_factory = sqlite3.Row
            catalog = connection.execute(
                "SELECT item_id,item_name,tradeable,discontinued FROM helm_item_catalog ORDER BY item_name COLLATE NOCASE"
            ).fetchall()
            books = {
                int(row["item_id"]): {
                    "bids_json": str(row["bids_json"]),
                    "asks_json": str(row["asks_json"]),
                    "captured_at": str(row["captured_at"]),
                }
                for row in connection.execute(
                    "SELECT item_id,bids_json,asks_json,captured_at FROM helm_inventory_books"
                )
            }
        refresh_states = load_inventory_refresh_states(cache_db)
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Inventory or market cache database is unavailable") from exc
    rows: list[dict[str, Any]] = []
    quick_total = Decimal("0")
    quick_complete = True
    patient_total = Decimal("0")
    patient_complete = True
    stock_total = 0
    covered_total = 0
    unknown_items = 0
    leader: dict[str, Any] | None = None
    catalog_by_id = {int(item["item_id"]): item for item in catalog}
    for row in items:
        cached_book = books.get(int(row["item_id"]))
        book_data_valid = True
        try:
            raw_bids = json.loads(cached_book["bids_json"]) if cached_book else []
            raw_asks = json.loads(cached_book["asks_json"]) if cached_book else []
            bids = _cached_market_decimal_levels(raw_bids, "bid")
            asks = _cached_market_decimal_levels(raw_asks, "ask")
        except (TypeError, ValueError, json.JSONDecodeError):
            bids = []
            asks = []
            book_data_valid = False
        book_captured_at = cached_book["captured_at"] if cached_book else None
        book_refresh_state = refresh_states.get((int(row["item_id"]), "book"), {})
        history_refresh_state = refresh_states.get((int(row["item_id"]), "history"), {})
        book_age_seconds: int | None = None
        book_status = "missing"
        if book_captured_at:
            try:
                captured = datetime.fromisoformat(book_captured_at.replace("Z", "+00:00"))
                if captured.tzinfo is None:
                    captured = captured.replace(tzinfo=UTC)
                age = (datetime.now(UTC) - captured.astimezone(UTC)).total_seconds()
                book_age_seconds = max(0, int(age))
                book_status = (
                    "invalid" if age < -5
                    else "stale" if age >= INVENTORY_BOOK_TTL_SECONDS
                    else "fresh"
                )
            except (TypeError, ValueError):
                book_status = "invalid"
        if not book_data_valid:
            book_status = "invalid"
        if book_refresh_state.get("error_type") and book_status == "fresh":
            book_status = "stale"
        history = inventory_load_trade_history(cache_db, int(row["item_id"]))
        catalog_row = catalog_by_id.get(int(row["item_id"]))
        catalog_known = catalog_row is not None and catalog_row["tradeable"] is not None
        tradeable = catalog_row is not None and catalog_row["tradeable"] == 1
        discontinued = catalog_row is not None and catalog_row["discontinued"] == 1
        tax_status = "OK" if tax_info["source"] == "api_cache" else (
            "STALE" if tax_info["source"] == "stale_cache" else "MISSING"
        )
        advice = inventory_liquidation_advice(
            quantity=int(row["quantity"]), bids=bids,
            asks=asks if book_status == "fresh" else [], history=history,
            tax=tax_info["rate"], profile=profile, book_status=book_status,
            tax_status=tax_status, tradeable=tradeable and not discontinued,
        )
        quick_value = advice["quick_liquidation_covered_net_gp"]
        patient_value = advice["estimated_patient_net_gp"]
        stock_total += int(row["quantity"])
        if advice["covered_quantity"] is None:
            unknown_items += 1
            quick_complete = False
        else:
            covered_total += int(advice["covered_quantity"])
            if int(advice["uncovered_quantity"] or 0) > 0:
                quick_complete = False
        if quick_value is None:
            quick_complete = False
        else:
            quick_total += quick_value
        if patient_value is None:
            patient_complete = False
        else:
            patient_total += patient_value
        legacy_signal = {
            "SELL_NOW": "SELL_NOW", "REDUCE": "LIMIT_SELL",
            "LIST": "LIMIT_SELL", "HOLD": "HOLD",
        }.get(advice["recommendation"], "HOLD")
        item = {"item_id": row["item_id"], "item_name": row["item_name"],
                "quantity": row["quantity"], "tradeable": tradeable and not discontinued,
                "catalog_known": catalog_known,
                "profile": advice["profile"], "data_status": advice["data_status"],
                "tax_source": tax_info["source"],
                "tax_source_reason": tax_info.get("fallback_reason"),
                "tax_fetched_at": tax_info["fetched_at"],
                "history_status": advice["history_status"],
                "liquidity_status": advice["liquidity_status"],
                "recommendation": advice["recommendation"],
                "recommended_action": advice["recommended_action"],
                "recommended_quantity": advice["recommended_quantity"],
                "decision_quality": advice["decision_quality"],
                "reason_codes": advice["reason_codes"],
                "trend_status": advice["trend_status"],
                "trend_change_pct": str(advice["trend_change_pct"]) if advice["trend_change_pct"] is not None else None,
                "history_coverage_days": str(advice["history_coverage_days"]),
                "recent_bucket_mean_gross_gp": str(advice["recent_bucket_mean_gross_gp"]) if advice["recent_bucket_mean_gross_gp"] is not None else None,
                "prior_bucket_mean_gross_gp": str(advice["prior_bucket_mean_gross_gp"]) if advice["prior_bucket_mean_gross_gp"] is not None else None,
                "bid_unit_net_gp": str(advice["bid_unit_net_gp"]) if advice["bid_unit_net_gp"] is not None else None,
                "listing_quote_gross_gp": str(advice["listing_quote_gross_gp"]) if advice["listing_quote_gross_gp"] is not None else None,
                "listing_quote_net_gp": str(advice["listing_quote_net_gp"]) if advice["listing_quote_net_gp"] is not None else None,
                "coverage_ratio": str(advice["coverage_ratio"]),
                "signal_state": legacy_signal, "data_quality": advice["data_status"],
                "samples": advice["history_sample_count"], "window_days": 1,
                "q_max": advice["covered_quantity"] or 0,
                "q_sellable": advice["covered_quantity"],
                "covered_quantity": advice["covered_quantity"],
                "uncovered_quantity": advice["uncovered_quantity"],
                "quick_liquidation_covered_net_gp": str(quick_value) if quick_value is not None else None,
                "net_now_gp": str(quick_value) if quick_value is not None else None,
                "historical_bucket_mean_gross_gp": str(advice["historical_bucket_mean_gross_gp"]) if advice["historical_bucket_mean_gross_gp"] is not None else None,
                "historical_bucket_mean_net_gp": str(advice["historical_bucket_mean_net_gp"]) if advice["historical_bucket_mean_net_gp"] is not None else None,
                "estimated_patient_net_gp": str(patient_value) if patient_value is not None else None,
                "trade_volume_1d": str(advice["trade_volume_1d"]) if advice["trade_volume_1d"] is not None else None,
                "stock_to_daily_volume": str(advice["stock_to_daily_volume"]) if advice["stock_to_daily_volume"] is not None else None,
                "observed_competitive_ask_gp": str(advice["observed_competitive_ask_gp"]) if advice["observed_competitive_ask_gp"] is not None else None,
                "history_fetched_at": advice["history_fetched_at"],
                "limitations": advice["limitations"],
                "bids": bids, "book_status": book_status,
                "book_captured_at": book_captured_at,
                "book_age_seconds": book_age_seconds,
                "refresh_status": {
                    "book": {
                        "status": book_refresh_state.get("status", "IDLE"),
                        "consecutive_failures": book_refresh_state.get("consecutive_failures", 0),
                        "last_attempt_at": book_refresh_state.get("last_attempt_at"),
                        "next_retry_at": book_refresh_state.get("next_retry_at"),
                        "error_type": book_refresh_state.get("error_type"),
                    },
                    "history": {
                        "status": history_refresh_state.get("status", "IDLE"),
                        "consecutive_failures": history_refresh_state.get("consecutive_failures", 0),
                        "last_attempt_at": history_refresh_state.get("last_attempt_at"),
                        "next_retry_at": history_refresh_state.get("next_retry_at"),
                        "error_type": history_refresh_state.get("error_type"),
                    },
                },
                "last_alert_at": row["last_alert_at"]}
        rows.append(item)
        if leader is None or (quick_value is not None and quick_value > Decimal(leader["net_now_gp"] or "-1")):
            leader = item
    realized = sum((inventory_decimal(row["net_total_gp"], "sale total") for row in sales), Decimal("0"))
    try:
        connection = sqlite3.connect(f"file:{Path(journal_db).expanduser().as_posix()}?mode=ro", uri=True, timeout=5.0)
        try:
            reserved = connection.execute("SELECT account_id,SUM(reserved_slots) FROM helm_cycles WHERE status='ACTIVE' GROUP BY account_id").fetchall()
        finally:
            connection.close()
        reserved_map = {str(row[0]): int(row[1] or 0) for row in reserved}
        accounts_uri = f"file:{Path(helm_db).expanduser().as_posix()}?mode=ro"
        accounts_connection = sqlite3.connect(accounts_uri, uri=True, timeout=5.0)
        try:
            account_rows = accounts_connection.execute(
                "SELECT account_id,label,max_slots FROM helm_accounts ORDER BY "
                "CASE account_id WHEN 'main' THEN 0 WHEN 'alt1' THEN 1 WHEN 'alt2' THEN 2 ELSE 3 END,account_id"
            ).fetchall()
        finally:
            accounts_connection.close()
        slots = {"slots_unavailable": False, "accounts": [
            {"account_id": str(account[0]), "label": str(account[1]),
             "used": reserved_map.get(str(account[0]), 0), "max": int(account[2]),
             "free": max(0, int(account[2]) - reserved_map.get(str(account[0]), 0))}
            for account in account_rows]}
    except (sqlite3.Error, OSError):
        slots = {"slots_unavailable": True, "accounts": []}
    catalog_rows = [dict(row) for row in catalog]
    for entry in catalog_rows:
        entry["catalog_known"] = entry["tradeable"] is not None
    return _safe_json({"items": rows, "catalog": catalog_rows,
                       "profile": profile.upper(),
                       "tax_rate": str(tax_info["rate"]), "tax_source": tax_info["source"],
                       "tax_source_reason": tax_info.get("fallback_reason"),
                       "tax_fetched_at": tax_info["fetched_at"],
                       "net_now_gp": str(quick_total) if quick_complete else None,
                       "quick_liquidation_covered_net_gp": str(quick_total),
                       "quick_liquidation_complete": quick_complete,
                       "stock_quantity": stock_total, "covered_quantity": covered_total,
                       "unpriced_items": unknown_items,
                       "estimated_patient_net_gp": str(patient_total) if patient_complete else None,
                       "net_sales_receipts_gp": str(realized),
                       "realized_gp": str(realized),
                       "leader": leader, "slots": slots,
                       "book_ttl_seconds": INVENTORY_BOOK_TTL_SECONDS,
                       "refresh_telemetry": dict(INVENTORY_REFRESH_LAST_METRICS)})


@app.get("/api/inventory")
async def inventory(profile: str = "BALANCED") -> dict[str, Any]:
    if profile.upper() not in {"FAST CASH", "BALANCED", "PATIENT"}:
        raise HTTPException(status_code=422, detail="profile must be FAST CASH, BALANCED or PATIENT")
    return _inventory_payload(profile=profile)


@app.post("/api/inventory/upsert")
async def inventory_upsert(payload: InventoryUpsert) -> dict[str, Any]:
    helm_db, _, _, _ = _paths()
    try:
        upsert_inventory(helm_db, payload.item_id, payload.item_name.strip(), payload.quantity)
    except (sqlite3.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "item_id": payload.item_id}


@app.post("/api/inventory/sell")
async def inventory_sell(payload: InventorySale) -> dict[str, Any]:
    helm_db, _, cache_db, _ = _paths()
    try:
        sale_id = sell_inventory(helm_db, payload.item_id, payload.quantity_sold,
                                 payload.net_total_gp, cached_tax(cache_db)["rate"])
    except (sqlite3.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "sale_id": sale_id}


@app.post("/api/inventory/undo-sale")
async def inventory_undo(payload: InventoryUndoSale) -> dict[str, Any]:
    helm_db, _, _, _ = _paths()
    try:
        undone = undo_sale(helm_db, payload.sale_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Inventory database is unavailable") from exc
    return {"ok": True, "sale_id": payload.sale_id, "undone": undone}


@app.get("/api/analytics")
async def analytics(period: str = "30d", account_id: str = "all") -> dict[str, Any]:
    """Return Decimal-based realized-cycle analytics from the read-only ledger."""
    if period not in {"7d", "30d", "90d", "all"}:
        raise HTTPException(status_code=422, detail="period must be 7d, 30d, 90d or all")
    helm_db, journal_db, _, _ = _paths()
    accounts_list = _canonical_analytics_accounts(list_accounts(helm_db))
    normalized_account_id = (
        "all"
        if account_id.casefold() == "all"
        else _normalize_analytics_account_id(account_id)
    )
    if normalized_account_id is None:
        raise HTTPException(status_code=422, detail="Unknown account_id")
    query = (
        "SELECT account_id,scanner,item_id,item_name,quantity,predicted_cost_gp,"
        "predicted_profit_gp,started_at,status,closed_at,actual_received_net_gp,"
        "actual_cost_gp,cogs_gp,realized_profit_gp,slot_hours FROM helm_cycles"
    )
    try:
        database_uri = f"file:{Path(journal_db).expanduser().as_posix()}?mode=ro"
        connection = sqlite3.connect(database_uri, uri=True, timeout=5.0)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute(query).fetchall()
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="HELM cycle ledger is unavailable") from exc
    return _build_analytics(
        rows=rows,
        accounts=accounts_list,
        period=period,
        account_id=normalized_account_id,
    )


@app.get("/api/accounts")
async def accounts() -> dict[str, Any]:
    helm_db, journal_db, _, _ = _paths()
    fleet_accounts, _ = _fleet_accounts(
        list_accounts(helm_db),
        list_helm_cycles(journal_db, limit=200),
    )
    return {"accounts": _safe_json(fleet_accounts)}


@app.put("/api/accounts/{account_id}")
async def set_account(account_id: str, payload: AccountUpdate) -> dict[str, Any]:
    helm_db, journal_db, _, _ = _paths()
    existing = next(
        (row for row in list_accounts(helm_db) if row["account_id"] == account_id),
        None,
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    slot_limit = payload.max_slots if payload.max_slots is not None else existing["max_slots"]
    try:
        update_account(
            account_id,
            budget_gp=payload.budget_gp,
            max_slots=slot_limit,
            db_path=helm_db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fleet_accounts, _ = _fleet_accounts(
        list_accounts(helm_db),
        list_helm_cycles(journal_db, limit=200),
    )
    updated = next((row for row in fleet_accounts if row["account_id"] == account_id), None)
    if updated is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    return _safe_json(updated)


@app.post("/api/opportunities/quote")
async def opportunity_quote(payload: OpportunityQuote) -> dict[str, Any]:
    helm_db, journal_db, _, _ = _paths()
    opportunity = next(
        (
            row
            for row in latest_opportunities(helm_db)
            if row["opportunity_id"] == payload.opportunity_id
        ),
        None,
    )
    if opportunity is None:
        raise HTTPException(status_code=404, detail="Opportunity is no longer in the latest scan")
    fleet_accounts, reserved_by_account = _fleet_accounts(
        list_accounts(helm_db),
        list_helm_cycles(journal_db, limit=200),
    )
    account = next(
        (row for row in fleet_accounts if row["account_id"] == payload.account_id),
        None,
    )
    if account is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    sizing = calculate_c_lite(
        opportunity,
        {**account, "budget_gp": account["free_budget_gp"]},
        occupied_slots=reserved_by_account.get(payload.account_id, 0),
    )
    if int(sizing["free_slots"]) < 1:
        raise HTTPException(status_code=422, detail="Brak wolnych slotów konta.")
    if int(sizing["max_qty"]) < 1:
        raise HTTPException(status_code=422, detail="Brak budżetu lub widocznej głębokości dla tej okazji.")
    if payload.quantity > int(sizing["max_qty"]):
        raise HTTPException(status_code=422, detail="Ilość przekracza aktualny limit C-lite wybranego konta.")

    total_cost: Decimal
    net_revenue: Decimal
    total_profit: Decimal
    output_units: int
    buy_unit_cost: Decimal | None = None
    sell_unit_price: Decimal | None = None
    quantity_kind: str
    shopping_list: list[dict[str, Any]] | None = None
    if opportunity.get("scanner") == "crafting":
        crafting_quote = _crafting_quote(opportunity, payload.quantity)
        if crafting_quote is None:
            raise HTTPException(status_code=422, detail="Głębokość Craftingu nie pokrywa wybranej ilości.")
        try:
            shopping_list = _crafting_shopping_list(opportunity, payload.quantity)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Nie można rozwiązać listy zakupów Craftingu.") from exc
        total_cost, total_profit = crafting_quote
        output_units = payload.quantity * int(opportunity.get("output_qty_each", 1))
        buy_unit_cost = total_cost / Decimal(output_units)
        sell_unit_price = _predicted_sell_unit_price(opportunity, payload.quantity)
        quantity_kind = "crafts"
        net_revenue = total_cost + total_profit
    else:
        bids = opportunity.get("visible_bid_levels")
        asks = opportunity.get("visible_ask_levels")
        if not isinstance(bids, list) or not isinstance(asks, list):
            raise HTTPException(status_code=422, detail="Głębokość księgi jest niedostępna.")
        tax_percentage = _decimal(
            opportunity.get("sell_tax_percentage", opportunity.get("tax_percentage", "0")),
            "sell tax percentage",
        )
        flipper_quote = _flipper_quote(bids, asks, payload.quantity, tax_percentage)
        if flipper_quote is None:
            raise HTTPException(status_code=422, detail="Widoczna głębokość nie pokrywa wybranej ilości.")
        total_cost, net_revenue, total_profit = flipper_quote
        buy_total = _book_value(bids, payload.quantity, reverse_price=True)
        sell_total = _book_value(asks, payload.quantity, reverse_price=False)
        buy_unit_cost = buy_total / Decimal(payload.quantity) if buy_total is not None else None
        sell_unit_price = sell_total / Decimal(payload.quantity) if sell_total is not None else None
        quantity_kind = "units"
        output_units = payload.quantity

    response = {
        "opportunity_id": payload.opportunity_id,
        "account_id": payload.account_id,
        "quantity": payload.quantity,
        "quantity_kind": quantity_kind,
        "output_quantity": output_units,
        "required_capital_gp": str(total_cost),
        "total_input_cost_gp": str(total_cost),
        "net_revenue_gp": str(net_revenue),
        "net_profit_gp": str(total_profit),
        "buy_unit_cost_gp": str(buy_unit_cost) if buy_unit_cost is not None else None,
        "sell_unit_price_gp": str(sell_unit_price) if sell_unit_price is not None else None,
        "max_qty": int(sizing["max_qty"]),
    }
    if shopping_list is not None:
        response["shopping_list"] = shopping_list
    return _safe_json(response)


@app.get("/api/cycles")
async def cycles() -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    return {
        "cycles": _safe_json(
            [_cycle_payload(cycle) for cycle in list_helm_cycles(journal_db, limit=200)]
        )
    }


@app.post("/api/cycles")
async def create_cycle(payload: CycleCreate) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    helm_db, _, _, _ = _paths()
    opportunities = {
        row["opportunity_id"]: row for row in latest_opportunities(helm_db)
    }
    opportunity = opportunities.get(payload.opportunity_id)
    if opportunity is None:
        raise HTTPException(status_code=404, detail="Opportunity is no longer in the latest scan")
    fleet_accounts, reserved_by_account = _fleet_accounts(
        list_accounts(helm_db),
        list_helm_cycles(journal_db, limit=200),
    )
    accounts_list = {row["account_id"]: row for row in fleet_accounts}
    account = accounts_list.get(payload.account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    occupied = reserved_by_account.get(payload.account_id, 0)
    sized = calculate_c_lite(
        opportunity,
        {**account, "budget_gp": account["free_budget_gp"]},
        occupied_slots=occupied,
    )
    if int(sized["max_qty"]) < 1:
        raise HTTPException(status_code=422, detail="No budget, free slot or visible depth for this opportunity")
    if payload.quantity > sized["max_qty"]:
        raise HTTPException(status_code=422, detail="Quantity exceeds current C-lite sizing")
    if payload.reserved_slots > sized["free_slots"]:
        raise HTTPException(status_code=422, detail="Not enough free offer slots")
    quantity = payload.quantity
    shopping_list: list[dict[str, Any]] | None = None
    if opportunity.get("scanner") == "crafting":
        quote = _crafting_quote(opportunity, quantity)
        if quote is None:
            raise HTTPException(status_code=422, detail="Crafting depth no longer covers this quantity")
        try:
            shopping_list = _crafting_shopping_list(opportunity, quantity)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Crafting shopping list is unavailable") from exc
        total_cost, total_profit = quote
    else:
        asks = opportunity.get("visible_ask_levels")
        bids = opportunity.get("visible_bid_levels")
        if not isinstance(asks, list) or not isinstance(bids, list):
            raise HTTPException(status_code=422, detail="Order-book depth is unavailable")
        tax_pct = _decimal(opportunity["sell_tax_percentage"], "sell tax")
        flipper_quote = _flipper_quote(bids, asks, quantity, tax_pct)
        if flipper_quote is None:
            raise HTTPException(status_code=422, detail="Visible book depth does not cover this quantity")
        total_cost, _net_revenue, total_profit = flipper_quote
    if total_profit <= 0:
        raise HTTPException(status_code=422, detail="Selected quantity is not profitable after tax")
    tax = _decimal(
        opportunity.get("sell_tax_percentage", opportunity.get("tax_percentage", "0")),
        "sell tax percentage",
    )
    item_id_value = opportunity.get("item_id")
    item_id = item_id_value if isinstance(item_id_value, int) else None
    cycle_id = uuid4().hex
    try:
        result = create_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            account_id=payload.account_id,
            opportunity_id=payload.opportunity_id,
            scanner=str(opportunity.get("scanner", "flipper")),
            item_id=item_id,
            item_name=str(opportunity.get("name", "Crafting opportunity")),
            quantity=quantity,
            predicted_cost_gp=total_cost,
            predicted_profit_gp=total_profit,
            sell_tax_percentage=tax,
            reserved_slots=payload.reserved_slots,
            predicted_sell_price_gp=_predicted_sell_unit_price(opportunity, quantity),
            sell_units_per_cycle=(
                int(_decimal(opportunity.get("output_qty_each", 1), "crafting output quantity"))
                if opportunity.get("scanner") == "crafting"
                else 1
            ),
            ingredients=shopping_list,
        )
    except (ValueError, sqlite3.Error) as exc:
        raise HTTPException(status_code=422, detail="Could not create the cycle") from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/partial-fill")
async def partial_fill(cycle_id: str, payload: PartialFill) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = add_helm_cycle_partial_fill(
            db_path=journal_db,
            cycle_id=cycle_id,
            quantity=payload.quantity,
            total_cost_gp=payload.total_cost_gp,
            ingredient_item_id=payload.ingredient_item_id,
            occurred_at=payload.occurred_at,
            idempotency_key=payload.idempotency_key,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/manual-buy")
async def manual_buy(cycle_id: str, payload: ManualBuy) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = add_helm_flipper_manual_buy(
            db_path=journal_db,
            cycle_id=cycle_id,
            quantity=payload.quantity,
            total_cost_gp=payload.total_cost_gp,
            occurred_at=payload.occurred_at,
            reason=payload.reason,
            idempotency_key=payload.idempotency_key,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/reconcile-buy")
async def reconcile_buy(cycle_id: str, payload: ReconcileBuy) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = reconcile_helm_cycle_buy(
            db_path=journal_db,
            cycle_id=cycle_id,
            quantity=payload.quantity,
            total_cost_gp=payload.total_cost_gp,
            ingredient_item_id=payload.ingredient_item_id,
            occurred_at=payload.occurred_at,
            reason=payload.reason,
            evidence=payload.evidence,
            idempotency_key=payload.idempotency_key,
            complete=payload.complete,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/skip")
async def skip_cycle(cycle_id: str) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = skip_helm_cycle(db_path=journal_db, cycle_id=cycle_id)
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if str(exc).startswith("Unknown HELM cycle:") else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/reopen")
async def reopen_cycle(cycle_id: str) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = reopen_helm_cycle(db_path=journal_db, cycle_id=cycle_id)
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if str(exc).startswith("Unknown HELM cycle:") else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/partial-sell")
async def partial_sell(cycle_id: str, payload: PartialSell) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = add_helm_cycle_partial_sell(
            db_path=journal_db,
            cycle_id=cycle_id,
            quantity=payload.quantity,
            total_revenue_gp=payload.total_revenue_gp,
            idempotency_key=payload.idempotency_key,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if str(exc).startswith("Unknown HELM cycle:") else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/record-sale")
async def record_cycle_sale(cycle_id: str, payload: CycleSale) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = record_helm_cycle_sale(
            db_path=journal_db,
            cycle_id=cycle_id,
            quantity=payload.quantity,
            total_revenue_gp=payload.total_revenue_gp,
            idempotency_key=payload.idempotency_key,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if str(exc).startswith("Unknown HELM cycle:") else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/sell")
async def advance_cycle_to_sell(cycle_id: str, payload: CycleSell) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = advance_helm_cycle_to_sell(
            db_path=journal_db,
            cycle_id=cycle_id,
            sell_price_gp=payload.sell_price_gp,
            quantity=payload.quantity,
            allow_partial=payload.allow_partial,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/close")
async def close_cycle(cycle_id: str, payload: CycleClose) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = close_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            actual_received_net_gp=payload.actual_received_net_gp,
            actual_cost_gp=payload.actual_cost_gp,
            status=payload.status,
            sold_quantity=payload.sold_quantity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/edit-closed")
async def edit_closed_cycle(cycle_id: str, payload: CycleClosedEdit) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = edit_closed_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            changes=payload.model_dump(exclude_unset=True),
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/adjust-cost")
async def adjust_cycle_cost(
    cycle_id: str,
    payload: CycleCostAdjustment,
) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = adjust_closed_helm_cycle_cost(
            db_path=journal_db,
            cycle_id=cycle_id,
            expected_actual_cost_gp=payload.expected_actual_cost_gp,
            new_actual_cost_gp=payload.new_actual_cost_gp,
            reason=payload.reason,
            idempotency_key=payload.idempotency_key,
            source=payload.source,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 404 if str(exc).startswith("Unknown HELM cycle:") else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


@app.post("/api/cycles/{cycle_id}/edit-buy-plan")
async def edit_buy_plan(cycle_id: str, payload: CycleBuyPlanEdit) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = edit_active_helm_cycle_buy_plan(
            db_path=journal_db,
            cycle_id=cycle_id,
            expected_quantity=payload.expected_quantity,
            quantity=payload.quantity,
        )
    except CycleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(_cycle_payload(result))


def _market_decimal_levels(payload: object, field: str) -> list[dict[str, str]]:
    if not isinstance(payload, list):
        raise ValueError("Order-book side must be a list")
    result: list[dict[str, str]] = []
    for level in payload:
        if not isinstance(level, dict):
            raise ValueError("Order-book level must be an object")
        price = inventory_decimal(level.get("key"), "market price")
        quantity = inventory_decimal(level.get("value"), "market quantity")
        if price < 0 or quantity < 0 or quantity != quantity.to_integral_value():
            raise ValueError("Order-book level contains an invalid price or quantity")
        result.append({"price": str(price), "quantity": str(int(quantity))})
    return sorted(result, key=lambda row: inventory_decimal(row["price"], field), reverse=field == "bid")


def _cached_market_decimal_levels(
    payload: object, field: str
) -> list[dict[str, str]]:
    """Validate a normalized order-book side loaded from the persistent cache."""
    if not isinstance(payload, list):
        raise ValueError("Cached order-book side must be a list")
    result: list[dict[str, str]] = []
    for level in payload:
        if not isinstance(level, dict):
            raise ValueError("Cached order-book level must be an object")
        price = inventory_decimal(level.get("price"), "cached market price")
        quantity = inventory_decimal(level.get("quantity"), "cached market quantity")
        if price < 0 or quantity < 0 or quantity != quantity.to_integral_value():
            raise ValueError("Cached order-book level contains an invalid price or quantity")
        result.append({"price": str(price), "quantity": str(int(quantity))})
    return sorted(
        result,
        key=lambda row: inventory_decimal(row["price"], field),
        reverse=field == "bid",
    )


def _inventory_book_is_stale(
    captured_at: str | None,
    *,
    now: datetime,
    force: bool = False,
) -> bool:
    if force or not captured_at:
        return True
    try:
        captured = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        if captured.tzinfo is None:
            captured = captured.replace(tzinfo=UTC)
        age = (now - captured.astimezone(UTC)).total_seconds()
    except (TypeError, ValueError):
        return True
    return age < -5 or age >= INVENTORY_BOOK_TTL_SECONDS


def _inventory_history_is_stale(
    fetched_at: str | None,
    *,
    now: datetime,
    force: bool = False,
) -> bool:
    if force or not fetched_at:
        return True
    try:
        fetched = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        if fetched.tzinfo is None:
            return True
        age = (now - fetched.astimezone(UTC)).total_seconds()
    except (TypeError, ValueError):
        return True
    return age < -5 or age >= TRADE_HISTORY_TTL_SECONDS


def _inventory_tax_allows_alert(tax_info: dict[str, Any]) -> bool:
    """Require a timestamped API tax value before emitting inventory alerts."""
    return tax_info.get("source") == "api_cache" and bool(tax_info.get("fetched_at"))


def _inventory_refresh_error_type(exc: Exception) -> str:
    """Map transport and validation failures to a safe, stable UI category."""
    if isinstance(exc, MarketApiError):
        status = exc.status_code
        if status == 429:
            return "RateLimited"
        if status is not None and 500 <= status <= 599:
            return "ServerError"
        if status is not None:
            return "HttpError"
        cause = exc.cause_type
        if cause == "Timeout":
            return "Timeout"
        if cause == "ConnectionError":
            return "ConnectionError"
        if cause == "InvalidResponse":
            return "InvalidResponse"
        return "ApiError"
    if isinstance(exc, requests.Timeout):
        return "Timeout"
    if isinstance(exc, requests.ConnectionError):
        return "ConnectionError"
    if isinstance(exc, sqlite3.Error):
        return "DatabaseError"
    if isinstance(exc, OSError):
        return "RequestError"
    if isinstance(exc, (TypeError, ValueError, KeyError)):
        return "InvalidResponse"
    return "RequestError"


def _inventory_refresh_retry_due(
    state: dict[str, Any],
    *,
    now: datetime,
    force: bool,
) -> bool:
    if force or not state or not state.get("next_retry_at"):
        return True
    try:
        retry_at = datetime.fromisoformat(
            str(state["next_retry_at"]).replace("Z", "+00:00")
        )
        if retry_at.tzinfo is None:
            return True
        return now >= retry_at.astimezone(UTC)
    except (TypeError, ValueError):
        return True


def _inventory_timestamp_order(value: object) -> float:
    if not value:
        return float("-inf")
    try:
        timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        return timestamp.astimezone(UTC).timestamp()
    except (TypeError, ValueError, OverflowError):
        return float("-inf")


def _inventory_refresh_candidates(
    active: list[Any],
    books: dict[int, str],
    history_states: dict[int, tuple[str, str]],
    refresh_states: dict[tuple[int, str], dict[str, Any]],
    *,
    now: datetime,
    force: bool,
) -> tuple[list[dict[str, Any]], int]:
    candidates: list[dict[str, Any]] = []
    skipped_backoff = 0
    for row in active:
        item_id = int(row[0])
        book_state = refresh_states.get((item_id, "book"), {})
        history_refresh = refresh_states.get((item_id, "history"), {})
        history_status, history_fetched_at = history_states.get(
            item_id, ("MISSING", "")
        )
        book_needs_refresh = (
            force
            or book_state.get("status") == "IN_PROGRESS"
            or bool(book_state.get("error_type"))
            or _inventory_book_is_stale(books.get(item_id), now=now)
        )
        history_needs_refresh = (
            force
            or history_refresh.get("status") == "IN_PROGRESS"
            or history_status in {"PARTIAL", "ERROR"}
            or bool(history_refresh.get("error_type"))
            or _inventory_history_is_stale(history_fetched_at, now=now)
        )
        resources: list[str] = []
        stale_timestamps: list[object] = []
        skipped_item = False
        if book_needs_refresh:
            if _inventory_refresh_retry_due(book_state, now=now, force=force):
                resources.append("book")
                stale_timestamps.append(books.get(item_id))
            else:
                skipped_item = True
        if history_needs_refresh:
            if _inventory_refresh_retry_due(history_refresh, now=now, force=force):
                resources.append("history")
                stale_timestamps.append(history_fetched_at)
            else:
                skipped_item = True
        if resources:
            candidates.append({
                "item_id": item_id,
                "alert_armed": bool(row[1]),
                "resources": tuple(resources),
                "oldest_timestamp": min(
                    _inventory_timestamp_order(value) for value in stale_timestamps
                ),
            })
        elif skipped_item:
            skipped_backoff += 1
    candidates.sort(
        key=lambda item: (
            -int(item["alert_armed"]),
            item["oldest_timestamp"],
            item["item_id"],
        )
    )
    return candidates, skipped_backoff


def _record_inventory_refresh_failure(
    cache_db: str,
    item_id: int,
    resource: str,
    *,
    current: datetime,
    exc: Exception,
) -> None:
    with contextlib.suppress(OSError, sqlite3.Error, ValueError):
        save_inventory_refresh_state(
            cache_db,
            item_id,
            resource,
            attempted_at=current,
            success=False,
            error_type=_inventory_refresh_error_type(exc),
            retry_after_seconds=(
                exc.retry_after_seconds if isinstance(exc, MarketApiError) else None
            ),
        )


def _mark_inventory_refresh_started(
    cache_db: str,
    item_id: int,
    resource: str,
    *,
    attempted_at: datetime,
) -> dict[str, Any]:
    """Record an inventory refresh start without widening module import groups."""
    return mark_inventory_refresh_in_progress(
        cache_db,
        item_id,
        resource,
        attempted_at=attempted_at,
    )


def _evaluate_inventory_item(
    item_id: int,
    *,
    current: datetime,
    session: requests.Session,
    helm_db: str,
    cache_db: str,
    send_alerts: bool,
) -> bool:
    """Evaluate one cached inventory snapshot; return False while retryable data is incomplete."""
    try:
        with contextlib.closing(connect_read_only(cache_db)) as connection:
            book = connection.execute(
                "SELECT bids_json,asks_json,captured_at FROM helm_inventory_books "
                "WHERE item_id=?",
                (item_id,),
            ).fetchone()
            catalog = connection.execute(
                "SELECT tradeable,discontinued FROM helm_item_catalog WHERE item_id=?",
                (item_id,),
            ).fetchone()
        with contextlib.closing(connect_read_only(helm_db)) as connection:
            item = connection.execute(
                "SELECT item_name,quantity,signal_state,data_quality,alert_armed,last_alert_at "
                "FROM player_inventory WHERE item_id=? AND quantity>0",
                (item_id,),
            ).fetchone()
    except (OSError, sqlite3.Error):
        return False

    if item is None or (send_alerts and not bool(item[4])):
        return True
    if book is None:
        return False

    try:
        bids = _cached_market_decimal_levels(json.loads(str(book[0])), "bid")
        asks = _cached_market_decimal_levels(json.loads(str(book[1])), "ask")
        captured_at = str(book[2])
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    if _inventory_book_is_stale(captured_at, now=current):
        return False

    history = inventory_load_trade_history(cache_db, item_id)
    tax_info = cached_tax(cache_db, now=current)
    advice = inventory_liquidation_advice(
        quantity=int(item[1]),
        bids=bids,
        asks=asks,
        history=history,
        tax=tax_info["rate"],
        profile="BALANCED",
        book_status="fresh",
        tax_status="OK" if tax_info["source"] == "api_cache" else (
            "STALE" if tax_info["source"] == "stale_cache" else "MISSING"
        ),
        tradeable=catalog is not None and catalog[0] == 1 and catalog[1] != 1,
        now=current,
    )
    retryable_history = (
        history.get("status") in {"PARTIAL", "ERROR"}
        or advice["data_status"] in {"STALE", "PARTIAL"}
    )

    should_alert = (
        send_alerts
        and bool(item[4])
        and _inventory_tax_allows_alert(tax_info)
        and advice["data_status"] == "OK"
        and advice["recommendation"] in {"SELL_NOW", "REDUCE"}
        and advice["quick_liquidation_covered_net_gp"] is not None
    )
    timestamp = current.isoformat()
    last_alert = item[5]
    alert_sent = False
    if should_alert and last_alert:
        try:
            last_dt = datetime.fromisoformat(str(last_alert).replace("Z", "+00:00"))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=UTC)
            should_alert = (current - last_dt.astimezone(UTC)).total_seconds() >= 300
        except ValueError:
            should_alert = True
    if should_alert:
        webhook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
        if webhook:
            with contextlib.suppress(ValueError, requests.RequestException):
                url = validate_webhook_url(webhook)
                response = session.post(
                    url,
                    json={
                        "content": (
                            f"SYGNAŁ SZYBKIEJ LIKWIDACJI: {item[0]} · widoczne wpływy netto "
                            f"{advice['quick_liquidation_covered_net_gp']} GP · "
                            f"pokryte {advice['covered_quantity']}/{item[1]} szt."
                        )
                    },
                    timeout=10,
                )
                response.raise_for_status()
                last_alert = timestamp
                alert_sent = True

    signal_state = {
        "SELL_NOW": "SELL_NOW",
        "REDUCE": "LIMIT_SELL",
        "LIST": "LIMIT_SELL",
        "HOLD": "HOLD",
    }.get(advice["recommendation"], "HOLD")
    data_quality = (
        "OK" if advice["data_status"] == "OK"
        else "LOW_CONFIDENCE" if advice["data_status"] in {"STALE", "PARTIAL"}
        else "LOW_DATA"
    )
    with contextlib.suppress(sqlite3.Error), contextlib.closing(
        sqlite3.connect(helm_db, timeout=5.0)
    ) as connection:
        connection.execute(
            "UPDATE player_inventory SET signal_state=?,data_quality=?,alert_armed=?,"
            "last_alert_at=?,updated_at=? WHERE item_id=?",
            (
                signal_state,
                data_quality,
                int(bool(item[4]) if not alert_sent else False),
                last_alert,
                timestamp,
                item_id,
            ),
        )
        connection.commit()

    return not retryable_history


def _queue_inventory_alerts(helm_db: str) -> None:
    """Remember armed alerts before trying to enter the single-flight refresh worker."""
    try:
        with contextlib.closing(connect_read_only(helm_db)) as connection:
            rows = connection.execute(
                "SELECT item_id FROM player_inventory "
                "WHERE quantity>0 AND alert_armed=1 ORDER BY item_id"
            ).fetchall()
    except (OSError, sqlite3.Error):
        return

    with _inventory_alert_queue_lock:
        for row in rows:
            item_id = int(row[0])
            if item_id not in _pending_inventory_alert_ids:
                _pending_inventory_alert_ids.add(item_id)
                _pending_inventory_alerts.append(item_id)


def _process_pending_inventory_alerts(
    *,
    current: datetime,
    helm_db: str,
    cache_db: str,
) -> None:
    """Evaluate a bounded FIFO batch of queued alerts without forcing another market GET."""
    with _inventory_alert_queue_lock:
        count = min(INVENTORY_REFRESH_BATCH_SIZE, len(_pending_inventory_alerts))
        pending = [_pending_inventory_alerts.popleft() for _ in range(count)]
    if not pending:
        return

    session = requests.Session()
    try:
        for item_id in pending:
            try:
                ready = _evaluate_inventory_item(
                    item_id,
                    current=current,
                    session=session,
                    helm_db=helm_db,
                    cache_db=cache_db,
                    send_alerts=True,
                )
            except (
                MarketApiError, requests.RequestException, OSError, sqlite3.Error,
                TypeError, ValueError,
            ):
                ready = False

            with _inventory_alert_queue_lock:
                if ready:
                    _pending_inventory_alert_ids.discard(item_id)
                else:
                    _pending_inventory_alerts.append(item_id)
    finally:
        session.close()


def _refresh_inventory_book(
    item_id: int,
    *,
    current: datetime,
    session: requests.Session,
    limiter: SQLiteMarketCache,
    helm_db: str,
    cache_db: str,
    send_alerts: bool,
) -> bool:
    try:
        _mark_inventory_refresh_started(
            cache_db, item_id, "book", attempted_at=current
        )
        payload = get_json(
            session,
            base_url=DEFAULT_BASE_URL,
            path=f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
            request_limiter=limiter,
            retry_on_rate_limit=False,
        )
        if (
            not isinstance(payload, dict)
            or "highestBuyPricesWithVolume" not in payload
            or "lowestSellPricesWithVolume" not in payload
            or (
                payload.get("itemId") is not None
                and str(payload["itemId"]) != str(item_id)
            )
        ):
            raise ValueError("Invalid comprehensive book payload")
        bids = _market_decimal_levels(payload["highestBuyPricesWithVolume"], "bid")
        asks = _market_decimal_levels(payload["lowestSellPricesWithVolume"], "ask")
        timestamp = current.isoformat()
        with contextlib.closing(sqlite3.connect(cache_db, timeout=5.0)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET "
                "bids_json=excluded.bids_json,asks_json=excluded.asks_json,"
                "captured_at=excluded.captured_at",
                (item_id, json.dumps(bids), json.dumps(asks), timestamp),
            )
            connection.commit()
    except (
        MarketApiError, requests.RequestException, OSError, sqlite3.Error,
        TypeError, ValueError,
    ) as exc:
        _record_inventory_refresh_failure(
            cache_db, item_id, "book", current=current, exc=exc
        )
        return False

    with contextlib.suppress(OSError, sqlite3.Error, ValueError):
        save_inventory_refresh_state(
            cache_db, item_id, "book", attempted_at=current, success=True
        )

    _evaluate_inventory_item(
        item_id,
        current=current,
        session=session,
        helm_db=helm_db,
        cache_db=cache_db,
        send_alerts=send_alerts,
    )
    return True

def _refresh_inventory_history(
    item_id: int,
    *,
    current: datetime,
    session: requests.Session,
    limiter: SQLiteMarketCache,
    cache_db: str,
) -> bool:
    try:
        _mark_inventory_refresh_started(
            cache_db, item_id, "history", attempted_at=current
        )
        response = get_json(
            session,
            base_url=DEFAULT_BASE_URL,
            path=f"/api/PlayerMarket/items/prices/history/{item_id}?period=1d",
            request_limiter=limiter,
            retry_on_rate_limit=False,
        )
        result = inventory_parse_trade_history(
            response, item_id, period="1d", available_at=current
        )
        if result.get("status") == "PARTIAL":
            inventory_save_trade_history(cache_db, result)
            _record_inventory_refresh_failure(
                cache_db,
                item_id,
                "history",
                current=current,
                exc=ValueError("Partial trade history payload"),
            )
            return False
        if result.get("status") == "ERROR":
            raise ValueError("Invalid trade history payload")
        inventory_save_trade_history(cache_db, result)
    except (
        MarketApiError, requests.RequestException, OSError, sqlite3.Error,
        TypeError, ValueError, KeyError,
    ) as exc:
        error_type = _inventory_refresh_error_type(exc)
        with contextlib.suppress(OSError, sqlite3.Error, ValueError):
            inventory_save_trade_history(
                cache_db,
                {
                    "item_id": item_id,
                    "period": "1d",
                    "status": "ERROR",
                    "fetched_at": current.isoformat(),
                    "row_count": 0,
                    "buckets": [],
                    "error_type": error_type,
                },
            )
        _record_inventory_refresh_failure(
            cache_db, item_id, "history", current=current, exc=exc
        )
        return False
    with contextlib.suppress(OSError, sqlite3.Error, ValueError):
        save_inventory_refresh_state(
            cache_db, item_id, "history", attempted_at=current, success=True
        )
    return True


def _refresh_inventory_market_data(
    *,
    now: datetime | None = None,
    force: bool = False,
    send_alerts: bool = False,
) -> int:
    """Refresh due inventory data and preserve scan alert requests across lock collisions."""
    helm_db, _, cache_db, _ = _paths()
    if send_alerts:
        _queue_inventory_alerts(helm_db)
    if not _inventory_market_refresh_lock.acquire(blocking=False):
        return 0

    started = time.perf_counter()
    current = (now or datetime.now(UTC)).astimezone(UTC)
    metrics: dict[str, Any] = {
        "last_run_at": current.isoformat(),
        "duration_seconds": 0.0,
        "pending": 0,
        "refreshed": 0,
        "skipped_backoff": 0,
        "failed": 0,
        "batch_size": 0,
        "batch_limit": INVENTORY_REFRESH_BATCH_SIZE,
    }
    updated = 0
    try:
        try:
            with contextlib.closing(connect_read_only(helm_db)) as connection:
                active = connection.execute(
                    "SELECT item_id,alert_armed FROM player_inventory "
                    "WHERE quantity>0 ORDER BY item_id"
                ).fetchall()
            with contextlib.closing(connect_read_only(cache_db)) as connection:
                books = {
                    int(row[0]): str(row[1])
                    for row in connection.execute(
                        "SELECT item_id,captured_at FROM helm_inventory_books"
                    )
                }
                history_states = {
                    int(row[0]): (str(row[1]), str(row[2]))
                    for row in connection.execute(
                        "SELECT item_id,status,fetched_at FROM helm_inventory_history_state"
                    )
                }
            refresh_states = load_inventory_refresh_states(cache_db)
        except (OSError, sqlite3.Error):
            return 0

        candidates, skipped_backoff = _inventory_refresh_candidates(
            active,
            books,
            history_states,
            refresh_states,
            now=current,
            force=force,
        )
        metrics["skipped_backoff"] = skipped_backoff
        selected = candidates[:INVENTORY_REFRESH_BATCH_SIZE]
        metrics["batch_size"] = len(selected)
        metrics["pending"] = max(0, len(candidates) - len(selected))

        if selected:
            if any("book" in candidate["resources"] for candidate in selected):
                with contextlib.suppress(
                    MarketApiError, requests.RequestException, OSError,
                    sqlite3.Error, ValueError, TypeError,
                ), requests.Session() as metadata_session:
                    metadata = get_json(
                        metadata_session,
                        base_url=DEFAULT_BASE_URL,
                        path="/api/Items/metadata",
                        request_limiter=SQLiteMarketCache(cache_db),
                    )
                    inventory_replace_item_catalog(cache_db, metadata)

            session = requests.Session()
            limiter = SQLiteMarketCache(cache_db)
            try:
                for candidate in selected:
                    item_id = int(candidate["item_id"])
                    resources = candidate["resources"]
                    position_failed = False
                    if "book" in resources:
                        if _refresh_inventory_book(
                            item_id,
                            current=current,
                            session=session,
                            limiter=limiter,
                            helm_db=helm_db,
                            cache_db=cache_db,
                            send_alerts=False,
                        ):
                            updated += 1
                        else:
                            position_failed = True
                    if "history" in resources and not _refresh_inventory_history(
                        item_id,
                        current=current,
                        session=session,
                        limiter=limiter,
                        cache_db=cache_db,
                    ):
                        position_failed = True
                    if position_failed:
                        metrics["failed"] += 1
                    else:
                        metrics["refreshed"] += 1
            finally:
                session.close()

        _process_pending_inventory_alerts(
            current=current,
            helm_db=helm_db,
            cache_db=cache_db,
        )
        return updated
    finally:
        metrics["duration_seconds"] = round(time.perf_counter() - started, 3)
        INVENTORY_REFRESH_LAST_METRICS.update(metrics)
        _inventory_market_refresh_lock.release()

async def _inventory_market_refresh_loop() -> None:
    """Keep active inventory books fresh without putting HTTP on dashboard GETs."""
    while True:
        with contextlib.suppress(
            MarketApiError, requests.RequestException, OSError, sqlite3.Error, ValueError
        ):
            await asyncio.to_thread(_refresh_inventory_market_data)
        await asyncio.sleep(INVENTORY_REFRESH_INTERVAL_SECONDS)


def _run_scan(scanners: list[str]) -> dict[str, Any]:
    helm_db, journal_db, cache_db, _ = _paths()
    env = os.environ.copy()
    env.update(
        {
            "HELM_DB_PATH": helm_db,
            "HELM_JOURNAL_DB_PATH": journal_db,
            "IDLECLANS_CACHE_DB": cache_db,
        }
    )
    outputs: list[str] = []
    completed_scanners: list[str] = []
    crafting_started = time.perf_counter()
    if "crafting" in scanners:
        evaluated = subprocess.run(  # noqa: S603,S607
            [
                sys.executable,
                str(ROOT / "tools" / "run_crafting_alert.py"),
                "--cache-db",
                cache_db,
                "--helm-store",
                "--skip-discord",
            ],
            cwd=ROOT,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=900,
        )
        if evaluated.returncode != 0:
            raise RuntimeError("Crafting evaluation failed; inspect scanner logs")
        marker = "HELM: saved crafting run "
        for line in evaluated.stderr.splitlines():
            if marker in line:
                run_id = line.split(marker, 1)[1].strip().split()[0]
                update_scan_run_metrics(
                    run_id,
                    {"wall_time_s": str(Decimal(str(time.perf_counter() - crafting_started)))},
                    db_path=helm_db,
                )
                break
        outputs.append(evaluated.stderr)
        completed_scanners.append("crafting")
    if "flipper" in scanners:
        scanned = subprocess.run(  # noqa: S603,S607
            [
                sys.executable,
                str(ROOT / "tools" / "market_flipper.py"),
                "scan",
                "--cache-db",
                cache_db,
                "--helm-store",
            ],
            cwd=ROOT,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=900,
        )
        if scanned.returncode != 0:
            raise RuntimeError("Market Flipper scan failed; inspect scanner logs")
        outputs.append(scanned.stderr)
        completed_scanners.append("flipper")
        _refresh_inventory_market_data(send_alerts=True)
    return {
        "status": "completed",
        "scanners": completed_scanners,
        "details": outputs[-3:],
    }


def _refresh_worker(job_id: str, scanners: list[str]) -> dict[str, Any]:
    global _refresh_state
    try:
        result = _run_scan(scanners)
        _refresh_state.update(
            {
                "state": "completed",
                "job_id": job_id,
                "finished_at": time.time(),
                "message": result["status"],
                "completed_scanners": result.get("scanners", scanners),
            }
        )
        return result
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        _refresh_state.update(
            {
                "state": "failed",
                "job_id": job_id,
                "finished_at": time.time(),
                "message": type(exc).__name__,
            }
        )
        return {"status": "failed", "message": type(exc).__name__}


@app.post("/api/refresh", status_code=202)
async def refresh(payload: RefreshRequest) -> dict[str, Any]:
    global _refresh_future, _refresh_last_started_monotonic
    scanners = sorted(set(payload.scanners))
    if not scanners or any(scanner not in {"crafting", "flipper"} for scanner in scanners):
        raise HTTPException(status_code=422, detail="scanners must be crafting and/or flipper")
    with _refresh_lock:
        if _refresh_future is not None and not _refresh_future.done():
            raise HTTPException(status_code=409, detail="Skan jest już uruchomiony.")
        now_monotonic = _refresh_monotonic_now()
        if _refresh_last_started_monotonic is not None:
            remaining = REFRESH_COOLDOWN_SECONDS - (
                now_monotonic - _refresh_last_started_monotonic
            )
            if remaining > 0:
                retry_after = max(1, math.ceil(remaining))
                raise HTTPException(
                    status_code=429,
                    detail=f"Odświeżanie danych objęte cooldownem. Spróbuj ponownie za {retry_after} s.",
                    headers={"Retry-After": str(retry_after)},
                )
        _refresh_last_started_monotonic = now_monotonic
        job_id = uuid4().hex
        started_at = time.time()
        _refresh_state.update(
            {
                "state": "running",
                "job_id": job_id,
                "started_at": started_at,
                "finished_at": None,
                "message": None,
                "scanners": scanners,
                "completed_scanners": [],
                "cooldown_until": started_at + REFRESH_COOLDOWN_SECONDS,
            }
        )
        _refresh_future = _executor.submit(_refresh_worker, job_id, scanners)
    return {"job_id": job_id, "state": "running"}


def _refresh_status_payload() -> dict[str, Any]:
    state = _refresh_state.copy()
    cooldown_until = state.get("cooldown_until")
    state["retry_after_seconds"] = (
        max(0, int(float(cooldown_until) - time.time() + 0.999))
        if cooldown_until is not None
        else 0
    )
    return state


@app.get("/api/refresh")
async def refresh_state() -> dict[str, Any]:
    return _refresh_status_payload()


@app.get("/api/status")
async def status() -> dict[str, Any]:
    helm_db, _, cache_db, history_db = _paths()
    return {
        "cache": cache_telemetry(cache_db),
        "market_history": market_history_status(history_db),
        "services": systemd_unit_status(),
        "scan_runs": recent_scan_runs(helm_db, limit=10),
        "refresh": _refresh_status_payload(),
        "process_rss_mb": process_rss_mb(),
        "process_rss_target_mb": 60,
    }
