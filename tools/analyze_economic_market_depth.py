#!/usr/bin/env python3
"""Run the official pilot replay and an extended offline economic analysis.

The ranking/candidate universe is created by the existing pilot analyzer. This
command adds diagnostics only; it does not alter production ranking or policy.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parents[1]
TOOLS_DIR = PROJECT_DIR / "tools"
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from analyze_market_depth_pilot import analyze_snapshots, load_snapshots, write_report as write_official_report  # noqa: E402
from economic_market_metrics import (  # noqa: E402
    DEFAULT_EXIT_SHOCKS_PCT,
    DEFAULT_HORIZONS_HOURS,
    DEFAULT_QUANTITIES,
    analyze_economic_snapshots,
    write_report as write_economic_report,
)

BASELINE_QUANTITIES = (1, 5, 10)


def _parse_int_tuple(value: str, field_name: str, maximum: int | None = None) -> tuple[int, ...]:
    try:
        values = tuple(int(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a comma-separated list of integers") from exc
    if not values or any(number < 1 for number in values) or len(set(values)) != len(values):
        raise ValueError(f"{field_name} must contain unique positive integers")
    if maximum is not None and any(number > maximum for number in values):
        raise ValueError(f"{field_name} values must be no greater than {maximum}")
    return values


def _parse_float_tuple(value: str, field_name: str) -> tuple[float, ...]:
    try:
        values = tuple(float(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a comma-separated list of numbers") from exc
    import math
    if not values or any(not math.isfinite(number) or number < 0 or number >= 100 for number in values) or len(set(values)) != len(values):
        raise ValueError(f"{field_name} must contain unique finite values in [0, 100)")
    return values


def _build_economic_trade_rows(
    snapshot_pairs: list[tuple[dict[str, Any], str]],
    ranking_rows: list[dict[str, Any]],
    quantities: tuple[int, ...],
) -> list[dict[str, Any]]:
    """Reuse one official 1/5/10 candidate universe at every tested quantity."""
    payload_by_digest = {digest: payload for payload, digest in snapshot_pairs}
    ref_times = {
        digest: payload.get("metadata", {}).get("reference_time_utc")
        for payload, digest in snapshot_pairs
    }
    candidates_by_digest: dict[str, dict[int, dict[str, Any]]] = {}
    for row in ranking_rows:
        digest = row.get("snapshot_sha256")
        item_id = row.get("item_id")
        candidate_rank = row.get("candidate_rank")
        if not digest or digest not in payload_by_digest or not isinstance(item_id, int) or isinstance(item_id, bool):
            continue
        if isinstance(candidate_rank, bool) or not isinstance(candidate_rank, int):
            continue
        candidates_by_digest.setdefault(str(digest), {})[item_id] = row

    # The original pilot's entry cohort is the first 12 hours of the sorted sample.
    from analyze_market_depth_pilot import parse_utc, _item_rows
    ordered = sorted(
        ((parse_utc(payload.get("metadata", {}).get("reference_time_utc")), digest, payload) for payload, digest in snapshot_pairs),
        key=lambda item: item[0] or parse_utc("1970-01-01T00:00:00Z"),
    )
    valid_refs = [item[0] for item in ordered if item[0] is not None]
    if not valid_refs:
        raise ValueError("no snapshots have a valid reference timestamp")
    cutoff = valid_refs[0].timestamp() + 12 * 3600
    trades = []
    for ref_time, digest, payload in ordered:
        if ref_time is None or ref_time.timestamp() > cutoff:
            continue
        rows = _item_rows(payload)
        for item_id, rank_row in sorted(candidates_by_digest.get(digest, {}).items()):
            item = rows.get(item_id)
            if item is None or not isinstance(item.get("market_depth"), dict):
                continue
            for quantity in quantities:
                trades.append({
                    "item_id": item_id,
                    "item_name": str(item.get("name") or f"Item #{item_id}"),
                    "quantity": quantity,
                    "candidate_rank": rank_row.get("candidate_rank"),
                    "snapshot_reference_time_utc": ref_times[digest],
                    "snapshot_sha256": digest,
                    "entry_candidate_shortlist": "official_1_5_10_candidate_universe",
                })
    return trades


def _compact_official_summary(summary: dict[str, Any], trades: list[dict[str, Any]], ranking_rows: list[dict[str, Any]]) -> dict[str, Any]:
    rank_comp = summary.get("ranking_comparison", {})
    return {
        "snapshot_count": summary.get("snapshot_count"),
        "replayable_snapshot_count": summary.get("replayable_snapshot_count"),
        "timing_valid_snapshot_count": summary.get("timing_valid_snapshot_count"),
        "trade_rows": len(trades),
        "ranking_comparison_rows": len(ranking_rows),
        "items_with_both_ranks": rank_comp.get("items_with_both_ranks"),
        "promoted_in_experimental_rank": rank_comp.get("promoted_in_experimental_rank"),
        "demoted_in_experimental_rank": rank_comp.get("demoted_in_experimental_rank"),
        "unchanged_rank": rank_comp.get("unchanged_rank"),
        "excluded_from_experimental_shortlist": rank_comp.get("excluded_from_experimental_shortlist"),
        "newly_selected_vs_legacy_ranking": rank_comp.get("newly_selected_vs_legacy_ranking"),
        "median_absolute_rank_change": rank_comp.get("median_absolute_rank_change"),
        "outcomes_by_quantity": summary.get("quantities", {}),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, nargs="+", required=True, help="Snapshot JSON, artifact directory, or ZIP archive(s).")
    parser.add_argument("--output-dir", type=Path, default=Path("economic-market-depth-report"))
    parser.add_argument("--quantities", default=",".join(map(str, DEFAULT_QUANTITIES)), help="Unique positive quantities, default: 1,5,10,50.")
    parser.add_argument("--horizons", default=",".join(map(str, DEFAULT_HORIZONS_HOURS)), help="Hour horizons from 1 through 12, default: 1,6,12.")
    parser.add_argument("--exit-shocks", default=",".join(str(value).rstrip("0").rstrip(".") for value in DEFAULT_EXIT_SHOCKS_PCT), help="Exit bid price shocks in percent, default: 1,3,5.")
    parser.add_argument("--expected-reproduction", type=Path, help="Optional previous source-aligned report JSON for aggregate comparison.")
    args = parser.parse_args()

    try:
        quantities = _parse_int_tuple(args.quantities, "quantities")
        horizons = _parse_int_tuple(args.horizons, "horizons", maximum=12)
        shocks = _parse_float_tuple(args.exit_shocks, "exit shocks")
        snapshot_pairs = load_snapshots(args.input)
        baseline_summary, baseline_trades, baseline_ranks = analyze_snapshots(snapshot_pairs, BASELINE_QUANTITIES)
        official_dir = args.output_dir / "official_pilot_baseline"
        write_official_report(official_dir, baseline_summary, baseline_trades, baseline_ranks)

        # The same candidate ranking is held constant across quantities 1/5/10/50.
        economic_trades = _build_economic_trade_rows(snapshot_pairs, baseline_ranks, quantities)
        report = analyze_economic_snapshots(
            snapshot_pairs,
            economic_trades,
            baseline_ranks,
            quantities=quantities,
            horizons_hours=horizons,
            exit_shocks_pct=shocks,
        )
        report["official_analyzer_baseline"] = _compact_official_summary(baseline_summary, baseline_trades, baseline_ranks)
        report["candidate_universe_policy"] = "Official experimental candidate ranking from quantities 1/5/10 is held fixed for all economic position-size scenarios, including 50. Production ranking is not changed."

        if args.expected_reproduction:
            expected_payload = json.loads(args.expected_reproduction.read_text(encoding="utf-8"))
            expected = expected_payload.get("summary", expected_payload)
            replay_expected = expected.get("replay", expected)
            checks = {
                "snapshot_count": report["official_analyzer_baseline"]["snapshot_count"] == expected.get("collection", {}).get("unique_snapshot_count", replay_expected.get("snapshots_compared")),
                "trade_rows": report["official_analyzer_baseline"]["trade_rows"] == replay_expected.get("trade_rows"),
                "rank_comparison_rows": report["official_analyzer_baseline"]["ranking_comparison_rows"] == replay_expected.get("ranking_comparison_rows"),
                "items_with_both_ranks": report["official_analyzer_baseline"]["items_with_both_ranks"] == replay_expected.get("item_snapshot_pairs_with_both_ranks"),
                "promoted": report["official_analyzer_baseline"]["promoted_in_experimental_rank"] == replay_expected.get("promoted_in_experimental_ranking"),
                "demoted": report["official_analyzer_baseline"]["demoted_in_experimental_rank"] == replay_expected.get("demoted_in_experimental_ranking"),
                "unchanged": report["official_analyzer_baseline"]["unchanged_rank"] == replay_expected.get("unchanged_rank"),
                "excluded": report["official_analyzer_baseline"]["excluded_from_experimental_shortlist"] == replay_expected.get("excluded_from_experimental_shortlist"),
            }
            report["previous_reproduction_comparison"] = {
                "reference_file": args.expected_reproduction.name,
                "checks": checks,
                "passed": all(value for value in checks.values() if value is not None),
                "note": "Aggregates are compared only; detailed calculations may differ because the prior report was a local source-aligned reproduction.",
            }
            if not report["previous_reproduction_comparison"]["passed"]:
                print(json.dumps(report["previous_reproduction_comparison"], indent=2), file=sys.stderr)

        economic_dir = args.output_dir / "economic"
        write_economic_report(economic_dir, report)
        print(json.dumps({
            "official_analyzer_baseline": report["official_analyzer_baseline"],
            "economic_report": {
                "snapshot_count": report["snapshot_count"],
                "observed_collection_span_hours": report["observed_collection_span_hours"],
                "candidate_entry_rows_by_quantity": report["candidate_entry_rows_by_quantity"],
                "outcomes_by_quantity_and_horizon": report["outcomes_by_quantity_and_horizon"],
                "market_impact_by_quantity": report["market_impact_by_quantity"],
                "validation": report["validation"],
            },
            "previous_reproduction_comparison": report.get("previous_reproduction_comparison"),
            "report_dir": str(args.output_dir),
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Economic pilot analysis error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
