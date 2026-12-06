#!/usr/bin/env python3
"""Read-only market-history probe for a systemd-equivalent HELM sandbox.

Run this module from a transient systemd service configured with the effective
helm-dashboard.service security properties. It never writes to the database,
creates directories, changes permissions, or prints environment values.
"""

from __future__ import annotations

import grp
import json
import os
import platform
import pwd
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from tools.helm_dashboard_storage import (
    DEFAULT_MARKET_HISTORY_DB_PATH,
    connect_read_only,
    market_history_status,
)

PROJECT_DIR = Path(__file__).resolve().parents[1]
SERVICE_NAME = "helm-dashboard.service"
SYSTEMD_PROPERTIES = (
    "LoadState",
    "ActiveState",
    "SubState",
    "User",
    "Group",
    "WorkingDirectory",
    "EnvironmentFiles",
    "StateDirectory",
    "ReadOnlyPaths",
    "ReadWritePaths",
    "ProtectSystem",
    "ProtectHome",
    "PrivateTmp",
    "PrivateDevices",
    "NoNewPrivileges",
    "ProtectKernelTunables",
    "ProtectKernelModules",
    "ProtectKernelLogs",
    "ProtectControlGroups",
    "RestrictSUIDSGID",
    "LockPersonality",
    "RemoveIPC",
    "RestrictAddressFamilies",
    "CapabilityBoundingSet",
    "AmbientCapabilities",
    "SystemCallArchitectures",
    "UMask",
    "DropInPaths",
)


