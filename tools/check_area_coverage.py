"""Report and enforce independent coverage floors for critical production modules."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

AREA_FILES = {
    "Market Scanner": ("market_scanner.py",),
    "Trend Analyzer": ("analyze_market_trends.py",),
    "HELM": (
        "tools/helm_dashboard.py",
        "tools/helm_dashboard_storage.py",
        "tools/helm_inventory.py",
        "tools/helm_dashboard_server.py",
    ),
}

METRIC_FIELDS = (
    "covered_lines",
    "num_statements",
    "covered_branches",
    "num_branches",
    "num_partial_branches",
)


def _count(summary: dict[str, Any], key: str, path: str) -> int:
    value = summary.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{path}: {key} must be a non-negative integer.")
    return value


def calculate_area_metrics(
    payload: dict[str, Any], area_files: tuple[str, ...]
) -> dict[str, float | int]:
    """Aggregate statement and branch coverage for one production area."""
    file_reports = payload.get("files")
    if not isinstance(file_reports, dict):
        raise ValueError("Coverage JSON does not contain a files object.")

    totals = dict.fromkeys(METRIC_FIELDS, 0)
    for path in area_files:
        report = file_reports.get(path)
        if not isinstance(report, dict) or not isinstance(report.get("summary"), dict):
            raise ValueError(f"Coverage report is missing production module: {path}.")
        summary = report["summary"]
        values = {field: _count(summary, field, path) for field in METRIC_FIELDS}
        if values["num_statements"] == 0:
            raise ValueError(f"{path}: no production statements were measured.")
        if values["covered_lines"] > values["num_statements"]:
            raise ValueError(f"{path}: covered statements exceed total statements.")
        if values["covered_branches"] > values["num_branches"]:
            raise ValueError(f"{path}: covered branches exceed total branches.")
        for field, value in values.items():
            totals[field] += value

    statement_total = totals["num_statements"]
    branch_total = totals["num_branches"]
    combined_total = statement_total + branch_total
    if combined_total == 0:
        raise ValueError("Coverage area contains no measurable code.")

    covered_total = totals["covered_lines"] + totals["covered_branches"]
    return {
        "statement_percent": totals["covered_lines"] / statement_total * 100,
        "branch_percent": (
            totals["covered_branches"] / branch_total * 100
            if branch_total
            else 0.0
        ),
        "combined_percent": covered_total / combined_total * 100,
        "statements": statement_total,
        "branches": branch_total,
        "missing_branches": branch_total - totals["covered_branches"],
        "partial_branches": totals["num_partial_branches"],
    }


def format_report(metrics: dict[str, dict[str, float | int]]) -> str:
    """Format one independent report per production area."""
    lines = ["Critical production-module coverage report:"]
    for area, values in metrics.items():
        lines.extend(
            (
                f"  {area}: combined={values['combined_percent']:.2f}% "
                f"statement={values['statement_percent']:.2f}% "
                f"branch={values['branch_percent']:.2f}%",
                f"    statements={values['statements']} branches={values['branches']} "
                f"missing_branches={values['missing_branches']} "
                f"partial_branches={values['partial_branches']}",
            )
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--min-market-scanner", type=float)
    parser.add_argument("--min-trend-analyzer", type=float)
    parser.add_argument("--min-helm", type=float)
    args = parser.parse_args(argv)

    thresholds: dict[str, float] | None = None
    if args.report_only:
        if any(
            value is not None
            for value in (
                args.min_market_scanner,
                args.min_trend_analyzer,
                args.min_helm,
            )
        ):
            parser.error("--report-only cannot be combined with coverage thresholds.")
    else:
        if (
            args.min_market_scanner is None
            or args.min_trend_analyzer is None
            or args.min_helm is None
        ):
            parser.error("Provide a threshold for Market Scanner, Trend Analyzer and HELM.")
        thresholds = {
            "Market Scanner": args.min_market_scanner,
            "Trend Analyzer": args.min_trend_analyzer,
            "HELM": args.min_helm,
        }
        for area, threshold in thresholds.items():
            if not 0 <= threshold <= 100:
                parser.error(f"{area} coverage threshold must be between 0 and 100.")

    try:
        payload = json.loads(args.coverage_json.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Coverage JSON root must be an object.")
        metrics = {
            area: calculate_area_metrics(payload, files)
            for area, files in AREA_FILES.items()
        }
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Critical-module coverage error: {exc}", file=sys.stderr)
        return 2

    print(format_report(metrics))
    if thresholds is None:
        return 0

    failures = 0
    for area, threshold in thresholds.items():
        actual = metrics[area]["combined_percent"]
        if actual + 1e-12 < threshold:
            print(
                f"Coverage gate FAILED: {area} {actual:.2f}% < {threshold:.2f}%.",
                file=sys.stderr,
            )
            failures += 1
        else:
            print(
                f"Coverage gate PASSED: {area} {actual:.2f}% >= {threshold:.2f}%."
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
