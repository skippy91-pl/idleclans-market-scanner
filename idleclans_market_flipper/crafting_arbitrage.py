"""Deterministic crafting valuations against an immutable order-book snapshot."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, getcontext
from typing import Any, Literal

from idleclans_market_flipper.crafting_depth import (
    DepthPathEvaluation,
    classify_flag,
    compute_gp_per_hour,
    cost_and_fill,
    evaluate_depth_path,
    q_max_buy_direct,
    q_max_buy_expanded,
    q_max_sell,
    revenue_instant,
    tax as calculate_tax,
)
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    _expanded_recipe_plan,
    expand_recipe_inputs,
    validate_recipe_graph,
)

type PriceLevel = tuple[Decimal, Decimal]
type OrderBook = Mapping[str, Any]
type OrderBooks = Mapping[str, OrderBook]

getcontext().prec = 28
getcontext().rounding = ROUND_HALF_EVEN

__all__ = [
    "CraftingArbitrageResult",
    "CraftingVariantResult",
    "OrderBooks",
    "classify_flag",
    "compute_gp_per_hour",
    "cost_and_fill",
    "evaluate_recipe",
    "evaluate_recipes",
    "evaluate_recipes_multi_batch",
    "q_max_buy_direct",
    "q_max_buy_expanded",
    "q_max_sell",
    "revenue_instant",
    "tax",
]


type VariantMode = Literal["instant", "passive"]


@dataclass
class _EvaluationCache:
    """Per-evaluation caches for normalized order levels and recipe inputs."""

    levels: dict[tuple[str, str], tuple[PriceLevel, ...]] = field(default_factory=dict)
    level_quality: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    requirements: dict[tuple[str, int, bool], dict[str, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class CraftingVariantResult:
    """Immutable financial result for one execution style.

    Internal valuation uses Decimal; output floats are intentional for reporting layers.
    """

    mode: VariantMode
    ingredient_cost: float | None
    crafting_fee: float
    gross_revenue: float | None
    tax_cost: float | None
    net_revenue: float | None
    net_profit: float | None
    roi_pct: float | None
    gp_per_hour: float | None
    average_buy_price: float | None
    sale_price: float | None
    feasible: bool
    reason: str | None


@dataclass(frozen=True)
class _PathEvaluation:
    """Complete quote and capacity information for one production path."""

    max_producible_crafts: int
    bottleneck_item: str | None
    instant: CraftingVariantResult
    passive: CraftingVariantResult
    total_craft_time_seconds: Decimal
    book_level_quality: dict[str, dict[str, dict[str, Any]]]


@dataclass(frozen=True)
class CraftingArbitrageResult:
    """Immutable recipe valuation; headline metrics describe the selected path.

    `feasible=True` means the complete input basket and finished output are covered
    by visible order-book liquidity. It does not imply a positive `net_profit`.
    `max_producible_crafts` is a diagnostic capacity limit for the selected path.
    """

    recipe_id: str
    output_name: str
    target_crafts: int
    max_producible_crafts: int
    bottleneck_item: str | None
    instant: CraftingVariantResult
    passive: CraftingVariantResult
    net_profit: float | None
    roi_pct: float | None
    gp_per_hour: float | None
    feasible: bool
    reason: str | None
    best_path: Literal["expanded", "direct"] | None = None
    total_craft_time_seconds: float | None = None
    expanded_instant: CraftingVariantResult | None = None
    direct_instant: CraftingVariantResult | None = None
    flag: Literal["GREEN", "YELLOW", "RED"] | None = None
    gp_per_hour_status: Literal["ok", "instant_craft"] | None = None
    bottleneck_side: Literal["buy", "sell"] | None = None
    q_max_buy: int | None = None
    q_max_sell: int | None = None
    q_max_instant: int | None = None
    gross_instant: float | None = None
    net_profit_instant: float | None = None
    depth_cost: float | None = None
    top1_cost: float | None = None
    delta_pct: float | None = None
    direct_flag: Literal["GREEN", "YELLOW", "RED"] | None = None
    expanded_flag: Literal["GREEN", "YELLOW", "RED"] | None = None
    direct_q_max_buy: int | None = None
    expanded_q_max_buy: int | None = None
    direct_q_max_sell: int | None = None
    expanded_q_max_sell: int | None = None
    direct_q_max_instant: int | None = None
    expanded_q_max_instant: int | None = None
    direct_bottleneck_item: str | None = None
    expanded_bottleneck_item: str | None = None
    direct_bottleneck_side: Literal["buy", "sell"] | None = None
    expanded_bottleneck_side: Literal["buy", "sell"] | None = None
    direct_depth_cost: float | None = None
    direct_top1_cost: float | None = None
    expanded_depth_cost: float | None = None
    expanded_top1_cost: float | None = None
    direct_delta_pct: float | None = None
    expanded_delta_pct: float | None = None
    direct_total_time_seconds: float | None = None
    expanded_total_time_seconds: float | None = None
    expanded_leaf_requirements: dict[str, int] | None = None
    book_quality_status: Literal["complete", "incomplete", "unknown"] = "unknown"
    book_level_quality: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)


def _decimal(value: object) -> Decimal | None:
    """Convert a positive finite market scalar without binary-float arithmetic."""
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() and number >= 0 else None


def _tax(value: Decimal | float) -> Decimal:
    """Validate and normalize the fractional seller tax rate."""
    if isinstance(value, bool):
        raise ValueError("tax_rate must be finite and in the range 0..1")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("tax_rate must be finite and in the range 0..1") from exc
    if not number.is_finite() or not Decimal("0") <= number <= Decimal("1"):
        raise ValueError("tax_rate must be finite and in the range 0..1")
    return number


def _levels(
    books: OrderBooks, item: str, side: str, cache: _EvaluationCache
) -> tuple[PriceLevel, ...]:
    """Read, normalize and cache levels by item and order-book side."""
    cache_key = (item, side)
    if cache_key in cache.levels:
        return cache.levels[cache_key]
    depth = books.get(item)
    if depth is None:
        raw: Any = ()
        quality: dict[str, Any] = {
            "input_count": 0, "accepted_count": 0, "rejected_count": 0,
            "invalid_shape": False,
        }
    elif not isinstance(depth, Mapping):
        raw = None
        quality = {
            "input_count": None, "accepted_count": 0, "rejected_count": None,
            "invalid_shape": True,
        }
    else:
        raw = depth.get(side, ())
        quality = {
            "input_count": None, "accepted_count": 0, "rejected_count": None,
            "invalid_shape": False,
        }
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        if raw is not None:
            quality["invalid_shape"] = True
        cache.level_quality[cache_key] = quality
        cache.levels[cache_key] = ()
        return ()
    quality["input_count"] = len(raw)
    quality["rejected_count"] = 0
    levels: list[PriceLevel] = []
    for row in raw:
        if not isinstance(row, Mapping):
            quality["rejected_count"] += 1
            continue
        price = _decimal(row.get("price"))
        quantity = _decimal(row.get("quantity"))
        if price is None or price <= 0 or quantity is None or quantity <= 0:
            quality["rejected_count"] += 1
            continue
        levels.append((price, quantity))
        quality["accepted_count"] += 1
    reported = (
        depth.get("level_quality") if isinstance(depth, Mapping) else None
    )
    if isinstance(reported, Mapping):
        reported_side = reported.get(side)
        if isinstance(reported_side, Mapping):
            for key in ("input_count", "accepted_count", "rejected_count"):
                if key in reported_side:
                    quality[key] = reported_side[key]
            quality["invalid_shape"] = bool(
                reported_side.get("invalid_shape", quality["invalid_shape"])
            )
    result = tuple(
        sorted(levels, key=lambda level: level[0], reverse=side == "buy_levels")
    )
    cache.level_quality[cache_key] = quality
    cache.levels[cache_key] = result
    return result


def _available(levels: Sequence[PriceLevel]) -> Decimal:
    """Return the total visible quantity on one side of one item book."""
    return sum((quantity for _, quantity in levels), Decimal("0"))


def _sweep(levels: Sequence[PriceLevel], requested: int) -> tuple[Decimal, Decimal]:
    """Return exact visible cost/proceeds and filled quantity for one book sweep."""
    remaining, value = Decimal(requested), Decimal("0")
    for price, quantity in levels:
        taken = min(remaining, quantity)
        value += taken * price
        remaining -= taken
        if remaining <= 0:
            break
    return value, Decimal(requested) - max(remaining, Decimal("0"))


def _requirements(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], crafts: int, expand: bool,
    cache: _EvaluationCache,
) -> dict[str, int]:
    """Expand and cache recipe dependencies for an exact batch size."""
    cache_key = (recipe_id, crafts, expand)
    if cache_key not in cache.requirements:
        cache.requirements[cache_key] = expand_recipe_inputs(
            recipe_id, graph, crafts, expand
        )
    return cache.requirements[cache_key]


def _expanded_craft_metrics(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], target_crafts: int,
) -> tuple[Decimal, Decimal]:
    """Sum stage time and fees using aggregated craft counts for the recipe DAG."""
    craft_counts, _ = _expanded_recipe_plan(recipe_id, graph, target_crafts)
    total_time = sum(
        (
            Decimal(str(graph[key].craft_time_seconds)) * craft_count
            for key, craft_count in craft_counts.items()
        ),
        Decimal("0"),
    )
    total_fee = sum(
        (
            Decimal(str(graph[key].crafting_fee)) * craft_count
            for key, craft_count in craft_counts.items()
        ),
        Decimal("0"),
    )
    return total_time, total_fee


def _inputs_fit(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    crafts: int, expand: bool, cache: _EvaluationCache,
) -> bool:
    """Check whether every expanded input can be bought from visible asks."""
    needed = _requirements(recipe_id, graph, crafts, expand, cache)
    return all(
        _available(_levels(books, name, "sell_levels", cache)) >= qty
        for name, qty in needed.items()
    )


def _input_capacity(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, expand: bool, cache: _EvaluationCache,
) -> int:
    """Find the largest input-covered craft count with monotonic binary search."""
    low, high = 0, target
    while low < high:
        middle = (low + high + 1) // 2
        if _inputs_fit(recipe_id, graph, books, middle, expand, cache):
            low = middle
        else:
            high = middle - 1
    return low


def _bottleneck(
    recipe: CraftingRecipe, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    maximum: int, target: int, expand: bool, cache: _EvaluationCache,
) -> str | None:
    """Name the first deterministic input or output constraint below target."""
    if maximum >= target:
        return None
    next_inputs = _requirements(
        recipe.recipe_id, graph, maximum + 1, expand, cache
    )
    for name in sorted(next_inputs):
        if _available(_levels(books, name, "sell_levels", cache)) < next_inputs[name]:
            return name
    return recipe.output_name


def _capacity(
    recipe: CraftingRecipe, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, expand: bool, cache: _EvaluationCache,
) -> tuple[int, str | None]:
    """Combine raw-input capacity and finished-product bid depth."""
    inputs = _input_capacity(
        recipe.recipe_id, graph, books, target, expand, cache
    )
    visible_output = _available(
        _levels(books, recipe.output_name, "buy_levels", cache)
    )
    output = int(visible_output // recipe.output_qty)
    maximum = min(target, inputs, output)
    return maximum, _bottleneck(
        recipe, graph, books, maximum, target, expand, cache
    )


def _metrics(
    cost: Decimal, gross: Decimal, tax: Decimal, fee: Decimal,
    total_craft_time_seconds: Decimal | float,
) -> tuple[Decimal, Decimal, Decimal | None, float, float | None]:
    """Calculate tax, net profit, ROI and GP/hour for the complete path."""
    tax_cost = calculate_tax(gross, tax)
    profit = gross - tax_cost - cost - fee
    capital = cost + fee
    roi = profit / capital * Decimal("100") if capital > 0 else None
    hourly = (
        float(profit * Decimal("3600") / Decimal(str(total_craft_time_seconds)))
        if Decimal(str(total_craft_time_seconds)) > 0
        else None
    )
    return fee, tax_cost, roi, float(profit), hourly


def _variant(
    mode: VariantMode, cost: Decimal | None, gross: Decimal | None,
    sale_price: Decimal | None, input_quantity: int, tax: Decimal,
    feasible: bool, reason: str | None, fee: Decimal,
    total_craft_time_seconds: Decimal | float,
) -> CraftingVariantResult:
    """Build an immutable quote and omit PnL metrics for incomplete fills."""
    if feasible and cost is not None and gross is not None:
        values = _metrics(cost, gross, tax, fee, total_craft_time_seconds)
    else:
        values = None
    average = float(cost / input_quantity) if feasible and cost is not None and input_quantity else None
    return CraftingVariantResult(
        mode, float(cost) if feasible and cost is not None else None, float(fee),
        float(gross) if feasible and gross is not None else None,
        float(values[1]) if values else None,
        float(gross - values[1]) if values and gross is not None else None,
        values[3] if values else None,
        float(values[2]) if values and values[2] is not None else None,
        values[4] if values else None, average,
        float(sale_price) if sale_price is not None else None, feasible, reason,
    )


def _instant_quote(
    recipe: CraftingRecipe, requirements: Mapping[str, int], books: OrderBooks,
    target: int, tax: Decimal, maximum: int, bottleneck: str | None,
    cache: _EvaluationCache, fee: Decimal, total_craft_time_seconds: Decimal | float,
) -> CraftingVariantResult:
    """Sweep ingredient asks and finished-item bids for the requested batch."""
    cost, input_complete, missing = Decimal("0"), True, None
    for name, quantity in requirements.items():
        part, filled = _sweep(_levels(books, name, "sell_levels", cache), quantity)
        cost += part
        if filled < quantity:
            input_complete, missing = False, missing or name
    output_qty = target * recipe.output_qty
    gross, sold = _sweep(
        _levels(books, recipe.output_name, "buy_levels", cache), output_qty
    )
    reason = None if maximum == target else f"insufficient_visible_liquidity:{bottleneck}"
    reason = reason or (f"insufficient_ask:{missing}" if not input_complete else None)
    reason = reason or (f"insufficient_bid:{recipe.output_name}" if sold < output_qty else None)
    average_sale = gross / output_qty if output_qty else None
    return _variant(
        "instant", cost, gross, average_sale, sum(requirements.values()),
        tax, reason is None, reason, fee,
        total_craft_time_seconds,
    )


def _passive_buy_price(
    books: OrderBooks, item: str, ticks: int, cache: _EvaluationCache
) -> tuple[Decimal | None, str | None]:
    """Return top-bid-plus-ticks only when both sides exist and remain passive."""
    bids = _levels(books, item, "buy_levels", cache)
    asks = _levels(books, item, "sell_levels", cache)
    if not bids or not asks:
        return None, f"missing_book:{item}"
    price = bids[0][0] + ticks
    return (price, None) if price < asks[0][0] else (None, f"spread_too_narrow:{item}")


def _passive_sell_price(
    books: OrderBooks, item: str, ticks: int, cache: _EvaluationCache
) -> tuple[Decimal | None, str | None]:
    """Return top-ask-minus-ticks only when the sell quote stays above top bid."""
    bids = _levels(books, item, "buy_levels", cache)
    asks = _levels(books, item, "sell_levels", cache)
    if not bids or not asks:
        return None, f"missing_book:{item}"
    price = asks[0][0] - ticks
    return (price, None) if price > bids[0][0] else (None, f"spread_too_narrow:{item}")


def _passive_quote(
    recipe: CraftingRecipe, requirements: Mapping[str, int], books: OrderBooks,
    target: int, tax: Decimal, ticks: int, cache: _EvaluationCache,
    fee: Decimal, total_craft_time_seconds: Decimal | float,
) -> CraftingVariantResult:
    """Price passive ingredient bids and a passive finished-item ask at ±ticks."""
    cost, reason = Decimal("0"), None
    for name, quantity in requirements.items():
        price, reason = _passive_buy_price(books, name, ticks, cache)
        if reason or price is None:
            reason = reason or f"missing_book:{name}"
            break
        cost += price * quantity
    sale, sale_reason = _passive_sell_price(
        books, recipe.output_name, ticks, cache
    )
    reason = reason or sale_reason
    gross = sale * target * recipe.output_qty if sale is not None and reason is None else None
    return _variant(
        "passive", cost if reason is None else None, gross, sale,
        sum(requirements.values()), tax, reason is None, reason, fee,
        total_craft_time_seconds,
    )


def _validate_request(target: int, ticks: int, tax_rate: Decimal | float) -> Decimal:
    """Reject invalid batch, tick and fractional tax inputs before any valuation."""
    if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
        raise ValueError("target_crafts must be a positive integer")
    if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 1:
        raise ValueError("undercut_ticks must be a positive integer")
    return _tax(tax_rate)


def _validate_path_mode(
    path_mode: str,
) -> Literal["auto", "expanded", "direct"]:
    """Validate the requested production-path evaluation mode."""
    if path_mode == "auto":
        return "auto"
    if path_mode == "expanded":
        return "expanded"
    if path_mode == "direct":
        return "direct"
    raise ValueError("path_mode must be 'auto', 'expanded', or 'direct'")


def _evaluate_path(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, tax: Decimal, ticks: int, expand: bool, cache: _EvaluationCache,
) -> _PathEvaluation:
    """Quote one path with its own ingredient requirements and liquidity limits."""
    recipe = graph[recipe_id]
    needed = _requirements(recipe_id, graph, target, expand, cache)
    maximum, bottleneck = _capacity(
        recipe, graph, books, target, expand, cache
    )
    if expand:
        total_time, fee = _expanded_craft_metrics(recipe_id, graph, target)
    else:
        total_time = Decimal(str(recipe.craft_time_seconds)) * target
        fee = Decimal(str(recipe.crafting_fee)) * target
    instant = _instant_quote(
        recipe, needed, books, target, tax, maximum, bottleneck, cache,
        fee, total_time,
    )
    passive = _passive_quote(
        recipe, needed, books, target, tax, ticks, cache, fee, total_time,
    )
    quality_items = tuple(dict.fromkeys((*needed.keys(), recipe.output_name)))
    for item in quality_items:
        for side in ("sell_levels", "buy_levels"):
            _levels(books, item, side, cache)
    quality = {
        item: {
            side: dict(cache.level_quality[(item, side)])
            for side in ("sell_levels", "buy_levels")
        }
        for item in quality_items
    }
    invalid_item = next(
        (
            item for item, sides in quality.items()
            if any(
                side_quality["invalid_shape"]
                or side_quality["rejected_count"] is None
                or side_quality["rejected_count"] > 0
                for side_quality in sides.values()
            )
        ),
        None,
    )
    if invalid_item is not None:
        reason = f"invalid_book:{invalid_item}"
        instant = replace(
            instant,
            ingredient_cost=None,
            gross_revenue=None,
            tax_cost=None,
            net_revenue=None,
            net_profit=None,
            roi_pct=None,
            gp_per_hour=None,
            average_buy_price=None,
            sale_price=None,
            feasible=False,
            reason=reason,
        )
        passive = replace(
            passive,
            ingredient_cost=None,
            gross_revenue=None,
            tax_cost=None,
            net_revenue=None,
            net_profit=None,
            roi_pct=None,
            gp_per_hour=None,
            average_buy_price=None,
            sale_price=None,
            feasible=False,
            reason=reason,
        )
        maximum, bottleneck = 0, invalid_item
    return _PathEvaluation(
        maximum, bottleneck, instant, passive, total_time, quality
    )


def _path_score(path: _PathEvaluation) -> tuple[float, float]:
    """Return stable comparison metrics, treating undefined GP/hour as lowest."""
    quote = path.instant
    return (
        quote.gp_per_hour if quote.gp_per_hour is not None else float("-inf"),
        quote.net_profit if quote.net_profit is not None else float("-inf"),
    )


def _select_best_path(
    paths: Mapping[str, _PathEvaluation],
    preferred_path: Literal["expanded", "direct"],
    other_path: Literal["expanded", "direct"],
) -> Literal["expanded", "direct"] | None:
    """Pick the best feasible auto path, using preference only on an exact tie."""
    feasible = [
        name for name in (preferred_path, other_path)
        if paths[name].instant.feasible
    ]
    if not feasible:
        return None
    winner = feasible[0]
    for candidate in feasible[1:]:
        if _path_score(paths[candidate]) > _path_score(paths[winner]):
            winner = candidate
    return winner


def _build_arbitrage_result(
    recipe: CraftingRecipe,
    target: int,
    paths: Mapping[str, _PathEvaluation],
    selected_path: Literal["expanded", "direct"],
    best_path: Literal["expanded", "direct"] | None,
) -> CraftingArbitrageResult:
    """Build the stable public result from one selected path and available quotes."""
    selected = paths[selected_path]
    instant, passive = selected.instant, selected.passive
    expanded_instant = paths["expanded"].instant if "expanded" in paths else None
    direct_instant = paths["direct"].instant if "direct" in paths else None
    total_time = selected.total_craft_time_seconds if best_path is not None else None
    return CraftingArbitrageResult(
        recipe.recipe_id, recipe.output_name, target,
        selected.max_producible_crafts, selected.bottleneck_item,
        instant, passive, instant.net_profit, instant.roi_pct, instant.gp_per_hour,
        instant.feasible, instant.reason, best_path,
        float(total_time) if total_time is not None else None,
        expanded_instant, direct_instant,
        book_quality_status=(
            "incomplete"
            if any(
                side_quality["invalid_shape"]
                or side_quality["rejected_count"] is None
                or side_quality["rejected_count"] > 0
                for sides in selected.book_level_quality.values()
                for side_quality in sides.values()
            )
            else "complete"
        ),
        book_level_quality=selected.book_level_quality,
    )


def _evaluate_validated_recipe(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, tax: Decimal, ticks: int, expand: bool, cache: _EvaluationCache,
    path_mode: Literal["auto", "expanded", "direct"] = "auto",
) -> CraftingArbitrageResult:
    """Evaluate one or both paths; expand is the auto-mode exact-tie preference."""
    path_mode = _validate_path_mode(path_mode)
    if recipe_id not in graph:
        raise ValueError(f"unknown recipe_id: {recipe_id}")
    recipe = graph[recipe_id]
    if (
        isinstance(recipe.output_qty, bool)
        or not isinstance(recipe.output_qty, int)
        or recipe.output_qty < 1
    ):
        raise ValueError("output_qty must be a positive integer")
    if (
        isinstance(recipe.crafting_fee, bool)
        or not isinstance(recipe.crafting_fee, (int, Decimal))
        or recipe.crafting_fee < 0
    ):
        raise ValueError("crafting_fee must be a non-negative integer")

    preferred_path: Literal["expanded", "direct"] = (
        "expanded" if expand else "direct"
    )
    other_path: Literal["expanded", "direct"] = (
        "direct" if expand else "expanded"
    )
    path_names: tuple[Literal["expanded", "direct"], ...] = (
        ("expanded", "direct") if path_mode == "auto" else (path_mode,)
    )
    paths: dict[str, _PathEvaluation] = {
        name: _evaluate_path(
            recipe_id, graph, books, target, tax, ticks, name == "expanded", cache
        )
        for name in path_names
    }

    if path_mode == "auto":
        best_path = _select_best_path(paths, preferred_path, other_path)
        selected_path = best_path or preferred_path
    else:
        forced_path: Literal["expanded", "direct"] = (
            "expanded" if path_mode == "expanded" else "direct"
        )
        best_path = forced_path if paths[forced_path].instant.feasible else None
        selected_path = forced_path

    return _build_arbitrage_result(
        recipe, target, paths, selected_path, best_path
    )


def evaluate_recipe(
    recipe_id: str, recipes: Mapping[str, CraftingRecipe], books: OrderBooks,
    target_crafts: int = 1, *, tax_rate: Decimal | float = 0.01, undercut_ticks: int = 1,
    expand_intermediates: bool = True,
    path_mode: Literal["auto", "expanded", "direct"] = "auto",
) -> CraftingArbitrageResult:
    """Evaluate a recipe using both paths or force one production path.

    In `auto`, `expand_intermediates` is the exact-tie preference. In forced
    modes only the named path is evaluated and the other path result is `None`.
    """
    tax = _validate_request(target_crafts, undercut_ticks, tax_rate)
    path_mode = _validate_path_mode(path_mode)
    graph = validate_recipe_graph(tuple(recipes.values()))
    return _evaluate_validated_recipe(
        recipe_id, graph, books, target_crafts, tax, undercut_ticks,
        expand_intermediates, _EvaluationCache(), path_mode,
    )


def _ranking_key(result: CraftingArbitrageResult) -> tuple[float, float, str]:
    """Sort feasible instant valuations first by hourly profit then net profit."""
    hourly = result.gp_per_hour if result.gp_per_hour is not None else float("-inf")
    profit = result.net_profit if result.net_profit is not None else float("-inf")
    return -hourly, -profit, result.recipe_id


def evaluate_recipes(
    recipes: Sequence[CraftingRecipe], books: OrderBooks, target_crafts: int = 1,
    *, tax_rate: Decimal | float = 0.01, undercut_ticks: int = 1,
    expand_intermediates: bool = True,
    path_mode: Literal["auto", "expanded", "direct"] = "auto",
) -> list[CraftingArbitrageResult]:
    """Evaluate every recipe with both paths or one forced path; rank by GP/hour."""
    tax = _validate_request(target_crafts, undercut_ticks, tax_rate)
    path_mode = _validate_path_mode(path_mode)
    graph = validate_recipe_graph(recipes)
    cache = _EvaluationCache()
    results = [
        _evaluate_validated_recipe(
            key, graph, books, target_crafts, tax, undercut_ticks,
            expand_intermediates, cache, path_mode,
        )
        for key in graph
    ]
    return sorted(results, key=_ranking_key)



def _select_depth_path(
    direct: DepthPathEvaluation,
    expanded: DepthPathEvaluation,
) -> DepthPathEvaluation:
    """Prefer fully executable paths, then highest feasible throughput."""
    candidates = (expanded, direct)
    green = [quote for quote in candidates if quote.flag == "GREEN"]
    yellow = [quote for quote in candidates if quote.flag == "YELLOW"]
    if green:
        return max(
            green,
            key=lambda quote: (
                quote.gp_per_hour if quote.gp_per_hour is not None else float("-inf"),
                quote.net_profit if quote.net_profit is not None else Decimal("-Infinity"),
                quote.path == "expanded",
            ),
        )
    if yellow:
        return max(
            yellow,
            key=lambda quote: (
                quote.q_max_instant,
                quote.net_profit_instant
                if quote.net_profit_instant is not None
                else Decimal("-Infinity"),
                quote.path == "expanded",
            ),
        )
    return max(
        candidates,
        key=lambda quote: (
            quote.q_max_instant,
            quote.q_max_buy,
            quote.path == "expanded",
        ),
    )


def _as_float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _attach_selected_path(
    base: CraftingArbitrageResult,
    selected: DepthPathEvaluation,
) -> CraftingArbitrageResult:
    """Set headline fields while preserving the legacy result's default shape."""
    is_red = selected.flag == "RED"
    return replace(
        base,
        max_producible_crafts=selected.q_max_instant,
        bottleneck_item=selected.bottleneck_item,
        # Keep the public headline contract hard even if a path evaluator
        # accidentally populates a diagnostic value for an infeasible path.
        net_profit=(
            _as_float(selected.net_profit)
            if selected.flag == "GREEN"
            else None
        ),
        roi_pct=_as_float(selected.roi_pct),
        gp_per_hour=(
            None if is_red else selected.gp_per_hour
        ),
        feasible=selected.flag == "GREEN",
        reason=selected.reason,
        best_path=None if is_red else selected.path,
        total_craft_time_seconds=(
            float(selected.total_time) if not is_red else None
        ),
        flag=selected.flag,
        gp_per_hour_status=selected.gp_per_hour_status,
        bottleneck_side=selected.bottleneck_side,
        q_max_buy=selected.q_max_buy,
        q_max_sell=selected.q_max_sell,
        q_max_instant=selected.q_max_instant,
        gross_instant=_as_float(selected.gross_instant),
        net_profit_instant=_as_float(selected.net_profit_instant),
        book_quality_status=(
            "incomplete"
            if any(
                side_quality["invalid_shape"]
                or side_quality["rejected_count"] is None
                or side_quality["rejected_count"] > 0
                for sides in selected.book_level_quality.values()
                for side_quality in sides.values()
            )
            else "complete"
        ),
        book_level_quality=selected.book_level_quality,
        depth_cost=_as_float(selected.cost_depth),
        top1_cost=_as_float(selected.cost_top1),
        delta_pct=_as_float(selected.delta_pct),
    )


