"""Offline analysis for the approved Market Flipper ROI threshold experiment."""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_THRESHOLDS = (5.0, 10.0, 15.0)
DEFAULT_QUANTITIES = (100, 250, 500, 1000)
EXECUTION_LIQUIDITY_STATUSES = {
    "sufficient_visible_liquidity",
    "liquidity_limited",
    "incomplete_book",
}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    offset = parsed.utcoffset()
    if parsed.tzinfo is None or offset is None or offset.total_seconds() != 0:
        return None
    return parsed


def load_snapshot(path: str | Path) -> dict[str, Any]:
    """Load and validate the minimal structure of one saved scan report."""
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read snapshot {source}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("candidates"), list):
        raise ValueError(
            f"Snapshot {source} must be a Market Flipper report with candidates."
        )
    if (
        not isinstance(payload.get("captured_at_utc"), str)
        or not payload["captured_at_utc"]
    ):
        raise ValueError(f"Snapshot {source} is missing captured_at_utc.")
    return {"path": str(source), "payload": payload}


def _passive_metrics(
    row: dict[str, Any], quantity: int, tax_pct: float
) -> dict[str, Any]:
    """Derive passive ROI and use visible execution depth when the schema provides it."""
    bid = _finite(row.get("best_bid_price"))
    ask = _finite(row.get("best_ask_price"))
    per_unit = _finite(row.get("net_profit_per_unit"))
    margin = _finite(row.get("net_margin_pct"))
    scenarios = row.get("quantity_scenarios")
    scenario = scenarios.get(str(quantity)) if isinstance(scenarios, dict) else None
    coverage_value = (
        scenario.get("top_level_covers_quantity")
        if isinstance(scenario, dict)
        else None
    )
    bid_qty = _finite(row.get("best_bid_quantity"))
    ask_qty = _finite(row.get("best_ask_quantity"))
    if isinstance(coverage_value, bool):
        top_level_coverage = coverage_value
    elif bid_qty is not None and ask_qty is not None:
        top_level_coverage = bid_qty >= quantity and ask_qty >= quantity
    else:
        top_level_coverage = None

    execution = (
        scenario.get("execution_feasibility") if isinstance(scenario, dict) else None
    )
    execution_present = isinstance(scenario, dict) and (
        "execution_feasibility" in scenario
    )
    if not execution_present:
        liquidity_status = "legacy_top1"
        visible_coverage = top_level_coverage
        entry_fill_ratio = None
        exit_fill_ratio = None
        estimated_entry_price = None
        estimated_exit_price = None
        execution_net_pnl = None
    else:
        reported_status = (
            execution.get("liquidity_status") if isinstance(execution, dict) else None
        )
        liquidity_status = (
            reported_status
            if reported_status in EXECUTION_LIQUIDITY_STATUSES
            else "unknown"
        )
        requested = (
            execution.get("requested_quantity") if isinstance(execution, dict) else None
        )
        quantity_matches = requested is None or (
            isinstance(requested, int)
            and not isinstance(requested, bool)
            and requested == quantity
        )
        visible_coverage = (
            liquidity_status == "sufficient_visible_liquidity"
            and isinstance(execution, dict)
            and execution.get("visible_depth_covers_requested_quantity") is True
            and quantity_matches
        )
        entry_fill = (
            execution.get("entry_fill_estimate")
            if isinstance(execution, dict)
            else None
        )
        exit_fill = (
            execution.get("exit_fill_estimate") if isinstance(execution, dict) else None
        )
        entry_fill_ratio = (
            _finite(entry_fill.get("visible_fill_ratio"))
            if isinstance(entry_fill, dict)
            else None
        )
        exit_fill_ratio = (
            _finite(exit_fill.get("visible_fill_ratio"))
            if isinstance(exit_fill, dict)
            else None
        )
        estimated_entry_price = (
            _finite(execution.get("estimated_entry_price"))
            if isinstance(execution, dict)
            else None
        )
        estimated_exit_price = (
            _finite(execution.get("estimated_exit_price"))
            if isinstance(execution, dict)
            else None
        )
        execution_net_pnl = (
            _finite(execution.get("estimated_net_pnl_after_tax"))
            if isinstance(execution, dict)
            else None
        )

    execution_fields = {
        "execution_feasibility_present": execution_present,
        "execution_liquidity_status": liquidity_status,
        "visible_depth_covers_quantity": visible_coverage,
        "entry_visible_fill_ratio": entry_fill_ratio,
        "exit_visible_fill_ratio": exit_fill_ratio,
        "estimated_entry_price": estimated_entry_price,
        "estimated_exit_price": estimated_exit_price,
        "execution_net_profit": execution_net_pnl,
    }
    if bid is None or ask is None or per_unit is None or margin is None or bid <= 0:
        return {
            "valid": False,
            "reason": "missing_passive_inputs",
            "top_level_covers_quantity": top_level_coverage,
            **execution_fields,
        }
    capital = bid * quantity
    return {
        "valid": True,
        "roi_pct": margin,
        "capital": capital,
        "net_profit": per_unit * quantity,
        "bid_quantity": bid_qty,
        "ask_quantity": ask_qty,
        "top_level_covers_quantity": top_level_coverage,
        "visible_depth_covers_quantity": visible_coverage,
        "tax_pct": tax_pct,
        "bid": bid,
        "ask": ask,
        **execution_fields,
    }


