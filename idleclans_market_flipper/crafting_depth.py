"""Depth-first Decimal valuation primitives for multi-batch crafting analysis."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    _expanded_recipe_plan,
)

PathMode = Literal["direct", "expanded"]
FeasibilityFlag = Literal["GREEN", "YELLOW", "RED"]
TAX_ROUNDING_MODE = ROUND_HALF_UP
TAX_AGGREGATION_MODE: Literal["aggregate", "per_level"] = "aggregate"
MAX_UNBOUNDED_CRAFTS = 2**63 - 1


@dataclass(frozen=True)
class DepthPathEvaluation:
    """A reproducible quote for one recipe, batch size, and production path."""

    path: PathMode
    flag: FeasibilityFlag
    reason: str | None
    q_max_buy: int
    q_max_sell: int
    q_max_instant: int
    bottleneck_item: str | None
    bottleneck_side: Literal["buy", "sell"] | None
    cost_depth: Decimal | None
    cost_top1: Decimal | None
    delta_pct: Decimal | None
    gross_full: Decimal | None
    gross_instant: Decimal | None
    sold: int | None
    net_profit: Decimal | None
    net_profit_instant: Decimal | None
    roi_pct: Decimal | None
    gp_per_hour: float | None
    gp_per_hour_status: Literal["ok", "instant_craft"] | None
    fee: Decimal
    total_time: Decimal
    book_level_quality: dict[str, dict[str, dict[str, int | None | bool]]] = field(
        default_factory=dict
    )


def _as_decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite non-negative number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite non-negative number") from exc
    if not number.is_finite() or number < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return number


def _book_levels(
    item: str, books: Mapping[str, Mapping[str, Any]], side: str
) -> tuple[tuple[Decimal, int], ...]:
    """Normalize one side of a book; prices are Decimal and volumes are integers."""
    book = books.get(item)
    if book is None:
        return ()
    if not isinstance(book, Mapping):
        raise ValueError(f"{item} book must be an object")
    raw = book.get(side, ())
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError(f"{side} for {item} must be a sequence")
    levels: list[tuple[Decimal, int]] = []
    for index, row in enumerate(raw):
        if not isinstance(row, Mapping):
            raise ValueError(f"{side}[{index}] for {item} must be an object")
        price = _as_decimal(row.get("price"), f"{item}.{side}.price")
        if price <= 0:
            raise ValueError(f"{item}.{side}.price must be greater than zero")
        quantity = _as_decimal(row.get("quantity"), f"{item}.{side}.quantity")
        if quantity != quantity.to_integral_value():
            raise ValueError(f"{item}.{side}.quantity must be an integer")
        if quantity <= 0:
            raise ValueError(f"{item}.{side}.quantity must be greater than zero")
        units = int(quantity)
        levels.append((price, units))
    levels.sort(key=lambda level: level[0], reverse=side == "buy_levels")
    return tuple(levels)


def _book_quality(
    items: Sequence[str], books: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, dict[str, int | None | bool]]]:
    """Count accepted and rejected rows for both sides of every required book."""
    quality: dict[str, dict[str, dict[str, int | None | bool]]] = {}
    for item in items:
        book = books.get(item)
        quality[item] = {}
        for side in ("sell_levels", "buy_levels"):
            raw = (
                book.get(side, ())
                if isinstance(book, Mapping)
                else None if book is not None else ()
            )
            if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
                quality[item][side] = {
                    "input_count": None, "accepted_count": 0,
                    "rejected_count": None, "invalid_shape": True,
                }
                continue
            accepted = rejected = 0
            for row in raw:
                if not isinstance(row, Mapping):
                    rejected += 1
                    continue
                try:
                    price = _as_decimal(row.get("price"), f"{item}.{side}.price")
                    quantity = _as_decimal(
                        row.get("quantity"), f"{item}.{side}.quantity"
                    )
                    if (
                        price <= 0
                        or quantity <= 0
                        or quantity != quantity.to_integral_value()
                    ):
                        rejected += 1
                    else:
                        accepted += 1
                except ValueError:
                    rejected += 1
            side_quality: dict[str, int | None | bool] = {
                "input_count": len(raw), "accepted_count": accepted,
                "rejected_count": rejected, "invalid_shape": False,
            }
            reported = book.get("level_quality") if isinstance(book, Mapping) else None
            if isinstance(reported, Mapping):
                reported_side = reported.get(side)
                if isinstance(reported_side, Mapping):
                    for key in ("input_count", "accepted_count", "rejected_count"):
                        if key in reported_side:
                            side_quality[key] = reported_side[key]
                    side_quality["invalid_shape"] = bool(
                        reported_side.get("invalid_shape", False)
                    )
            quality[item][side] = side_quality
    return quality


def _depth(item: str, books: Mapping[str, Mapping[str, Any]], side: str) -> int:
    return sum(quantity for _, quantity in _book_levels(item, books, side))


def _output_name(recipe: CraftingRecipe | str) -> str:
    return recipe.output_name if isinstance(recipe, CraftingRecipe) else recipe


def _direct_requirements(recipe: CraftingRecipe, crafts: int) -> dict[str, int]:
    requirements: dict[str, int] = {}
    for ingredient in recipe.inputs:
        requirements[ingredient.name] = (
            requirements.get(ingredient.name, 0) + ingredient.qty * crafts
        )
    return requirements


def _required_items(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    crafts: int,
    path: PathMode,
) -> dict[str, int]:
    if path == "direct":
        return _direct_requirements(recipe, crafts)
    return _expanded_recipe_plan(recipe.recipe_id, graph, crafts)[1]


def _book_reason(
    items: Sequence[str], books: Mapping[str, Mapping[str, Any]]
) -> str | None:
    for item in items:
        book = books.get(item)
        if book is not None and not isinstance(book, Mapping):
            return f"invalid_book:{item}"
        if isinstance(book, Mapping) and book.get("tradeable") is False:
            return f"nontradeable:{item}"
    for item in items:
        book = books.get(item)
        if book is None:
            return f"no_book:{item}"
        if not book.get("sell_levels") and not book.get("buy_levels"):
            return f"no_book:{item}"
    return None


def _well_defined(
    items: Sequence[str], books: Mapping[str, Mapping[str, Any]]
) -> str | None:
    quality = _book_quality(items, books)
    for item in items:
        for side in ("sell_levels", "buy_levels"):
            side_quality = quality[item][side]
            rejected = side_quality["rejected_count"]
            if (
                side_quality["invalid_shape"]
                or rejected is None
                or rejected > 0
            ):
                return f"invalid_book:{item}"
        try:
            _book_levels(item, books, "sell_levels")
            _book_levels(item, books, "buy_levels")
        except ValueError:
            return f"invalid_book:{item}"
    return None


def cost_and_fill(
    m: str, Q: int, books: Mapping[str, Mapping[str, Any]]
) -> tuple[Decimal, int]:
    """Sweep up to Q units from best-to-worst asks and return cost and filled units."""
    if isinstance(Q, bool) or not isinstance(Q, int) or Q < 0:
        raise ValueError("Q must be a non-negative integer")
    if Q == 0:
        return Decimal("0"), 0
    remaining = Q
    cost = Decimal("0")
    for price, quantity in _book_levels(m, books, "sell_levels"):
        taken = min(remaining, quantity)
        cost += price * taken
        remaining -= taken
        if remaining == 0:
            break
    return cost, Q - remaining


def revenue_instant(
    R: CraftingRecipe | str,
    V: int,
    books: Mapping[str, Mapping[str, Any]],
) -> tuple[Decimal | None, Decimal, int]:
    """Sweep bids; the first value is None when the requested output cannot be sold."""
    if isinstance(V, bool) or not isinstance(V, int) or V < 0:
        raise ValueError("V must be a non-negative integer")
    if V == 0:
        return Decimal("0"), Decimal("0"), 0
    gross = Decimal("0")
    sold = 0
    for price, quantity in _book_levels(_output_name(R), books, "buy_levels"):
        taken = min(V - sold, quantity)
        gross += price * taken
        sold += taken
        if sold == V:
            break
    return (gross if sold == V else None), gross, sold


def tax(
    gross: Decimal | Sequence[Decimal],
    tax_rate: Decimal | float,
    mode: Literal["aggregate", "per_level"] | None = None,
    rounding: str | None = None,
) -> Decimal:
    """Tax gross revenue using aggregate or per-level whole-GP rounding."""
    mode = TAX_AGGREGATION_MODE if mode is None else mode
    rounding = TAX_ROUNDING_MODE if rounding is None else rounding
    rate = _as_decimal(tax_rate, "tax_rate")
    if rate > 1:
        raise ValueError("tax_rate must be in the range 0..1")
    values = (gross,) if isinstance(gross, Decimal) else tuple(gross)
    amounts = tuple(_as_decimal(value, "gross") for value in values)
    if mode == "aggregate":
        taxable = sum(amounts, Decimal("0")) * rate
        return taxable.quantize(Decimal("1"), rounding=rounding)
    if mode == "per_level":
        return sum(
            (
                (amount * rate).quantize(Decimal("1"), rounding=rounding)
                for amount in amounts
            ),
            Decimal("0"),
        )
    raise ValueError("mode must be 'aggregate' or 'per_level'")


def q_max_buy_direct(
    R: CraftingRecipe, books: Mapping[str, Mapping[str, Any]]
) -> tuple[int, str | None]:
    """Return the maximum direct craft count covered by all visible ask depth."""
    totals: dict[str, int] = {}
    for ingredient in R.inputs:
        totals[ingredient.name] = totals.get(ingredient.name, 0) + ingredient.qty
    if not totals:
        return MAX_UNBOUNDED_CRAFTS, None
    capacities = {
        item: _depth(item, books, "sell_levels") // quantity
        for item, quantity in totals.items()
    }
    bottleneck = min(capacities, key=lambda item: (capacities[item], item))
    return capacities[bottleneck], bottleneck


def q_max_buy_expanded(
    R: CraftingRecipe,
    G: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
) -> tuple[int, str | None]:
    """Find the expanded DAG buy limit by binary-searching monotonic leaf demand."""
    leaves = _expanded_recipe_plan(R.recipe_id, G, 1)[1]
    if not leaves:
        return MAX_UNBOUNDED_CRAFTS, None
    capacities: dict[str, int] = {}
    for leaf in sorted(leaves):
        depth = _depth(leaf, books, "sell_levels")
        low, high = 0, max(1, depth)
        while (
            _expanded_recipe_plan(R.recipe_id, G, high)[1].get(leaf, 0) <= depth
            and high < MAX_UNBOUNDED_CRAFTS // 2
        ):
            low, high = high, high * 2
        while low < high:
            middle = (low + high + 1) // 2
            required = _expanded_recipe_plan(R.recipe_id, G, middle)[1].get(
                leaf, 0
            )
            if required <= depth:
                low = middle
            else:
                high = middle - 1
        capacities[leaf] = low
    bottleneck = min(capacities, key=lambda item: (capacities[item], item))
    return capacities[bottleneck], bottleneck


def q_max_sell(R: CraftingRecipe, books: Mapping[str, Mapping[str, Any]]) -> int:
    """Return the number of full craft actions covered by the visible output bids."""
    return _depth(R.output_name, books, "buy_levels") // R.output_qty


def classify_flag(
    R: CraftingRecipe,
    q: int,
    books: Mapping[str, Mapping[str, Any]],
    *,
    G: Mapping[str, CraftingRecipe] | None = None,
    path: PathMode = "direct",
) -> FeasibilityFlag:
    """Classify a path strictly from tradability, book validity, and visible depth."""
    if isinstance(q, bool) or not isinstance(q, int) or q < 1:
        raise ValueError("q must be a positive integer")
    graph = G or {R.recipe_id: R}
    required = _required_items(R, graph, q, path)
    items = tuple(dict.fromkeys((*required.keys(), R.output_name)))
    if _book_reason(items, books) or _well_defined(items, books):
        return "RED"
    buy_limit, _ = (
        q_max_buy_direct(R, books)
        if path == "direct"
        else q_max_buy_expanded(R, graph, books)
    )
    sell_limit = q_max_sell(R, books)
    if q > buy_limit:
        return "RED"
    if q > sell_limit:
        return "YELLOW"
    return "GREEN"


def compute_gp_per_hour(
    profit: Decimal, total_time: Decimal
) -> tuple[float | None, Literal["ok", "instant_craft"]]:
    """Return finite GP/hour, or an explicit instant-craft status at zero time."""
    if total_time < 0:
        raise ValueError("total_craft_time_seconds < 0 — DAG validation error")
    if total_time == 0:
        return None, "instant_craft"
    hourly = Decimal(profit) * Decimal(3600) / Decimal(total_time)
    return float(hourly), "ok"


def _fees_and_time(
    R: CraftingRecipe,
    G: Mapping[str, CraftingRecipe],
    q: int,
    path: PathMode,
) -> tuple[Decimal, Decimal]:
    if path == "direct":
        return (
            _as_decimal(R.crafting_fee, "crafting_fee") * q,
            _as_decimal(R.craft_time_seconds, "craft_time_seconds") * q,
        )
    counts, _ = _expanded_recipe_plan(R.recipe_id, G, q)
    fee = sum(
        (
            _as_decimal(G[key].crafting_fee, "crafting_fee") * count
            for key, count in counts.items()
        ),
        Decimal("0"),
    )
    duration = sum(
        (
            _as_decimal(G[key].craft_time_seconds, "craft_time_seconds") * count
            for key, count in counts.items()
        ),
        Decimal("0"),
    )
    return fee, duration


def _top1_cost(
    requirements: Mapping[str, int], books: Mapping[str, Mapping[str, Any]]
) -> Decimal | None:
    total = Decimal("0")
    for item, quantity in requirements.items():
        levels = _book_levels(item, books, "sell_levels")
        if not levels:
            return None
        total += levels[0][0] * quantity
    return total


def _bid_level_proceeds(
    item: str, quantity: int, books: Mapping[str, Mapping[str, Any]]
) -> tuple[Decimal, ...]:
    remaining = quantity
    parts: list[Decimal] = []
    for price, available in _book_levels(item, books, "buy_levels"):
        taken = min(remaining, available)
        if taken:
            parts.append(price * taken)
            remaining -= taken
        if remaining == 0:
            break
    return tuple(parts)



def _path_limits_and_flag(
    R: CraftingRecipe,
    G: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
    q: int,
    path: PathMode,
    requirements: Mapping[str, int],
) -> tuple[
    FeasibilityFlag, str | None, int, int, int, str | None,
    Literal["buy", "sell"] | None,
]:
    items = tuple(dict.fromkeys((*requirements.keys(), R.output_name)))
    reason = _book_reason(items, books) or _well_defined(items, books)
    if reason is not None and reason.startswith("invalid_book:"):
        invalid_item = reason.partition(":")[2]
        return "RED", reason, 0, 0, 0, invalid_item or None, None
    q_buy, buy_item = (
        q_max_buy_direct(R, books)
        if path == "direct"
        else q_max_buy_expanded(R, G, books)
    )
    q_sell = q_max_sell(R, books)
    q_instant = min(q_buy, q_sell)
    bottleneck_side: Literal["buy", "sell"] = (
        "buy" if q_buy <= q_sell else "sell"
    )
    bottleneck = buy_item if bottleneck_side == "buy" else R.output_name
    if reason is None and q > q_buy:
        reason = f"insufficient_ask:{buy_item or 'input'}"
    elif reason is None and q > q_sell:
        reason = f"insufficient_bid:{R.output_name}"
    if reason is not None and reason.startswith(
        ("nontradeable:", "no_book:", "invalid_book:", "insufficient_ask:")
    ):
        flag: FeasibilityFlag = "RED"
    elif q > q_buy:
        flag = "RED"
    elif q > q_sell:
        flag = "YELLOW"
    else:
        flag = "GREEN"
    return flag, reason, q_buy, q_sell, q_instant, bottleneck, bottleneck_side


def _cost_metrics(
    requirements: Mapping[str, int],
    books: Mapping[str, Mapping[str, Any]],
) -> tuple[Decimal | None, Decimal | None, Decimal | None, bool]:
    cost = Decimal("0")
    buy_complete = True
    for item, needed in requirements.items():
        part, filled = cost_and_fill(item, needed, books)
        cost += part
        buy_complete = buy_complete and filled == needed
    if not buy_complete:
        return None, None, None, False
    top1 = _top1_cost(requirements, books)
    delta = (
        (cost - top1) / top1 * Decimal("100")
        if top1 is not None and top1 > 0
        else None
    )
    return cost, top1, delta, True


def _revenue_metrics(
    R: CraftingRecipe,
    q: int,
    books: Mapping[str, Mapping[str, Any]],
    tax_rate: Decimal | float,
    cost: Decimal,
    fee: Decimal,
    buy_complete: bool,
) -> tuple[Decimal | None, Decimal, int, Decimal | None]:
    output_quantity = q * R.output_qty
    gross_full, gross_instant, sold = revenue_instant(R, output_quantity, books)
    bid_parts = _bid_level_proceeds(R.output_name, output_quantity, books)
    rate = _as_decimal(tax_rate, "tax_rate")
    tax_amount = tax(
        gross_instant if TAX_AGGREGATION_MODE == "aggregate" else bid_parts,
        rate,
        TAX_AGGREGATION_MODE,
        TAX_ROUNDING_MODE,
    )
    net_instant = (
        gross_instant - tax_amount - cost - fee if buy_complete else None
    )
    return gross_full, gross_instant, sold, net_instant


def _profit_metrics(
    net_profit: Decimal | None,
    cost: Decimal | None,
    fee: Decimal,
    total_time: Decimal,
) -> tuple[Decimal | None, float | None, Literal["ok", "instant_craft"] | None]:
    if net_profit is None:
        return None, None, None
    capital = (cost or Decimal("0")) + fee
    roi = net_profit / capital * Decimal("100") if capital > 0 else None
    hourly, status = compute_gp_per_hour(net_profit, total_time)
    return roi, hourly, status


def evaluate_depth_path(
    R: CraftingRecipe,
    G: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
    q: int,
    path: PathMode,
    tax_rate: Decimal | float,
) -> DepthPathEvaluation:
    """Calculate a complete path quote with hard GREEN/YELLOW/RED semantics."""
    if isinstance(q, bool) or not isinstance(q, int) or q < 1:
        raise ValueError("q must be a positive integer")
    requirements = _required_items(R, G, q, path)
    items = tuple(dict.fromkeys((*requirements.keys(), R.output_name)))
    book_quality = _book_quality(items, books)
    (
        flag, reason, q_buy, q_sell, q_instant, bottleneck, bottleneck_side
    ) = _path_limits_and_flag(R, G, books, q, path, requirements)
    if flag == "RED" and reason is not None and reason.startswith("invalid_book:"):
        fee, duration = _fees_and_time(R, G, q, path)
        return DepthPathEvaluation(
            path=path,
            flag=flag,
            reason=reason,
            q_max_buy=q_buy,
            q_max_sell=q_sell,
            q_max_instant=q_instant,
            bottleneck_item=bottleneck,
            bottleneck_side=bottleneck_side,
            cost_depth=None,
            cost_top1=None,
            delta_pct=None,
            gross_full=None,
            gross_instant=None,
            sold=None,
            net_profit=None,
            net_profit_instant=None,
            roi_pct=None,
            gp_per_hour=None,
            gp_per_hour_status=None,
            fee=fee,
            total_time=duration,
            book_level_quality=book_quality,
        )
    fee, duration = _fees_and_time(R, G, q, path)
    cost_depth, top1, delta, buy_complete = _cost_metrics(requirements, books)
    cost_for_profit = cost_depth if cost_depth is not None else Decimal("0")
    gross_full, gross_instant, sold, net_instant = _revenue_metrics(
        R, q, books, tax_rate, cost_for_profit, fee, buy_complete
    )
    net_profit = net_instant if flag == "GREEN" else None
    roi, hourly, hourly_status = _profit_metrics(
        net_profit, cost_depth, fee, duration
    )
    return DepthPathEvaluation(
        path=path,
        flag=flag,
        reason=reason,
        q_max_buy=q_buy,
        q_max_sell=q_sell,
        q_max_instant=q_instant,
        bottleneck_item=bottleneck,
        bottleneck_side=bottleneck_side,
        cost_depth=cost_depth,
        cost_top1=top1,
        delta_pct=delta,
        gross_full=gross_full,
        gross_instant=gross_instant,
        sold=sold,
        net_profit=net_profit,
        net_profit_instant=net_instant,
        roi_pct=roi,
        gp_per_hour=hourly,
        gp_per_hour_status=hourly_status,
        fee=fee,
        total_time=duration,
        book_level_quality=book_quality,
    )
