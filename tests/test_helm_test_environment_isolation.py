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


def test_helm_tests_are_independent_of_timezone_order_and_working_directory(
    tmp_path: Path,
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    scenarios = (
        ("UTC", HELM_TEST_MODULES),
        ("America/Los_Angeles", tuple(reversed(HELM_TEST_MODULES))),
    )

    for timezone, modules in scenarios:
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
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-W",
            "error",
            *(str(repository_root / module) for module in modules),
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