def _sweep_metrics(
    row: dict[str, Any], quantity: int, tax_pct: float
) -> dict[str, Any]:
    """Calculate immediate visible-book sweep PnL only when both sides fill."""
    scenarios = row.get("quantity_scenarios")
    scenario = scenarios.get(str(quantity)) if isinstance(scenarios, dict) else None
    if not isinstance(scenario, dict):
        return {"valid": False, "reason": "missing_sweep_scenario"}
    sweep = scenario.get("immediate_book_sweep")
    if (
        not isinstance(sweep, dict)
        or sweep.get("complete_for_requested_quantity") is not True
    ):
        return {"valid": False, "reason": "incomplete_sweep"}
    buy = sweep.get("buy_through_asks")
    sell = sweep.get("sell_through_bids")
    if not isinstance(buy, dict) or not isinstance(sell, dict):
        return {"valid": False, "reason": "missing_sweep_sides"}
    cost = _finite(buy.get("gross_value_for_visible_fill"))
    proceeds = _finite(sell.get("gross_value_for_visible_fill"))
    if cost is None or proceeds is None or cost <= 0:
        return {"valid": False, "reason": "missing_sweep_values"}
    pnl = proceeds * (1.0 - tax_pct / 100.0) - cost
    return {
        "valid": True,
        "capital": cost,
        "net_profit": pnl,
        "roi_pct": pnl / cost * 100.0,
    }


def _numeric_summary(values: Iterable[Any]) -> dict[str, float | int | None]:
    clean = [number for value in values if (number := _finite(value)) is not None]
    return {
        "count": len(clean),
        "median": statistics.median(clean) if clean else None,
        "min": min(clean) if clean else None,
        "max": max(clean) if clean else None,
    }


def _build_item_aggregates(
    observations: list[dict[str, Any]], snapshot_count: int
) -> list[dict[str, Any]]:
    """Aggregate passive observations by item, threshold, and quantity."""
    groups: dict[tuple[float, int, int], list[dict[str, Any]]] = {}
    for row in observations:
        groups.setdefault(
            (row["threshold_pct"], row["quantity"], row["item_id"]), []
        ).append(row)

    result = []
    for (threshold, quantity, item_id), rows in sorted(groups.items()):
        valid = [
            r for r in rows if r["passive_valid"] and r["passive_roi_pct"] is not None
        ]
        qualified = [r for r in rows if r["passive_qualifies"]]
        roi = _numeric_summary(r["passive_roi_pct"] for r in valid)
        qualified_roi = _numeric_summary(r["passive_roi_pct"] for r in qualified)
        profit = _numeric_summary(r["passive_net_profit"] for r in qualified)
        capital = _numeric_summary(r["passive_capital"] for r in qualified)
        observed_count = len({r["snapshot_index"] for r in rows})
        qualified_count = len({r["snapshot_index"] for r in qualified})
        result.append(
            {
                "threshold_pct": threshold,
                "quantity": quantity,
                "item_id": item_id,
                "name": rows[0]["name"],
                "observed_snapshots": observed_count,
                "possible_snapshots": snapshot_count,
                "passive_valid_snapshots": len({r["snapshot_index"] for r in valid}),
                "qualifying_snapshots": qualified_count,
                "qualified_in_all_snapshots": qualified_count == snapshot_count,
                "roi_median_pct": roi["median"],
                "roi_min_pct": roi["min"],
                "roi_max_pct": roi["max"],
                "qualifying_roi_median_pct": qualified_roi["median"],
                "qualifying_roi_min_pct": qualified_roi["min"],
                "qualifying_roi_max_pct": qualified_roi["max"],
                "median_net_profit": profit["median"],
                "min_net_profit": profit["min"],
                "max_net_profit": profit["max"],
                "median_required_capital": capital["median"],
                "top_level_coverage_by_snapshot": {
                    str(r["snapshot_index"]): r["top_level_covers_quantity"]
                    for r in rows
                },
                "execution_liquidity_by_snapshot": {
                    str(r["snapshot_index"]): r["execution_liquidity_status"]
                    for r in rows
                },
                "visible_depth_coverage_by_snapshot": {
                    str(r["snapshot_index"]): r["visible_depth_covers_quantity"]
                    for r in rows
                },
                "entry_fill_ratio_summary": _numeric_summary(
                    r["entry_visible_fill_ratio"] for r in rows
                ),
                "exit_fill_ratio_summary": _numeric_summary(
                    r["exit_visible_fill_ratio"] for r in rows
                ),
            }
        )
    return result


