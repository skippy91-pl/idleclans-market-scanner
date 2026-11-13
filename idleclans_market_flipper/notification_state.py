"""Persistent change detection and rate limiting for Market Flipper Discord alerts."""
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


def _validate_options(
    *,
    max_items: int,
    quantity: int,
    change_threshold_pct: float,
    cooldown_seconds: float,
) -> None:
    if isinstance(max_items, bool) or not isinstance(max_items, int) or not 1 <= max_items <= 10:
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
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS recommendation_state (
            item_id INTEGER PRIMARY KEY,
            active INTEGER NOT NULL DEFAULT 0,
            last_notified_at REAL,
            last_notified_net_profit_per_unit REAL,
            pending_reason TEXT
        )
        """
    )
    return connection


def _profit_change_pct(current: float, baseline: float | None) -> float | None:
    if baseline is None or not math.isfinite(baseline) or baseline <= 0:
        return None
    return abs(current - baseline) / baseline * 100.0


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
    """Return only new, returning, or materially changed eligible recommendations.

    The comparison baseline is the last successfully delivered notification, not
    the previous scan. Deferred new/return events survive the per-item cooldown.
    """
    if report is None or not isinstance(report, dict):
        raise ValueError("report must be a dictionary.")
    _validate_options(
        max_items=max_items,
        quantity=quantity,
        change_threshold_pct=change_threshold_pct,
        cooldown_seconds=cooldown_seconds,
    )
    timestamp = time.time() if now is None else float(now)
    if not math.isfinite(timestamp):
        raise ValueError("now must be a finite Unix timestamp.")

    current = eligible_candidates(report, quantity=quantity)[:max_items]
    connection = _connect(db_path)
    selected: list[dict[str, Any]] = []
    try:
        with connection:
            previous_rows = connection.execute(
                """
                SELECT item_id, active, last_notified_at,
                       last_notified_net_profit_per_unit, pending_reason
                FROM recommendation_state
                """
            ).fetchall()
            previous = {
                int(row[0]): {
                    "active": bool(row[1]),
                    "last_notified_at": row[2],
                    "last_notified_net_profit_per_unit": row[3],
                    "pending_reason": row[4],
                }
                for row in previous_rows
            }

            # A missing candidate is not announced; it only becomes inactive.
            connection.execute(
                "UPDATE recommendation_state SET active = 0, pending_reason = NULL"
            )

            for row in current:
                try:
                    item_id = int(row["item_id"])
                    net_profit = float(row["net_profit_per_unit"])
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("Eligible recommendation has invalid item_id or net profit.") from exc
                if not math.isfinite(net_profit) or net_profit <= 0:
                    raise ValueError("Eligible recommendation must have positive finite net profit.")

                old = previous.get(item_id)
                reason: str | None = None
                pending_reason: str | None = None
                last_notified_at = old["last_notified_at"] if old else None
                baseline = old["last_notified_net_profit_per_unit"] if old else None

                if old is None:
                    reason = PENDING_NEW
                elif not old["active"]:
                    reason = PENDING_RETURN
                elif old["pending_reason"] in {PENDING_NEW, PENDING_RETURN}:
                    # Keep a new/return event pending until it can actually be sent.
                    reason = old["pending_reason"]
                else:
                    change_pct = _profit_change_pct(net_profit, baseline)
                    if change_pct is None:
                        reason = PENDING_NEW
                    elif change_pct >= float(change_threshold_pct):
                        reason = REASON_CHANGED

                cooldown_elapsed = (
                    last_notified_at is None
                    or timestamp - float(last_notified_at) >= float(cooldown_seconds)
                )
                if reason is not None and cooldown_elapsed:
                    selected.append({**row, "notification_reason": reason})
                    # Keep the reason until the webhook confirms delivery.
                    pending_reason = reason if reason in {PENDING_NEW, PENDING_RETURN} else None
                elif reason in {PENDING_NEW, PENDING_RETURN}:
                    pending_reason = reason

                connection.execute(
                    """
                    INSERT INTO recommendation_state (
                        item_id, active, last_notified_at,
                        last_notified_net_profit_per_unit, pending_reason
                    ) VALUES (?, 1, ?, ?, ?)
                    ON CONFLICT(item_id) DO UPDATE SET
                        active = 1,
                        pending_reason = excluded.pending_reason
                    """,
                    (
                        item_id,
                        last_notified_at,
                        baseline,
                        pending_reason,
                    ),
                )
    finally:
        connection.close()

    return selected


def mark_notifications_sent(
    db_path: str | Path,
    candidates: list[dict[str, Any]],
    *,
    now: float | None = None,
) -> None:
    """Advance cooldown/baselines only after Discord reports a successful POST."""
    if not candidates:
        return
    timestamp = time.time() if now is None else float(now)
    if not math.isfinite(timestamp):
        raise ValueError("now must be a finite Unix timestamp.")

    connection = _connect(db_path)
    try:
        with connection:
            for row in candidates:
                try:
                    item_id = int(row["item_id"])
                    net_profit = float(row["net_profit_per_unit"])
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("Sent recommendation has invalid item_id or net profit.") from exc
                if not math.isfinite(net_profit) or net_profit <= 0:
                    raise ValueError("Sent recommendation must have positive finite net profit.")
                connection.execute(
                    """
                    INSERT INTO recommendation_state (
                        item_id, active, last_notified_at,
                        last_notified_net_profit_per_unit, pending_reason
                    ) VALUES (?, 1, ?, ?, NULL)
                    ON CONFLICT(item_id) DO UPDATE SET
                        last_notified_at = excluded.last_notified_at,
                        last_notified_net_profit_per_unit = excluded.last_notified_net_profit_per_unit,
                        pending_reason = NULL
                    """,
                    (item_id, timestamp, net_profit),
                )
    finally:
        connection.close()