def _attach_path_diagnostics(
    result: CraftingArbitrageResult,
    direct: DepthPathEvaluation,
    expanded: DepthPathEvaluation,
    expanded_leaves: Mapping[str, int],
) -> CraftingArbitrageResult:
    """Attach independent direct/expanded flag and bottleneck diagnostics."""
    return replace(
        result,
        direct_flag=direct.flag,
        expanded_flag=expanded.flag,
        direct_q_max_buy=direct.q_max_buy,
        expanded_q_max_buy=expanded.q_max_buy,
        direct_q_max_sell=direct.q_max_sell,
        expanded_q_max_sell=expanded.q_max_sell,
        direct_q_max_instant=direct.q_max_instant,
        expanded_q_max_instant=expanded.q_max_instant,
        direct_bottleneck_item=direct.bottleneck_item,
        expanded_bottleneck_item=expanded.bottleneck_item,
        direct_bottleneck_side=direct.bottleneck_side,
        expanded_bottleneck_side=expanded.bottleneck_side,
        direct_depth_cost=_as_float(direct.cost_depth),
        direct_top1_cost=_as_float(direct.cost_top1),
        expanded_depth_cost=_as_float(expanded.cost_depth),
        expanded_top1_cost=_as_float(expanded.cost_top1),
        direct_delta_pct=_as_float(direct.delta_pct),
        expanded_delta_pct=_as_float(expanded.delta_pct),
        direct_total_time_seconds=float(direct.total_time),
        expanded_total_time_seconds=float(expanded.total_time),
        expanded_leaf_requirements=dict(expanded_leaves),
    )