def _build_sweep_summaries(
    observations: list[dict[str, Any]], quantities: tuple[int, ...]
) -> list[dict[str, Any]]:
    """Summarize complete sweeps once per snapshot, item, and quantity."""
    # A sweep is independent of threshold and is counted once per snapshot/item/quantity.
    unique: dict[tuple[int, int, int], dict[str, Any]] = {}
    for row in observations:
        unique.setdefault((row["snapshot_index"], row["item_id"], row["quantity"]), row)

    result = []
    for quantity in quantities:
        rows = [row for key, row in unique.items() if key[2] == quantity]
        complete = [
            row
            for row in rows
            if row["sweep_valid"] and row["sweep_net_profit"] is not None
        ]
        pnls = [row["sweep_net_profit"] for row in complete]
        roi = _numeric_summary(row["sweep_roi_pct"] for row in complete)
        pnl = _numeric_summary(pnls)
        positive = sum(value > 1e-9 for value in pnls)
        negative = sum(value < -1e-9 for value in pnls)
        result.append(
            {
                "quantity": quantity,
                "total_observations": len(rows),
                "complete_observations": len(complete),
                "incomplete_observations": len(rows) - len(complete),
                "unique_items": len({row["item_id"] for row in rows}),
                "positive_pnl_count": positive,
                "zero_pnl_count": len(pnls) - positive - negative,
                "negative_pnl_count": negative,
                "median_roi_pct": roi["median"],
                "min_roi_pct": roi["min"],
                "max_roi_pct": roi["max"],
                "median_net_profit": pnl["median"],
                "min_net_profit": pnl["min"],
                "max_net_profit": pnl["max"],
            }
        )
    return result


