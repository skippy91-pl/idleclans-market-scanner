"""Regression tests for the HELM read-only probe launcher."""

from __future__ import annotations

from pathlib import Path


LAUNCHER = Path(__file__).resolve().parents[1] / "tools" / "run_helm_history_readonly_probe.sh"


def test_launcher_uses_system_state_directory_root() -> None:
    content = LAUNCHER.read_text(encoding="utf-8")

    assert 'STATE_ROOT="/var/lib"' in content
    assert 'systemd-path state' not in content
