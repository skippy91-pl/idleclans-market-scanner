"""Persistent change detection and liquidity-aware rate limiting for Discord alerts."""

from __future__ import annotations

import math
import sqlite3
import time
from pathlib import Path
from typing import Any

from .discord import (
    DEFAULT_MAX_ITEMS,
    DEFAULT_RECOMMENDATION_QUANTITY,
    eligible_candidates,
)

DEFAULT_NOTIFICATION_DB_PATH = (
    Path.home() / ".idleclans-market-flipper" / "notifications.db"
)
DEFAULT_CHANGE_THRESHOLD_PCT = 5.0
DEFAULT_COOLDOWN_SECONDS = 2 * 60 * 60
PENDING_NEW = "new"
PENDING_RETURN = "return"
REASON_CHANGED = "changed"
LIQUIDITY_STATUSES = {
    "sufficient_visible_liquidity",
    "liquidity_limited",
    "incomplete_book",
}
LEGACY_LIQUIDITY_STATUS = "legacy_top1"


def _validate_options(
    *,
    max_items: int,
    quantity: int,
    change_threshold_pct: float,
    cooldown_seconds: float,
) -> None:
    if (
        isinstance(max_items, bool)
        or not isinstance(max_items, int)
        or not 1 <= max_items <= 10
    ):
        raise ValueError("max_items must be an integer between 1 and 10.")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    if (
        isinstance(change_threshold_pct, bool)
        or not isinstance(change_threshold_pct, (int, float))
        or not math.isfinite(float(change_threshold_pct))
        or float(change_threshold_pct) <= 0
    ):
        raise ValueError("change_threshold_pct must be a finite positive number.")
    if (
        isinstance(cooldown_seconds, bool)
        or not isinstance(cooldown_seconds, (int, float))
        or not math.isfinite(float(cooldown_seconds))
        or float(cooldown_seconds) < 0
    ):
        raise ValueError("cooldown_seconds must be a finite non-negative number.")


def _connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA journal_mode = WAL")
    with connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS recommendation_state_v2 (
                item_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 0,
                last_notified_at REAL,
                last_notified_net_profit_per_unit REAL,
                pending_reason TEXT,
                liquidity_status TEXT,
                PRIMARY KEY (item_id, quantity)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notification_state_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        migrated = connection.execute(
            "SELECT 1 FROM notification_state_meta WHERE key = 'legacy_state_v1_migrated'"
        ).fetchone()
        if migrated is None:
            legacy_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recommendation_state'"
            ).fetchone()
            if legacy_exists:
                columns = {
                    row[1]
                    for row in connection.execute(
                        "PRAGMA table_info(recommendation_state)"
                    ).fetchall()
                }
                required = {
                    "item_id",
                    "active",
                    "last_notified_at",
                    "last_notified_net_profit_per_unit",
                    "pending_reason",
                }
                if required.issubset(columns):
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO recommendation_state_v2 (
                            item_id, quantity, active, last_notified_at,
                            last_notified_net_profit_per_unit, pending_reason,
                            liquidity_status
                        )
                        SELECT item_id, ?, active, last_notified_at,
                               last_notified_net_profit_per_unit, pending_reason,
                               ?
                        FROM recommendation_state
                        """,
                        (DEFAULT_RECOMMENDATION_QUANTITY, LEGACY_LIQUIDITY_STATUS),
                    )
            connection.execute(
                """
                INSERT INTO notification_state_meta (key, value)
                VALUES ('legacy_state_v1_migrated', '1')
                """
            )
    return connection


def _profit_change_pct(current: float, baseline: float | None) -> float | None:
    if baseline is None or not math.isfinite(baseline) or baseline <= 0:
        return None
    return abs(current - baseline) / baseline * 100.0


def _liquidity_status(row: dict[str, Any], quantity: int) -> str:
    scenarios = row.get("quantity_scenarios")
    scenario = scenarios.get(str(quantity)) if isinstance(scenarios, dict) else None
    if not isinstance(scenario, dict) or "execution_feasibility" not in scenario:
        return LEGACY_LIQUIDITY_STATUS
    feasibility = scenario.get("execution_feasibility")
    if not isinstance(feasibility, dict):
        return "unknown"
    status = feasibility.get("liquidity_status")
    return status if status in LIQUIDITY_STATUSES else "unknown"


def _report_liquidity_states(
    report: dict[str, Any],
    quantity: int,
) -> dict[int, str]:
    candidates = report.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("Scan report is missing the candidates array.")
    states: dict[int, str] = {}
    for row in candidates:
        if not isinstance(row, dict):
            continue
        item_id = row.get("item_id")
        if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
            continue
        states[item_id] = _liquidity_status(row, quantity)
    return states


def _timestamp(value: float | None) -> float:
    if isinstance(value, bool):
        raise ValueError("now must be a finite Unix timestamp.")
    try:
        timestamp = time.time() if value is None else float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("now must be a finite Unix timestamp.") from exc
    if not math.isfinite(timestamp):
        raise ValueError("now must be a finite Unix timestamp.")
    return timestamp


def _load_previous_states(connection: sqlite3.Connection, quantity: int) -> dict[int, dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT item_id, active, last_notified_at,
               last_notified_net_profit_per_unit, pending_reason,
               liquidity_status
        FROM recommendation_state_v2
        WHERE quantity = ?
        """,
        (quantity,),
    ).fetchall()
    return {
        int(row[0]): {
            "active": bool(row[1]),
            "last_notified_at": row[2],
            "last_notified_net_profit_per_unit": row[3],
            "pending_reason": row[4],
            "liquidity_status": row[5],
        }
        for row in rows
    }


