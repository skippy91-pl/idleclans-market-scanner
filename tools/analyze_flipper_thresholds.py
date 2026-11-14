#!/usr/bin/env python3
"""Analyze saved Market Flipper snapshots without network or database access."""

from __future__ import annotations

import argparse
import math
import sys

from idleclans_market_flipper.thresholds import (
    DEFAULT_QUANTITIES,
    DEFAULT_THRESHOLDS,
    analyze_snapshots,
    load_snapshot,
    write_reports,
)


def _float_list(value: str) -> tuple[float, ...]:
    try:
        result = tuple(float(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Expected comma-separated percentages."
        ) from exc
    if (
        not result
        or len(set(result)) != len(result)
        or any(not math.isfinite(x) or x < 0 for x in result)
    ):
        raise argparse.ArgumentTypeError(
            "Percentages must be unique finite non-negative values."
        )
    return result


def _int_list(value: str) -> tuple[int, ...]:
    try:
        result = tuple(int(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Expected comma-separated positive integers."
        ) from exc
    if not result or len(set(result)) != len(result) or any(x <= 0 for x in result):
        raise argparse.ArgumentTypeError("Quantities must be unique positive integers.")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Offline analysis of Market Flipper scan snapshots; no network or database access."
        )
    )
    parser.add_argument(
        "--input",
        action="append",
        required=True,
        metavar="SNAPSHOT.json",
        help="Snapshot JSON produced by tools/market_flipper.py scan; repeat once per capture",
    )
    parser.add_argument(
        "--thresholds",
        type=_float_list,
        default=DEFAULT_THRESHOLDS,
        help="Unique non-negative ROI percentages (default: 5,10,15)",
    )
    parser.add_argument(
        "--quantities",
        type=_int_list,
        default=DEFAULT_QUANTITIES,
        help="Unique positive target quantities (default: 100,250,500,1000)",
    )
    parser.add_argument(
        "--output-prefix",
        required=True,
        metavar="PATH",
        help="Output path prefix; writes .json, .md and .csv reports",
    )
    args = parser.parse_args(argv)
    try:
        snapshots = [load_snapshot(path) for path in args.input]
        report = analyze_snapshots(snapshots, args.thresholds, args.quantities)
        paths = write_reports(report, args.output_prefix)
        for path in paths:
            print(f"Raport zapisany: {path}")
        if report["errors"]:
            print(
                f"Ostrzeżenie: {len(report['errors'])} błędów strukturalnych; sprawdź raport JSON.",
                file=sys.stderr,
            )
        return 0
    except (OSError, ValueError) as exc:
        print(f"Błąd: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
