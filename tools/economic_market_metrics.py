#!/usr/bin/env python3
"""Deterministic, offline economic metrics for captured market-depth snapshots.

This module has no network, database, webhook, or filesystem side effects beyond
its explicit report-writing helper. Inputs are immutable snapshot payloads.
"""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median, stdev
from typing import Any, Iterable

DEFAULT_QUANTITIES = (1, 5, 10, 50)
DEFAULT_HORIZONS_HOURS = (1, 6, 12)
DEFAULT_EXIT_SHOCKS_PCT = (1.0, 3.0, 5.0)


def parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _positive(value: Any) -> float | None:
    parsed = _number(value)
    return parsed if parsed is not None and parsed > 0 else None


def _simulate_fill(levels: Any, requested_quantity: int, *, side: str) -> dict[str, Any]:
    """Simulate fills from finite positive captured levels only, without extrapolation."""
    if side not in {"buy", "sell"}:
        raise ValueError("side must be 'buy' or 'sell'")
    if isinstance(requested_quantity, bool) or not isinstance(requested_quantity, int) or requested_quantity < 1:
        raise ValueError("requested_quantity must be a positive integer")
    if not isinstance(levels, list):
        raise ValueError("order-book levels must be a list")

    parsed_levels = []
    for index, level in enumerate(levels):
        if not isinstance(level, dict):
            raise ValueError(f"invalid_level:{index}:not_object")
        price = _positive(level.get("price"))
        amount = _positive(level.get("quantity"))
        if price is None or amount is None:
            raise ValueError(f"invalid_level:{index}:price_or_quantity")
        parsed_levels.append({"price": price, "quantity": amount})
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
        fills.append({"price": level["price"], "quantity": take, "gross_value": take * level["price"]})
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


def _safe_fill(levels: Any, quantity: int, side: str) -> dict[str, Any] | None:
    try:
        return _simulate_fill(levels, quantity, side=side)
    except (ValueError, TypeError, KeyError, OverflowError):
        return None


def _snapshot_rows(payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        row["itemId"]: row
        for row in payload.get("items", [])
        if isinstance(row, dict)
        and isinstance(row.get("itemId"), int)
        and not isinstance(row.get("itemId"), bool)
    }


def _depth_observations(snapshot_pairs: list[tuple[dict[str, Any], str]], valid_digests: set[str]):
    observations: dict[int, list[tuple[datetime, dict[str, Any], float]]] = defaultdict(list)
    for payload, digest in snapshot_pairs:
        if digest not in valid_digests:
            continue
        try:
            tax_pct = float(payload.get("tax_pct", 0.0))
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(tax_pct) or tax_pct < 0 or tax_pct > 100:
            continue
        for item_id, row in _snapshot_rows(payload).items():
            depth = row.get("market_depth")
            if not isinstance(depth, dict):
                continue
            depth_item_id = depth.get("item_id")
            if depth_item_id is not None and (
                isinstance(depth_item_id, bool)
                or not isinstance(depth_item_id, int)
                or depth_item_id != item_id
            ):
                continue
            observed_at = parse_utc(depth.get("response_received_utc"))
            if observed_at is None:
                continue
            observations[item_id].append((observed_at, depth, tax_pct))
    for item_id in observations:
        observations[item_id].sort(key=lambda row: row[0])
    return observations


