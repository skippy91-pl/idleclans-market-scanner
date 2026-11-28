from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

from tools import helm_dashboard_storage


class SystemdUnitStatusTests(unittest.TestCase):
    @staticmethod
    def completed(values: tuple[str, ...], returncode: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=["systemctl"], returncode=returncode, stdout="\n".join(values) + "\n", stderr="")

    def test_oneshot_reports_timer_waiting_and_last_success(self) -> None:
        service = self.completed(("oneshot", "inactive", "dead", "success", "0", "Sat 2026-11-28 14:00:00 CET"))
        timer = self.completed(("active", "waiting", "Sat 2026-11-28 15:00:00 CET"))
        with (
            patch.object(helm_dashboard_storage.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(helm_dashboard_storage.subprocess, "run", side_effect=(service, timer)) as run,
        ):
            result = helm_dashboard_storage.systemd_unit_status(("idleclans-market-scanner.service",))

        self.assertEqual(
            result,
            [
                {
                    "unit": "idleclans-market-scanner.service",
                    "type": "oneshot",
                    "active_state": "inactive",
                    "sub_state": "dead",
                    "result": "success",
                    "exec_main_status": "0",
                    "last_run_at": "Sat 2026-11-28 14:00:00 CET",
                    "timer_active_state": "active",
                    "timer_sub_state": "waiting",
                    "timer_next_elapse": "Sat 2026-11-28 15:00:00 CET",
                }
            ],
        )
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(call.kwargs["timeout"] == 2.0 for call in run.call_args_list))
        self.assertIn("idleclans-market-scanner.timer", run.call_args_list[1].args[0])

    def test_failed_oneshot_preserves_failed_result_and_nonzero_exit(self) -> None:
        service = self.completed(("oneshot", "failed", "failed", "exit-code", "1", "Sat 2026-11-28 14:00:00 CET"))
        timer = self.completed(("inactive", "dead", "n/a"))
        with (
            patch.object(helm_dashboard_storage.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(helm_dashboard_storage.subprocess, "run", side_effect=(service, timer)),
        ):
            result = helm_dashboard_storage.systemd_unit_status(("idleclans-market-scanner.service",))[0]

        self.assertEqual(result["result"], "exit-code")
        self.assertEqual(result["exec_main_status"], "1")
        self.assertEqual(result["timer_active_state"], "inactive")

    def test_missing_systemctl_reports_unknown_without_throwing(self) -> None:
        with patch.object(helm_dashboard_storage.shutil, "which", return_value=None):
            result = helm_dashboard_storage.systemd_unit_status(("idleclans-market-scanner.service",))

        self.assertEqual(result[0]["active_state"], "unknown")
        self.assertEqual(result[0]["timer_sub_state"], "unknown")

    def test_invalid_unit_names_are_ignored(self) -> None:
        with patch.object(helm_dashboard_storage.shutil, "which") as which:
            result = helm_dashboard_storage.systemd_unit_status(("../bad.service", "-bad.service"))

        self.assertEqual(result, [])
        which.assert_not_called()


if __name__ == "__main__":
    unittest.main()