def _systemd_properties() -> dict[str, str]:
    systemctl = shutil.which("systemctl")
    if systemctl is None:
        return {}
    try:
        completed = subprocess.run(
            [
                systemctl,
                "show",
                "--no-pager",
                "--property=" + ",".join(SYSTEMD_PROPERTIES),
                SERVICE_NAME,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if completed.returncode != 0:
        return {}
    return {
        key: value
        for line in completed.stdout.splitlines()
        if "=" in line
        for key, value in (line.split("=", 1),)
    }


def _path_list_contains(value: str, expected: str) -> bool:
    return any(
        token.removeprefix("-") == expected
        for token in value.split()
    )


def inspect_service_context() -> dict[str, Any]:
    properties = _systemd_properties()
    if not properties:
        return {"available": False, "matches_expected": False}

    try:
        username = pwd.getpwuid(os.geteuid()).pw_name
        groupname = grp.getgrgid(os.getegid()).gr_name
    except KeyError:
        username = ""
        groupname = ""

    expected = {
        "load_state_loaded": properties.get("LoadState") == "loaded",
        "user_matches": properties.get("User") == username and bool(username),
        "group_matches": properties.get("Group") == groupname and bool(groupname),
        "working_directory_matches": properties.get("WorkingDirectory")
        == str(PROJECT_DIR),
        "environment_file_configured": ".env" in properties.get("EnvironmentFiles", ""),
        "state_directory_configured": "idleclans" in properties.get("StateDirectory", "").split(),
        "project_is_read_only": _path_list_contains(
            properties.get("ReadOnlyPaths", ""), str(PROJECT_DIR)
        ),
        "journal_directory_is_writable": ".idleclans-market-flipper"
        in properties.get("ReadWritePaths", ""),
        "protect_system_strict": properties.get("ProtectSystem") == "strict",
        "protect_home_read_only": properties.get("ProtectHome") == "read-only",
        "private_tmp": properties.get("PrivateTmp") == "yes",
        "private_devices": properties.get("PrivateDevices") == "yes",
        "no_new_privileges": properties.get("NoNewPrivileges") == "yes",
        "protect_kernel_tunables": properties.get("ProtectKernelTunables") == "yes",
        "protect_kernel_modules": properties.get("ProtectKernelModules") == "yes",
        "protect_kernel_logs": properties.get("ProtectKernelLogs") == "yes",
        "protect_control_groups": properties.get("ProtectControlGroups") == "yes",
        "restrict_suid_sgid": properties.get("RestrictSUIDSGID") == "yes",
        "lock_personality": properties.get("LockPersonality") == "yes",
        "remove_ipc": properties.get("RemoveIPC") == "yes",
        "address_families_restricted": set(
            properties.get("RestrictAddressFamilies", "").split()
        )
        == {"AF_UNIX", "AF_INET", "AF_INET6"},
        "capabilities_empty": not properties.get("CapabilityBoundingSet", "").strip()
        and not properties.get("AmbientCapabilities", "").strip(),
        "native_syscall_architecture": properties.get("SystemCallArchitectures") == "native",
        "umask_restricted": properties.get("UMask", "").lower() in {"0077", "0o077"},
        "no_drop_ins": not properties.get("DropInPaths", "").strip(),
    }
    return {
        "available": True,
        "unit_active": properties.get("ActiveState") == "active",
        "unit_substate": properties.get("SubState", "unknown"),
        "checks": expected,
        "matches_expected": all(expected.values()),
    }


def _file_metadata(path: Path) -> dict[str, Any]:
    try:
        info = path.stat()
    except FileNotFoundError:
        return {"exists": False}
    except OSError as exc:
        return {"exists": None, "stat_error": type(exc).__name__}
    return {
        "exists": True,
        "regular_file": path.is_file(),
        "bytes": info.st_size,
        "uid": info.st_uid,
        "gid": info.st_gid,
        "mode": oct(info.st_mode & 0o777),
        "readable": os.access(path, os.R_OK),
        "writable": os.access(path, os.W_OK),
    }


def inspect_database(database: Path) -> dict[str, Any]:
    resolved = database.expanduser().resolve()
    report: dict[str, Any] = {
        "file": _file_metadata(resolved),
        "parent": _file_metadata(resolved.parent),
        "wal": _file_metadata(resolved.with_name(resolved.name + "-wal")),
        "shm": _file_metadata(resolved.with_name(resolved.name + "-shm")),
        "read_only_open": False,
        "journal_mode": None,
        "tables": [],
        "price_history_rows": None,
        "last_price_at": None,
        "market_depth_rows": None,
        "last_depth_at": None,
        "error_type": None,
        "sqlite_errorcode": None,
        "sqlite_errorname": None,
    }
    if not resolved.is_file():
        report["status"] = "missing"
        return report

    try:
        with closing(connect_read_only(resolved)) as connection:
            report["journal_mode"] = str(
                connection.execute("PRAGMA journal_mode").fetchone()[0]
            ).lower()
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            report["tables"] = sorted(tables)
            if "price_history" in tables:
                row = connection.execute(
                    "SELECT COUNT(*), MAX(timestamp) FROM price_history"
                ).fetchone()
                report["price_history_rows"] = int(row[0])
                report["last_price_at"] = row[1]
            if "market_depth_snapshots" in tables:
                row = connection.execute(
                    "SELECT COUNT(*), MAX(observed_at_utc) FROM market_depth_snapshots"
                ).fetchone()
                report["market_depth_rows"] = int(row[0])
                report["last_depth_at"] = row[1]
            report["read_only_open"] = True
    except (OSError, sqlite3.Error) as exc:
        report["error_type"] = type(exc).__name__
        if isinstance(exc, sqlite3.Error):
            report["sqlite_errorcode"] = getattr(exc, "sqlite_errorcode", None)
            report["sqlite_errorname"] = getattr(exc, "sqlite_errorname", None)
        report["status"] = "unavailable"
        return report

    required = {"price_history", "market_depth_snapshots"}
    report["status"] = (
        "ok" if required.issubset(set(report["tables"])) else "schema_incomplete"
    )
    return report


def build_report() -> dict[str, Any]:
    database = Path(DEFAULT_MARKET_HISTORY_DB_PATH).expanduser()
    try:
        username = pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        username = "unknown"
    try:
        groupname = grp.getgrgid(os.getegid()).gr_name
    except KeyError:
        groupname = "unknown"

    database_report = inspect_database(database)
    helm_status = market_history_status(database)
    return {
        "probe": "helm_market_history_readonly",
        "systemd_invocation_present": bool(os.environ.get("INVOCATION_ID")),
        "identity": {
            "uid": os.geteuid(),
            "gid": os.getegid(),
            "user": username,
            "group": groupname,
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        "market_history_path": {
            "configured_by_environment": bool(
                os.environ.get("MARKET_HISTORY_DB_PATH", "").strip()
            ),
            "location_role": (
                "project"
                if database.resolve().is_relative_to(PROJECT_DIR)
                else "external"
            ),
        },
        "service_context": inspect_service_context(),
        "database": database_report,
        "helm_market_history_status": {
            key: helm_status.get(key)
            for key in (
                "status",
                "price_history_rows",
                "last_price_at",
                "market_depth_rows",
                "last_depth_at",
                "error_type",
                "sqlite_errorcode",
                "sqlite_errorname",
            )
        },
    }


def main() -> int:
    report = build_report()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    service = report["service_context"]
    database = report["database"]
    if not report["systemd_invocation_present"]:
        return 2
    if not service.get("available") or not service.get("matches_expected"):
        return 2
    if database.get("status") != "ok" or not database.get("read_only_open"):
        return 1
    helm_status = report["helm_market_history_status"]
    if helm_status.get("status") != "ok":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