def _entry_base(entry_trade: dict[str, Any], payload_by_digest: dict[str, dict[str, Any]],
                depth_observations: dict[int, list[tuple[datetime, dict[str, Any], float]]]):
    digest = entry_trade.get("snapshot_sha256")
    payload = payload_by_digest.get(digest)
    if not payload:
        return None
    item_id = entry_trade.get("item_id")
    row = _snapshot_rows(payload).get(item_id)
    if not row:
        return None
    depth = row.get("market_depth")
    if not isinstance(depth, dict):
        return None
    entry_time = parse_utc(depth.get("response_received_utc")) or parse_utc(payload.get("metadata", {}).get("reference_time_utc"))
    if entry_time is None:
        return None
    quantity = entry_trade.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        return None
    entry_fill = _safe_fill(depth.get("sell_levels"), quantity, "buy") if depth.get("status") == "ok" else None
    baseline = {
        "item_id": item_id,
        "item_name": str(row.get("name") or f"Item #{item_id}"),
        "quantity": quantity,
        "candidate_rank": entry_trade.get("candidate_rank"),
        "baseline_rank": entry_trade.get("legacy_rank"),
        "snapshot_reference_time_utc": parse_utc(payload.get("metadata", {}).get("reference_time_utc")).isoformat().replace("+00:00", "Z"),
        "entry_observation_utc": entry_time.isoformat().replace("+00:00", "Z"),
        "snapshot_sha256": digest,
        "daily_volume": _positive(row.get("tradeVolume")),
        "entry_status": "entry_depth_missing" if depth.get("status") != "ok" else "entry_book_invalid",
        "entry_capital_required": None,
        "entry_average_price": None,
        "entry_best_ask": None,
        "entry_impact_pct_vs_best_ask": None,
        "entry_levels_used": None,
        "size_pct_of_daily_volume": None,
    }
    if entry_fill is not None:
        baseline["entry_fill_quantity"] = entry_fill["filled_quantity"]
        baseline["entry_remaining_quantity"] = entry_fill["remaining_quantity"]
        if entry_fill["fully_filled_in_captured_depth"]:
            best_ask = min((level["price"] for level in depth.get("sell_levels", []) if isinstance(level, dict) and _positive(level.get("price")) is not None), default=None)
            avg_price = entry_fill["average_fill_price"]
            baseline.update({
                "entry_status": "fully_filled",
                "entry_capital_required": entry_fill["gross_value"],
                "entry_average_price": avg_price,
                "entry_best_ask": best_ask,
                "entry_impact_pct_vs_best_ask": ((avg_price - best_ask) / best_ask * 100.0) if best_ask else None,
                "entry_levels_used": entry_fill["levels_used"],
                "size_pct_of_daily_volume": (quantity / baseline["daily_volume"] * 100.0) if baseline["daily_volume"] else None,
            })
        else:
            baseline.update({
                "entry_status": "entry_depth_insufficient",
                "entry_capital_required": None,
                "entry_average_price": None,
                "entry_levels_used": entry_fill["levels_used"],
            })
    return baseline, depth_observations.get(item_id, [])


