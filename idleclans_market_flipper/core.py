"""Pure parsing and analysis functions for the Market Flipper prototype."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any


def is_number(value: Any) -> bool:
    """Return whether value is a finite numeric scalar, excluding bool."""
    return (
        isinstance(value, (int, float, Decimal))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def positive_number(value: Any) -> bool:
    """Return whether value is a finite number greater than zero."""
    return is_number(value) and float(value) > 0


def nonnegative_number(value: Any) -> bool:
    """Return whether value is a finite number greater than or equal to zero."""
    return is_number(value) and float(value) >= 0


def valid_item_id(value: Any) -> int | None:
    """Normalize a non-negative integer item ID, or return None when invalid."""
    if isinstance(value, bool):
        return None
    try:
        item_id = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if str(item_id) != str(value).strip() and not isinstance(value, int):
        return None
    return item_id if item_id >= 0 else None


def parse_market_settings(payload: Any) -> dict[str, Any]:
    """Validate market settings and normalize the fields used by the scanner."""
    if not isinstance(payload, dict):
        raise ValueError("Market settings response must be a JSON object.")
    tax = payload.get("sellTaxPercentage")
    if tax is None or not nonnegative_number(tax) or float(tax) > 100:
        raise ValueError(
            "Market settings must contain sellTaxPercentage in range 0..100."
        )

    result: dict[str, Any] = {"sell_tax_percentage": float(tax)}
    for source, target in (
        ("maxOfferSlotsFree", "max_offer_slots_free"),
        ("maxOfferSlotsPremium", "max_offer_slots_premium"),
    ):
        value = payload.get(source)
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(
                    f"{source} must be a non-negative integer when present."
                )
            result[target] = value
    return result


def parse_catalog(payload: Any) -> dict[int, dict[str, Any]]:
    """Build an item-ID keyed catalog from the API metadata array."""
    if not isinstance(payload, list) or not payload:
        raise ValueError("Items metadata response must be a non-empty JSON array.")
    catalog: dict[int, dict[str, Any]] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        item_id = valid_item_id(row.get("id"))
        if item_id is None:
            continue
        catalog[item_id] = {
            "item_id": item_id,
            "name": str(row.get("name") or f"Item #{item_id}"),
            "tradeable": row.get("tradeable"),
            "discontinued": row.get("discontinued"),
        }
    if not catalog:
        raise ValueError("Items metadata response contains no valid item IDs.")
    return catalog


def parse_activity_summary(payload: Any) -> dict[int, dict[str, Any]]:
    """Parse 24h activity; tradeVolume is the total number of item units traded."""
    if isinstance(payload, dict):
        rows = [(key, value) for key, value in payload.items()]
    elif isinstance(payload, list):
        rows = [(None, value) for value in payload]
    else:
        raise ValueError(
            "Market summary must be an object keyed by item ID or an array."
        )

    activity: dict[int, dict[str, Any]] = {}
    for key, row in rows:
        if not isinstance(row, dict):
            continue
        item_id = valid_item_id(row.get("itemId", key))
        volume = row.get("tradeVolume")
        if item_id is None or volume is None or not nonnegative_number(volume):
            continue
        activity[item_id] = {
            "trade_volume_1d_raw": float(volume),
            "last_trade_timestamp": row.get("lastTradeTimestamp"),
            "max_trade_price": (
                row.get("maxTradePrice")
                if positive_number(row.get("maxTradePrice"))
                else None
            ),
            "trade_volume_unit": "items",
        }
    if not activity:
        raise ValueError("Market summary contains no valid item tradeVolume values.")
    return activity


def _normalize_offer_levels_with_quality(
    raw: Any, *, side: str
) -> tuple[list[dict[str, float]], dict[str, int]]:
    """Normalize levels and count every accepted or rejected input row."""
    if not isinstance(raw, list):
        raise ValueError(f"{side} offer levels must be a JSON array.")
    quality = {
        "input_count": len(raw),
        "accepted_count": 0,
        "rejected_count": 0,
    }
    levels: list[dict[str, float]] = []
    for row in raw:
        if not isinstance(row, dict):
            quality["rejected_count"] += 1
            continue
        price = row.get("key")
        quantity = row.get("value")
        if (
            price is None
            or quantity is None
            or not positive_number(price)
            or not positive_number(quantity)
        ):
            quality["rejected_count"] += 1
            continue
        levels.append({"price": float(price), "quantity": float(quantity)})
        quality["accepted_count"] += 1
    levels.sort(key=lambda item: item["price"], reverse=(side == "buy"))
    if raw and not levels:
        raise ValueError(
            f"{side} offer levels are non-empty but contain no valid price/quantity pairs."
        )
    return levels, quality


def normalize_offer_levels(raw: Any, *, side: str) -> list[dict[str, float]]:
    """Validate and sort price/quantity levels in best-price-first order."""
    levels, _ = _normalize_offer_levels_with_quality(raw, side=side)
    return levels


def parse_depth_payload(payload: Any, *, expected_item_id: int) -> dict[str, Any]:
    """Validate one order-book response and preserve missing sides as empty."""
    if not isinstance(payload, dict):
        raise ValueError("Comprehensive-depth response must be a JSON object.")
    if (
        "lowestSellPricesWithVolume" not in payload
        or "highestBuyPricesWithVolume" not in payload
    ):
        raise ValueError("Comprehensive-depth response is missing offer-level arrays.")
    response_item_id = valid_item_id(payload.get("itemId"))
    if response_item_id is not None and response_item_id != expected_item_id:
        raise ValueError(
            f"Comprehensive-depth response itemId {response_item_id} does not match requested {expected_item_id}."
        )
    sells, sell_quality = _normalize_offer_levels_with_quality(
        payload["lowestSellPricesWithVolume"], side="sell"
    )
    buys, buy_quality = _normalize_offer_levels_with_quality(
        payload["highestBuyPricesWithVolume"], side="buy"
    )
    rejected_levels = (
        sell_quality["rejected_count"] + buy_quality["rejected_count"]
    )
    return {
        "item_id": expected_item_id,
        "depth_status": "incomplete"
        if rejected_levels
        else "ok"
        if sells and buys
        else "partial"
        if sells or buys
        else "empty",
        "level_quality": {"sell": sell_quality, "buy": buy_quality},
        "sell_levels": sells,
        "buy_levels": buys,
        "average_price_1d": (
            payload.get("averagePrice1Day")
            if positive_number(payload.get("averagePrice1Day"))
            else None
        ),
        "average_price_7d": (
            payload.get("averagePrice7Days")
            if positive_number(payload.get("averagePrice7Days"))
            else None
        ),
        "average_price_30d": (
            payload.get("averagePrice30Days")
            if positive_number(payload.get("averagePrice30Days"))
            else None
        ),
        "trade_volume_1d_comprehensive_raw": (
            float(payload["tradeVolume1Day"])
            if nonnegative_number(payload.get("tradeVolume1Day"))
            else None
        ),
    }


def _quantity_at_price(levels: list[dict[str, float]], price: float | None) -> float:
    if price is None:
        return 0.0
    return sum(level["quantity"] for level in levels if level["price"] == price)


def _sweep_levels(levels: list[dict[str, float]], quantity: int) -> dict[str, Any]:
    """Estimate how a taker order would consume the returned visible levels."""
    remaining = Decimal(quantity)
    filled = Decimal("0")
    gross_value = Decimal("0")
    for level in levels:
        available = Decimal(str(level["quantity"]))
        take = min(remaining, available)
        if take <= 0:
            continue
        filled += take
        gross_value += Decimal(str(level["price"])) * take
        remaining -= take
        if remaining <= 0:
            break
    complete = remaining <= 0
    return {
        "filled_quantity": float(filled),
        "unfilled_quantity": float(max(Decimal("0"), remaining)),
        "gross_value_for_visible_fill": float(gross_value),
        "average_price_for_visible_fill": (
            float(gross_value / filled) if filled > 0 else None
        ),
        "complete_for_requested_quantity": complete,
    }


def _fill_estimate(sweep: dict[str, Any], quantity: int) -> dict[str, Any]:
    """Describe visible quantity coverage without predicting a future fill."""
    filled = sweep["filled_quantity"]
    return {
        "requested_quantity": quantity,
        "visible_fill_quantity": filled,
        "unfilled_quantity": sweep["unfilled_quantity"],
        "visible_fill_ratio": min(1.0, filled / quantity),
        "average_execution_price": sweep["average_price_for_visible_fill"],
        "gross_value_for_visible_fill": sweep["gross_value_for_visible_fill"],
        "fully_covered_by_visible_levels": sweep["complete_for_requested_quantity"],
    }


def _priority_passive(
    *,
    best_bid: dict[str, float] | None,
    best_ask: dict[str, float] | None,
    quantity: int,
    sell_tax_percentage: float,
    undercut_ticks: int,
) -> dict[str, Any]:
    """Calculate a passive priority quote without crossing the visible spread."""
    result: dict[str, Any] = {
        "undercut_ticks": undercut_ticks,
        "quantity": quantity,
        "priority_buy_price": None,
        "priority_sell_price": None,
        "required_capital": None,
        "gross_revenue": None,
        "net_revenue_after_tax": None,
        "net_profit": None,
        "net_roi_pct": None,
        "viable": False,
        "profitable": False,
        "reason": None,
    }
    if undercut_ticks == 0:
        result["reason"] = "disabled"
        return result
    if best_bid is None or best_ask is None:
        result["reason"] = "incomplete_book"
        return result

    buy_price = Decimal(str(best_bid["price"])) + Decimal(undercut_ticks)
    sell_price = Decimal(str(best_ask["price"])) - Decimal(undercut_ticks)
    result["priority_buy_price"] = float(buy_price)
    result["priority_sell_price"] = float(sell_price)
    if buy_price >= sell_price:
        result["reason"] = "spread_too_narrow"
        return result

    required_capital = buy_price * Decimal(quantity)
    gross_revenue = sell_price * Decimal(quantity)
    tax_fraction = Decimal(str(sell_tax_percentage)) / Decimal("100")
    net_revenue = gross_revenue * (Decimal("1") - tax_fraction)
    net_profit = net_revenue - required_capital
    result.update(
        {
            "required_capital": float(required_capital),
            "gross_revenue": float(gross_revenue),
            "net_revenue_after_tax": float(net_revenue),
            "net_profit": float(net_profit),
            "net_roi_pct": float(net_profit / required_capital * Decimal("100")),
            "viable": True,
            "profitable": net_profit > 0,
            "reason": None if net_profit > 0 else "non_positive_after_tax",
        }
    )
    return result


def _execution_liquidity_status(
    *,
    depth_status: str,
    has_asks: bool,
    has_bids: bool,
    entry_complete: bool,
    exit_complete: bool,
) -> str:
    if depth_status == "incomplete" or not has_asks or not has_bids:
        return "incomplete_book"
    if entry_complete and exit_complete:
        return "sufficient_visible_liquidity"
    return "liquidity_limited"


def _execution_opportunity_classification(
    liquidity_status: str,
    opportunity_status: str,
) -> str:
    if liquidity_status == "incomplete_book":
        return "incomplete_book"
    if opportunity_status == "positive_after_tax":
        if liquidity_status == "sufficient_visible_liquidity":
            return "positive_reference_with_sufficient_visible_liquidity"
        return "positive_reference_liquidity_limited"
    if liquidity_status == "sufficient_visible_liquidity":
        return "non_positive_reference_with_sufficient_visible_liquidity"
    return "non_positive_reference_liquidity_limited"


def _execution_net_result(
    *,
    depth_status: str,
    entry_complete: bool,
    exit_complete: bool,
    buy_sweep: dict[str, Any],
    sell_sweep: dict[str, Any],
    sell_tax_percentage: float,
) -> tuple[float | None, float | None]:
    if depth_status == "incomplete" or not entry_complete or not exit_complete:
        return None, None

    entry_cost = Decimal(str(buy_sweep["gross_value_for_visible_fill"]))
    exit_proceeds = Decimal(str(sell_sweep["gross_value_for_visible_fill"]))
    tax_fraction = Decimal(str(sell_tax_percentage)) / Decimal("100")
    net_pnl_decimal = exit_proceeds * (Decimal("1") - tax_fraction) - entry_cost
    return (
        float(net_pnl_decimal),
        float(net_pnl_decimal / entry_cost * Decimal("100")),
    )


def _execution_feasibility(
    *,
    quantity: int,
    depth_status: str,
    has_asks: bool,
    has_bids: bool,
    opportunity_status: str,
    buy_sweep: dict[str, Any],
    sell_sweep: dict[str, Any],
    sell_tax_percentage: float,
) -> dict[str, Any]:
    """Assess snapshot depth and marketable-sweep prices, not passive fill probability."""
    entry_complete = buy_sweep["complete_for_requested_quantity"]
    exit_complete = sell_sweep["complete_for_requested_quantity"]
    limiting_sides: list[str] = []

    if not has_asks or not entry_complete:
        limiting_sides.append("entry")
    if not has_bids or not exit_complete:
        limiting_sides.append("exit")

    liquidity_status = _execution_liquidity_status(
        depth_status=depth_status,
        has_asks=has_asks,
        has_bids=has_bids,
        entry_complete=entry_complete,
        exit_complete=exit_complete,
    )
    classification = _execution_opportunity_classification(
        liquidity_status, opportunity_status
    )
    net_pnl, net_margin = _execution_net_result(
        depth_status=depth_status,
        entry_complete=entry_complete,
        exit_complete=exit_complete,
        buy_sweep=buy_sweep,
        sell_sweep=sell_sweep,
        sell_tax_percentage=sell_tax_percentage,
    )

    return {
        "liquidity_status": liquidity_status,
        "opportunity_classification": classification,
        "requested_quantity": quantity,
        "entry_fill_estimate": _fill_estimate(buy_sweep, quantity),
        "exit_fill_estimate": _fill_estimate(sell_sweep, quantity),
        "estimated_entry_price": buy_sweep["average_price_for_visible_fill"],
        "estimated_exit_price": sell_sweep["average_price_for_visible_fill"],
        "estimated_net_pnl_after_tax": net_pnl,
        "estimated_net_margin_pct_after_tax": net_margin,
        "limiting_sides": limiting_sides,
        "depth_status": depth_status,
        "execution_mode": "immediate_marketable_sweep",
        "fill_basis": "visible_levels_in_one_point_in_time_snapshot",
        "visible_depth_covers_requested_quantity": (
            entry_complete and exit_complete
            if depth_status != "incomplete" and has_asks and has_bids
            else None
        ),
        "is_fill_probability": False,
        "is_realized_trade": False,
    }


def _validate_analysis_inputs(
    sell_tax_percentage: float,
    quantities: tuple[int, ...],
    undercut_ticks: int,
) -> None:
    if (
        isinstance(undercut_ticks, bool)
        or not isinstance(undercut_ticks, int)
        or undercut_ticks < 0
    ):
        raise ValueError("undercut_ticks must be a non-negative integer.")
    if not nonnegative_number(sell_tax_percentage) or float(sell_tax_percentage) > 100:
        raise ValueError("sell_tax_percentage must be in range 0..100.")
    if not quantities or any(
        isinstance(q, bool) or not isinstance(q, int) or q <= 0 for q in quantities
    ):
        raise ValueError("quantities must contain positive integers.")


def _level_value(level: dict[str, float] | None, key: str) -> float | None:
    return level[key] if level is not None else None


def _initial_reference_prices(
    best_bid: dict[str, float] | None,
    best_ask: dict[str, float] | None,
) -> dict[str, float | None]:
    return {
        "best_bid_price": _level_value(best_bid, "price"),
        "best_ask_price": _level_value(best_ask, "price"),
        "raw_spread_absolute": None,
        "raw_spread_pct": None,
        "passive_buy_limit_price": _level_value(best_bid, "price"),
        "passive_sell_limit_price": _level_value(best_ask, "price"),
        "passive_net_profit_per_unit_after_tax": None,
        "passive_net_margin_pct_after_tax": None,
    }


def _initial_order_book_result(
    *,
    item_id: int,
    name: str,
    depth: dict[str, Any],
    activity: dict[str, Any] | None,
    sells: list[dict[str, float]],
    buys: list[dict[str, float]],
    best_bid: dict[str, float] | None,
    best_ask: dict[str, float] | None,
) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "name": name,
        "depth_status": depth["depth_status"],
        "level_quality": depth.get("level_quality"),
        "best_ask_price": _level_value(best_ask, "price"),
        "best_ask_quantity": _level_value(best_ask, "quantity"),
        "best_bid_price": _level_value(best_bid, "price"),
        "best_bid_quantity": _level_value(best_bid, "quantity"),
        "sell_tax_percentage": float(depth.get("sell_tax_percentage", 0) or 0),
        "trade_volume_1d_raw": (activity or {}).get("trade_volume_1d_raw"),
        "trade_volume_unit": (activity or {}).get("trade_volume_unit"),
        "last_trade_timestamp": (activity or {}).get("last_trade_timestamp"),
        "visible_ask_depth_quantity_returned": sum(
            level["quantity"] for level in sells
        ),
        "visible_bid_depth_quantity_returned": sum(level["quantity"] for level in buys),
        "visible_ask_levels": sells,
        "visible_bid_levels": buys,
        "reference_prices": _initial_reference_prices(best_bid, best_ask),
        "queue_pressure": {
            "buy_same_price_visible_quantity": _quantity_at_price(
                buys, _level_value(best_bid, "price")
            ),
            "sell_same_price_visible_quantity": _quantity_at_price(
                sells, _level_value(best_ask, "price")
            ),
            "buy_better_price_quantity_at_best_bid": (
                0.0 if best_bid is not None else None
            ),
            "sell_better_price_quantity_at_best_ask": (
                0.0 if best_ask is not None else None
            ),
            "same_price_priority": "unknown",
            "eta_estimate": None,
        },
        "quantity_scenarios": {},
    }


def _apply_reference_price_metrics(
    result: dict[str, Any],
    best_bid: dict[str, float] | None,
    best_ask: dict[str, float] | None,
    sell_tax_percentage: float,
) -> tuple[str, Decimal | None, float | None]:
    if result["depth_status"] == "incomplete":
        result.update(
            {
                "spread_pct": None,
                "net_profit_per_unit": None,
                "net_margin_pct": None,
            }
        )
        return "incomplete_book", None, None
    if best_ask is None or best_bid is None:
        result.update(
            {
                "spread_pct": None,
                "net_profit_per_unit": None,
                "net_margin_pct": None,
            }
        )
        return "incomplete_book", None, None

    ask_price = Decimal(str(best_ask["price"]))
    bid_price = Decimal(str(best_bid["price"]))
    tax_fraction = Decimal(str(sell_tax_percentage)) / Decimal("100")
    net_per_unit = ask_price * (Decimal("1") - tax_fraction) - bid_price
    spread_pct = (ask_price - bid_price) / bid_price * Decimal("100")
    margin_pct = net_per_unit / bid_price * Decimal("100")
    top_level_quantity = min(best_ask["quantity"], best_bid["quantity"])
    status = "positive_after_tax" if net_per_unit > 0 else "non_positive_after_tax"
    result["reference_prices"].update(
        {
            "raw_spread_absolute": float(ask_price - bid_price),
            "raw_spread_pct": float(spread_pct),
            "passive_net_profit_per_unit_after_tax": float(net_per_unit),
            "passive_net_margin_pct_after_tax": float(margin_pct),
        }
    )
    result.update(
        {
            "spread_pct": float(spread_pct),
            "net_profit_per_unit": float(net_per_unit),
            "net_margin_pct": float(margin_pct),
            "top_level_visible_quantity_both_sides": top_level_quantity,
        }
    )
    return status, net_per_unit, top_level_quantity


def _sweep_net_profit(
    buy_sweep: dict[str, Any],
    sell_sweep: dict[str, Any],
    sell_tax_percentage: float,
) -> float | None:
    if not (
        buy_sweep["complete_for_requested_quantity"]
        and sell_sweep["complete_for_requested_quantity"]
    ):
        return None
    net_sale = Decimal(str(sell_sweep["gross_value_for_visible_fill"])) * (
        Decimal("1") - Decimal(str(sell_tax_percentage)) / Decimal("100")
    )
    return float(
        net_sale - Decimal(str(buy_sweep["gross_value_for_visible_fill"]))
    )


def _coverage_value(
    top_level_quantity: float | None, quantity: int
) -> bool | None:
    return top_level_quantity >= quantity if top_level_quantity is not None else None


def _coverage_ratio(
    top_level_quantity: float | None, quantity: int
) -> float | None:
    return (
        min(1.0, top_level_quantity / quantity)
        if top_level_quantity is not None
        else None
    )


def _analyze_quantity_scenario(
    *,
    quantity: int,
    sells: list[dict[str, float]],
    buys: list[dict[str, float]],
    depth: dict[str, Any],
    best_bid: dict[str, float] | None,
    best_ask: dict[str, float] | None,
    opportunity_status: str,
    net_per_unit: Decimal | None,
    top_level_quantity: float | None,
    sell_tax_percentage: float,
    undercut_ticks: int,
) -> dict[str, Any]:
    buy_sweep = _sweep_levels(sells, quantity)
    sell_sweep = _sweep_levels(buys, quantity)
    complete = (
        depth["depth_status"] != "incomplete"
        and buy_sweep["complete_for_requested_quantity"]
        and sell_sweep["complete_for_requested_quantity"]
    )
    feasibility = _execution_feasibility(
        quantity=quantity,
        depth_status=depth["depth_status"],
        has_asks=best_ask is not None,
        has_bids=best_bid is not None,
        opportunity_status=opportunity_status,
        buy_sweep=buy_sweep,
        sell_sweep=sell_sweep,
        sell_tax_percentage=sell_tax_percentage,
    )
    return {
        "quantity": quantity,
        "potential_net_profit_passive_top1": (
            float(net_per_unit * Decimal(quantity))
            if net_per_unit is not None
            else None
        ),
        "top_level_visible_quantity_both_sides": top_level_quantity,
        "top_level_covers_quantity": _coverage_value(top_level_quantity, quantity),
        "top_level_coverage_ratio": _coverage_ratio(top_level_quantity, quantity),
        "immediate_book_sweep": {
            "buy_through_asks": buy_sweep,
            "sell_through_bids": sell_sweep,
            "complete_for_requested_quantity": complete,
            "potential_net_pnl_after_tax": (
                _sweep_net_profit(buy_sweep, sell_sweep, sell_tax_percentage)
                if depth["depth_status"] != "incomplete"
                else None
            ),
            "is_realized_trade": False,
        },
        "execution_feasibility": feasibility,
        "priority_passive": _priority_passive(
            best_bid=None if depth["depth_status"] == "incomplete" else best_bid,
            best_ask=None if depth["depth_status"] == "incomplete" else best_ask,
            quantity=quantity,
            sell_tax_percentage=sell_tax_percentage,
            undercut_ticks=undercut_ticks,
        ),
        "is_fill_probability": False,
    }


def analyze_order_book(
    *,
    item_id: int,
    name: str,
    depth: dict[str, Any],
    sell_tax_percentage: float,
    activity: dict[str, Any] | None = None,
    quantities: tuple[int, ...] = (1, 5, 10),
    undercut_ticks: int = 1,
) -> dict[str, Any]:
    """Compute passive Top 1 and priority quotes with visible-book estimates."""
    _validate_analysis_inputs(sell_tax_percentage, quantities, undercut_ticks)
    sells = depth["sell_levels"]
    buys = depth["buy_levels"]
    best_ask = sells[0] if sells else None
    best_bid = buys[0] if buys else None
    result = _initial_order_book_result(
        item_id=item_id,
        name=name,
        depth=depth,
        activity=activity,
        sells=sells,
        buys=buys,
        best_bid=best_bid,
        best_ask=best_ask,
    )
    result["sell_tax_percentage"] = float(sell_tax_percentage)
    opportunity_status, net_per_unit, top_level_quantity = (
        _apply_reference_price_metrics(
            result, best_bid, best_ask, sell_tax_percentage
        )
    )
    result["opportunity_status"] = opportunity_status
    result["quantity_scenarios"] = {
        str(quantity): _analyze_quantity_scenario(
            quantity=quantity,
            sells=sells,
            buys=buys,
            depth=depth,
            best_bid=best_bid,
            best_ask=best_ask,
            opportunity_status=opportunity_status,
            net_per_unit=net_per_unit,
            top_level_quantity=top_level_quantity,
            sell_tax_percentage=sell_tax_percentage,
            undercut_ticks=undercut_ticks,
        )
        for quantity in quantities
    }
    return result
