#!/usr/bin/env python3
"""Analyze hourly market-depth snapshots and observed profitable exits within 12 hours.

This is a retrospective simulation of sampled books, not proof of execution between captures.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import zipfile
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from replay_market_ranking import replay_snapshot, simulate_book_fill

DEFAULT_QUANTITIES = (1, 5, 10)
EXIT_HORIZON = timedelta(hours=12)


def parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def _read_snapshot_bytes(raw: bytes, source: str) -> tuple[dict[str, Any], str]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{source}: invalid JSON: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("metadata"), dict):
        raise ValueError(f"{source}: snapshot root or metadata is not an object")
    if not isinstance(payload.get("items"), list):
        raise ValueError(f"{source}: items is not a list")
    if parse_utc(payload["metadata"].get("reference_time_utc")) is None:
        raise ValueError(f"{source}: missing or invalid reference_time_utc")
    return payload, hashlib.sha256(raw).hexdigest()


def _snapshots_from_zip_bytes(
    raw: bytes, source: str
) -> list[tuple[dict[str, Any], str]]:
    result: list[tuple[dict[str, Any], str]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            snapshots = [
                name for name in names if Path(name).name == "market_snapshot.json"
            ]
            if snapshots:
                for name in snapshots:
                    result.append(
                        _read_snapshot_bytes(archive.read(name), f"{source}:{name}")
                    )
                return result
            nested_zips = [name for name in names if name.lower().endswith(".zip")]
            for name in nested_zips:
                result.extend(
                    _snapshots_from_zip_bytes(archive.read(name), f"{source}:{name}")
                )
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{source}: invalid ZIP archive") from exc
    return result


def load_snapshots(inputs: Iterable[Path]) -> list[tuple[dict[str, Any], str]]:
    """Read raw snapshot JSON, extracted artifact directories, capture ZIPs, or artifact ZIPs."""
    loaded: list[tuple[dict[str, Any], str]] = []
    for source in inputs:
        if not source.exists():
            raise ValueError(f"input does not exist: {source}")
        if source.is_dir():
            json_files = sorted(source.rglob("market_snapshot.json"))
            for path in json_files:
                loaded.append(_read_snapshot_bytes(path.read_bytes(), str(path)))
            # Support mixed directories containing both extracted artifacts and still-zipped runs.
            for path in sorted(source.rglob("*.zip")):
                loaded.extend(_snapshots_from_zip_bytes(path.read_bytes(), str(path)))
        elif source.suffix.lower() == ".zip":
            loaded.extend(_snapshots_from_zip_bytes(source.read_bytes(), str(source)))
        elif source.suffix.lower() == ".json":
            loaded.append(_read_snapshot_bytes(source.read_bytes(), str(source)))
        else:
            raise ValueError(f"unsupported input path: {source}")

    # GitHub artifact ZIPs can contain the raw snapshot and the inner capture ZIP.
    # Prefer their identical content once, identified by SHA-256.
    unique: dict[str, tuple[dict[str, Any], str]] = {}
    for payload, digest in loaded:
        unique.setdefault(digest, (payload, digest))
    result = list(unique.values())
    result.sort(
        key=lambda pair: (
            parse_utc(pair[0]["metadata"]["reference_time_utc"]) is None,
            parse_utc(pair[0]["metadata"]["reference_time_utc"]) or datetime.min,
        )
    )
    return result


def _item_rows(payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        row["itemId"]: row
        for row in payload.get("items", [])
        if isinstance(row, dict)
        and isinstance(row.get("itemId"), int)
        and not isinstance(row.get("itemId"), bool)
    }


def evaluate_candidate_trade(
    item_id: int,
    entry_depth: dict[str, Any],
    entry_time: datetime,
    future_observations: Iterable[tuple[datetime, dict[str, Any], float]],
    quantity: int,
    *,
    analysis_end_time: datetime | None = None,
) -> dict[str, Any]:
    """Find the first later sampled bid book that fully exits the entry quantity profitably."""
    observation_window_complete = (
        analysis_end_time is None or analysis_end_time >= entry_time + EXIT_HORIZON
    )
    result: dict[str, Any] = {
        "item_id": item_id,
        "quantity": quantity,
        "entry_observation_utc": entry_time.isoformat().replace("+00:00", "Z"),
        "observation_window_complete": observation_window_complete,
        "entry_status": None,
        "entry_fill_quantity": 0.0,
        "entry_remaining_quantity": float(quantity),
        "entry_gross_value": None,
        "future_depth_observation_count": 0,
        "full_exit_quantity_observation_count": 0,
        "exit_status": None,
        "exit_observation_utc": None,
        "exit_gross_value": None,
        "exit_net_after_tax": None,
        "exit_tax_pct": None,
        "profit_after_tax": None,
        "margin_pct_after_tax": None,
        "observed_holding_hours": None,
    }

    if entry_depth.get("status") != "ok":
        result["entry_status"] = "entry_depth_missing"
        result["exit_status"] = "not_evaluated"
        return result
    try:
        entry = simulate_book_fill(entry_depth.get("sell_levels"), quantity, side="buy")
    except (ValueError, TypeError, KeyError, OverflowError):
        result["entry_status"] = "entry_book_invalid"
        result["exit_status"] = "not_evaluated"
        return result
    result["entry_fill_quantity"] = entry["filled_quantity"]
    result["entry_remaining_quantity"] = entry["remaining_quantity"]
    if not entry["fully_filled_in_captured_depth"]:
        result["entry_status"] = "entry_depth_insufficient"
        result["exit_status"] = "not_evaluated"
        return result

    entry_cost = float(entry["gross_value"])
    result["entry_status"] = "fully_filled"
    result["entry_gross_value"] = entry_cost
    any_valid_book = False
    any_full_exit = False
    for observed_at, depth, tax_pct in sorted(
        future_observations, key=lambda item: item[0]
    ):
        if observed_at <= entry_time or observed_at > entry_time + EXIT_HORIZON:
            continue
        if depth.get("status") != "ok":
            continue
        result["future_depth_observation_count"] += 1
        try:
            exit_fill = simulate_book_fill(
                depth.get("buy_levels"), quantity, side="sell"
            )
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        any_valid_book = True
        if not exit_fill["fully_filled_in_captured_depth"]:
            continue
        any_full_exit = True
        result["full_exit_quantity_observation_count"] += 1
        gross_exit = float(exit_fill["gross_value"])
        net_exit = gross_exit * (1.0 - float(tax_pct) / 100.0)
        profit = net_exit - entry_cost
        if profit > 1e-9:
            result.update(
                {
                    "exit_status": "profitable_exit_observed_within_12h",
                    "exit_observation_utc": observed_at.isoformat().replace(
                        "+00:00", "Z"
                    ),
                    "exit_gross_value": gross_exit,
                    "exit_net_after_tax": net_exit,
                    "exit_tax_pct": float(tax_pct),
                    "profit_after_tax": profit,
                    "margin_pct_after_tax": profit / entry_cost * 100.0
                    if entry_cost > 0
                    else None,
                    "observed_holding_hours": (observed_at - entry_time).total_seconds()
                    / 3600.0,
                }
            )
            return result

    if not observation_window_complete:
        status = "observation_window_censored"
    elif result["future_depth_observation_count"] == 0:
        status = "no_future_depth_observation"
    elif not any_valid_book:
        status = "no_valid_future_exit_book"
    elif not any_full_exit:
        status = "no_full_exit_quantity_observed"
    else:
        status = "no_profitable_exit_observed_within_12h"
    result["exit_status"] = status
    return result


def analyze_snapshots(
    snapshot_pairs: list[tuple[dict[str, Any], str]],
    quantities: tuple[int, ...] = DEFAULT_QUANTITIES,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    if not snapshot_pairs:
        raise ValueError("no valid snapshots were found")
    if not quantities or any(
        isinstance(q, bool) or not isinstance(q, int) or q < 1 for q in quantities
    ):
        raise ValueError("quantities must be positive integers")
    if len(set(quantities)) != len(quantities):
        raise ValueError("quantities must not contain duplicates")

    prepared: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for payload, digest in snapshot_pairs:
        ref_time = parse_utc(payload.get("metadata", {}).get("reference_time_utc"))
        try:
            source_type = payload.get("metadata", {}).get("source_type")
            if source_type not in {"captured_api", "api_capture", "live_api"}:
                raise ValueError(
                    f"unsupported source_type for live pilot analysis: {source_type!r}"
                )
            report = replay_snapshot(
                payload, digest, max_data_age_seconds=None, quantity_targets=quantities
            )
            timing_ok = bool(report.get("snapshot_timing_validation", {}).get("passed"))
            ranked_items = report.get("depth_aware_candidate", {}).get(
                "ranked_items", []
            )
            ranked_by_id = (
                {
                    item["item_id"]: item.get("candidate_rank")
                    for item in ranked_items
                    if isinstance(item.get("item_id"), int)
                }
                if timing_ok
                else {}
            )
            prepared.append(
                {
                    "payload": payload,
                    "digest": digest,
                    "reference_time": ref_time,
                    "timing_ok": timing_ok,
                    "ranked_ids": set(ranked_by_id),
                    "ranked_by_id": ranked_by_id,
                    "ranking_comparison": report.get("depth_aware_candidate", {}).get(
                        "ranking_comparison", []
                    )
                    if timing_ok
                    else [],
                    "rows_by_id": _item_rows(payload),
                    "tax_pct": float(payload.get("tax_pct", 0.0)),
                }
            )
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            errors.append(
                {
                    "reference_time_utc": str(
                        payload.get("metadata", {}).get("reference_time_utc")
                    ),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    prepared.sort(key=lambda item: item["reference_time"])
    if not prepared:
        raise ValueError("none of the snapshots could be replayed")
    first_time = prepared[0]["reference_time"]
    last_time = prepared[-1]["reference_time"]
    # Only create hypothetical entry cohorts in the first 12 hours. The remaining
    # observations provide the complete 12-hour follow-up window within a 24-hour pilot.
    entry_cutoff = first_time + EXIT_HORIZON

    future_by_id: dict[int, list[tuple[datetime, dict[str, Any], float]]] = {}
    successful_timing_snapshots = 0
    for snap in prepared:
        if not snap["timing_ok"]:
            continue
        successful_timing_snapshots += 1
        for item_id, row in snap["rows_by_id"].items():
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
            future_by_id.setdefault(item_id, []).append(
                (observed_at, depth, snap["tax_pct"])
            )

    analysis_end_time = max(
        (
            observation[0]
            for observations in future_by_id.values()
            for observation in observations
        ),
        default=last_time,
    )
    ranking_rows: list[dict[str, Any]] = []
    for snap in prepared:
        for comparison in snap["ranking_comparison"]:
            ranking_rows.append(
                {
                    **comparison,
                    "snapshot_reference_time_utc": snap["reference_time"]
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "snapshot_sha256": snap["digest"],
                }
            )

    trade_rows: list[dict[str, Any]] = []
    for snap in prepared:
        if snap["reference_time"] > entry_cutoff or not snap["timing_ok"]:
            continue
        for item_id in sorted(snap["ranked_ids"]):
            row = snap["rows_by_id"].get(item_id)
            if not row:
                continue
            depth = row.get("market_depth")
            if not isinstance(depth, dict):
                continue
            entry_time = (
                parse_utc(depth.get("response_received_utc")) or snap["reference_time"]
            )
            observations = future_by_id.get(item_id, [])
            candidate_rank = snap["ranked_by_id"].get(item_id)
            for quantity in quantities:
                outcome = evaluate_candidate_trade(
                    item_id,
                    depth,
                    entry_time,
                    observations,
                    quantity,
                    analysis_end_time=analysis_end_time,
                )
                outcome.update(
                    {
                        "item_name": str(row.get("name") or f"Item #{item_id}"),
                        "candidate_rank": candidate_rank,
                        "snapshot_reference_time_utc": snap["reference_time"]
                        .isoformat()
                        .replace("+00:00", "Z"),
                        "snapshot_sha256": snap["digest"],
                        "entry_candidate_shortlist": "conservative_future_reference",
                    }
                )
                trade_rows.append(outcome)

    quantities_summary: dict[str, Any] = {}
    for quantity in quantities:
        cohort = [row for row in trade_rows if row["quantity"] == quantity]
        statuses = Counter(row["exit_status"] for row in cohort)
        fully_entered = [row for row in cohort if row["entry_status"] == "fully_filled"]
        matured_entries = [
            row for row in fully_entered if row["observation_window_complete"]
        ]
        observed_exit = [
            row for row in matured_entries if row["future_depth_observation_count"] > 0
        ]
        profitable = [
            row
            for row in matured_entries
            if row["exit_status"] == "profitable_exit_observed_within_12h"
        ]
        quantities_summary[str(quantity)] = {
            "candidate_entries": len(cohort),
            "fully_filled_entries": len(fully_entered),
            "matured_fully_filled_entries": len(matured_entries),
            "observation_window_censored_entries": sum(
                row["entry_status"] == "fully_filled"
                and not row["observation_window_complete"]
                for row in cohort
            ),
            "entry_depth_insufficient": sum(
                row["entry_status"] == "entry_depth_insufficient" for row in cohort
            ),
            "profitable_exit_observed_within_12h": len(profitable),
            "observed_profitable_exit_rate_among_matured_entries_pct": round(
                len(profitable) / len(matured_entries) * 100.0, 4
            )
            if matured_entries
            else None,
            "profitable_exit_rate_among_matured_entries_with_future_book_observation_pct": round(
                len(profitable) / len(observed_exit) * 100.0, 4
            )
            if observed_exit
            else None,
            "matured_fully_filled_entries_with_future_book_observation": len(
                observed_exit
            ),
            "exit_status_counts": dict(sorted(statuses.items())),
        }

    comparable_ranks = [
        row
        for row in ranking_rows
        if row.get("legacy_rank") is not None
        and row.get("candidate_rank") is not None
        and row.get("rank_change") is not None
    ]
    summary = {
        "report_type": "market-depth-pilot-observed-exit-analysis",
        "snapshot_count": len(snapshot_pairs),
        "replayable_snapshot_count": len(prepared),
        "timing_valid_snapshot_count": successful_timing_snapshots,
        "invalid_snapshot_errors": errors,
        "first_snapshot_reference_time_utc": first_time.isoformat().replace(
            "+00:00", "Z"
        ),
        "last_snapshot_reference_time_utc": last_time.isoformat().replace(
            "+00:00", "Z"
        ),
        "observed_collection_span_hours": round(
            (last_time - first_time).total_seconds() / 3600.0, 4
        ),
        "entry_cohort_cutoff_utc": entry_cutoff.isoformat().replace("+00:00", "Z"),
        "exit_horizon_hours": EXIT_HORIZON.total_seconds() / 3600.0,
        "entry_cohort_count": len({row["snapshot_sha256"] for row in trade_rows}),
        "trade_rows": len(trade_rows),
        "ranking_comparison": {
            "comparison_rows": len(ranking_rows),
            "snapshots_compared": len({row["snapshot_sha256"] for row in ranking_rows}),
            "items_with_both_ranks": len(comparable_ranks),
            "promoted_in_experimental_rank": sum(
                row["rank_change"] > 0 for row in comparable_ranks
            ),
            "demoted_in_experimental_rank": sum(
                row["rank_change"] < 0 for row in comparable_ranks
            ),
            "unchanged_rank": sum(row["rank_change"] == 0 for row in comparable_ranks),
            "excluded_from_experimental_shortlist": sum(
                row.get("legacy_rank") is not None and row.get("candidate_rank") is None
                for row in ranking_rows
            ),
            "newly_selected_vs_legacy_ranking": sum(
                row.get("legacy_rank") is None and row.get("candidate_rank") is not None
                for row in ranking_rows
            ),
            "median_absolute_rank_change": (
                median(abs(row["rank_change"]) for row in comparable_ranks)
                if comparable_ranks
                else None
            ),
        },
        "quantities": quantities_summary,
        "limitations": [
            "Entries are hypothetical fills at captured ask levels; no orders were placed.",
            "Exits are observed against sampled bid books only; the book can change between hourly captures.",
            "A missing future book observation is unknown, not proof that an item could not be sold.",
            "Candidate entries repeat across snapshots and are not statistically independent trades.",
            "Only candidate entries from the first 12 hours are used so their full 12-hour observation horizon fits inside the planned 24-hour pilot.",
            "The shortlist uses the existing experimental conservative future-reference rule; this is not a validated production strategy.",
        ],
    }
    return summary, trade_rows, ranking_rows


def write_report(
    output_dir: Path,
    summary: dict[str, Any],
    trade_rows: list[dict[str, Any]],
    ranking_rows: list[dict[str, Any]],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "market_depth_pilot_report.json").write_text(
        json.dumps(
            {
                "summary": summary,
                "trades": trade_rows,
                "rank_comparisons": ranking_rows,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    if trade_rows:
        fieldnames = list(trade_rows[0].keys())
        with (output_dir / "market_depth_pilot_trades.csv").open(
            "w", newline="", encoding="utf-8"
        ) as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(trade_rows)
    if ranking_rows:
        fieldnames = list(ranking_rows[0].keys())
        with (output_dir / "market_depth_pilot_rank_comparison.csv").open(
            "w", newline="", encoding="utf-8"
        ) as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(ranking_rows)
    lines = [
        "# Market-depth pilot report",
        "",
        f"- Snapshots: {summary['snapshot_count']} (timing-valid: {summary['timing_valid_snapshot_count']})",
        f"- Collection span: {summary['observed_collection_span_hours']} hours",
        f"- Entry cohort cutoff: {summary['entry_cohort_cutoff_utc']}",
        "- Planned entry candidates come only from the first 12 hours; later snapshots form the exit-observation window.",
        "",
        "## Ranking comparison",
        "",
        f"- Snapshots compared: {summary['ranking_comparison']['snapshots_compared']}",
        f"- Items promoted in experimental ranking: {summary['ranking_comparison']['promoted_in_experimental_rank']}",
        f"- Items demoted in experimental ranking: {summary['ranking_comparison']['demoted_in_experimental_rank']}",
        f"- Items excluded from experimental shortlist: {summary['ranking_comparison']['excluded_from_experimental_shortlist']}",
        "",
        "## Outcomes by quantity",
        "",
        "| Quantity | Candidate entries | Fully filled entries | Matured entries | Matured with future book | Profitable exits observed within 12h | Exit hit rate when observed |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for quantity, values in summary["quantities"].items():
        rate = values[
            "profitable_exit_rate_among_matured_entries_with_future_book_observation_pct"
        ]
        lines.append(
            f"| {quantity} | {values['candidate_entries']} | {values['fully_filled_entries']} | "
            f"{values['matured_fully_filled_entries']} | "
            f"{values['matured_fully_filled_entries_with_future_book_observation']} | "
            f"{values['profitable_exit_observed_within_12h']} | "
            f"{f'{rate:.2f}%' if rate is not None else 'n/a'} |"
        )
    lines.extend(["", "## Interpretation limits", ""])
    lines.extend(f"- {item}" for item in summary["limitations"])
    (output_dir / "market_depth_pilot_report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        nargs="+",
        required=True,
        help="Snapshot JSON, extracted artifact directory, or ZIP archive(s).",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("market-depth-pilot-report")
    )
    parser.add_argument(
        "--quantities", default="1,5,10", help="Comma-separated positive quantities."
    )
    args = parser.parse_args()
    try:
        quantities = tuple(
            int(part.strip()) for part in args.quantities.split(",") if part.strip()
        )
        if (
            not quantities
            or any(quantity < 1 for quantity in quantities)
            or len(set(quantities)) != len(quantities)
        ):
            raise ValueError("quantities must be unique positive integers")
        snapshots = load_snapshots(args.input)
        summary, trades, ranking_rows = analyze_snapshots(snapshots, quantities)
        write_report(args.output_dir, summary, trades, ranking_rows)
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        print(f"Reports written to: {args.output_dir}")
        return 0
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Pilot analysis error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