def _evaluate_horizon(base: dict[str, Any], entry_depth: dict[str, Any],
                      future: list[tuple[datetime, dict[str, Any], float]],
                      analysis_end: datetime, horizon_hours: int,
                      shocks_pct: tuple[float, ...]) -> dict[str, Any]:
    result = dict(base)
    result["horizon_hours"] = horizon_hours
    entry_time = parse_utc(base["entry_observation_utc"])
    horizon_end = entry_time + timedelta(hours=horizon_hours)
    result["observation_window_complete"] = analysis_end >= horizon_end
    result["future_book_observations"] = 0
    result["full_exit_observations"] = 0
    result["profitable_full_exit_observations"] = 0
    result["first_full_exit_hours"] = None
    result["first_profitable_exit_hours"] = None
    result["first_full_exit_net_after_tax"] = None
    result["first_full_exit_profit_after_tax"] = None
    result["best_exit_observation_utc"] = None
    result["best_exit_gross_value"] = None
    result["best_exit_net_after_tax"] = None
    result["best_profit_after_tax"] = None
    result["best_margin_pct_after_tax"] = None
    result["best_capital_velocity_per_hour"] = None
    result["best_exit_average_price"] = None
    result["best_exit_impact_pct_vs_best_bid"] = None
    result["worst_exit_observation_utc"] = None
    result["worst_profit_after_tax"] = None
    result["worst_margin_pct_after_tax"] = None
    result["median_exit_impact_pct_vs_best_bid"] = None
    result["outcome_status"] = base["entry_status"] if base["entry_status"] != "fully_filled" else "not_evaluated"
    for shock in shocks_pct:
        key = _pct_key(shock)
        result[f"shock_{key}_full_exit_observations"] = 0
        result[f"shock_{key}_profitable_exits"] = 0
        result[f"shock_{key}_best_profit_after_tax"] = None
        result[f"shock_{key}_profit_hit_rate_pct"] = None

    if base["entry_status"] != "fully_filled":
        if not result["observation_window_complete"]:
            result["outcome_status"] = "entry_not_filled_observation_window_censored"
        return result

    entry_cost = float(base["entry_capital_required"])
    full_exit_rows: list[dict[str, Any]] = []
    shock_results = {shock: [] for shock in shocks_pct}
    for observed_at, depth, tax_pct in future:
        if observed_at <= entry_time or observed_at > horizon_end:
            continue
        if depth.get("status") != "ok":
            continue
        result["future_book_observations"] += 1
        levels = depth.get("buy_levels")
        exit_fill = _safe_fill(levels, base["quantity"], "sell")
        if exit_fill is not None and exit_fill["fully_filled_in_captured_depth"]:
            gross = float(exit_fill["gross_value"])
            net = gross * (1.0 - tax_pct / 100.0)
            profit = net - entry_cost
            held_hours = (observed_at - entry_time).total_seconds() / 3600.0
            best_bid = max((level["price"] for level in levels if isinstance(level, dict) and _positive(level.get("price")) is not None), default=None)
            avg_exit = exit_fill["average_fill_price"]
            full_exit_rows.append({
                "observed_at": observed_at,
                "gross": gross,
                "net": net,
                "profit": profit,
                "margin_pct": profit / entry_cost * 100.0 if entry_cost > 0 else None,
                "held_hours": held_hours,
                "average_price": avg_exit,
                "impact_pct": ((best_bid - avg_exit) / best_bid * 100.0) if best_bid else None,
            })
        for shock in shocks_pct:
            shocked_levels = []
            if not isinstance(levels, list):
                continue
            for level in levels:
                if not isinstance(level, dict):
                    continue
                price = _positive(level.get("price"))
                qty = _positive(level.get("quantity"))
                if price is None or qty is None:
                    shocked_levels = []
                    break
                shocked_levels.append({"price": price * (1.0 - shock / 100.0), "quantity": qty})
            shock_fill = _safe_fill(shocked_levels, base["quantity"], "sell") if shocked_levels else None
            if shock_fill is not None and shock_fill["fully_filled_in_captured_depth"]:
                net = float(shock_fill["gross_value"]) * (1.0 - tax_pct / 100.0)
                shock_results[shock].append({"profit": net - entry_cost, "held_hours": (observed_at - entry_time).total_seconds() / 3600.0})

    full_exit_rows.sort(key=lambda row: row["observed_at"])
    result["full_exit_observations"] = len(full_exit_rows)
    result["profitable_full_exit_observations"] = sum(row["profit"] > 1e-9 for row in full_exit_rows)
    if full_exit_rows:
        first = full_exit_rows[0]
        best = max(full_exit_rows, key=lambda row: row["profit"])
        worst = min(full_exit_rows, key=lambda row: row["profit"])
        profitable = [row for row in full_exit_rows if row["profit"] > 1e-9]
        result.update({
            "first_full_exit_hours": first["held_hours"],
            "first_full_exit_net_after_tax": first["net"],
            "first_full_exit_profit_after_tax": first["profit"],
            "best_exit_observation_utc": best["observed_at"].isoformat().replace("+00:00", "Z"),
            "best_exit_gross_value": best["gross"],
            "best_exit_net_after_tax": best["net"],
            "best_profit_after_tax": best["profit"],
            "best_margin_pct_after_tax": best["margin_pct"],
            "best_capital_velocity_per_hour": (
                best["profit"] / (entry_cost * best["held_hours"])
                if entry_cost > 0 and best["held_hours"] > 0 else None
            ),
            "best_exit_average_price": best["average_price"],
            "best_exit_impact_pct_vs_best_bid": best["impact_pct"],
            "worst_exit_observation_utc": worst["observed_at"].isoformat().replace("+00:00", "Z"),
            "worst_profit_after_tax": worst["profit"],
            "worst_margin_pct_after_tax": worst["margin_pct"],
            "median_exit_impact_pct_vs_best_bid": median([row["impact_pct"] for row in full_exit_rows if row["impact_pct"] is not None]) if any(row["impact_pct"] is not None for row in full_exit_rows) else None,
            "first_profitable_exit_hours": min((row["held_hours"] for row in profitable), default=None),
        })
    if not result["observation_window_complete"]:
        result["outcome_status"] = "observation_window_censored"
    elif result["future_book_observations"] == 0:
        result["outcome_status"] = "no_future_depth_observation"
    elif result["full_exit_observations"] == 0:
        result["outcome_status"] = "no_full_exit_quantity_observed"
    elif result["profitable_full_exit_observations"] == 0:
        result["outcome_status"] = "full_exit_observed_unprofitable"
    else:
        result["outcome_status"] = "profitable_exit_observed"

    for shock in shocks_pct:
        key = _pct_key(shock)
        samples = shock_results[shock]
        result[f"shock_{key}_full_exit_observations"] = len(samples)
        result[f"shock_{key}_profitable_exits"] = sum(row["profit"] > 1e-9 for row in samples)
        result[f"shock_{key}_best_profit_after_tax"] = max((row["profit"] for row in samples), default=None)
        result[f"shock_{key}_profit_hit_rate_pct"] = (
            sum(row["profit"] > 1e-9 for row in samples) / len(samples) * 100.0 if samples else None
        )
    return result


