#!/usr/bin/env python3
"""Deterministic offline baseline replay for a frozen market snapshot.

This tool deliberately performs no API requests and calls no production side
effects. The committed fixture is synthetic and is only a technical smoke test,
not a historical profitability backtest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import market_scanner as scanner  # noqa: E402

DEFAULT_FIXTURE = (
    PROJECT_DIR / "tests" / "fixtures" / "replay" / "synthetic_market_snapshot.json"
)


def build_limitations(source_type: str, has_market_depth: bool) -> list[str]:
    """Describe the actual fixture provenance and available order-book evidence."""
    if source_type == "synthetic":
        provenance = (
            "The input data is synthetic and is only a deterministic technical fixture; "
            "it is not a captured API market snapshot."
        )
    elif source_type in {"captured_api", "api_capture", "live_api"}:
        provenance = (
            "The input is a captured API snapshot at one reference time, not a historical "
            "sequence of market states."
        )
    else:
        provenance = (
            f"The input declares source_type={source_type!r}; its provenance has not been "
            "classified by this tool and should be verified before interpreting results."
        )

    limitations = [
        provenance,
        "A price replay cannot prove an offer was fillable or that the assumed resale price was executable.",
        "The current scanner calculation does not enforce the strategy's 12-hour exit-time target; this is not an implemented filter.",
        "The replay itself does not call API, SQLite, Discord, or Uptime Kuma.",
    ]
    if has_market_depth:
        limitations.append(
            "Market-depth rows are observations captured separately per item; the book can change between requests and does not guarantee execution."
        )
        limitations.append(
            "The current baseline ranking does not use market_depth fields; a separate experimental candidate ranking is reported and does not change the baseline."
        )
    else:
        limitations.append(
            "This snapshot contains no successful market-depth observations, so executable bid prices and available order quantities cannot be evaluated."
        )
    return limitations


def _rejection_reason(
    item: dict[str, Any], policy: dict[str, Any], tax_pct: Any
) -> str | None:
    """Explain which current calculate_opportunity filter rejected a row."""
    buy = item.get("lowestSellPrice")
    avg_24h = item.get("dailyAveragePrice")
    if buy is None or not scanner.is_positive_number(buy):
        return "missing_or_invalid_lowest_sell_price"
    if avg_24h is None or not scanner.is_positive_number(avg_24h):
        return "missing_or_invalid_daily_average_price"
    volume = item.get("tradeVolume", 0)
    if volume is None or not scanner.is_nonnegative_number(volume):
        return "invalid_daily_volume"
    if float(volume) < float(policy["min_daily_volume"]):
        return "volume_below_minimum"
    if float(buy) < float(policy["min_buy_price"]):
        return "buy_price_below_minimum"
    if (
        tax_pct is None
        or not scanner.is_nonnegative_number(tax_pct)
        or float(tax_pct) > 100
    ):
        return "invalid_tax_percentage"
    avg_7d = item.get("averagePrice7d")
    if avg_7d is None or not scanner.is_positive_number(avg_7d):
        return "missing_or_invalid_7d_average"
    if float(avg_24h) > float(avg_7d) * float(policy["anti_pump_multiplier"]):
        return "anti_pump_filter"
    net_revenue = float(avg_24h) * (1.0 - float(tax_pct) / 100.0)
    margin_pct = ((net_revenue - float(buy)) / float(buy)) * 100.0
    if margin_pct < float(policy["min_profit_margin_pct"]):
        return "margin_below_minimum"
    return None


DEFAULT_EXECUTION_QUANTITIES = (1, 5, 10)
DEFAULT_MAX_SNAPSHOT_SKEW_SECONDS = 30.0


def _finite_positive(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and float(value) > 0
    )


def _parse_utc(value: Any):
    from datetime import UTC, datetime

    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def validate_snapshot_timing(
    metadata: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    max_skew_seconds: float = DEFAULT_MAX_SNAPSHOT_SKEW_SECONDS,
    max_data_age_seconds: float | None = None,
) -> dict[str, Any]:
    """Check that captured price and order-book observations form one time-coherent snapshot."""
    source_type = metadata.get("source_type")
    if source_type not in {"captured_api", "api_capture", "live_api"}:
        return {
            "status": "not_applicable",
            "passed": True,
            "max_allowed_skew_seconds": max_skew_seconds,
            "max_data_age_seconds": max_data_age_seconds,
            "wall_clock_age_seconds": None,
            "absolute_age_check_enabled": max_data_age_seconds is not None,
            "wall_clock_age_status": "not_applicable",
            "observed_span_seconds": None,
            "timestamp_count": 0,
            "errors": [],
        }

    errors: list[str] = []
    timestamps = []
    reference_time = _parse_utc(metadata.get("reference_time_utc"))
    if reference_time is None:
        errors.append("invalid_reference_time_utc")
    else:
        timestamps.append(reference_time)

    core = metadata.get("endpoint_response_received_utc")
    required_core = {
        "responses/market_settings.json",
        "responses/items_metadata.json",
        "responses/prices_latest.json",
        "responses/prices_summary_1d.json",
        "responses/prices_history_7d.json",
    }
    if not isinstance(core, dict) or not core:
        errors.append("missing_core_endpoint_timestamps")
    else:
        missing_core = required_core - set(core)
        if missing_core:
            errors.append(
                "missing_core_endpoint_timestamp:" + ",".join(sorted(missing_core))
            )
        for name, value in core.items():
            parsed = _parse_utc(value)
            if parsed is None:
                errors.append(f"invalid_core_timestamp:{name}")
            else:
                timestamps.append(parsed)

    depth_count = 0
    for row in rows:
        depth = row.get("market_depth")
        if not isinstance(depth, dict):
            continue
        depth_count += 1
        for field in ("request_started_utc", "response_received_utc"):
            parsed = _parse_utc(depth.get(field))
            if parsed is None:
                errors.append(f"invalid_depth_timestamp:{row.get('itemId')}:{field}")
            else:
                timestamps.append(parsed)
        started = _parse_utc(depth.get("request_started_utc"))
        received = _parse_utc(depth.get("response_received_utc"))
        if started is not None and received is not None and received < started:
            errors.append(f"depth_timestamp_order_invalid:{row.get('itemId')}")
    if depth_count == 0:
        errors.append("no_depth_observations")

    span = (max(timestamps) - min(timestamps)).total_seconds() if timestamps else None
    if span is not None and span > max_skew_seconds:
        errors.append("snapshot_temporal_skew_exceeded")

    from datetime import UTC, datetime

    now = datetime.now(UTC)
    # Fresh depth must not hide old core price inputs. A live-use age gate is
    # based on the oldest required observation in the capture, not the newest.
    oldest_observation = min(timestamps) if timestamps else None
    wall_clock_age = (
        (now - oldest_observation).total_seconds()
        if oldest_observation is not None
        else None
    )
    if any(observed > now for observed in timestamps):
        errors.append("snapshot_timestamp_in_future")
    age_status = "not_enforced"
    if max_data_age_seconds is not None:
        if wall_clock_age is None:
            age_status = "invalid"
            errors.append("snapshot_absolute_age_unavailable")
        elif wall_clock_age > max_data_age_seconds:
            age_status = "exceeded"
            errors.append("snapshot_absolute_age_exceeded")
        elif wall_clock_age >= 0:
            age_status = "within_limit"

    return {
        "status": "valid" if not errors else "invalid",
        "passed": not errors,
        "max_allowed_skew_seconds": max_skew_seconds,
        "max_data_age_seconds": max_data_age_seconds,
        "wall_clock_age_seconds": round(wall_clock_age, 6)
        if wall_clock_age is not None
        else None,
        "absolute_age_check_enabled": max_data_age_seconds is not None,
        "wall_clock_age_status": age_status,
        "observed_span_seconds": round(span, 6) if span is not None else None,
        "timestamp_count": len(timestamps),
        "depth_observation_count": depth_count,
        "errors": errors,
    }


def simulate_book_fill(
    levels: Any,
    requested_quantity: int,
    *,
    side: str,
) -> dict[str, Any]:
    """Simulate a buy against asks or a sell into bids using captured levels only."""
    if side not in {"buy", "sell"}:
        raise ValueError("side must be 'buy' or 'sell'")
    if (
        isinstance(requested_quantity, bool)
        or not isinstance(requested_quantity, int)
        or requested_quantity < 1
    ):
        raise ValueError("requested_quantity must be a positive integer")
    if not isinstance(levels, list):
        raise ValueError("order-book levels must be a list")

    parsed_levels = []
    for index, level in enumerate(levels):
        if not isinstance(level, dict):
            raise ValueError(f"invalid_level:{index}:not_object")
        price, quantity = level.get("price"), level.get("quantity")
        if (
            price is None
            or quantity is None
            or not _finite_positive(price)
            or not _finite_positive(quantity)
        ):
            raise ValueError(f"invalid_level:{index}:price_or_quantity")
        parsed_levels.append({"price": float(price), "quantity": float(quantity)})
    parsed_levels.sort(key=lambda level: level["price"], reverse=(side == "sell"))

    remaining = float(requested_quantity)
    filled = 0.0
    gross_value = 0.0
    fills = []
    for level in parsed_levels:
        take = min(remaining, level["quantity"])
        if take <= 0:
            continue
        gross_value += take * level["price"]
        filled += take
        remaining -= take
        fills.append(
            {
                "price": level["price"],
                "quantity": take,
                "gross_value": take * level["price"],
            }
        )
        if remaining <= 1e-9:
            remaining = 0.0
            break

    return {
        "side": side,
        "requested_quantity": requested_quantity,
        "filled_quantity": filled,
        "remaining_quantity": max(0.0, remaining),
        "fully_filled_in_captured_depth": remaining <= 1e-9,
        "gross_value": gross_value,
        "average_fill_price": gross_value / filled if filled > 0 else None,
        "levels_used": len(fills),
        "fills": fills,
        "captured_level_count": len(parsed_levels),
    }


def simulate_round_trip(
    depth: dict[str, Any],
    quantity: int,
    tax_pct: float,
) -> dict[str, Any]:
    """Buy from ask levels and immediately sell the same amount into bid levels."""
    entry = simulate_book_fill(depth.get("sell_levels"), quantity, side="buy")
    exit_ = simulate_book_fill(depth.get("buy_levels"), quantity, side="sell")
    complete = (
        entry["fully_filled_in_captured_depth"]
        and exit_["fully_filled_in_captured_depth"]
    )
    net_exit = exit_["gross_value"] * (1.0 - tax_pct / 100.0)
    profit = net_exit - entry["gross_value"] if complete else None
    margin = (
        profit / entry["gross_value"] * 100.0
        if complete and entry["gross_value"] > 0
        else None
    )
    return {
        "requested_quantity": quantity,
        "entry": entry,
        "exit": exit_,
        "round_trip_fully_filled_in_captured_depth": complete,
        "exit_gross_value": exit_["gross_value"] if complete else None,
        "exit_net_after_tax": net_exit if complete else None,
        "profit_after_tax": profit,
        "margin_pct_after_tax": margin,
    }


def _evaluate_depth_candidate(
    row: dict[str, Any],
    policy: dict[str, Any],
    tax_pct: float,
    legacy_rank: int | None,
    *,
    quantity_targets: tuple[int, ...] = DEFAULT_EXECUTION_QUANTITIES,
    timing_validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one captured book with a conservative, explicitly experimental rule.

    Entry uses captured best ask. The exit benchmark is min(avg24, avg7), after tax.
    Best bid is reported as an immediate-liquidation diagnostic, not assumed to be
    the planned exit price, because the strategy can hold an item before relisting.
    """
    depth = row.get("market_depth")
    item_id = row["itemId"]
    name = str(row.get("name") or f"Item #{item_id}")
    ask = depth.get("best_ask_price") if isinstance(depth, dict) else None
    ask_qty = depth.get("best_ask_quantity") if isinstance(depth, dict) else None
    bid = depth.get("best_bid_price") if isinstance(depth, dict) else None
    bid_qty = depth.get("best_bid_quantity") if isinstance(depth, dict) else None
    avg_24h = row.get("dailyAveragePrice")
    avg_7d = row.get("averagePrice7d")
    volume = row.get("tradeVolume", 0)
    legacy_ask = row.get("lowestSellPrice")

    result: dict[str, Any] = {
        "item_id": item_id,
        "name": name,
        "legacy_rank": legacy_rank,
        "best_ask_price": ask,
        "best_ask_quantity": ask_qty,
        "best_bid_price": bid,
        "best_bid_quantity": bid_qty,
        "avg_24h": avg_24h,
        "avg_7d": avg_7d,
        "volume_24h": volume,
        "book_status": depth.get("status") if isinstance(depth, dict) else "missing",
        "request_started_utc": depth.get("request_started_utc")
        if isinstance(depth, dict)
        else None,
        "response_received_utc": depth.get("response_received_utc")
        if isinstance(depth, dict)
        else None,
        "legacy_lowest_sell_price": legacy_ask,
        "execution_simulations": [],
        "execution_data_validated": False,
        "execution_screen_rejection_reason": "invalid_or_incomplete_market_depth",
        "timing_validation_passed": timing_validation.get("passed", True)
        if timing_validation
        else True,
    }

    if timing_validation is not None and not timing_validation.get("passed", False):
        result["rejection_reason"] = "snapshot_temporal_validation_failed"
        return result
    if not isinstance(depth, dict) or result["book_status"] != "ok":
        result["rejection_reason"] = "invalid_or_incomplete_market_depth"
        return result
    depth_item_id = depth.get("item_id")
    if depth_item_id is not None and (
        isinstance(depth_item_id, bool)
        or not isinstance(depth_item_id, int)
        or depth_item_id != item_id
    ):
        result["rejection_reason"] = "market_depth_item_id_mismatch"
        return result
    if (
        not all(_finite_positive(x) for x in (ask, ask_qty, bid, bid_qty))
        or ask is None
        or ask_qty is None
        or bid is None
        or bid_qty is None
    ):
        result["rejection_reason"] = "invalid_or_incomplete_top_of_book"
        return result
    try:
        sell_levels = depth.get("sell_levels")
        buy_levels = depth.get("buy_levels")
        if not isinstance(sell_levels, list) or not sell_levels:
            raise ValueError("missing_sell_levels")
        if not isinstance(buy_levels, list) or not buy_levels:
            raise ValueError("missing_buy_levels")
        simulations = [
            simulate_round_trip(depth, quantity, tax_pct)
            for quantity in quantity_targets
        ]
        first_ask = min(sell_levels, key=lambda level: float(level["price"]))
        first_bid = max(buy_levels, key=lambda level: float(level["price"]))
        if not (
            math.isclose(
                float(ask), float(first_ask["price"]), rel_tol=1e-9, abs_tol=1e-9
            )
            and math.isclose(
                float(ask_qty), float(first_ask["quantity"]), rel_tol=1e-9, abs_tol=1e-9
            )
            and math.isclose(
                float(bid), float(first_bid["price"]), rel_tol=1e-9, abs_tol=1e-9
            )
            and math.isclose(
                float(bid_qty), float(first_bid["quantity"]), rel_tol=1e-9, abs_tol=1e-9
            )
        ):
            raise ValueError("top_of_book_mismatch")
        result["execution_simulations"] = simulations
        result["execution_data_validated"] = True
        if not scanner.is_nonnegative_number(volume) or float(volume) < float(
            policy["min_daily_volume"]
        ):
            result["execution_screen_rejection_reason"] = "volume_below_minimum"
        elif float(ask) < float(policy["min_buy_price"]):
            result["execution_screen_rejection_reason"] = "buy_price_below_minimum"
        else:
            result["execution_screen_rejection_reason"] = None
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError) as exc:
        result["rejection_reason"] = "invalid_order_book_levels"
        result["data_validation_error"] = str(exc)
        return result
    if (
        not all(_finite_positive(x) for x in (avg_24h, avg_7d))
        or avg_24h is None
        or avg_7d is None
    ):
        result["rejection_reason"] = "missing_or_invalid_average"
        return result
    if (
        volume is None
        or not scanner.is_nonnegative_number(volume)
        or float(volume) < float(policy["min_daily_volume"])
    ):
        result["rejection_reason"] = "volume_below_minimum"
        return result
    if float(ask) < float(policy["min_buy_price"]):
        result["rejection_reason"] = "buy_price_below_minimum"
        return result
    if float(avg_24h) > float(avg_7d) * float(policy["anti_pump_multiplier"]):
        result["rejection_reason"] = "anti_pump_filter"
        return result

    exit_reference = min(float(avg_24h), float(avg_7d))
    net_exit_reference = exit_reference * (1.0 - float(tax_pct) / 100.0)
    conservative_profit = net_exit_reference - float(ask)
    conservative_margin = conservative_profit / float(ask) * 100.0
    immediate_profit = float(bid) * (1.0 - float(tax_pct) / 100.0) - float(ask)
    immediate_margin = immediate_profit / float(ask) * 100.0
    spread_pct = (float(ask) - float(bid)) / float(ask) * 100.0
    ask_mismatch_pct = None
    if legacy_ask is not None and _finite_positive(legacy_ask):
        ask_mismatch_pct = (float(ask) - float(legacy_ask)) / float(legacy_ask) * 100.0

    result.update(
        {
            "conservative_exit_reference": exit_reference,
            "conservative_exit_after_tax": net_exit_reference,
            "conservative_profit_per_item": conservative_profit,
            "conservative_margin_pct": conservative_margin,
            "immediate_exit_profit_per_item": immediate_profit,
            "immediate_exit_margin_pct": immediate_margin,
            "best_bid_ask_spread_pct": spread_pct,
            "book_ask_vs_latest_price_pct": ask_mismatch_pct,
        }
    )
    if conservative_margin < float(policy["min_profit_margin_pct"]):
        result["rejection_reason"] = "conservative_margin_below_minimum"
    else:
        result["rejection_reason"] = None
    return result


