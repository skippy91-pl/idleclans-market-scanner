"""Persistent, passive HELM dashboard state; scanner databases remain independent."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from idleclans_market_flipper.sqlite_utils import market_history_db_path

DEFAULT_HELM_DB_PATH = Path(os.getenv("HELM_DB_PATH", "/var/lib/idleclans/helm.sqlite"))
DEFAULT_CACHE_DB_PATH = Path(os.getenv("IDLECLANS_CACHE_DB", "/var/lib/idleclans/cache.sqlite"))
DEFAULT_MARKET_HISTORY_DB_PATH = market_history_db_path(Path(__file__).resolve().parents[1])
DEFAULT_JOURNAL_DB_PATH = Path(
    os.getenv(
        "HELM_JOURNAL_DB_PATH",
        str(Path.home() / ".idleclans-market-flipper" / "market_flipper.db"),
    )
)
ACCOUNT_DEFAULTS = (
    ("main", "Konto 1 — Główne / Premium", 6),
    ("alt1", "Konto 2 — Alt 1 / Free", 3),
    ("alt2", "Konto 3 — Alt 2 / Free", 3),
)


def _connect(path: str | Path) -> sqlite3.Connection:
    database = Path(path).expanduser()
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


@contextmanager
def _connection(path: str | Path) -> Iterator[sqlite3.Connection]:
    """Commit or roll back the operation, then always release its connection."""
    connection = _connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def connect_read_only(path: str | Path) -> sqlite3.Connection:
    """Open an existing SQLite database without creating or mutating it."""
    database = Path(path).expanduser().resolve()
    connection = sqlite3.connect(
        f"{database.as_uri()}?mode=ro",
        uri=True,
        timeout=5.0,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=5000")
    return connection


def _history_unavailable(error: BaseException) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unavailable",
        "price_history_rows": None,
        "last_price_at": None,
        "error_type": type(error).__name__,
    }
    if isinstance(error, sqlite3.Error):
        result["sqlite_errorcode"] = getattr(error, "sqlite_errorcode", None)
        result["sqlite_errorname"] = getattr(error, "sqlite_errorname", None)
    return result


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} musi być liczbą dziesiętną.")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} musi być liczbą dziesiętną.") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} musi być skończoną, nieujemną liczbą.")
    return result


def init_helm_storage(db_path: str | Path = DEFAULT_HELM_DB_PATH) -> None:
    """Create the dashboard's own tables without migrating scanner databases."""
    with _connection(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS helm_accounts (
                account_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                max_slots INTEGER NOT NULL CHECK(max_slots > 0),
                free_slots INTEGER NOT NULL CHECK(free_slots >= 0 AND free_slots <= max_slots),
                budget_gp TEXT NOT NULL DEFAULT '0'
            );
            CREATE TABLE IF NOT EXISTS helm_scan_runs (
                run_id TEXT PRIMARY KEY,
                scanner TEXT NOT NULL CHECK(scanner IN ('crafting', 'flipper')),
                captured_at TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                opportunities_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_helm_scan_runs_scanner_time
                ON helm_scan_runs(scanner, captured_at DESC);
            """
        )
        for account_id, label, slots in ACCOUNT_DEFAULTS:
            connection.execute(
                """INSERT OR IGNORE INTO helm_accounts
                   (account_id, label, max_slots, free_slots, budget_gp)
                   VALUES (?, ?, ?, ?, '0')""",
                (account_id, label, slots, slots),
            )


def list_accounts(db_path: str | Path = DEFAULT_HELM_DB_PATH) -> list[dict[str, Any]]:
    init_helm_storage(db_path)
    with _connection(db_path) as connection:
        rows = connection.execute(
            "SELECT account_id,label,max_slots,free_slots,budget_gp FROM helm_accounts "
            "ORDER BY CASE account_id WHEN 'main' THEN 0 WHEN 'alt1' THEN 1 "
            "WHEN 'alt2' THEN 2 ELSE 3 END, account_id"
        ).fetchall()
    return [
        {
            "account_id": str(row["account_id"]),
            "label": str(row["label"]),
            "max_slots": int(row["max_slots"]),
            "budget_gp": str(_decimal(row["budget_gp"], "budget_gp")),
        }
        for row in rows
    ]


def update_account(
    account_id: str,
    *,
    budget_gp: object,
    max_slots: int | None = None,
    free_slots: int | None = None,
    db_path: str | Path = DEFAULT_HELM_DB_PATH,
) -> dict[str, Any]:
    """Update the account budget and slot limit; free slots come from the ledger.

    `free_slots` is retained only as an internal compatibility alias for older tests
    and callers. It now sets the configured slot limit, never an availability value.
    """
    budget = _decimal(budget_gp, "budget_gp")
    slot_limit = max_slots if max_slots is not None else free_slots
    if isinstance(slot_limit, bool) or not isinstance(slot_limit, int) or slot_limit < 1:
        raise ValueError("max_slots musi być dodatnią liczbą całkowitą.")
    init_helm_storage(db_path)
    with _connection(db_path) as connection:
        row = connection.execute(
            "SELECT account_id FROM helm_accounts WHERE account_id=?",
            (account_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Nieznane konto.")
        connection.execute(
            "UPDATE helm_accounts SET budget_gp=?,max_slots=?,free_slots=MIN(free_slots,?) "
            "WHERE account_id=?",
            (str(budget), slot_limit, slot_limit, account_id),
        )
    return next(account for account in list_accounts(db_path) if account["account_id"] == account_id)


def save_scan_run(
    scanner: str,
    *,
    metrics: dict[str, Any],
    opportunities: list[dict[str, Any]],
    captured_at: str | None = None,
    db_path: str | Path = DEFAULT_HELM_DB_PATH,
) -> str:
    """Persist a scanner result after its existing poll; no API request is made here."""
    if scanner not in {"crafting", "flipper"}:
        raise ValueError("scanner must be crafting or flipper")
    timestamp = captured_at or datetime.now(UTC).isoformat()
    run_id = uuid4().hex
    with _connection(db_path) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS helm_scan_runs (
                run_id TEXT PRIMARY KEY,
                scanner TEXT NOT NULL CHECK(scanner IN ('crafting', 'flipper')),
                captured_at TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                opportunities_json TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO helm_scan_runs
               (run_id,scanner,captured_at,metrics_json,opportunities_json)
               VALUES (?,?,?,?,?)""",
            (
                run_id,
                scanner,
                timestamp,
                json.dumps(metrics, ensure_ascii=False, default=str),
                json.dumps(opportunities, ensure_ascii=False, default=str),
            ),
        )
    return run_id


def latest_opportunities(
    db_path: str | Path = DEFAULT_HELM_DB_PATH,
) -> list[dict[str, Any]]:
    init_helm_storage(db_path)
    with _connection(db_path) as connection:
        rows = connection.execute(
            """SELECT r.run_id,r.scanner,r.captured_at,r.metrics_json,r.opportunities_json
               FROM helm_scan_runs AS r
               JOIN (
                 SELECT scanner, MAX(captured_at) AS latest_at
                 FROM helm_scan_runs GROUP BY scanner
               ) AS latest
               ON latest.scanner=r.scanner AND latest.latest_at=r.captured_at
               ORDER BY r.scanner"""
        ).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        try:
            opportunities = json.loads(str(row["opportunities_json"]))
            metrics = json.loads(str(row["metrics_json"]))
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(opportunities, list):
            continue
        for index, opportunity in enumerate(opportunities):
            if isinstance(opportunity, dict):
                results.append(
                    {
                        **opportunity,
                        "opportunity_id": f"{row['run_id']}:{index}",
                        "scanner": str(row["scanner"]),
                        "captured_at": str(row["captured_at"]),
                        "run_metrics": metrics if isinstance(metrics, dict) else {},
                    }
                )
    return results


def recent_scan_runs(
    db_path: str | Path = DEFAULT_HELM_DB_PATH,
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    init_helm_storage(db_path)
    with _connection(db_path) as connection:
        rows = connection.execute(
            """SELECT run_id,scanner,captured_at,metrics_json
               FROM helm_scan_runs ORDER BY captured_at DESC LIMIT ?""",
            (max(1, min(limit, 100)),),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        try:
            metrics = json.loads(str(row["metrics_json"]))
        except json.JSONDecodeError:
            metrics = {}
        if not isinstance(metrics, dict):
            metrics = {}
        wall_time = metrics.get("wall_time_s")
        if wall_time is not None:
            try:
                wall_time_decimal = Decimal(str(wall_time))
            except (InvalidOperation, TypeError, ValueError):
                pass
            else:
                if wall_time_decimal.is_finite():
                    metrics["wall_time_s"] = format(wall_time_decimal, ".2f")
        result.append(
            {
                "run_id": str(row["run_id"]),
                "scanner": str(row["scanner"]),
                "captured_at": str(row["captured_at"]),
                "metrics": metrics,
            }
        )
    return result



def update_scan_run_metrics(
    run_id: str,
    updates: dict[str, Any],
    *,
    db_path: str | Path = DEFAULT_HELM_DB_PATH,
) -> bool:
    """Update metrics for an existing scan row without creating another run."""
    if not run_id or not isinstance(updates, dict):
        raise ValueError("run_id and metrics updates are required")
    init_helm_storage(db_path)
    with _connection(db_path) as connection:
        row = connection.execute(
            "SELECT metrics_json FROM helm_scan_runs WHERE run_id=?",
            (run_id,),
        ).fetchone()
        if row is None:
            return False
        try:
            metrics = json.loads(str(row["metrics_json"]))
        except json.JSONDecodeError:
            metrics = {}
        if not isinstance(metrics, dict):
            metrics = {}
        metrics.update(updates)
        connection.execute(
            "UPDATE helm_scan_runs SET metrics_json=? WHERE run_id=?",
            (json.dumps(metrics, ensure_ascii=False, default=str), run_id),
        )
    return True


def active_cycle_counts(
    journal_db_path: str | Path = DEFAULT_JOURNAL_DB_PATH,
) -> dict[str, int]:
    database = Path(journal_db_path).expanduser()
    if not database.is_file():
        return {}
    try:
        with closing(connect_read_only(database)) as connection:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='helm_cycles'"
            ).fetchone()
            if exists is None:
                return {}
            rows = connection.execute(
                "SELECT account_id,COALESCE(SUM(reserved_slots),0) AS active_count "
                "FROM helm_cycles WHERE status='ACTIVE' GROUP BY account_id"
            ).fetchall()
        return {str(row["account_id"]): int(row["active_count"]) for row in rows}
    except sqlite3.Error:
        return {}


def cache_telemetry(cache_db_path: str | Path = DEFAULT_CACHE_DB_PATH) -> dict[str, Any]:
    database = Path(cache_db_path).expanduser()
    if not database.is_file():
        return {"status": "unavailable", "requests_in_window": None, "limit": 45}
    try:
        with closing(connect_read_only(database)) as connection:
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "req_log" not in tables:
                return {"status": "unavailable", "requests_in_window": None, "limit": 45}
            now = time.time()
            requests_in_window = int(
                connection.execute(
                    "SELECT COUNT(*) FROM req_log WHERE ts > ?",
                    (now - 60.0,),
                ).fetchone()[0]
            )
            cached_books = (
                int(connection.execute("SELECT COUNT(*) FROM book_cache").fetchone()[0])
                if "book_cache" in tables
                else None
            )
            active_leases = (
                int(connection.execute("SELECT COUNT(*) FROM inflight WHERE lease_until > ?", (now,)).fetchone()[0])
                if "inflight" in tables
                else None
            )
        return {
            "status": "ok",
            "requests_in_window": requests_in_window,
            "limit": 45,
            "cached_books": cached_books,
            "active_leases": active_leases,
        }
    except sqlite3.Error:
        return {"status": "unavailable", "requests_in_window": None, "limit": 45}


def market_history_status(
    history_db_path: str | Path = DEFAULT_MARKET_HISTORY_DB_PATH,
) -> dict[str, Any]:
    database = Path(history_db_path).expanduser()
    try:
        metadata = database.stat()
    except FileNotFoundError:
        return {"status": "missing", "price_history_rows": None, "last_price_at": None}
    except OSError as exc:
        return _history_unavailable(exc)
    if not stat.S_ISREG(metadata.st_mode):
        return _history_unavailable(ValueError("history database path is not a regular file"))
    try:
        with closing(connect_read_only(database)) as connection:
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            result: dict[str, Any] = {"status": "ok", "tables": sorted(tables)}
            if "price_history" in tables:
                row = connection.execute(
                    "SELECT COUNT(*) AS row_count,MAX(timestamp) AS latest FROM price_history"
                ).fetchone()
                result.update(
                    {"price_history_rows": int(row["row_count"]), "last_price_at": row["latest"]}
                )
            if "market_depth_snapshots" in tables:
                row = connection.execute(
                    "SELECT COUNT(*) AS row_count,MAX(observed_at_utc) AS latest FROM market_depth_snapshots"
                ).fetchone()
                result.update(
                    {
                        "market_depth_rows": int(row["row_count"]),
                        "last_depth_at": row["latest"],
                    }
                )
            return result
    except (OSError, sqlite3.Error) as exc:
        return _history_unavailable(exc)


def _systemd_properties(unit: str, properties: tuple[str, ...]) -> dict[str, str]:
    """Read a bounded set of systemd properties without changing unit state."""
    unknown = dict.fromkeys(properties, "unknown")
    systemctl_path = shutil.which("systemctl")
    if systemctl_path is None:
        return unknown
    try:
        completed = subprocess.run(  # noqa: S603
            [
                systemctl_path,
                "show",
                "--no-pager",
                "--property=" + ",".join(properties),
                unit,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=2.0,
        )
    except (OSError, subprocess.SubprocessError):
        return unknown
    if completed.returncode != 0:
        return unknown
    parsed: dict[str, str] = {}
    for line in completed.stdout.splitlines():
        property_name, separator, value = line.partition("=")
        if not separator or property_name not in unknown:
            continue
        if property_name in parsed:
            return unknown
        parsed[property_name] = value.strip() or "unknown"
    return {
        property_name: parsed.get(property_name, "unknown")
        for property_name in properties
    }


def systemd_unit_status(units: tuple[str, ...] | None = None) -> list[dict[str, str]]:
    """Read service and associated timer state for explicitly configured units."""
    configured = units
    if configured is None:
        configured = tuple(
            value.strip()
            for value in os.getenv("HELM_SYSTEMD_UNITS", "").split(",")
            if value.strip()
        )
    results: list[dict[str, str]] = []
    for unit in configured:
        if not unit or "/" in unit or unit.startswith("-"):
            continue
        service = _systemd_properties(
            unit,
            (
                "Type",
                "ActiveState",
                "SubState",
                "Result",
                "ExecMainCode",
                "ExecMainStatus",
                "ExecMainStartTimestamp",
                "ExecMainExitTimestamp",
            ),
        )
        result = {
            "unit": unit,
            "type": service["Type"],
            "active_state": service["ActiveState"],
            "sub_state": service["SubState"],
            "result": service["Result"],
            "exec_main_code": service["ExecMainCode"],
            "exec_main_status": service["ExecMainStatus"],
            "last_run_at": service["ExecMainStartTimestamp"],
            "last_run_finished_at": service["ExecMainExitTimestamp"],
            "timer_active_state": "unknown",
            "timer_sub_state": "unknown",
            "timer_next_elapse": "unknown",
            "timer_last_trigger": "unknown",
        }
        if service["Type"] == "oneshot" and unit.endswith(".service"):
            timer_unit = unit.removesuffix(".service") + ".timer"
            timer = _systemd_properties(
                timer_unit,
                ("ActiveState", "SubState", "NextElapseUSecRealtime", "LastTriggerUSec"),
            )
            result.update(
                {
                    "timer_active_state": timer["ActiveState"],
                    "timer_sub_state": timer["SubState"],
                    "timer_next_elapse": timer["NextElapseUSecRealtime"],
                    "timer_last_trigger": timer["LastTriggerUSec"],
                }
            )
        results.append(result)
    return results