def analyze_snapshots(
    snapshots: list[dict[str, Any]],
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
    quantities: tuple[int, ...] = DEFAULT_QUANTITIES,
) -> dict[str, Any]:
    """Analyze snapshots while keeping passive offers separate from taker sweeps."""
    if not snapshots:
        raise ValueError("At least one snapshot is required.")
    if not thresholds or any(_finite(x) is None or x < 0 for x in thresholds):
        raise ValueError("Thresholds must be finite non-negative percentages.")
    if len(set(thresholds)) != len(thresholds):
        raise ValueError("Thresholds must be unique.")
    if not quantities or any(
        isinstance(q, bool) or not isinstance(q, int) or q <= 0 for q in quantities
    ):
        raise ValueError("Quantities must be positive integers.")
    if len(set(quantities)) != len(quantities):
        raise ValueError("Quantities must be unique.")

    observations: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    snapshot_metadata: list[dict[str, Any]] = []
    for index, snap in enumerate(snapshots, start=1):
        payload = snap["payload"]
        captured = payload["captured_at_utc"]
        settings = payload.get("settings")
        tax = (
            _finite(settings.get("sell_tax_percentage"))
            if isinstance(settings, dict)
            else None
        )
        tax_request_started_at = (
            settings.get("sell_tax_request_started_at_utc")
            if isinstance(settings, dict)
            else None
        )
        tax_fetched_at = (
            settings.get("sell_tax_fetched_at_utc")
            if isinstance(settings, dict)
            else None
        )
        tax_request_started = _parse_utc_timestamp(tax_request_started_at)
        tax_fetched = _parse_utc_timestamp(tax_fetched_at)
        tax_source = (
            settings.get("sell_tax_source_endpoint")
            if isinstance(settings, dict)
            else None
        )
        tax_source_field = (
            settings.get("sell_tax_source_field")
            if isinstance(settings, dict)
            else None
        )
        snapshot_metadata.append(
            {
                "path": snap.get("path"),
                "captured_at_utc": captured,
                "sell_tax_percentage": tax,
                "sell_tax_request_started_at_utc": tax_request_started_at,
                "sell_tax_fetched_at_utc": tax_fetched_at,
                "sell_tax_source_endpoint": tax_source,
                "sell_tax_source_field": tax_source_field,
            }
        )
        if tax is None or not 0 <= tax <= 100:
            errors.append({"snapshot": index, "error": "invalid_or_missing_sell_tax"})
            continue
        if (
            tax_request_started is None
            or tax_fetched is None
            or tax_fetched < tax_request_started
        ):
            errors.append(
                {"snapshot": index, "error": "invalid_or_missing_sell_tax_timestamp"}
            )
            continue
        if (
            tax_source != "/api/Configuration/market-settings"
            or tax_source_field != "sellTaxPercentage"
        ):
            errors.append(
                {"snapshot": index, "error": "invalid_or_missing_sell_tax_source"}
            )
            continue
        for row in payload["candidates"]:
            if (
                not isinstance(row, dict)
                or isinstance(row.get("item_id"), bool)
                or not isinstance(row.get("item_id"), int)
            ):
                errors.append({"snapshot": index, "error": "invalid_candidate_row"})
                continue
            candidate_tax = _finite(row.get("sell_tax_percentage"))
            if candidate_tax is None or not math.isclose(
                candidate_tax, tax, rel_tol=0.0, abs_tol=1e-9
            ):
                errors.append(
                    {
                        "snapshot": index,
                        "error": "candidate_sell_tax_mismatch",
                        "item_id": row["item_id"],
                    }
                )
                continue
            for quantity in quantities:
                passive = _passive_metrics(row, quantity, tax)
                sweep = _sweep_metrics(row, quantity, tax)
                for threshold in thresholds:
                    qualifies = (
                        passive.get("valid") is True
                        and passive.get("roi_pct") is not None
                        and passive["roi_pct"] >= threshold
                        and passive.get("visible_depth_covers_quantity") is True
                    )
                    observations.append(
                        {
                            "snapshot_index": index,
                            "captured_at_utc": captured,
                            "sell_tax_percentage": tax,
                            "sell_tax_request_started_at_utc": tax_request_started_at,
                            "sell_tax_fetched_at_utc": tax_fetched_at,
                            "source": snap.get("path"),
                            "item_id": row["item_id"],
                            "name": str(row.get("name") or f"Item #{row['item_id']}"),
                            "threshold_pct": threshold,
                            "quantity": quantity,
                            "passive_valid": passive.get("valid", False),
                            "passive_qualifies": bool(qualifies),
                            "passive_roi_pct": passive.get("roi_pct"),
                            "passive_capital": passive.get("capital"),
                            "passive_net_profit": passive.get("net_profit"),
                            "top_level_covers_quantity": passive.get(
                                "top_level_covers_quantity"
                            ),
                            "execution_feasibility_present": passive.get(
                                "execution_feasibility_present"
                            ),
                            "execution_liquidity_status": passive.get(
                                "execution_liquidity_status"
                            ),
                            "visible_depth_covers_quantity": passive.get(
                                "visible_depth_covers_quantity"
                            ),
                            "entry_visible_fill_ratio": passive.get(
                                "entry_visible_fill_ratio"
                            ),
                            "exit_visible_fill_ratio": passive.get(
                                "exit_visible_fill_ratio"
                            ),
                            "estimated_entry_price": passive.get(
                                "estimated_entry_price"
                            ),
                            "estimated_exit_price": passive.get("estimated_exit_price"),
                            "execution_net_profit": passive.get("execution_net_profit"),
                            "best_bid_quantity": passive.get("bid_quantity"),
                            "best_ask_quantity": passive.get("ask_quantity"),
                            "best_bid_price": passive.get("bid"),
                            "best_ask_price": passive.get("ask"),
                            "sweep_valid": sweep.get("valid", False),
                            "sweep_roi_pct": sweep.get("roi_pct"),
                            "sweep_capital": sweep.get("capital"),
                            "sweep_net_profit": sweep.get("net_profit"),
                        }
                    )

    item_aggregates = _build_item_aggregates(observations, len(snapshots))
    sweep_summaries = _build_sweep_summaries(observations, quantities)
    sweep_by_quantity = {row["quantity"]: row for row in sweep_summaries}

    summaries = []
    for threshold in thresholds:
        for quantity in quantities:
            rows = [
                r
                for r in observations
                if r["threshold_pct"] == threshold and r["quantity"] == quantity
            ]
            eligible = [r for r in rows if r["passive_qualifies"]]
            grouped = [
                r
                for r in item_aggregates
                if r["threshold_pct"] == threshold and r["quantity"] == quantity
            ]
            summaries.append(
                {
                    "threshold_pct": threshold,
                    "quantity": quantity,
                    "candidate_observations": len(eligible),
                    "unique_items": len({r["item_id"] for r in eligible}),
                    "items_qualified_in_all_snapshots": sum(
                        1 for r in grouped if r["qualified_in_all_snapshots"]
                    ),
                    "median_passive_roi_pct": _numeric_summary(
                        r["passive_roi_pct"] for r in eligible
                    )["median"],
                    "median_passive_net_profit": _numeric_summary(
                        r["passive_net_profit"] for r in eligible
                    )["median"],
                    "max_passive_net_profit": _numeric_summary(
                        r["passive_net_profit"] for r in eligible
                    )["max"],
                    "median_required_capital": _numeric_summary(
                        r["passive_capital"] for r in eligible
                    )["median"],
                    "sweep_complete_observations": sweep_by_quantity[quantity][
                        "complete_observations"
                    ],
                    "execution_status_counts": {
                        status: sum(
                            row["execution_liquidity_status"] == status for row in rows
                        )
                        for status in (
                            "sufficient_visible_liquidity",
                            "liquidity_limited",
                            "incomplete_book",
                            "legacy_top1",
                            "unknown",
                        )
                    },
                }
            )

    rankings: dict[str, Any] = {}
    for threshold in thresholds:
        for quantity in quantities:
            eligible = [
                row
                for row in item_aggregates
                if row["threshold_pct"] == threshold
                and row["quantity"] == quantity
                and row["qualifying_snapshots"] > 0
            ]
            key = f"{threshold:g}% / {quantity}"
            by_profit = sorted(
                eligible,
                key=lambda row: (
                    row["median_net_profit"] is not None,
                    row["median_net_profit"]
                    if row["median_net_profit"] is not None
                    else float("-inf"),
                    -row["item_id"],
                ),
                reverse=True,
            )[:10]
            by_roi = sorted(
                eligible,
                key=lambda row: (
                    row["qualifying_roi_median_pct"] is not None,
                    row["qualifying_roi_median_pct"]
                    if row["qualifying_roi_median_pct"] is not None
                    else float("-inf"),
                    -row["item_id"],
                ),
                reverse=True,
            )[:10]
            rankings[key] = {"by_nominal_profit": by_profit, "by_roi": by_roi}

    base_threshold, base_quantity = thresholds[0], quantities[0]
    base_rows = [
        r
        for r in observations
        if r["threshold_pct"] == base_threshold and r["quantity"] == base_quantity
    ]
    by_item: dict[int, list[dict[str, Any]]] = {}
    for row in base_rows:
        by_item.setdefault(row["item_id"], []).append(row)
    stability = []
    for item_id, rows in sorted(by_item.items()):
        valid = [
            r for r in rows if r["passive_valid"] and r["passive_roi_pct"] is not None
        ]
        stats = _numeric_summary(r["passive_roi_pct"] for r in valid)
        qualifying = [r for r in rows if r["passive_qualifies"]]
        stability.append(
            {
                "item_id": item_id,
                "name": rows[0]["name"],
                "observed_snapshots": len({r["snapshot_index"] for r in rows}),
                "possible_snapshots": len(snapshots),
                "qualifying_snapshots": len({r["snapshot_index"] for r in qualifying}),
                "median_roi_pct": stats["median"],
                "min_roi_pct": stats["min"],
                "max_roi_pct": stats["max"],
                "roi_values_by_snapshot": {
                    str(r["snapshot_index"]): r["passive_roi_pct"] for r in valid
                },
            }
        )

    return {
        "schema_version": 2,
        "snapshot_count": len(snapshots),
        "snapshots": snapshot_metadata,
        "thresholds_pct": list(thresholds),
        "quantities": list(quantities),
        "summaries": summaries,
        "item_aggregates": item_aggregates,
        "sweep_summaries": sweep_summaries,
        "observations": observations,
        "stability": stability,
        "rankings": rankings,
        "errors": errors,
        "methodology": {
            "passive": "net_profit_per_unit / best_bid_price; qualification requires ROI threshold and visible quantity coverage",
            "execution_feasibility": "new snapshots require sufficient_visible_liquidity and visible_depth_covers_requested_quantity=true; snapshots without execution_feasibility retain the legacy Top 1 coverage rule",
            "item_aggregation": "one row per item_id, threshold and quantity; ROI distribution uses valid observations; qualifying profit/capital uses only qualifying snapshots",
            "ranking": "Top 10 contains unique item_id aggregates, ordered separately by median qualifying nominal profit and median qualifying ROI",
            "sweep": "de-duplicated by snapshot_index, item_id and quantity; seller tax applied to proceeds; zero classified with 1e-9 tolerance",
            "missing_values": "missing or incomplete values are not converted to zero",
            "stability": "matched by item_id; absence in a snapshot is not interpreted as zero ROI",
        },
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render the computed report as a human-readable Markdown summary."""
    lines = [
        "# Market Flipper — raport progów rentowności",
        "",
        f"- Migawki: **{report['snapshot_count']}**",
        f"- Progi ROI netto: **{', '.join(str(x) + '%' for x in report['thresholds_pct'])}**",
        f"- Ilości: **{', '.join(str(x) for x in report['quantities'])} szt.**",
        "",
        "## Podsumowanie pasywnego BUY → SELL",
        "",
        "| ROI min. | Ilość | Obserwacje kwalifikujące | Unikalne ID | ID we wszystkich migawkach | Mediana ROI | Mediana zysku | Maks. zysk | Mediana kapitału |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    def fmt(value: float | int | None, suffix: str = "") -> str:
        """Format optional numeric values without treating missing data as zero."""
        return "n/d" if value is None else f"{value:.2f}{suffix}"

    for row in report["summaries"]:
        lines.append(
            f"| {row['threshold_pct']:g}% | {row['quantity']} | {row['candidate_observations']} | {row['unique_items']} | "
            f"{row['items_qualified_in_all_snapshots']} | {fmt(row['median_passive_roi_pct'], '%')} | "
            f"{fmt(row['median_passive_net_profit'])} | {fmt(row['max_passive_net_profit'])} | {fmt(row['median_required_capital'])} |"
        )

    lines += [
        "",
        "## Widoczna wykonalność i płynność",
        "",
        "| ROI min. | Ilość | Wystarczająca płynność | Ograniczona płynność | Niekompletna księga | Legacy Top 1 | Nieznany status |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["summaries"]:
        counts = row.get("execution_status_counts", {})
        lines.append(
            f"| {row['threshold_pct']:g}% | {row['quantity']} | "
            f"{counts.get('sufficient_visible_liquidity', 0)} | "
            f"{counts.get('liquidity_limited', 0)} | "
            f"{counts.get('incomplete_book', 0)} | "
            f"{counts.get('legacy_top1', 0)} | {counts.get('unknown', 0)} |"
        )

    lines += [
        "",
        "## Pełne statystyki natychmiastowego sweepu",
        "",
        "| Ilość | Kompletne | Niekompletne | Dodatni PnL | Zerowy PnL | Ujemny PnL | Mediana ROI | Min ROI | Maks. ROI | Mediana PnL | Min PnL | Maks. PnL |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["sweep_summaries"]:
        lines.append(
            f"| {row['quantity']} | {row['complete_observations']} | {row['incomplete_observations']} | "
            f"{row['positive_pnl_count']} | {row['zero_pnl_count']} | {row['negative_pnl_count']} | "
            f"{fmt(row['median_roi_pct'], '%')} | {fmt(row['min_roi_pct'], '%')} | {fmt(row['max_roi_pct'], '%')} | "
            f"{fmt(row['median_net_profit'])} | {fmt(row['min_net_profit'])} | {fmt(row['max_net_profit'])} |"
        )

    lines += [
        "",
        "## Stabilność między migawkami",
        "",
        "| ID | Przedmiot | Migawki obecności | Migawki kwalifikacji | Mediana ROI | Min. ROI | Maks. ROI |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for row in report["stability"]:
        lines.append(
            f"| {row['item_id']} | {row['name']} | {row['observed_snapshots']}/{row['possible_snapshots']} | "
            f"{row['qualifying_snapshots']}/{row['possible_snapshots']} | {fmt(row['median_roi_pct'], '%')} | "
            f"{fmt(row['min_roi_pct'], '%')} | {fmt(row['max_roi_pct'], '%')} |"
        )

    lines += ["", "## Rankingi Top 10 unikalnych przedmiotów", ""]
    for key, ranks in report["rankings"].items():
        lines += [
            f"### {key}",
            "",
            "**Według mediany nominalnego zysku netto**",
            "",
            "| ID | Przedmiot | Migawki kwalifikacji | Mediana ROI | Zakres ROI | Mediana zysku | Mediana kapitału |",
            "|---:|---|---:|---:|---:|---:|---:|",
        ]
        for row in ranks["by_nominal_profit"]:
            roi_range = (
                f"{fmt(row['qualifying_roi_min_pct'], '%')}–"
                f"{fmt(row['qualifying_roi_max_pct'], '%')}"
            )
            lines.append(
                f"| {row['item_id']} | {row['name']} | {row['qualifying_snapshots']}/{row['possible_snapshots']} | "
                f"{fmt(row['qualifying_roi_median_pct'], '%')} | {roi_range} | "
                f"{fmt(row['median_net_profit'])} | {fmt(row['median_required_capital'])} |"
            )
        lines += [
            "",
            "**Według mediany ROI**",
            "",
            "| ID | Przedmiot | Migawki kwalifikacji | Mediana ROI | Zakres ROI | Mediana zysku | Mediana kapitału |",
            "|---:|---|---:|---:|---:|---:|---:|",
        ]
        for row in ranks["by_roi"]:
            roi_range = (
                f"{fmt(row['qualifying_roi_min_pct'], '%')}–"
                f"{fmt(row['qualifying_roi_max_pct'], '%')}"
            )
            lines.append(
                f"| {row['item_id']} | {row['name']} | {row['qualifying_snapshots']}/{row['possible_snapshots']} | "
                f"{fmt(row['qualifying_roi_median_pct'], '%')} | {roi_range} | "
                f"{fmt(row['median_net_profit'])} | {fmt(row['median_required_capital'])} |"
            )
        lines.append("")

    lines += ["## Błędy i ograniczenia", ""]
    lines += [
        f"- Migawka {row['snapshot']}: {row['error']}" for row in report["errors"]
    ] or ["- Brak błędów strukturalnych zgłoszonych przez analizator."]
    lines += [
        "",
        "Rankingi są deduplikowane po item_id i bazują na medianach obserwacji kwalifikujących. Statystyki sweepu są niezależne od progu ROI i deduplikowane po (snapshot_index, item_id, quantity). Pasywne wyniki są potencjałem, nie zrealizowanym PnL. Sweep jest odrębną symulacją natychmiastowego przejścia przez widoczne poziomy. Brak danych nie oznacza zera. Trzy migawki nie dowodzą długoterminowej trwałości ani prawdopodobieństwa realizacji.",
        "",
    ]
    return "\n".join(lines)


def write_reports(
    report: dict[str, Any], output_prefix: str | Path
) -> tuple[Path, Path, Path]:
    """Write the report as JSON, Markdown, and observation-level CSV."""
    prefix = Path(output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path, md_path, csv_path = (
        Path(str(prefix) + suffix) for suffix in (".json", ".md", ".csv")
    )
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_markdown(report), encoding="utf-8")
    # CSV contains every observation, not only Top 10 ranking entries.
    rows = report.get("observations", [])
    fields = [
        "snapshot_index",
        "captured_at_utc",
        "sell_tax_percentage",
        "sell_tax_request_started_at_utc",
        "sell_tax_fetched_at_utc",
        "item_id",
        "name",
        "threshold_pct",
        "quantity",
        "passive_roi_pct",
        "passive_capital",
        "passive_net_profit",
        "top_level_covers_quantity",
        "execution_feasibility_present",
        "execution_liquidity_status",
        "visible_depth_covers_quantity",
        "entry_visible_fill_ratio",
        "exit_visible_fill_ratio",
        "estimated_entry_price",
        "estimated_exit_price",
        "execution_net_profit",
        "sweep_valid",
        "sweep_roi_pct",
        "sweep_net_profit",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return json_path, md_path, csv_path