def _pct_key(value: float) -> str:
    return str(value).rstrip("0").rstrip(".").replace(".", "p")


def _price_risk_rows(snapshot_pairs: list[tuple[dict[str, Any], str]], valid_digests: set[str]) -> list[dict[str, Any]]:
    series: dict[int, list[tuple[datetime, float, float]]] = defaultdict(list)
    for payload, digest in snapshot_pairs:
        if digest not in valid_digests:
            continue
        rows = _snapshot_rows(payload)
        ref_time = parse_utc(payload.get("metadata", {}).get("reference_time_utc"))
        for item_id, row in rows.items():
            depth = row.get("market_depth")
            if not isinstance(depth, dict) or depth.get("status") != "ok":
                continue
            observed = parse_utc(depth.get("response_received_utc")) or ref_time
            if observed is None:
                continue
            bids = depth.get("buy_levels")
            asks = depth.get("sell_levels")
            bid_values = [_positive(level.get("price")) for level in bids if isinstance(level, dict)] if isinstance(bids, list) else []
            ask_values = [_positive(level.get("price")) for level in asks if isinstance(level, dict)] if isinstance(asks, list) else []
            bid_values = [value for value in bid_values if value is not None]
            ask_values = [value for value in ask_values if value is not None]
            bid = max(bid_values) if bid_values else None
            ask = min(ask_values) if ask_values else None
            if bid is not None and ask is not None:
                series[item_id].append((observed, bid, ask))

    output = []
    for item_id, points in sorted(series.items()):
        points.sort(key=lambda point: point[0])
        bids = [point[1] for point in points]
        spreads = [(ask - bid) / ask * 100.0 for _, bid, ask in points if ask > 0]
        returns = [(bids[i] / bids[i - 1] - 1.0) * 100.0 for i in range(1, len(bids)) if bids[i - 1] > 0]
        peak = bids[0] if bids else None
        drawdown = 0.0
        for bid in bids:
            peak = max(peak, bid) if peak is not None else bid
            if peak and peak > 0:
                drawdown = max(drawdown, (peak - bid) / peak * 100.0)
        enough = len(points) >= 3
        output.append({
            "item_id": item_id,
            "valid_book_points": len(points),
            "first_observation_utc": points[0][0].isoformat().replace("+00:00", "Z"),
            "last_observation_utc": points[-1][0].isoformat().replace("+00:00", "Z"),
            "sampled_bid_return_stdev_pct": stdev(returns) if len(returns) >= 2 else None,
            "max_observed_bid_drawdown_pct": drawdown if enough else None,
            "median_top_of_book_spread_pct": median(spreads) if enough and spreads else None,
            "risk_metrics_status": "available_irregularly_sampled" if enough and len(returns) >= 2 else "insufficient_points",
            "method_note": "Unannualized return standard deviation between irregularly spaced captured bids; drawdown is peak-to-subsequent-observed-bid only.",
        })
    return output