def _deactivate_quantity_states(
    connection: sqlite3.Connection, quantity: int
) -> None:
    connection.execute(
        """
        UPDATE recommendation_state_v2
        SET active = 0, pending_reason = NULL
        WHERE quantity = ?
        """,
        (quantity,),
    )


def _store_liquidity_states(
    connection: sqlite3.Connection,
    quantity: int,
    liquidity_states: dict[int, str],
) -> None:
    for item_id, status in liquidity_states.items():
        connection.execute(
            """
            INSERT INTO recommendation_state_v2 (
                item_id, quantity, active, liquidity_status
            ) VALUES (?, ?, 0, ?)
            ON CONFLICT(item_id, quantity) DO UPDATE SET
                active = 0,
                pending_reason = NULL,
                liquidity_status = excluded.liquidity_status
            """,
            (item_id, quantity, status),
        )


def _validated_candidate_values(row: dict[str, Any]) -> tuple[int, float]:
    try:
        item_id = row["item_id"]
        if isinstance(item_id, bool):
            raise ValueError("boolean item_id")
        item_id = int(item_id)
        net_profit = float(row["net_profit_per_unit"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(
            "Eligible recommendation has invalid item_id or net profit."
        ) from exc
    if item_id <= 0 or not math.isfinite(net_profit) or net_profit <= 0:
        raise ValueError(
            "Eligible recommendation must have positive item_id and finite net profit."
        )
    return item_id, net_profit


def _candidate_notification_reason(
    old: dict[str, Any] | None,
    net_profit: float,
    change_threshold_pct: float,
) -> str | None:
    if old is None or old["last_notified_at"] is None:
        return PENDING_NEW
    if old["pending_reason"] in {PENDING_NEW, PENDING_RETURN} and old["active"]:
        return old["pending_reason"]
    if not old["active"]:
        return PENDING_RETURN
    change_pct = _profit_change_pct(
        net_profit, old["last_notified_net_profit_per_unit"]
    )
    if change_pct is None:
        return PENDING_NEW
    if change_pct >= float(change_threshold_pct):
        return REASON_CHANGED
    return None


def _persist_candidate_state(
    connection: sqlite3.Connection,
    row: dict[str, Any],
    previous: dict[int, dict[str, Any]],
    liquidity_states: dict[int, str],
    *,
    quantity: int,
    timestamp: float,
    change_threshold_pct: float,
    cooldown_seconds: float,
) -> dict[str, Any] | None:
    item_id, net_profit = _validated_candidate_values(row)
    old = previous.get(item_id)
    reason = _candidate_notification_reason(old, net_profit, change_threshold_pct)
    last_notified_at = old["last_notified_at"] if old else None
    baseline = old["last_notified_net_profit_per_unit"] if old else None
    status = liquidity_states.get(item_id, LEGACY_LIQUIDITY_STATUS)
    cooldown_elapsed = last_notified_at is None or (
        timestamp - float(last_notified_at) >= float(cooldown_seconds)
    )
    selected = None
    pending_reason = None
    if reason is not None and cooldown_elapsed:
        selected = {
            **row,
            "notification_reason": reason,
            "_notification_quantity": quantity,
        }
        pending_reason = (
            reason if reason in {PENDING_NEW, PENDING_RETURN} else None
        )
    elif reason in {PENDING_NEW, PENDING_RETURN}:
        pending_reason = reason

    connection.execute(
        """
        INSERT INTO recommendation_state_v2 (
            item_id, quantity, active, last_notified_at,
            last_notified_net_profit_per_unit, pending_reason,
            liquidity_status
        ) VALUES (?, ?, 1, ?, ?, ?, ?)
        ON CONFLICT(item_id, quantity) DO UPDATE SET
            active = 1,
            pending_reason = excluded.pending_reason,
            liquidity_status = excluded.liquidity_status
        """,
        (
            item_id,
            quantity,
            last_notified_at,
            baseline,
            pending_reason,
            status,
        ),
    )
    return selected


def prepare_notification_candidates(
    db_path: str | Path = DEFAULT_NOTIFICATION_DB_PATH,
    report: dict[str, Any] | None = None,
    *,
    now: float | None = None,
    max_items: int = DEFAULT_MAX_ITEMS,
    quantity: int = DEFAULT_RECOMMENDATION_QUANTITY,
    change_threshold_pct: float = DEFAULT_CHANGE_THRESHOLD_PCT,
    cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
) -> list[dict[str, Any]]:
    """Return eligible recommendations and track rejected liquidity states.

    Liquidity-limited and incomplete books are persisted for transition tracking,
    but they never start a cooldown. Only mark_notifications_sent() advances
    the cooldown and profit baseline after a successful Discord POST.
    """
    if report is None or not isinstance(report, dict):
        raise ValueError("report must be a dictionary.")
    _validate_options(
        max_items=max_items,
        quantity=quantity,
        change_threshold_pct=change_threshold_pct,
        cooldown_seconds=cooldown_seconds,
    )
    timestamp = _timestamp(now)
    current = eligible_candidates(report, quantity=quantity)[:max_items]
    liquidity_states = _report_liquidity_states(report, quantity)
    connection = _connect(db_path)
    selected: list[dict[str, Any]] = []
    try:
        with connection:
            previous = _load_previous_states(connection, quantity)
            _deactivate_quantity_states(connection, quantity)
            _store_liquidity_states(connection, quantity, liquidity_states)
            for row in current:
                candidate = _persist_candidate_state(
                    connection,
                    row,
                    previous,
                    liquidity_states,
                    quantity=quantity,
                    timestamp=timestamp,
                    change_threshold_pct=change_threshold_pct,
                    cooldown_seconds=cooldown_seconds,
                )
                if candidate is not None:
                    selected.append(candidate)
    finally:
        connection.close()
    return selected


def mark_notifications_sent(
    db_path: str | Path,
    candidates: list[dict[str, Any]],
    *,
    now: float | None = None,
) -> None:
    """Advance cooldown and baselines only after Discord confirms a successful POST."""
    if not candidates:
        return
    timestamp = _timestamp(now)
    connection = _connect(db_path)
    try:
        with connection:
            for row in candidates:
                try:
                    item_id = row["item_id"]
                    if isinstance(item_id, bool):
                        raise ValueError("boolean item_id")
                    item_id = int(item_id)
                    net_profit = float(row["net_profit_per_unit"])
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise ValueError(
                        "Sent recommendation has invalid item_id or net profit."
                    ) from exc
                if item_id <= 0 or not math.isfinite(net_profit) or net_profit <= 0:
                    raise ValueError(
                        "Sent recommendation must have positive item_id and finite net profit."
                    )
                quantity = row.get("_notification_quantity")
                if (
                    isinstance(quantity, bool)
                    or not isinstance(quantity, int)
                    or quantity <= 0
                ):
                    quantity = DEFAULT_RECOMMENDATION_QUANTITY
                    scenarios = row.get("quantity_scenarios")
                    if isinstance(scenarios, dict):
                        for scenario in scenarios.values():
                            feasibility = (
                                scenario.get("execution_feasibility")
                                if isinstance(scenario, dict)
                                else None
                            )
                            requested = (
                                feasibility.get("requested_quantity")
                                if isinstance(feasibility, dict)
                                else None
                            )
                            if (
                                isinstance(requested, int)
                                and not isinstance(requested, bool)
                                and requested > 0
                            ):
                                quantity = requested
                                break
                status = _liquidity_status(row, quantity)
                connection.execute(
                    """
                    INSERT INTO recommendation_state_v2 (
                        item_id, quantity, active, last_notified_at,
                        last_notified_net_profit_per_unit, pending_reason,
                        liquidity_status
                    ) VALUES (?, ?, 1, ?, ?, NULL, ?)
                    ON CONFLICT(item_id, quantity) DO UPDATE SET
                        active = 1,
                        last_notified_at = excluded.last_notified_at,
                        last_notified_net_profit_per_unit =
                            excluded.last_notified_net_profit_per_unit,
                        pending_reason = NULL,
                        liquidity_status = excluded.liquidity_status
                    """,
                    (item_id, quantity, timestamp, net_profit, status),
                )
    finally:
        connection.close()