def build_depth_aware_candidate_ranking(
    rows: list[dict[str, Any]],
    policy: dict[str, Any],
    tax_pct: float,
    baseline_ranked: list[dict[str, Any]],
    *,
    quantity_targets: tuple[int, ...] = DEFAULT_EXECUTION_QUANTITIES,
    timing_validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an exploratory depth-aware shortlist without changing production logic."""
    baseline_by_id: dict[int, dict[str, Any]] = {
        item["item_id"]: {"rank": rank, "item": item}
        for rank, item in enumerate(baseline_ranked, start=1)
    }
    depth_rows = [row for row in rows if isinstance(row.get("market_depth"), dict)]
    evaluated = [
        _evaluate_depth_candidate(
            row,
            policy,
            tax_pct,
            baseline_by_id.get(row["itemId"], {}).get("rank"),
            quantity_targets=quantity_targets,
            timing_validation=timing_validation,
        )
        for row in depth_rows
    ]
    eligible = [item for item in evaluated if item["rejection_reason"] is None]
    eligible.sort(
        key=lambda item: (
            item["conservative_margin_pct"],
            item["conservative_profit_per_item"],
            item["volume_24h"],
        ),
        reverse=True,
    )
    for rank, item in enumerate(eligible, start=1):
        item["candidate_rank"] = rank

    rejected = [item for item in evaluated if item["rejection_reason"] is not None]
    reason_counts = Counter(item["rejection_reason"] for item in rejected)
    eligible_by_id = {item["item_id"]: item for item in eligible}
    comparisons = []
    for item in sorted(
        evaluated,
        key=lambda candidate: (
            candidate["legacy_rank"] is None,
            candidate["legacy_rank"] if candidate["legacy_rank"] is not None else 10**9,
            candidate["item_id"],
        ),
    ):
        old_rank = item["legacy_rank"]
        new_item = eligible_by_id.get(item["item_id"])
        comparisons.append(
            {
                "item_id": item["item_id"],
                "name": item["name"],
                "legacy_rank": old_rank,
                "candidate_rank": new_item["candidate_rank"] if new_item else None,
                "rank_change": (
                    old_rank - new_item["candidate_rank"]
                    if old_rank is not None and new_item is not None
                    else None
                ),
                "legacy_profit_per_item": (
                    baseline_by_id[item["item_id"]]["item"].get(
                        "profit_raw",
                        baseline_by_id[item["item_id"]]["item"].get("profit"),
                    )
                    if item["item_id"] in baseline_by_id
                    else None
                ),
                "legacy_margin_pct": (
                    baseline_by_id[item["item_id"]]["item"].get("margin_pct")
                    if item["item_id"] in baseline_by_id
                    else None
                ),
                "conservative_profit_per_item": item.get(
                    "conservative_profit_per_item"
                ),
                "conservative_margin_pct": item.get("conservative_margin_pct"),
                "immediate_exit_profit_per_item": item.get(
                    "immediate_exit_profit_per_item"
                ),
                "immediate_exit_margin_pct": item.get("immediate_exit_margin_pct"),
                "best_bid_price": item.get("best_bid_price"),
                "best_bid_quantity": item.get("best_bid_quantity"),
                "best_ask_price": item.get("best_ask_price"),
                "best_ask_quantity": item.get("best_ask_quantity"),
                "best_bid_ask_spread_pct": item.get("best_bid_ask_spread_pct"),
                "book_ask_vs_latest_price_pct": item.get(
                    "book_ask_vs_latest_price_pct"
                ),
                "execution_simulations": item.get("execution_simulations", []),
                "execution_screen_rejection_reason": item.get(
                    "execution_screen_rejection_reason"
                ),
                "decision": "eligible" if new_item else item["rejection_reason"],
            }
        )

    has_depth = bool(evaluated)
    if not has_depth:
        status = "blocked_no_candidate"
        status_reason = (
            "No captured market-depth rows are available for a fair comparison."
        )
    elif eligible:
        status = "exploratory_candidate_available"
        status_reason = (
            "Exploratory candidate only. Entry uses captured best ask; the exit benchmark is "
            "min(avg24, avg7) after tax. Candidates must pass the current volume, buy-price, "
            "anti-pump and minimum-margin policy. Ranking sorts by conservative margin, then "
            "conservative profit per item, then daily volume. Best bid is reported as an "
            "immediate-exit diagnostic, not treated as the planned sale price."
        )
    else:
        status = "no_candidate_passed_filters"
        status_reason = "Captured order books were evaluated, but no candidate passed the experimental filters."

    execution_quantity = quantity_targets[0]
    execution_rows = []
    for item in evaluated:
        simulation = next(
            (
                entry
                for entry in item.get("execution_simulations", [])
                if entry["requested_quantity"] == execution_quantity
            ),
            None,
        )
        if simulation is None:
            continue
        execution_rows.append(
            {
                "item_id": item["item_id"],
                "name": item["name"],
                "legacy_rank": item["legacy_rank"],
                "quantity": execution_quantity,
                "fully_filled": simulation["round_trip_fully_filled_in_captured_depth"],
                "entry_cost_for_requested_quantity": (
                    simulation["entry"]["gross_value"]
                    if simulation["entry"]["fully_filled_in_captured_depth"]
                    else None
                ),
                "entry_captured_gross_cost": simulation["entry"]["gross_value"],
                "entry_filled_quantity": simulation["entry"]["filled_quantity"],
                "entry_remaining_quantity": simulation["entry"]["remaining_quantity"],
                "exit_filled_quantity": simulation["exit"]["filled_quantity"],
                "exit_remaining_quantity": simulation["exit"]["remaining_quantity"],
                "exit_captured_gross_proceeds": simulation["exit"]["gross_value"],
                "exit_gross_value": simulation["exit"]["gross_value"]
                if simulation["round_trip_fully_filled_in_captured_depth"]
                else None,
                "exit_net_after_tax": simulation["exit_net_after_tax"],
                "profit_after_tax": simulation["profit_after_tax"],
                "margin_pct_after_tax": simulation["margin_pct_after_tax"],
                "passes_minimum_margin": (
                    simulation["margin_pct_after_tax"] is not None
                    and simulation["margin_pct_after_tax"]
                    >= float(policy["min_profit_margin_pct"])
                ),
                "book_status": item["book_status"],
                "execution_data_validated": item.get("execution_data_validated", False),
                "execution_screen_rejection_reason": item.get(
                    "execution_screen_rejection_reason"
                ),
                "future_reference_rejection_reason": item.get("rejection_reason"),
            }
        )
    executable_now = [
        item
        for item in execution_rows
        if item["execution_data_validated"]
        and item["execution_screen_rejection_reason"] is None
        and item["fully_filled"]
        and item["passes_minimum_margin"]
        and item["profit_after_tax"] is not None
    ]
    executable_now.sort(
        key=lambda item: (
            item["margin_pct_after_tax"],
            item["profit_after_tax"],
            item["item_id"],
        ),
        reverse=True,
    )
    for rank, item in enumerate(executable_now, start=1):
        item["execution_rank"] = rank

    return {
        "algorithm": "experimental_v2_quantity_aware_book_crossing_plus_conservative_future_reference",
        "status": status,
        "reason": status_reason,
        "items_evaluated": len(evaluated),
        "eligible_count": len(eligible),
        "rejected_count": len(rejected),
        "rejection_reason_counts": dict(sorted(reason_counts.items())),
        "ranked_items": eligible,
        "rejected_items": rejected,
        "ranking_comparison": comparisons,
        "execution_screen": {
            "status": "executable_candidates_available"
            if executable_now
            else "no_candidate_passed_immediate_execution_margin",
            "requested_quantity": execution_quantity,
            "minimum_margin_pct": policy["min_profit_margin_pct"],
            "eligible_count": len(executable_now),
            "ranked_items": executable_now,
            "all_captured_items": execution_rows,
            "note": "Immediate buy-from-ask and sell-into-bid is a strict present-book execution test, not a proxy for a later sale after holding.",
        },
        "parameters": {
            "entry_price": "captured market_depth.best_ask_price",
            "exit_reference_before_tax": "min(dailyAveragePrice, averagePrice7d)",
            "exit_tax_pct": tax_pct,
            "minimum_margin_pct": policy["min_profit_margin_pct"],
            "minimum_buy_price": policy["min_buy_price"],
            "minimum_daily_volume": policy["min_daily_volume"],
            "anti_pump_multiplier": policy["anti_pump_multiplier"],
            "sort": [
                "conservative_margin_pct DESC",
                "conservative_profit_per_item DESC",
                "volume_24h DESC",
            ],
            "immediate_exit_profit_is_diagnostic_only": True,
            "execution_quantities": list(quantity_targets),
            "execution_screen_quantity": execution_quantity,
        },
        "limitations": [
            "This is an experimental ranking hypothesis, not production logic or a validated 12-hour backtest.",
            "Average prices are reference values, not guarantees that an offer can be sold at that price.",
            "Depth responses are captured sequentially per item, not as one atomic market state.",
            "The quantity simulator uses only captured levels; if requested quantity exceeds captured depth, it reports incomplete fill and suppresses round-trip PnL.",
            "The immediate-execution screen assumes buying from current asks then selling into current bids after tax; it is a strict present-book test, not the planned 12-hour exit.",
            "Ranking is only comparable for rows with captured market depth; uncaptured items are not scored by this candidate.",
        ],
    }


def replay_snapshot(
    payload: dict[str, Any],
    fixture_sha256: str,
    *,
    max_snapshot_skew_seconds: float = DEFAULT_MAX_SNAPSHOT_SKEW_SECONDS,
    max_data_age_seconds: float | None = None,
    quantity_targets: tuple[int, ...] = DEFAULT_EXECUTION_QUANTITIES,
) -> dict[str, Any]:
    """Run the current production opportunity calculation on frozen fixture rows."""
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Fixture must contain a metadata object.")
    source_type = metadata.get("source_type")
    if not isinstance(source_type, str) or not source_type.strip():
        raise ValueError("Fixture metadata.source_type must identify data provenance.")
    observed_at = metadata.get("reference_time_utc")
    if not isinstance(observed_at, str) or not observed_at.strip():
        raise ValueError("Fixture metadata.reference_time_utc is required.")

    if not _finite_positive(max_snapshot_skew_seconds):
        raise ValueError("max_snapshot_skew_seconds must be a positive finite number.")
    if max_data_age_seconds is not None and not _finite_positive(max_data_age_seconds):
        raise ValueError(
            "max_data_age_seconds must be None or a positive finite number."
        )
    if not quantity_targets or any(
        isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1
        for quantity in quantity_targets
    ):
        raise ValueError("quantity_targets must contain positive integers.")
    if len(set(quantity_targets)) != len(quantity_targets):
        raise ValueError("quantity_targets must not contain duplicates.")

    tax_pct = payload.get("tax_pct")
    if (
        tax_pct is None
        or not scanner.is_nonnegative_number(tax_pct)
        or float(tax_pct) > 100
    ):
        raise ValueError("Fixture tax_pct must be a finite number between 0 and 100.")
    policy = payload.get("policy")
    rows = payload.get("items")
    if not isinstance(policy, dict) or not isinstance(rows, list):
        raise ValueError("Fixture must contain policy object and items array.")
    required_policy = (
        "min_profit_margin_pct",
        "min_buy_price",
        "min_daily_volume",
        "anti_pump_multiplier",
        "mega_flip_margin_pct",
        "top_n",
    )
    if not all(key in policy for key in required_policy):
        raise ValueError("Fixture policy is missing required keys.")
    if (
        isinstance(policy["top_n"], bool)
        or not isinstance(policy["top_n"], int)
        or policy["top_n"] < 1
    ):
        raise ValueError("policy.top_n must be a positive integer.")

    seen_ids: set[int] = set()
    market_data: list[dict[str, Any]] = []
    catalog: dict[int, dict[str, str]] = {}
    volumes: dict[int, Any] = {}
    averages_7d: dict[int, Any] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Every fixture item must be an object.")
        item_id = row.get("itemId")
        if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 0:
            raise ValueError(
                "Every fixture item must have a non-negative integer itemId."
            )
        if item_id in seen_ids:
            raise ValueError(f"Duplicate itemId in fixture: {item_id}")
        seen_ids.add(item_id)
        market_data.append(
            {
                "itemId": item_id,
                "lowestSellPrice": row.get("lowestSellPrice"),
                "dailyAveragePrice": row.get("dailyAveragePrice"),
            }
        )
        catalog[item_id] = {"name": str(row.get("name") or f"Item #{item_id}")}
        volumes[item_id] = row.get("tradeVolume", 0)
        if "averagePrice7d" in row:
            averages_7d[item_id] = row["averagePrice7d"]

    old_values = {
        "MIN_PROFIT_MARGIN_PCT": scanner.MIN_PROFIT_MARGIN_PCT,
        "MIN_BUY_PRICE": scanner.MIN_BUY_PRICE,
        "MIN_DAILY_VOLUME": scanner.MIN_DAILY_VOLUME,
        "ANTI_PUMP_MULTIPLIER": scanner.ANTI_PUMP_MULTIPLIER,
        "MEGA_FLIP_MARGIN_PCT": scanner.MEGA_FLIP_MARGIN_PCT,
    }
    try:
        scanner.MIN_PROFIT_MARGIN_PCT = float(policy["min_profit_margin_pct"])
        scanner.MIN_BUY_PRICE = int(policy["min_buy_price"])
        scanner.MIN_DAILY_VOLUME = int(policy["min_daily_volume"])
        scanner.ANTI_PUMP_MULTIPLIER = float(policy["anti_pump_multiplier"])
        scanner.MEGA_FLIP_MARGIN_PCT = float(policy["mega_flip_margin_pct"])
        ranked: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        original_by_id = {row["itemId"]: row for row in rows}

        for price_row in market_data:
            item_id = price_row["itemId"]
            opportunity = scanner.calculate_opportunity(
                price_row,
                item_id=item_id,
                catalog=catalog,
                volumes=volumes,
                averages_7d=averages_7d,
                tax_pct=float(tax_pct),
            )
            if opportunity is None:
                rejected.append(
                    {
                        "item_id": item_id,
                        "reason": _rejection_reason(
                            original_by_id[item_id], policy, tax_pct
                        )
                        or "rejected_by_current_calculator",
                    }
                )
            else:
                ranked.append(opportunity)

        # Exactly the current production sort key.
        ranked.sort(
            key=lambda item: (
                item.get("profit_raw", item["profit"]),
                item["volume_24h"],
            ),
            reverse=True,
        )
    finally:
        for key, value in old_values.items():
            setattr(scanner, key, value)

    def present(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "item_id": item["item_id"],
            "name": item["name"],
            "buy_price": item["buy_price"],
            "avg_24h": item["avg_24h"],
            "avg_7d": item["avg_7d"],
            "profit_net_per_item": round(float(item["profit_raw"]), 8),
            "margin_pct": item["margin_pct"],
            "volume_24h": item["volume_24h"],
            "is_mega_flip": item["is_mega_flip"],
        }

    reason_counts = Counter(entry["reason"] for entry in rejected)
    timing_validation = validate_snapshot_timing(
        metadata,
        rows,
        max_skew_seconds=float(max_snapshot_skew_seconds),
        max_data_age_seconds=max_data_age_seconds,
    )
    depth_aware = build_depth_aware_candidate_ranking(
        rows,
        policy,
        float(tax_pct),
        ranked,
        quantity_targets=quantity_targets,
        timing_validation=(
            timing_validation
            if source_type in {"captured_api", "api_capture", "live_api"}
            else None
        ),
    )
    return {
        "report_type": "offline-market-ranking-replay",
        "fixture": {
            "name": metadata.get("name", "unnamed"),
            "source_type": source_type,
            "reference_time_utc": observed_at,
            "sha256": fixture_sha256,
            "item_count": len(rows),
        },
        "policy": {key: policy[key] for key in required_policy},
        "baseline": {
            "algorithm": "market_scanner.calculate_opportunity; sort by profit_raw DESC, volume_24h DESC",
            "eligible_count": len(ranked),
            "rejected_count": len(rejected),
            "rejection_reason_counts": dict(sorted(reason_counts.items())),
            "rejected_items": rejected,
            "ranked_items": [present(item) for item in ranked],
            "alert_top_n": [present(item) for item in ranked[: policy["top_n"]]],
        },
        "snapshot_timing_validation": timing_validation,
        "depth_aware_candidate": depth_aware,
        "comparison": {
            "status": depth_aware["status"],
            "reason": depth_aware["reason"],
            "baseline_eligible_count": len(ranked),
            "candidate_eligible_count": depth_aware["eligible_count"],
            "captured_items_evaluated": depth_aware["items_evaluated"],
            "candidate_ranked_item_ids": [
                item["item_id"] for item in depth_aware["ranked_items"]
            ],
            "immediate_execution_screen_status": depth_aware["execution_screen"][
                "status"
            ],
            "immediate_execution_eligible_count": depth_aware["execution_screen"][
                "eligible_count"
            ],
            "immediate_execution_ranked_item_ids": [
                item["item_id"]
                for item in depth_aware["execution_screen"]["ranked_items"]
            ],
        },
        "limitations": build_limitations(
            source_type,
            any(
                isinstance(row.get("market_depth"), dict)
                and row["market_depth"].get("status") == "ok"
                for row in rows
            ),
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, default=DEFAULT_FIXTURE, help="Frozen JSON fixture"
    )
    parser.add_argument(
        "--output", type=Path, default=None, help="Optional path for the JSON report"
    )
    parser.add_argument(
        "--quantities",
        default="1,5,10",
        help="Comma-separated positive quantities for book-level execution simulations (default: 1,5,10)",
    )
    parser.add_argument(
        "--max-snapshot-skew-seconds",
        type=float,
        default=DEFAULT_MAX_SNAPSHOT_SKEW_SECONDS,
        help="Reject captured-API depth candidates when the full input timestamp span exceeds this value (default: 30)",
    )
    parser.add_argument(
        "--max-data-age-seconds",
        type=float,
        default=None,
        help="Optional wall-clock age limit for captured-API snapshots; omitted for historical offline replay",
    )
    args = parser.parse_args()
    try:
        quantity_targets = tuple(
            int(part.strip()) for part in args.quantities.split(",") if part.strip()
        )
    except ValueError:
        parser.error("--quantities must be comma-separated positive integers")
    if not quantity_targets or any(quantity < 1 for quantity in quantity_targets):
        parser.error("--quantities must contain positive integers")
    if len(set(quantity_targets)) != len(quantity_targets):
        parser.error("--quantities must not contain duplicates")
    if not _finite_positive(args.max_snapshot_skew_seconds):
        parser.error("--max-snapshot-skew-seconds must be positive")
    if args.max_data_age_seconds is not None and not _finite_positive(
        args.max_data_age_seconds
    ):
        parser.error("--max-data-age-seconds must be positive")
    try:
        raw = args.input.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Fixture root must be a JSON object.")
        report = replay_snapshot(
            payload,
            hashlib.sha256(raw).hexdigest(),
            max_snapshot_skew_seconds=args.max_snapshot_skew_seconds,
            max_data_age_seconds=args.max_data_age_seconds,
            quantity_targets=quantity_targets,
        )
        rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"Replay error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