def _rank_variant_rows(horizon_rows: list[dict[str, Any]], ranking_rows: list[dict[str, Any]], risk_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    price_risk = {row["item_id"]: row for row in risk_rows}
    aggregate: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    baseline_ranks: dict[int, list[float]] = defaultdict(list)
    candidate_ranks: dict[int, list[float]] = defaultdict(list)
    for row in ranking_rows:
        item_id = row.get("item_id")
        if not isinstance(item_id, int):
            continue
        if _number(row.get("legacy_rank")) is not None:
            baseline_ranks[item_id].append(float(row["legacy_rank"]))
        if _number(row.get("candidate_rank")) is not None:
            candidate_ranks[item_id].append(float(row["candidate_rank"]))
    for row in horizon_rows:
        if row.get("quantity") != 1 or row.get("horizon_hours") != 12 or row.get("entry_status") != "fully_filled":
            continue
        item_id = row.get("item_id")
        if not isinstance(item_id, int):
            continue
        if _number(row.get("best_capital_velocity_per_hour")) is not None:
            aggregate[item_id]["capital_velocity"].append(float(row["best_capital_velocity_per_hour"]))
        if _number(row.get("best_margin_pct_after_tax")) is not None:
            aggregate[item_id]["best_margin_pct"].append(float(row["best_margin_pct_after_tax"]))
    item_ids = sorted(set(baseline_ranks) | set(candidate_ranks) | set(aggregate) | set(price_risk))
    interim = []
    for item_id in item_ids:
        velocities = aggregate[item_id]["capital_velocity"]
        margins = aggregate[item_id]["best_margin_pct"]
        drawdown = price_risk.get(item_id, {}).get("max_observed_bid_drawdown_pct")
        median_velocity = median(velocities) if velocities else None
        median_margin = median(margins) if margins else None
        risk_score = median_margin - drawdown if median_margin is not None and _number(drawdown) is not None else None
        interim.append({
            "item_id": item_id,
            "baseline_median_rank": median(baseline_ranks[item_id]) if baseline_ranks[item_id] else None,
            "experimental_median_rank": median(candidate_ranks[item_id]) if candidate_ranks[item_id] else None,
            "capital_velocity_samples": len(velocities),
            "capital_velocity_median_per_hour": median_velocity,
            "best_observed_margin_median_pct": median_margin,
            "max_observed_bid_drawdown_pct": drawdown,
            "risk_premium_score_pct_points": risk_score,
        })
    cv_sorted = sorted((row for row in interim if row["capital_velocity_median_per_hour"] is not None), key=lambda row: (-row["capital_velocity_median_per_hour"], row["item_id"]))
    risk_sorted = sorted((row for row in interim if row["risk_premium_score_pct_points"] is not None), key=lambda row: (-row["risk_premium_score_pct_points"], row["item_id"]))
    for rank, row in enumerate(cv_sorted, 1):
        row["capital_velocity_rank"] = rank
    for rank, row in enumerate(risk_sorted, 1):
        row["risk_premium_rank"] = rank
    for row in interim:
        row.setdefault("capital_velocity_rank", None)
        row.setdefault("risk_premium_rank", None)
    return sorted(interim, key=lambda row: (row["baseline_median_rank"] is None, row["baseline_median_rank"] or 10**9, row["item_id"]))


def analyze_economic_snapshots(
    snapshot_pairs: list[tuple[dict[str, Any], str]],
    trades: list[dict[str, Any]],
    ranking_rows: list[dict[str, Any]],
    *,
    quantities: tuple[int, ...] = DEFAULT_QUANTITIES,
    horizons_hours: tuple[int, ...] = DEFAULT_HORIZONS_HOURS,
    exit_shocks_pct: tuple[float, ...] = DEFAULT_EXIT_SHOCKS_PCT,
) -> dict[str, Any]:
    if not snapshot_pairs:
        raise ValueError("no valid snapshots were supplied")
    if not quantities or any(isinstance(q, bool) or not isinstance(q, int) or q < 1 for q in quantities) or len(set(quantities)) != len(quantities):
        raise ValueError("quantities must be unique positive integers")
    if not horizons_hours or any(isinstance(h, bool) or not isinstance(h, int) or h < 1 or h > 12 for h in horizons_hours) or len(set(horizons_hours)) != len(horizons_hours):
        raise ValueError("horizons must be unique positive integers no greater than 12")
    if any(_number(shock) is None or float(shock) < 0 or float(shock) >= 100 for shock in exit_shocks_pct) or len(set(exit_shocks_pct)) != len(exit_shocks_pct):
        raise ValueError("exit shocks must be unique finite numbers in [0, 100)")

    prepared = []
    for payload, digest in snapshot_pairs:
        ref_time = parse_utc(payload.get("metadata", {}).get("reference_time_utc"))
        if ref_time is not None:
            prepared.append((ref_time, payload, digest))
    prepared.sort(key=lambda row: row[0])
    if not prepared:
        raise ValueError("no snapshots have valid reference times")

    # Ranking rows are only emitted by the existing analyzer for timing-valid books.
    valid_digests = {str(row["snapshot_sha256"]) for row in ranking_rows if row.get("snapshot_sha256")}
    payload_by_digest = {digest: payload for _, payload, digest in prepared}
    depth_obs = _depth_observations(snapshot_pairs, valid_digests)
    analysis_end = max(
        (observed_at for observations in depth_obs.values() for observed_at, _depth, _tax in observations),
        default=prepared[-1][0],
    )
    first_time = prepared[0][0]
    entry_cutoff = first_time + timedelta(hours=12)
    filtered_trades = [
        trade for trade in trades
        if parse_utc(trade.get("snapshot_reference_time_utc")) is not None
        and parse_utc(trade.get("snapshot_reference_time_utc")) <= entry_cutoff
    ]

    rank_metadata = {
        (str(row.get("snapshot_sha256")), row.get("item_id")): row
        for row in ranking_rows
        if row.get("snapshot_sha256") and isinstance(row.get("item_id"), int)
    }
    horizon_rows: list[dict[str, Any]] = []
    entry_only_rows: list[dict[str, Any]] = []
    for trade in filtered_trades:
        base_info = _entry_base(trade, payload_by_digest, depth_obs)
        if base_info is None:
            continue
        base, future = base_info
        rank_meta = rank_metadata.get((str(trade.get("snapshot_sha256")), trade.get("item_id")), {})
        base["baseline_rank"] = rank_meta.get("legacy_rank")
        base["candidate_rank"] = rank_meta.get("candidate_rank", trade.get("candidate_rank"))
        entry_payload = payload_by_digest[trade["snapshot_sha256"]]
        entry_depth = _snapshot_rows(entry_payload)[trade["item_id"]]["market_depth"]
        entry_only_rows.append(dict(base))
        for horizon in horizons_hours:
            horizon_rows.append(_evaluate_horizon(base, entry_depth, future, analysis_end, horizon, exit_shocks_pct))

    by_quantity_horizon = {}
    for quantity in quantities:
        for horizon in horizons_hours:
            cohort = [row for row in horizon_rows if row["quantity"] == quantity and row["horizon_hours"] == horizon]
            filled = [row for row in cohort if row["entry_status"] == "fully_filled"]
            mature = [row for row in filled if row["observation_window_complete"]]
            with_book = [row for row in mature if row["future_book_observations"] > 0]
            with_full_exit = [row for row in mature if row["full_exit_observations"] > 0]
            profitable = [row for row in mature if row["profitable_full_exit_observations"] > 0]
            best_profits = [float(row["best_profit_after_tax"]) for row in with_full_exit if _number(row.get("best_profit_after_tax")) is not None]
            margins = [float(row["best_margin_pct_after_tax"]) for row in with_full_exit if _number(row.get("best_margin_pct_after_tax")) is not None]
            first_exits = [float(row["first_full_exit_hours"]) for row in with_full_exit if _number(row.get("first_full_exit_hours")) is not None]
            first_profitable = [float(row["first_profitable_exit_hours"]) for row in profitable if _number(row.get("first_profitable_exit_hours")) is not None]
            velocities = [float(row["best_capital_velocity_per_hour"]) for row in with_full_exit if _number(row.get("best_capital_velocity_per_hour")) is not None]
            impact = [float(row["median_exit_impact_pct_vs_best_bid"]) for row in with_full_exit if _number(row.get("median_exit_impact_pct_vs_best_bid")) is not None]
            summary_key = f"q{quantity}_h{horizon}"
            by_quantity_horizon[summary_key] = {
                "quantity": quantity,
                "horizon_hours": horizon,
                "candidate_entries": len(cohort),
                "fully_filled_entries": len(filled),
                "entry_depth_insufficient_or_invalid": sum(row["entry_status"] != "fully_filled" for row in cohort),
                "matured_fully_filled_entries": len(mature),
                "censored_entries": sum(not row["observation_window_complete"] for row in filled),
                "matured_entries_with_future_book_observation": len(with_book),
                "matured_entries_with_any_full_exit": len(with_full_exit),
                "matured_entries_with_profitable_full_exit": len(profitable),
                "profitable_exit_rate_among_matured_entries_with_future_book_pct": len(profitable) / len(with_book) * 100.0 if with_book else None,
                "profitable_exit_rate_among_matured_entries_pct": len(profitable) / len(mature) * 100.0 if mature else None,
                "median_capital_required": median([float(row["entry_capital_required"]) for row in filled if _number(row.get("entry_capital_required")) is not None]) if filled else None,
                "median_best_profit_after_tax_when_full_exit_observed": median(best_profits) if best_profits else None,
                "median_best_margin_pct_when_full_exit_observed": median(margins) if margins else None,
                "median_time_to_first_full_exit_hours": median(first_exits) if first_exits else None,
                "median_time_to_first_profitable_exit_hours": median(first_profitable) if first_profitable else None,
                "median_best_capital_velocity_per_hour": median(velocities) if velocities else None,
                "median_exit_impact_pct_vs_best_bid": median(impact) if impact else None,
            }

    risk_rows = _price_risk_rows(snapshot_pairs, valid_digests)
    ranking_variant_rows = _rank_variant_rows(horizon_rows, ranking_rows, risk_rows)
    impact_summary = {}
    for quantity in quantities:
        entry_rows = [row for row in entry_only_rows if row["quantity"] == quantity]
        filled = [row for row in entry_rows if row.get("entry_status") == "fully_filled"]
        impacts = [float(row["entry_impact_pct_vs_best_ask"]) for row in filled if _number(row.get("entry_impact_pct_vs_best_ask")) is not None]
        costs = [float(row["entry_capital_required"]) for row in filled if _number(row.get("entry_capital_required")) is not None]
        impact_summary[str(quantity)] = {
            "candidate_entry_rows": len(entry_rows),
            "fully_filled_entries": len(filled),
            "not_fully_fillable_entries": len(entry_rows) - len(filled),
            "median_capital_required": median(costs) if costs else None,
            "max_capital_required": max(costs) if costs else None,
            "median_entry_impact_pct_vs_best_ask": median(impacts) if impacts else None,
            "max_entry_impact_pct_vs_best_ask": max(impacts) if impacts else None,
            "median_size_pct_of_daily_volume": median([float(row["size_pct_of_daily_volume"]) for row in filled if _number(row.get("size_pct_of_daily_volume")) is not None]) if any(_number(row.get("size_pct_of_daily_volume")) is not None for row in filled) else None,
        }

    return {
        "report_type": "offline-economic-market-depth-analysis",
        "snapshot_count": len(snapshot_pairs),
        "timing_valid_snapshot_count_from_existing_analyzer": len(valid_digests),
        "first_snapshot_reference_time_utc": first_time.isoformat().replace("+00:00", "Z"),
        "last_snapshot_reference_time_utc": prepared[-1][0].isoformat().replace("+00:00", "Z"),
        "observed_collection_span_hours": round((prepared[-1][0] - first_time).total_seconds() / 3600.0, 4),
        "entry_cohort_cutoff_utc": entry_cutoff.isoformat().replace("+00:00", "Z"),
        "analysis_end_time_utc": analysis_end.isoformat().replace("+00:00", "Z"),
        "candidate_entry_rows_by_quantity": {str(q): sum(row["quantity"] == q for row in entry_only_rows) for q in quantities},
        "outcomes_by_quantity_and_horizon": by_quantity_horizon,
        "market_impact_by_quantity": impact_summary,
        "price_risk_rows": risk_rows,
        "ranking_variant_rows": ranking_variant_rows,
        "validation": {
            "same_sample_comparison": "computed; baseline ranks and experimental ranks are paired to the same captured snapshots where available",
            "independent_holdout": "not_run_insufficient_temporal_coverage",
            "holdout_note": "The 24-hour pilot is an exploratory sample with overlapping/repeated item cohorts. It does not provide an independently predeclared later holdout period. Collect a separate 7–14 day dataset, pre-register a time split, and embargo at least the 12-hour exit horizon before claiming validation.",
            "production_ranking_changed": False,
            "production_threshold_percent": 8,
            "undercutting_scenario": "not_computed; captured market_settings.json does not include a confirmed minimum price tick",
        },
        "limitations": [
            "All entries and exits are hypothetical; no real orders were placed.",
            "A full exit means only that the entire target quantity fits in one captured bid book, not that an order would have filled in a live queue.",
            "A missing future book observation is unknown, not a loss; a censored horizon is not a failed exit.",
            "Capital Velocity is best observed after-tax profit divided by entry capital and the elapsed time to that best observation; it is descriptive hindsight, not a forecast and is not annualized.",
            "The risk-premium score is the median best observed after-tax margin minus the maximum observed bid drawdown in percentage points. It is a transparent heuristic, not a fitted or validated model.",
            "Return volatility is unannualized standard deviation of returns between irregularly spaced sampled best bids; do not compare it to a regular-interval volatility estimate without normalizing intervals.",
            "Only 24 captured snapshots cover about 23.14 hours; this does not support an independent calibration/holdout claim.",
            "The minimum price tick is absent from captured settings, so one-tick undercutting is deliberately omitted.",
        ],
        "_horizon_rows": horizon_rows,
        "_entry_rows": entry_only_rows,
    }


def write_report(output_dir: Path, report: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    horizon_rows = report.pop("_horizon_rows", [])
    entry_rows = report.pop("_entry_rows", [])
    (output_dir / "economic_market_depth_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    def write_csv(filename: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            (output_dir / filename).write_text("", encoding="utf-8")
            return
        keys = list(dict.fromkeys(key for row in rows for key in row.keys()))
        with (output_dir / filename).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=keys, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
    write_csv("economic_trade_horizons.csv", horizon_rows)
    write_csv("economic_entry_impact.csv", entry_rows)
    write_csv("economic_price_risk.csv", report["price_risk_rows"])
    write_csv("economic_ranking_variants.csv", report["ranking_variant_rows"])

    lines = [
        "# Offline economic market-depth report",
        "",
        f"- Unique snapshots: {report['snapshot_count']} (timing-valid snapshots used for replay: {report['timing_valid_snapshot_count_from_existing_analyzer']})",
        f"- Observed span: {report['observed_collection_span_hours']} hours",
        f"- First snapshot: `{report['first_snapshot_reference_time_utc']}`",
        f"- Last snapshot: `{report['last_snapshot_reference_time_utc']}`",
        f"- Entry cohort cutoff: `{report['entry_cohort_cutoff_utc']}`",
        "",
        "## Exit outcomes by quantity and horizon",
        "",
        "| Quantity | Horizon | Entries | Matured | Censored | Matured with a future book | Any full exit | Profitable full exit | Hit rate when future book observed | Median best net PnL | Median best margin |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key in sorted(report["outcomes_by_quantity_and_horizon"], key=lambda k: (report["outcomes_by_quantity_and_horizon"][k]["quantity"], report["outcomes_by_quantity_and_horizon"][k]["horizon_hours"])):
        item = report["outcomes_by_quantity_and_horizon"][key]
        rate = item["profitable_exit_rate_among_matured_entries_with_future_book_pct"]
        net = item["median_best_profit_after_tax_when_full_exit_observed"]
        margin = item["median_best_margin_pct_when_full_exit_observed"]
        lines.append(f"| {item['quantity']} | {item['horizon_hours']}h | {item['candidate_entries']} | {item['matured_fully_filled_entries']} | {item['censored_entries']} | {item['matured_entries_with_future_book_observation']} | {item['matured_entries_with_any_full_exit']} | {item['matured_entries_with_profitable_full_exit']} | {f'{rate:.2f}%' if rate is not None else 'n/a'} | {f'{net:.3f}' if net is not None else 'n/a'} | {f'{margin:.3f}%' if margin is not None else 'n/a'} |")
    lines += ["", "## Market impact", "", "| Quantity | Candidate rows | Fully fillable entries | Not fully fillable | Median capital | Median entry impact vs best ask | Median size / 24h volume |", "|---:|---:|---:|---:|---:|---:|---:|"]
    for quantity, item in sorted(report["market_impact_by_quantity"].items(), key=lambda pair: int(pair[0])):
        capital = item["median_capital_required"]
        impact = item["median_entry_impact_pct_vs_best_ask"]
        volume = item["median_size_pct_of_daily_volume"]
        lines.append(f"| {quantity} | {item['candidate_entry_rows']} | {item['fully_filled_entries']} | {item['not_fully_fillable_entries']} | {f'{capital:.3f}' if capital is not None else 'n/a'} | {f'{impact:.3f}%' if impact is not None else 'n/a'} | {f'{volume:.5f}%' if volume is not None else 'n/a'} |")
    lines += ["", "## Model comparison and validation", "", "- Capital Velocity variant: rank by the median observed `best after-tax profit / (entry capital × hours to that observation)` for quantity 1 and the 12-hour horizon.", "- Risk-premium variant: median best observed after-tax margin minus maximum observed bid drawdown, in percentage points. This heuristic is not calibrated.", "- These are same-sample retrospective diagnostics. The score uses future outcomes from this same pilot and therefore is not evidence of prospective performance.", "- Independent holdout: **not run**. The pilot is too short to provide a separately predeclared temporal holdout with a 12-hour outcome horizon.", "- Undercutting by one tick: **not computed** because the captured market settings do not confirm the minimum tick size.", "", "## Limitations", ""]
    lines.extend(f"- {note}" for note in report["limitations"])
    (output_dir / "economic_market_depth_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
