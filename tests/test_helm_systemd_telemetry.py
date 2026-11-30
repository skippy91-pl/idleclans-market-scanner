from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

from tools import helm_dashboard_storage


class SystemdUnitStatusTests(unittest.TestCase):
    @staticmethod
    def completed(properties: tuple[str, ...], returncode: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=["systemctl"], returncode=returncode, stdout="\n".join(properties) + "\n", stderr="")

    def test_oneshot_reports_timer_waiting_and_last_success(self) -> None:
        service = self.completed(
            (
                "ExecMainExitTimestamp=Sat 2026-11-28 14:00:02 CET",
                "ExecMainStartTimestamp=Sat 2026-11-28 14:00:00 CET",
                "ExecMainStatus=0",
                "ExecMainCode=1",
                "Result=success",
                "SubState=dead",
                "ActiveState=inactive",
                "Type=oneshot",
            )
        )
        timer = self.completed(
            (
                "LastTriggerUSec=Sat 2026-11-28 14:00:00 CET",
                "NextElapseUSecRealtime=Sat 2026-11-28 15:00:00 CET",
                "SubState=waiting",
                "ActiveState=active",
            )
        )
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
                    "exec_main_code": "1",
                    "exec_main_status": "0",
                    "last_run_at": "Sat 2026-11-28 14:00:00 CET",
                    "last_run_finished_at": "Sat 2026-11-28 14:00:02 CET",
                    "timer_active_state": "active",
                    "timer_sub_state": "waiting",
                    "timer_next_elapse": "Sat 2026-11-28 15:00:00 CET",
                    "timer_last_trigger": "Sat 2026-11-28 14:00:00 CET",
                }
            ],
        )
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(call.kwargs["timeout"] == 2.0 for call in run.call_args_list))
        self.assertNotIn("--value", run.call_args_list[0].args[0])
        self.assertIn("--no-pager", run.call_args_list[0].args[0])
        self.assertIn("idleclans-market-scanner.timer", run.call_args_list[1].args[0])

    def test_failed_oneshot_preserves_failed_result_and_nonzero_exit(self) -> None:
        service = self.completed(
            (
                "Type=oneshot",
                "ActiveState=failed",
                "SubState=failed",
                "Result=exit-code",
                "ExecMainCode=1",
                "ExecMainStatus=1",
                "ExecMainStartTimestamp=Sat 2026-11-28 14:00:00 CET",
                "ExecMainExitTimestamp=Sat 2026-11-28 14:00:01 CET",
            )
        )
        timer = self.completed(
            (
                "ActiveState=inactive",
                "SubState=dead",
                "NextElapseUSecRealtime=n/a",
                "LastTriggerUSec=Sat 2026-11-28 13:00:00 CET",
            )
        )
        with (
            patch.object(helm_dashboard_storage.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(helm_dashboard_storage.subprocess, "run", side_effect=(service, timer)),
        ):
            result = helm_dashboard_storage.systemd_unit_status(("idleclans-market-scanner.service",))[0]

        self.assertEqual(result["result"], "exit-code")
        self.assertEqual(result["exec_main_code"], "1")
        self.assertEqual(result["exec_main_status"], "1")
        self.assertEqual(result["last_run_finished_at"], "Sat 2026-11-28 14:00:01 CET")
        self.assertEqual(result["timer_active_state"], "inactive")
        self.assertEqual(result["timer_last_trigger"], "Sat 2026-11-28 13:00:00 CET")

    def test_properties_are_mapped_by_name_even_when_systemd_reorders_them(self) -> None:
        completed = self.completed(
            (
                "ExecMainStatus=0",
                "ActiveState=active",
                "Type=simple",
                "SubState=running",
            )
        )
        with (
            patch.object(helm_dashboard_storage.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(helm_dashboard_storage.subprocess, "run", return_value=completed),
        ):
            result = helm_dashboard_storage._systemd_properties(
                "helm-dashboard.service",
                ("Type", "ActiveState", "SubState", "ExecMainStatus", "Result"),
            )

        self.assertEqual(
            result,
            {
                "Type": "simple",
                "ActiveState": "active",
                "SubState": "running",
                "ExecMainStatus": "0",
                "Result": "unknown",
            },
        )

    def test_empty_property_does_not_shift_following_values(self) -> None:
        completed = self.completed(
            (
                "Type=simple",
                "ActiveState=active",
                "SubState=",
                "ExecMainStatus=0",
            )
        )
        with (
            patch.object(helm_dashboard_storage.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(helm_dashboard_storage.subprocess, "run", return_value=completed),
        ):
            result = helm_dashboard_storage._systemd_properties(
                "helm-dashboard.service",
                ("Type", "ActiveState", "SubState", "ExecMainStatus"),
            )

        self.assertEqual(result["SubState"], "unknown")
        self.assertEqual(result["ExecMainStatus"], "0")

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
