"""Offline analysis for the approved Market Flipper ROI threshold experiment."""
from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path
from typing import Any, Iterable

DEFAULT_THRESHOLDS = (5.0, 10.0, 15.0)
DEFAULT_QUANTITIES = (100, 250, 500, 1000)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if result == result and abs(result) != float("inf") else None


def _median(values: Iterable[float]) -> float | None:
    clean = [v for v in values if _finite(v) is not None]
    return statistics.median(clean) if clean else None


def load_snapshot(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read snapshot {source}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("candidates"), list):
        raise ValueError(f"Snapshot {source} must be a Market Flipper report with candidates.")
    if not isinstance(payload.get("captured_at_utc"), str) or not payload["captured_at_utc"]:
        raise ValueError(f"Snapshot {source} is missing captured_at_utc.")
    return {"path": str(source), "payload": payload}


def _passive_metrics(row: dict[str, Any], quantity: int, tax_pct: float) -> dict[str, Any]:
    bid = _finite(row.get("best_bid_price"))
    ask = _finite(row.get("best_ask_price"))
    per_unit = _finite(row.get("net_profit_per_unit"))
    margin = _finite(row.get("net_margin_pct"))
    scenario = row.get("quantity_scenarios", {}).get(str(quantity), {})
    coverage = scenario.get("top_level_covers_quantity")
    bid_qty = _finite(row.get("best_bid_quantity"))
    ask_qty = _finite(row.get("best_ask_quantity"))
    if bid is None or ask is None or per_unit is None or margin is None or bid <= 0:
        return {"valid": False, "reason": "missing_passive_inputs"}
    capital = bid * quantity
    return {
        "valid": True,
        "roi_pct": margin,
        "capital": capital,
        "net_profit": per_unit * quantity,
        "bid_quantity": bid_qty,
        "ask_quantity": ask_qty,
        "top_level_covers_quantity": bool(coverage) if coverage is not None else (
            bid_qty is not None and ask_qty is not None and bid_qty >= quantity and ask_qty >= quantity
        ),
        "tax_pct": tax_pct,
        "bid": bid,
        "ask": ask,
    }


def _sweep_metrics(row: dict[str, Any], quantity: int, tax_pct: float) -> dict[str, Any]:
    scenario = row.get("quantity_scenarios", {}).get(str(quantity), {})
    sweep = scenario.get("immediate_book_sweep", {})
    if not isinstance(sweep, dict) or not sweep.get("complete_for_requested_quantity"):
        return {"valid": False, "reason": "incomplete_sweep"}
    buy = sweep.get("buy_through_asks", {})
    sell = sweep.get("sell_through_bids", {})
    cost = _finite(buy.get("gross_value_for_visible_fill"))
    proceeds = _finite(sell.get("gross_value_for_visible_fill"))
    if cost is None or proceeds is None or cost <= 0:
        return {"valid": False, "reason": "missing_sweep_values"}
    pnl = proceeds * (1.0 - tax_pct / 100.0) - cost
    return {"valid": True, "capital": cost, "net_profit": pnl, "roi_pct": pnl / cost * 100.0}


