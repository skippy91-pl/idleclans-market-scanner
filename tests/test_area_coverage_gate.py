"""Tests for critical production-module coverage aggregation."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.check_area_coverage import AREA_FILES, calculate_area_metrics, main


def coverage_summary(
    covered_lines: int = 90,
    num_statements: int = 100,
    covered_branches: int = 18,
    num_branches: int = 20,
) -> dict[str, int]:
    return {
        "covered_lines": covered_lines,
        "num_statements": num_statements,
        "covered_branches": covered_branches,
        "num_branches": num_branches,
        "num_partial_branches": num_branches - covered_branches,
    }


class CriticalModuleCoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = {
            "files": {
                path: {"summary": coverage_summary()}
                for paths in AREA_FILES.values()
                for path in paths
            }
        }

    def test_area_metrics_aggregate_statement_and_branch_coverage(self) -> None:
        metrics = calculate_area_metrics(self.payload, AREA_FILES["HELM"])

        self.assertEqual(metrics["statement_percent"], 90.0)
        self.assertEqual(metrics["branch_percent"], 90.0)
        self.assertEqual(metrics["combined_percent"], 90.0)
        self.assertEqual(metrics["statements"], 400)
        self.assertEqual(metrics["branches"], 80)

    def test_missing_production_module_is_rejected(self) -> None:
        payload = {"files": {"market_scanner.py": {"summary": coverage_summary()}}}

        with self.assertRaisesRegex(ValueError, "missing production module"):
            calculate_area_metrics(payload, AREA_FILES["HELM"])

    def test_zero_statement_denominator_is_rejected(self) -> None:
        payload = {
            "files": {
                "market_scanner.py": {
                    "summary": coverage_summary(num_statements=0, covered_lines=0)
                }
            }
        }

        with self.assertRaisesRegex(ValueError, "no production statements"):
            calculate_area_metrics(payload, AREA_FILES["Market Scanner"])

    def test_report_only_command_accepts_complete_coverage_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "coverage.json"
            report.write_text(json.dumps(self.payload), encoding="utf-8")

            result = main([str(report), "--report-only"])

        self.assertEqual(result, 0)


if __name__ == "__main__":
    unittest.main()
