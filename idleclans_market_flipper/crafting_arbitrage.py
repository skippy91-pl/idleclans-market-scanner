"""Deterministic crafting valuations against an immutable order-book snapshot."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Literal

from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    expand_recipe_inputs,
    validate_recipe_graph,
)

type PriceLevel = tuple[Decimal, Decimal]
type OrderBook = Mapping[str, Sequence[Mapping[str, float]]]
type OrderBooks = Mapping[str, OrderBook]
type VariantMode = Literal["instant", "passive"]


@dataclass(frozen=True)
class CraftingVariantResult:
    """Immutable financial result for one execution style."""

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
class CraftingArbitrageResult:
    """Immutable recipe valuation; headline metrics describe the instant path."""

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


def _decimal(value: object) -> Decimal | None:
    """Convert a positive finite market scalar without binary-float arithmetic."""
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def _tax(value: float) -> Decimal:
    """Validate the fractional sale-tax rate (0.01 means one percent)."""
    if isinstance(value, bool) or not isfinite(value) or not 0 <= value <= 1:
        raise ValueError("tax_rate must be finite and in the range 0..1")
    return Decimal(str(value))


def _levels(books: OrderBooks, item: str, side: str) -> tuple[PriceLevel, ...]:
    """Read normalized core.py levels and sort asks low-first or bids high-first."""
    depth = books.get(item)
    if depth is None:
        return ()
    levels = [
        (_decimal(row.get("price")), _decimal(row.get("quantity")))
        for row in depth.get(side, ())
    ]
    valid = [
        (price, quantity)
        for price, quantity in levels
        if price is not None and quantity is not None
    ]
    return tuple(
        sorted(valid, key=lambda level: level[0], reverse=side == "buy_levels")
    )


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
    recipe_id: str, graph: Mapping[str, CraftingRecipe], crafts: int, expand: bool
) -> dict[str, int]:
    """Expand recipe dependencies for an exact batch size."""
    return expand_recipe_inputs(recipe_id, graph, crafts, expand)


def _inputs_fit(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    crafts: int, expand: bool,
) -> bool:
    """Check whether every expanded input can be bought from visible asks."""
    needed = _requirements(recipe_id, graph, crafts, expand)
    return all(
        _available(_levels(books, name, "sell_levels")) >= qty
        for name, qty in needed.items()
    )


def _input_capacity(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, expand: bool,
) -> int:
    """Find the largest input-covered craft count with monotonic binary search."""
    low, high = 0, target
    while low < high:
        middle = (low + high + 1) // 2
        if _inputs_fit(recipe_id, graph, books, middle, expand):
            low = middle
        else:
            high = middle - 1
    return low


def _bottleneck(
    recipe: CraftingRecipe, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    maximum: int, target: int, expand: bool,
) -> str | None:
    """Name the first deterministic input or output constraint below target."""
    if maximum >= target:
        return None
    next_inputs = _requirements(recipe.recipe_id, graph, maximum + 1, expand)
    for name in sorted(next_inputs):
        if _available(_levels(books, name, "sell_levels")) < next_inputs[name]:
            return name
    return recipe.output_name


def _capacity(
    recipe: CraftingRecipe, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, expand: bool,
) -> tuple[int, str | None]:
    """Combine raw-input capacity and finished-product bid depth."""
    inputs = _input_capacity(recipe.recipe_id, graph, books, target, expand)
    visible_output = _available(_levels(books, recipe.output_name, "buy_levels"))
    output = int(visible_output // recipe.output_qty)
    maximum = min(target, inputs, output)
    return maximum, _bottleneck(recipe, graph, books, maximum, target, expand)


def _metrics(
    recipe: CraftingRecipe, target: int, cost: Decimal, gross: Decimal, tax: Decimal
) -> tuple[Decimal, Decimal, Decimal | None, float | None, float | None]:
    """Calculate profit and ROI; GP/hour is undefined for zero-time tasks."""
    fee = Decimal(recipe.crafting_fee * target)
    tax_cost = gross * tax
    profit = gross - tax_cost - cost - fee
    capital = cost + fee
    roi = profit / capital * Decimal("100") if capital > 0 else None
    hourly = (
        float(profit) * 3600.0 / (target * recipe.craft_time_seconds)
        if recipe.craft_time_seconds > 0
        else None
    )
    return fee, tax_cost, roi, float(profit), hourly


def _variant(
    mode: VariantMode, recipe: CraftingRecipe, target: int, cost: Decimal | None,
    gross: Decimal | None, sale_price: Decimal | None, input_quantity: int,
    tax: Decimal, feasible: bool, reason: str | None,
) -> CraftingVariantResult:
    """Build an immutable quote and omit PnL metrics for incomplete fills."""
    fee = Decimal(recipe.crafting_fee * target)
    values = _metrics(recipe, target, cost, gross, tax) if feasible and cost is not None and gross is not None else None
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
) -> CraftingVariantResult:
    """Sweep ingredient asks and finished-item bids for the requested batch."""
    cost, input_complete, missing = Decimal("0"), True, None
    for name, quantity in requirements.items():
        part, filled = _sweep(_levels(books, name, "sell_levels"), quantity)
        cost += part
        if filled < quantity:
            input_complete, missing = False, missing or name
    output_qty = target * recipe.output_qty
    gross, sold = _sweep(_levels(books, recipe.output_name, "buy_levels"), output_qty)
    reason = None if maximum == target else f"insufficient_visible_liquidity:{bottleneck}"
    reason = reason or (f"insufficient_ask:{missing}" if not input_complete else None)
    reason = reason or (f"insufficient_bid:{recipe.output_name}" if sold < output_qty else None)
    average_sale = gross / output_qty if output_qty else None
    return _variant("instant", recipe, target, cost, gross, average_sale, sum(requirements.values()), tax, reason is None, reason)


def _passive_buy_price(
    books: OrderBooks, item: str, ticks: int
) -> tuple[Decimal | None, str | None]:
    """Return top-bid-plus-ticks only when both sides exist and remain passive."""
    bids, asks = _levels(books, item, "buy_levels"), _levels(books, item, "sell_levels")
    if not bids or not asks:
        return None, f"missing_book:{item}"
    price = bids[0][0] + ticks
    return (price, None) if price < asks[0][0] else (None, f"spread_too_narrow:{item}")


def _passive_sell_price(
    books: OrderBooks, item: str, ticks: int
) -> tuple[Decimal | None, str | None]:
    """Return top-ask-minus-ticks only when the sell quote stays above top bid."""
    bids, asks = _levels(books, item, "buy_levels"), _levels(books, item, "sell_levels")
    if not bids or not asks:
        return None, f"missing_book:{item}"
    price = asks[0][0] - ticks
    return (price, None) if price > bids[0][0] else (None, f"spread_too_narrow:{item}")


def _passive_quote(
    recipe: CraftingRecipe, requirements: Mapping[str, int], books: OrderBooks,
    target: int, tax: Decimal, ticks: int,
) -> CraftingVariantResult:
    """Price passive ingredient bids and a passive finished-item ask at ±ticks."""
    cost, reason = Decimal("0"), None
    for name, quantity in requirements.items():
        price, reason = _passive_buy_price(books, name, ticks)
        if reason or price is None:
            reason = reason or f"missing_book:{name}"
            break
        cost += price * quantity
    sale, sale_reason = _passive_sell_price(books, recipe.output_name, ticks)
    reason = reason or sale_reason
    gross = sale * target * recipe.output_qty if sale is not None and reason is None else None
    return _variant(
        "passive", recipe, target, cost if reason is None else None, gross,
        sale, sum(requirements.values()), tax, reason is None, reason,
    )


def _validate_request(target: int, ticks: int, tax_rate: float) -> Decimal:
    """Reject invalid batch, tick and fractional tax inputs before any valuation."""
    if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
        raise ValueError("target_crafts must be a positive integer")
    if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 1:
        raise ValueError("undercut_ticks must be a positive integer")
    return _tax(tax_rate)


def _evaluate_validated_recipe(
    recipe_id: str, graph: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, tax_rate: float, ticks: int, expand: bool,
) -> CraftingArbitrageResult:
    """Build both execution styles for one already-validated recipe graph."""
    tax = _validate_request(target, ticks, tax_rate)
    if recipe_id not in graph:
        raise ValueError(f"unknown recipe_id: {recipe_id}")
    recipe = graph[recipe_id]
    needed = _requirements(recipe_id, graph, target, expand)
    maximum, bottleneck = _capacity(recipe, graph, books, target, expand)
    instant = _instant_quote(recipe, needed, books, target, tax, maximum, bottleneck)
    passive = _passive_quote(recipe, needed, books, target, tax, ticks)
    return CraftingArbitrageResult(
        recipe_id, recipe.output_name, target, maximum, bottleneck, instant, passive,
        instant.net_profit, instant.roi_pct, instant.gp_per_hour,
        instant.feasible, instant.reason,
    )


def evaluate_recipe(
    recipe_id: str, recipes: Mapping[str, CraftingRecipe], books: OrderBooks,
    target_crafts: int = 1, *, tax_rate: float = 0.01, undercut_ticks: int = 1,
    expand_intermediates: bool = True,
) -> CraftingArbitrageResult:
    """Evaluate one recipe against read-only core.py order-book snapshots."""
    graph = validate_recipe_graph(tuple(recipes.values()))
    return _evaluate_validated_recipe(
        recipe_id, graph, books, target_crafts, tax_rate, undercut_ticks,
        expand_intermediates,
    )


def _ranking_key(result: CraftingArbitrageResult) -> tuple[float, float, str]:
    """Sort feasible instant valuations first by hourly profit then net profit."""
    hourly = result.gp_per_hour if result.gp_per_hour is not None else float("-inf")
    profit = result.net_profit if result.net_profit is not None else float("-inf")
    return -hourly, -profit, result.recipe_id


def evaluate_recipes(
    recipes: Sequence[CraftingRecipe], books: OrderBooks, target_crafts: int = 1,
    *, tax_rate: float = 0.01, undercut_ticks: int = 1,
    expand_intermediates: bool = True,
) -> list[CraftingArbitrageResult]:
    """Evaluate a shared snapshot and rank by instant GP/hour, then net profit."""
    graph = validate_recipe_graph(recipes)
    results = [
        _evaluate_validated_recipe(
            key, graph, books, target_crafts, tax_rate, undercut_ticks,
            expand_intermediates,
        )
        for key in graph
    ]
    return sorted(results, key=_ranking_key)