def analyze_snapshots(
    snapshots: list[dict[str, Any]],
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
    quantities: tuple[int, ...] = DEFAULT_QUANTITIES,
) -> dict[str, Any]:
    if not snapshots:
        raise ValueError("At least one snapshot is required.")
    if not thresholds or any(_finite(x) is None or x < 0 for x in thresholds):
        raise ValueError("Thresholds must be finite non-negative percentages.")
    if not quantities or any(isinstance(q, bool) or not isinstance(q, int) or q <= 0 for q in quantities):
        raise ValueError("Quantities must be positive integers.")

    observations: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, snap in enumerate(snapshots, start=1):
        payload = snap["payload"]
        captured = payload["captured_at_utc"]
        tax = _finite(payload.get("settings", {}).get("sell_tax_percentage"))
        if tax is None or not 0 <= tax <= 100:
            errors.append({"snapshot": index, "error": "invalid_or_missing_sell_tax"})
            continue
        for row in payload["candidates"]:
            if not isinstance(row, dict) or not isinstance(row.get("item_id"), int):
                errors.append({"snapshot": index, "error": "invalid_candidate_row"})
                continue
            for quantity in quantities:
                passive = _passive_metrics(row, quantity, tax)
                sweep = _sweep_metrics(row, quantity, tax)
                for threshold in thresholds:
                    qualifies = (
                        passive.get("valid")
                        and passive["roi_pct"] >= threshold
                        and passive["top_level_covers_quantity"]
                    )
                    observations.append({
                        "snapshot_index": index,
                        "captured_at_utc": captured,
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
                        "top_level_covers_quantity": passive.get("top_level_covers_quantity", False),
                        "best_bid_quantity": passive.get("bid_quantity"),
                        "best_ask_quantity": passive.get("ask_quantity"),
                        "best_bid_price": passive.get("bid"),
                        "best_ask_price": passive.get("ask"),
                        "sweep_valid": sweep.get("valid", False),
                        "sweep_roi_pct": sweep.get("roi_pct"),
                        "sweep_capital": sweep.get("capital"),
                        "sweep_net_profit": sweep.get("net_profit"),
                    })

    summaries = []
    for threshold in thresholds:
        for quantity in quantities:
            rows = [r for r in observations if r["threshold_pct"] == threshold and r["quantity"] == quantity]
            eligible = [r for r in rows if r["passive_qualifies"]]
            profits = [r["passive_net_profit"] for r in eligible if r["passive_net_profit"] is not None]
            rois = [r["passive_roi_pct"] for r in eligible if r["passive_roi_pct"] is not None]
            capitals = [r["passive_capital"] for r in eligible if r["passive_capital"] is not None]
            sweep_rows = [r for r in rows if r["sweep_valid"]]
            sweep_pnls = [r["sweep_net_profit"] for r in sweep_rows if r["sweep_net_profit"] is not None]
            summaries.append({
                "threshold_pct": threshold,
                "quantity": quantity,
                "candidate_observations": len(eligible),
                "unique_items": len({r["item_id"] for r in eligible}),
                "median_passive_roi_pct": _median(rois),
                "median_passive_net_profit": _median(profits),
                "max_passive_net_profit": max(profits) if profits else None,
                "median_required_capital": _median(capitals),
                "sweep_complete_observations": len(sweep_rows),
                "median_sweep_net_profit": _median(sweep_pnls),
            })

    by_item: dict[int, list[dict[str, Any]]] = {}
    for row in observations:
        if row["quantity"] == quantities[0] and row["threshold_pct"] == thresholds[0]:
            by_item.setdefault(row["item_id"], []).append(row)
    stability = []
    for item_id, rows in sorted(by_item.items()):
        valid = [r for r in rows if r["passive_valid"] and r["passive_roi_pct"] is not None]
        rois = [r["passive_roi_pct"] for r in valid]
        stability.append({
            "item_id": item_id,
            "name": rows[0]["name"],
            "observed_snapshots": len({r["snapshot_index"] for r in rows}),
            "possible_snapshots": len(snapshots),
            "median_roi_pct": _median(rois),
            "min_roi_pct": min(rois) if rois else None,
            "max_roi_pct": max(rois) if rois else None,
            "roi_values_by_snapshot": {str(r["snapshot_index"]): r["passive_roi_pct"] for r in valid},
        })

    ranking = {}
    for threshold in thresholds:
        for quantity in quantities:
            eligible = [r for r in observations if r["threshold_pct"] == threshold and r["quantity"] == quantity and r["passive_qualifies"]]
            key = f"{threshold:g}% / {quantity}"
            ranking[key] = {
                "by_nominal_profit": sorted(eligible, key=lambda r: r["passive_net_profit"] or float("-inf"), reverse=True)[:10],
                "by_roi": sorted(eligible, key=lambda r: r["passive_roi_pct"] or float("-inf"), reverse=True)[:10],
            }

    return {
        "schema_version": 1,
        "snapshot_count": len(snapshots),
        "snapshots": [{"path": s.get("path"), "captured_at_utc": s["payload"]["captured_at_utc"]} for s in snapshots],
        "thresholds_pct": list(thresholds),
        "quantities": list(quantities),
        "summaries": summaries,
        "stability": stability,
        "rankings": ranking,
        "errors": errors,
        "methodology": {
            "passive": "net_profit_per_unit / best_bid_price; requires top-level BUY and SELL quantities to cover requested quantity",
            "sweep": "full visible ask-side buy and bid-side sell sweeps; seller tax applied to proceeds; ROI denominator is sweep buy cost",
            "missing_values": "missing or incomplete values are not converted to zero",
            "stability": "matched by item_id; absence in a snapshot is not interpreted as zero ROI",
        },
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Market Flipper — raport progów rentowności",
        "",
        f"- Migawki: **{report['snapshot_count']}**",
        f"- Progi ROI netto: **{', '.join(str(x) + '%' for x in report['thresholds_pct'])}**",
        f"- Ilości: **{', '.join(str(x) for x in report['quantities'])} szt.**",
        "",
        "## Podsumowanie pasywnego BUY → SELL",
        "",
        "| ROI min. | Ilość | Obserwacje | Unikalne ID | Mediana ROI | Mediana zysku | Maks. zysk | Mediana kapitału | Sweep kompletne |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in report["summaries"]:
        fmt = lambda v: "n/d" if v is None else f"{v:.2f}"
        lines.append(f"| {s['threshold_pct']:g}% | {s['quantity']} | {s['candidate_observations']} | {s['unique_items']} | {fmt(s['median_passive_roi_pct'])}% | {fmt(s['median_passive_net_profit'])} | {fmt(s['max_passive_net_profit'])} | {fmt(s['median_required_capital'])} | {s['sweep_complete_observations']} |")
    lines += ["", "## Stabilność między migawkami", "", "| ID | Przedmiot | Migawki | Mediana ROI | Min. ROI | Maks. ROI |", "|---:|---|---:|---:|---:|---:|"]
    for s in report["stability"]:
        fmt = lambda v: "n/d" if v is None else f"{v:.2f}%"
        lines.append(f"| {s['item_id']} | {s['name']} | {s['observed_snapshots']}/{s['possible_snapshots']} | {fmt(s['median_roi_pct'])} | {fmt(s['min_roi_pct'])} | {fmt(s['max_roi_pct'])} |")
    lines += ["", "## Rankingi Top 10", ""]
    for key, ranks in report["rankings"].items():
        lines += [f"### {key}", "", "**Według nominalnego zysku**", "", "| ID | Przedmiot | ROI | Zysk netto | Kapitał |", "|---:|---|---:|---:|---:|"]
        for r in ranks["by_nominal_profit"]:
            lines.append(f"| {r['item_id']} | {r['name']} | {r['passive_roi_pct']:.2f}% | {r['passive_net_profit']:.2f} | {r['passive_capital']:.2f} |")
        lines += ["", "**Według ROI**", "", "| ID | Przedmiot | ROI | Zysk netto | Kapitał |", "|---:|---|---:|---:|---:|"]
        for r in ranks["by_roi"]:
            lines.append(f"| {r['item_id']} | {r['name']} | {r['passive_roi_pct']:.2f}% | {r['passive_net_profit']:.2f} | {r['passive_capital']:.2f} |")
        lines.append("")
    lines += ["## Błędy i ograniczenia", ""]
    lines += [f"- Migawka {e['snapshot']}: {e['error']}" for e in report["errors"]] or ["- Brak błędów strukturalnych zgłoszonych przez analizator."]
    lines += ["", "Pasywne wyniki są potencjałem, nie zrealizowanym PnL. Sweep jest odrębną symulacją natychmiastowego przejścia przez widoczne poziomy. Brak danych nie oznacza zera. Trzy migawki nie dowodzą długoterminowej trwałości ani prawdopodobieństwa realizacji.", ""]
    return "\n".join(lines)


def write_reports(report: dict[str, Any], output_prefix: str | Path) -> tuple[Path, Path, Path]:
    prefix = Path(output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path, md_path, csv_path = (Path(str(prefix) + suffix) for suffix in (".json", ".md", ".csv"))
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    rows = []
    for ranks in report["rankings"].values():
        rows.extend(ranks["by_nominal_profit"])
    # Export the complete observation table via a deterministic de-duplicated key.
    unique = {(r["snapshot_index"], r["item_id"], r["threshold_pct"], r["quantity"]): r for r in rows}
    # The JSON remains the complete record; CSV contains the ranked candidates.
    fields = ["snapshot_index", "captured_at_utc", "item_id", "name", "threshold_pct", "quantity", "passive_roi_pct", "passive_capital", "passive_net_profit", "top_level_covers_quantity", "sweep_valid", "sweep_roi_pct", "sweep_net_profit"]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(unique.values())
    return json_path, md_path, csv_path
