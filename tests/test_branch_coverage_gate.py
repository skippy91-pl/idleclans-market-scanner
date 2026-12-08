"""Tests for independent statement and branch coverage reporting."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.check_branch_coverage import (
    calculate_metrics,
    main,
)


class BranchCoverageMetricsTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "totals": {
                "covered_lines": 900,
                "num_statements": 1000,
                "covered_branches": 930,
                "num_branches": 1000,
                "missing_branches": 70,
                "num_partial_branches": 70,
            }
        }

    def test_statement_and_branch_coverage_are_calculated_independently(self):
        metrics = calculate_metrics(self.payload)

        self.assertEqual(metrics.statement_percent, 90.0)
        self.assertEqual(metrics.branch_percent, 93.0)
        self.assertEqual(metrics.missing_branches, 70)
        self.assertEqual(metrics.partial_branches, 70)

    def test_missing_coverage_totals_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "totals object"):
            calculate_metrics({})

    def test_inconsistent_branch_totals_are_rejected(self):
        payload = {
            "totals": {
                **self.payload["totals"],
                "missing_branches": 149,
            }
        }

        with self.assertRaisesRegex(ValueError, "internally inconsistent"):
            calculate_metrics(payload)

    def test_branch_gate_fails_below_threshold(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "coverage.json"
            below_threshold = {
                "totals": {
                    **self.payload["totals"],
                    "covered_branches": 929,
                    "missing_branches": 71,
                }
            }
            report.write_text(json.dumps(below_threshold), encoding="utf-8")

            result = main([str(report), "--min-branch-coverage", "93.0"])

        self.assertEqual(result, 1)

    def test_branch_gate_passes_at_threshold(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "coverage.json"
            report.write_text(json.dumps(self.payload), encoding="utf-8")

            result = main([str(report), "--min-branch-coverage", "93.0"])

        self.assertEqual(result, 0)


if __name__ == "__main__":
    unittest.main()
