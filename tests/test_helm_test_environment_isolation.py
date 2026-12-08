"""Regression checks for HELM test isolation across process environments."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HELM_TEST_MODULES = (
    "tests/test_helm_dashboard.py",
    "tests/test_helm_journal_guard_coverage.py",
    "tests/test_helm_buy_plan_api.py",
    "tests/test_helm_flipper_buy_ledger.py",
    "tests/test_helm_decimal_contract.py",
    "tests/test_helm_multicomponent.py",
)
REVERSE_COLLECTION_RUNNER = """
import sys

import pytest


class ReverseCollection:
    def pytest_collection_modifyitems(self, session, config, items):
        items.reverse()


raise SystemExit(pytest.main(sys.argv[1:], plugins=[ReverseCollection()]))
"""


def test_helm_tests_are_independent_of_timezone_order_and_working_directory(
    tmp_path: Path,
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    scenarios = (
        ("UTC", HELM_TEST_MODULES, False),
        (
            "America/Los_Angeles",
            tuple(reversed(HELM_TEST_MODULES)),
            True,
        ),
    )

    for timezone, modules, reverse_items in scenarios:
        environment = os.environ.copy()
        environment["TZ"] = timezone
        environment["PYTHONPATH"] = os.pathsep.join(
            filter(
                None,
                (
                    str(repository_root),
                    environment.get("PYTHONPATH", ""),
                ),
            )
        )
        test_paths = [str(repository_root / module) for module in modules]
        if reverse_items:
            command = [
                sys.executable,
                "-c",
                REVERSE_COLLECTION_RUNNER,
                "-q",
                "-W",
                "error",
                *test_paths,
            ]
        else:
            command = [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-W",
                "error",
                *test_paths,
            ]
        result = subprocess.run(
            command,
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        assert result.returncode == 0, (
            f"HELM tests failed with TZ={timezone} and cwd={tmp_path}.\n"
            f"Command: {' '.join(command)}\n"
            f"stdout:\n{result.stdout[-12000:]}\n"
            f"stderr:\n{result.stderr[-12000:]}"
        )
