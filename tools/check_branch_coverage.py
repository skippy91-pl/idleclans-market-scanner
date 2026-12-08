"""Report statement and branch coverage from a Coverage.py JSON report."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CoverageMetrics:
    statement_percent: float
    branch_percent: float
    missing_branches: int
    partial_branches: int
    statements: int
    branches: int


def calculate_metrics(payload: dict[str, Any]) -> CoverageMetrics:
    """Calculate independent statement and branch coverage metrics."""
    totals = payload.get("totals")
    if not isinstance(totals, dict):
        raise ValueError("Coverage JSON does not contain a totals object.")

    required = (
        "covered_lines",
        "num_statements",
        "covered_branches",
        "num_branches",
        "missing_branches",
        "num_partial_branches",
    )
    values: dict[str, int] = {}
    for key in required:
        value = totals.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(
                f"Coverage JSON field {key!r} must be a non-negative integer."
            )
        values[key] = value

    statements = values["num_statements"]
    branches = values["num_branches"]
    covered_lines = values["covered_lines"]
    covered_branches = values["covered_branches"]
    if statements == 0:
        raise ValueError("Coverage JSON contains no measured statements.")
    if branches == 0:
        raise ValueError("Coverage JSON contains no measured branches.")
    if covered_lines > statements:
        raise ValueError("Covered statements exceed the statement total.")
    if covered_branches > branches:
        raise ValueError("Covered branches exceed the branch total.")
    if values["missing_branches"] > branches:
        raise ValueError("Missing branches exceed the branch total.")
    if values["missing_branches"] != branches - covered_branches:
        raise ValueError("Coverage JSON branch totals are internally inconsistent.")

    return CoverageMetrics(
        statement_percent=covered_lines / statements * 100,
        branch_percent=covered_branches / branches * 100,
        missing_branches=values["missing_branches"],
        partial_branches=values["num_partial_branches"],
        statements=statements,
        branches=branches,
    )


def format_report(metrics: CoverageMetrics) -> str:
    """Format independent coverage metrics for GitHub Actions logs."""
    return "\n".join(
        (
            "Independent coverage report (idleclans_market_flipper/*):",
            f"  Statement coverage: {metrics.statement_percent:.2f}% "
            f"({metrics.statements} statements)",
            f"  Branch coverage: {metrics.branch_percent:.2f}% "
            f"({metrics.branches - metrics.missing_branches}/{metrics.branches} branches)",
            f"  Missing branches: {metrics.missing_branches}",
            f"  Partially covered branches: {metrics.partial_branches}",
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path, help="Coverage.py JSON report path")
    parser.add_argument(
        "--min-branch-coverage",
        type=float,
        help="Fail when branch coverage is below this percentage.",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Report metrics without enforcing a branch coverage threshold.",
    )
    args = parser.parse_args(argv)

    if args.report_only == (args.min_branch_coverage is not None):
        parser.error("Choose exactly one of --report-only or --min-branch-coverage.")
    if (
        args.min_branch_coverage is not None
        and not 0 <= args.min_branch_coverage <= 100
    ):
        parser.error("--min-branch-coverage must be between 0 and 100.")

    try:
        payload = json.loads(args.coverage_json.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Coverage JSON root must be an object.")
        metrics = calculate_metrics(payload)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Coverage report error: {exc}", file=sys.stderr)
        return 2

    print(format_report(metrics))
    if args.min_branch_coverage is not None:
        threshold = args.min_branch_coverage
        if metrics.branch_percent + 1e-12 < threshold:
            print(
                f"Branch coverage gate FAILED: {metrics.branch_percent:.2f}% "
                f"is below {threshold:.2f}%.",
                file=sys.stderr,
            )
            return 1
        print(
            f"Branch coverage gate PASSED: {metrics.branch_percent:.2f}% >= {threshold:.2f}%."
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