def _evaluate_multi_batch_recipe(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    books: OrderBooks,
    batch_size: int,
    tax_rate: Decimal,
    undercut_ticks: int,
) -> CraftingArbitrageResult:
    """Evaluate both paths once for one recipe and attach compatibility metrics."""
    direct = evaluate_depth_path(
        recipe, graph, books, batch_size, "direct", tax_rate
    )
    expanded = evaluate_depth_path(
        recipe, graph, books, batch_size, "expanded", tax_rate
    )
    selected = _select_depth_path(direct, expanded)
    base = evaluate_recipe(
        recipe.recipe_id,
        graph,
        books,
        batch_size,
        tax_rate=tax_rate,
        undercut_ticks=undercut_ticks,
        path_mode=selected.path,
    )
    with_selected = _attach_selected_path(base, selected)
    expanded_leaves = _expanded_recipe_plan(recipe.recipe_id, graph, batch_size)[1]
    return _attach_path_diagnostics(
        with_selected, direct, expanded, expanded_leaves
    )


def evaluate_recipes_multi_batch(
    recipes: Sequence[CraftingRecipe],
    books: OrderBooks,
    batch_sizes: Sequence[int] = (1, 10, 50, 100, 500),
    *,
    tax_rate: Decimal | float = Decimal("0.01"),
    undercut_ticks: int = 1,
) -> dict[int, list[CraftingArbitrageResult]]:
    """Evaluate a batch grid against one immutable snapshot; no API calls are made."""
    if not batch_sizes:
        raise ValueError("batch_sizes must contain at least one positive integer")
    if any(
        isinstance(size, bool) or not isinstance(size, int) or size < 1
        for size in batch_sizes
    ):
        raise ValueError("batch_sizes must contain positive integers")
    if len(set(batch_sizes)) != len(batch_sizes):
        raise ValueError("batch_sizes must not contain duplicates")
    tax_value = _validate_request(1, undercut_ticks, tax_rate)
    graph = validate_recipe_graph(recipes)
    return {
        batch_size: sorted(
            [
                _evaluate_multi_batch_recipe(
                    recipe, graph, books, batch_size, tax_value, undercut_ticks
                )
                for recipe in graph.values()
            ],
            key=_ranking_key,
        )
        for batch_size in batch_sizes
    }
