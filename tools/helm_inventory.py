"""Isolated player inventory ledger and Decimal based market advice."""

from __future__ import annotations

import contextlib
import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from tools.helm_dashboard_storage import connect_read_only

TAX_FALLBACK = Decimal("0.05")
TAX_TTL_SECONDS = 3600
TRADE_HISTORY_TTL_SECONDS = 21600
TRADE_HISTORY_RETENTION_DAYS = 7
TRADE_TREND_MIN_CHANGE_PCT = Decimal("5")
INVENTORY_REFRESH_RETRY_DELAYS_SECONDS = (60, 120, 300, 600, 900)
INVENTORY_REFRESH_ERROR_TYPES = {
    "RateLimited", "ServerError", "HttpError", "Timeout", "ConnectionError",
    "InvalidResponse", "DatabaseError", "ApiError", "RequestError", "UnknownError",
}


def decimal_value(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite decimal")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    return result


def normalize_tax(value: object) -> Decimal:
    tax = decimal_value(value, "sellTaxPercentage")
    if not Decimal("0") <= tax <= Decimal("100"):
        raise ValueError("sellTaxPercentage must be in range 0..100")
    return tax / Decimal("100")


def _connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), timeout=5.0)
    connection.row_factory = sqlite3.Row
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


def init_inventory(db_path: str | Path) -> None:
    """Apply only additive inventory migrations to helm.sqlite."""
    with _connection(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS player_inventory (
                item_id INTEGER PRIMARY KEY,
                item_name TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity >= 0),
                signal_state TEXT NOT NULL DEFAULT 'HOLD'
                    CHECK(signal_state IN ('HOLD','LIMIT_SELL','SELL_NOW','SELL_NOW_STRONG')),
                data_quality TEXT NOT NULL DEFAULT 'LOW_DATA'
                    CHECK(data_quality IN ('OK','LOW_CONFIDENCE','LOW_DATA')),
                alert_armed INTEGER NOT NULL DEFAULT 1 CHECK(alert_armed IN (0,1)),
                last_alert_at TEXT NULL,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS player_inventory_sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                quantity_sold INTEGER NOT NULL CHECK(quantity_sold > 0),
                net_total_gp TEXT NOT NULL,
                tax_rate_applied TEXT NOT NULL,
                sold_at TEXT NOT NULL,
                undone_at TEXT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_inventory_sales_item
                ON player_inventory_sales(item_id, sold_at);
            """
        )


def init_market_cache(db_path: str | Path) -> None:
    """Create inventory market settings, catalog and book cache tables."""
    with _connection(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS helm_market_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS helm_item_catalog (
                item_id INTEGER PRIMARY KEY,
                item_name TEXT NOT NULL,
                tradeable INTEGER NULL,
                discontinued INTEGER NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS helm_inventory_books (
                item_id INTEGER PRIMARY KEY,
                bids_json TEXT NOT NULL,
                asks_json TEXT NOT NULL,
                captured_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS helm_inventory_history_state (
                item_id INTEGER PRIMARY KEY,
                period TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('OK','PARTIAL','MISSING','ERROR')),
                fetched_at TEXT NOT NULL,
                row_count INTEGER NOT NULL DEFAULT 0,
                error_type TEXT NULL
            );
            CREATE TABLE IF NOT EXISTS helm_inventory_trade_buckets (
                item_id INTEGER NOT NULL,
                period TEXT NOT NULL,
                bucket_timestamp TEXT NOT NULL,
                average_price TEXT NOT NULL,
                trade_volume TEXT NOT NULL,
                lowest_sell_price TEXT NULL,
                highest_sell_price TEXT NULL,
                available_at TEXT NOT NULL,
                PRIMARY KEY(item_id, period, bucket_timestamp)
            );
            CREATE INDEX IF NOT EXISTS idx_inventory_trade_buckets_window
                ON helm_inventory_trade_buckets(item_id, period, bucket_timestamp);
            CREATE TABLE IF NOT EXISTS helm_inventory_refresh_state (
                item_id INTEGER NOT NULL,
                resource TEXT NOT NULL CHECK(resource IN ('book','history')),
                status TEXT NOT NULL CHECK(status IN ('OK','RETRY_WAIT','IN_PROGRESS')),
                consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK(consecutive_failures >= 0),
                last_attempt_at TEXT NOT NULL,
                next_retry_at TEXT NULL,
                error_type TEXT NULL,
                PRIMARY KEY(item_id, resource)
            );
            """
        )
        schema = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='helm_inventory_refresh_state'"
        ).fetchone()
        if schema is not None and "'IN_PROGRESS'" not in str(schema[0]):
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "ALTER TABLE helm_inventory_refresh_state "
                "RENAME TO helm_inventory_refresh_state_legacy"
            )
            connection.execute(
                "CREATE TABLE helm_inventory_refresh_state ("
                "item_id INTEGER NOT NULL,"
                "resource TEXT NOT NULL CHECK(resource IN ('book','history')),"
                "status TEXT NOT NULL CHECK(status IN ('OK','RETRY_WAIT','IN_PROGRESS')),"
                "consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK(consecutive_failures >= 0),"
                "last_attempt_at TEXT NOT NULL,"
                "next_retry_at TEXT NULL,"
                "error_type TEXT NULL,"
                "PRIMARY KEY(item_id, resource)"
                ")"
            )
            connection.execute(
                "INSERT INTO helm_inventory_refresh_state("
                "item_id,resource,status,consecutive_failures,last_attempt_at,next_retry_at,error_type"
                ") SELECT item_id,resource,status,consecutive_failures,last_attempt_at,"
                "next_retry_at,error_type FROM helm_inventory_refresh_state_legacy"
            )
            connection.execute("DROP TABLE helm_inventory_refresh_state_legacy")


def load_inventory_refresh_states(
    db_path: str | Path,
) -> dict[tuple[int, str], dict[str, Any]]:
    """Read per-item retry metadata without modifying the shared market cache."""
    with contextlib.closing(connect_read_only(db_path)) as connection:
        rows = connection.execute(
            "SELECT item_id,resource,status,consecutive_failures,last_attempt_at,"
            "next_retry_at,error_type FROM helm_inventory_refresh_state"
        ).fetchall()
    return {
        (int(row[0]), str(row[1])): {
            "status": str(row[2]),
            "consecutive_failures": int(row[3]),
            "last_attempt_at": str(row[4]),
            "next_retry_at": row[5],
            "error_type": row[6],
        }
        for row in rows
    }


def mark_inventory_refresh_in_progress(
    db_path: str | Path,
    item_id: int,
    resource: str,
    *,
    attempted_at: datetime,
) -> dict[str, Any]:
    """Publish an in-progress resource refresh while preserving its retry count."""
    if resource not in {"book", "history"}:
        raise ValueError("invalid inventory refresh resource")
    if attempted_at.tzinfo is None:
        raise ValueError("refresh attempt timestamp must be timezone-aware")
    attempted = attempted_at.astimezone(UTC)
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT consecutive_failures FROM helm_inventory_refresh_state "
            "WHERE item_id=? AND resource=?",
            (item_id, resource),
        ).fetchone()
        failures = int(previous[0]) if previous is not None else 0
        connection.execute(
            "INSERT INTO helm_inventory_refresh_state("
            "item_id,resource,status,consecutive_failures,last_attempt_at,next_retry_at,error_type"
            ") VALUES(?,?,'IN_PROGRESS',?,?,NULL,NULL) "
            "ON CONFLICT(item_id,resource) DO UPDATE SET "
            "status='IN_PROGRESS',last_attempt_at=excluded.last_attempt_at,"
            "next_retry_at=NULL,error_type=NULL",
            (item_id, resource, failures, attempted.isoformat()),
        )
    return {
        "status": "IN_PROGRESS",
        "consecutive_failures": failures,
        "last_attempt_at": attempted.isoformat(),
        "next_retry_at": None,
        "error_type": None,
    }


def save_inventory_refresh_state(
    db_path: str | Path,
    item_id: int,
    resource: str,
    *,
    attempted_at: datetime,
    success: bool,
    error_type: str | None = None,
    retry_after_seconds: float | None = None,
) -> dict[str, Any]:
    """Persist a bounded retry schedule for one item and one market resource."""
    if resource not in {"book", "history"}:
        raise ValueError("invalid inventory refresh resource")
    if attempted_at.tzinfo is None:
        raise ValueError("refresh attempt timestamp must be timezone-aware")
    attempted = attempted_at.astimezone(UTC)
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT consecutive_failures FROM helm_inventory_refresh_state "
            "WHERE item_id=? AND resource=?",
            (item_id, resource),
        ).fetchone()
        if success:
            failures = 0
            status = "OK"
            next_retry_at = None
            normalized_error = None
        else:
            failures = min(
                int(previous[0] if previous is not None else 0) + 1,
                len(INVENTORY_REFRESH_RETRY_DELAYS_SECONDS),
            )
            delay = float(INVENTORY_REFRESH_RETRY_DELAYS_SECONDS[failures - 1])
            if retry_after_seconds is not None:
                try:
                    retry_after = float(retry_after_seconds)
                except (TypeError, ValueError, OverflowError):
                    retry_after = -1.0
                if math.isfinite(retry_after) and retry_after >= 0:
                    delay = max(delay, min(retry_after, 900.0))
            status = "RETRY_WAIT"
            next_retry_at = (attempted + timedelta(seconds=delay)).isoformat()
            normalized_error = (
                error_type if error_type in INVENTORY_REFRESH_ERROR_TYPES else "UnknownError"
            )
        connection.execute(
            "INSERT INTO helm_inventory_refresh_state("
            "item_id,resource,status,consecutive_failures,last_attempt_at,next_retry_at,error_type"
            ") VALUES(?,?,?,?,?,?,?) ON CONFLICT(item_id,resource) DO UPDATE SET "
            "status=excluded.status,consecutive_failures=excluded.consecutive_failures,"
            "last_attempt_at=excluded.last_attempt_at,next_retry_at=excluded.next_retry_at,"
            "error_type=excluded.error_type",
            (
                item_id, resource, status, failures, attempted.isoformat(),
                next_retry_at, normalized_error,
            ),
        )
    return {
        "status": status,
        "consecutive_failures": failures,
        "last_attempt_at": attempted.isoformat(),
        "next_retry_at": next_retry_at,
        "error_type": normalized_error,
    }


def parse_trade_history(
    payload: object,
    item_id: int,
    *,
    period: str = "1d",
    available_at: datetime | None = None,
) -> dict[str, Any]:
    """Validate API history buckets without treating them as individual trades."""
    if period not in {"1d", "7d", "30d", "1y"}:
        raise ValueError("unsupported trade history period")
    if not isinstance(payload, list):
        raise ValueError("trade history response must be a list")
    received = (available_at or datetime.now(UTC)).astimezone(UTC).isoformat()
    buckets: dict[str, dict[str, str | None]] = {}
    invalid = 0
    for row in payload:
        if not isinstance(row, dict):
            invalid += 1
            continue
        try:
            row_id = int(row["itemId"])
            if row_id != item_id:
                invalid += 1
                continue
            timestamp = datetime.fromisoformat(
                str(row["timestamp"]).replace("Z", "+00:00")
            )
            if timestamp.tzinfo is None:
                invalid += 1
                continue
            stamp = timestamp.astimezone(UTC).isoformat()
            average = decimal_value(row["averagePrice"], "averagePrice")
            volume = decimal_value(row["tradeVolume"], "tradeVolume")
            if average <= 0 or volume < 0:
                invalid += 1
                continue
            low = row.get("lowesSellPrice")
            high = row.get("highestSellPrice")
            low_value = decimal_value(low, "lowesSellPrice") if low is not None else None
            high_value = decimal_value(high, "highestSellPrice") if high is not None else None
            if (low_value is not None and low_value < 0) or (high_value is not None and high_value < 0):
                invalid += 1
                continue
            buckets[stamp] = {
                "timestamp": stamp,
                "average_price": str(average),
                "trade_volume": str(volume),
                "lowest_sell_price": str(low_value) if low_value is not None else None,
                "highest_sell_price": str(high_value) if high_value is not None else None,
                "available_at": received,
            }
        except (KeyError, TypeError, ValueError):
            invalid += 1
    rows = [buckets[key] for key in sorted(buckets)]
    status = (
        "ERROR" if invalid and not rows
        else "MISSING" if not rows
        else "PARTIAL" if invalid
        else "OK"
    )
    return {"item_id": item_id, "period": period, "status": status,
            "fetched_at": received, "row_count": len(rows), "buckets": rows,
            "invalid_row_count": invalid,
            "error_type": "InvalidResponse" if status in {"PARTIAL", "ERROR"} else None}


def save_trade_history(db_path: str | Path, result: dict[str, Any]) -> None:
    """Merge refreshed buckets into the rolling cache; retain rows on bad reads."""
    item_id = int(result["item_id"])
    period = str(result["period"])
    fetched_at = str(result["fetched_at"])
    status = str(result["status"])
    if status not in {"OK", "PARTIAL", "MISSING", "ERROR"}:
        raise ValueError("invalid history state")
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        if status == "OK":
            connection.executemany(
                "INSERT INTO helm_inventory_trade_buckets(item_id,period,bucket_timestamp,"
                "average_price,trade_volume,lowest_sell_price,highest_sell_price,available_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(item_id,period,bucket_timestamp) DO UPDATE SET "
                "average_price=excluded.average_price,trade_volume=excluded.trade_volume,"
                "lowest_sell_price=excluded.lowest_sell_price,highest_sell_price=excluded.highest_sell_price,"
                "available_at=excluded.available_at",
                [(item_id, period, row["timestamp"], row["average_price"], row["trade_volume"],
                  row["lowest_sell_price"], row["highest_sell_price"], row["available_at"])
                 for row in result["buckets"]],
            )
            cutoff = (
                datetime.fromisoformat(fetched_at.replace("Z", "+00:00")).astimezone(UTC)
                - timedelta(days=TRADE_HISTORY_RETENTION_DAYS)
            ).isoformat()
            connection.execute(
                "DELETE FROM helm_inventory_trade_buckets WHERE item_id=? AND period=? "
                "AND bucket_timestamp<?",
                (item_id, period, cutoff),
            )
        connection.execute(
            "INSERT INTO helm_inventory_history_state(item_id,period,status,fetched_at,row_count,error_type) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET period=excluded.period,"
            "status=excluded.status,fetched_at=CASE WHEN excluded.status IN ('ERROR','PARTIAL') THEN "
            "COALESCE(NULLIF(helm_inventory_history_state.fetched_at,''),'') "
            "ELSE excluded.fetched_at END,row_count=CASE WHEN excluded.status IN ('ERROR','PARTIAL') THEN "
            "helm_inventory_history_state.row_count ELSE excluded.row_count END,"
            "error_type=excluded.error_type",
            (item_id, period, status,
             "" if status in {"ERROR", "PARTIAL"} else fetched_at,
             0 if status in {"ERROR", "PARTIAL"} else int(result.get("row_count", 0)),
             result.get("error_type")),
        )


def load_trade_history(db_path: str | Path, item_id: int) -> dict[str, Any]:
    """Read a cached 1d series and preserve missing/stale/partial as distinct states."""
    try:
        with contextlib.closing(connect_read_only(db_path)) as connection:
            state = connection.execute(
                "SELECT period,status,fetched_at,row_count,error_type "
                "FROM helm_inventory_history_state WHERE item_id=?", (item_id,)
            ).fetchone()
            if state is None:
                return {"status": "MISSING", "buckets": [], "fetched_at": None}
            rows = connection.execute(
                "SELECT bucket_timestamp,average_price,trade_volume,lowest_sell_price,"
                "highest_sell_price,available_at FROM helm_inventory_trade_buckets "
                "WHERE item_id=? AND period=? ORDER BY bucket_timestamp",
                (item_id, state["period"]),
            ).fetchall()
    except (OSError, sqlite3.Error):
        return {"status": "ERROR", "buckets": [], "fetched_at": None}
    return {"status": str(state["status"]), "period": str(state["period"]),
            "fetched_at": str(state["fetched_at"]), "row_count": int(state["row_count"]),
            "error_type": state["error_type"], "buckets": [
                {"timestamp": str(row["bucket_timestamp"]),
                 "average_price": str(row["average_price"]),
                 "trade_volume": str(row["trade_volume"]),
                 "lowest_sell_price": row["lowest_sell_price"],
                 "highest_sell_price": row["highest_sell_price"],
                 "available_at": str(row["available_at"])} for row in rows]}


def history_reference(history: dict[str, Any], tax: Decimal, *, now: datetime | None = None) -> dict[str, Any]:
    """Compare recent and prior bucket means; never infer trade-level percentiles."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    status = str(history.get("status", "MISSING"))
    fetched = history.get("fetched_at")
    age_seconds = None
    if fetched:
        try:
            fetched_dt = datetime.fromisoformat(str(fetched).replace("Z", "+00:00"))
            if fetched_dt.tzinfo is None:
                raise ValueError("history timestamp lacks timezone")
            age_seconds = max(0, int((current - fetched_dt.astimezone(UTC)).total_seconds()))
            if (current - fetched_dt.astimezone(UTC)).total_seconds() < -5:
                status = "ERROR"
            elif age_seconds >= TRADE_HISTORY_TTL_SECONDS and status == "OK":
                status = "STALE"
        except (TypeError, ValueError):
            status = "ERROR"
    raw_buckets = history.get("buckets", [])
    buckets: list[dict[str, Any]] = []
    for row in raw_buckets if isinstance(raw_buckets, list) else []:
        try:
            stamp = datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
            available = datetime.fromisoformat(str(row["available_at"]).replace("Z", "+00:00"))
            if stamp.tzinfo is None or available.tzinfo is None:
                continue
            if stamp.astimezone(UTC) <= current and available.astimezone(UTC) <= current:
                buckets.append(row)
        except (KeyError, TypeError, ValueError):
            continue
    one_day_ago = current - timedelta(days=1)
    seven_days_ago = current - timedelta(days=TRADE_HISTORY_RETENTION_DAYS)
    recent_weighted = Decimal("0")
    recent_volume = Decimal("0")
    prior_weighted = Decimal("0")
    prior_volume = Decimal("0")
    lowest_ask: Decimal | None = None
    recent_count = 0
    prior_count = 0
    for row in buckets:
        try:
            stamp = datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00")).astimezone(UTC)
            price = decimal_value(row.get("average_price"), "average_price")
            units = decimal_value(row.get("trade_volume"), "trade_volume")
            if price <= 0 or units < 0:
                continue
            if stamp >= one_day_ago:
                recent_weighted += price * units
                recent_volume += units
                recent_count += 1
            elif stamp >= seven_days_ago:
                prior_weighted += price * units
                prior_volume += units
                prior_count += 1
            ask = row.get("lowest_sell_price")
            ask_value = decimal_value(ask, "lowest_sell_price") if ask is not None else None
            if ask_value is not None and ask_value > 0:
                lowest_ask = ask_value if lowest_ask is None else min(lowest_ask, ask_value)
        except (TypeError, ValueError):
            continue
    recent_gross = recent_weighted / recent_volume if recent_volume > 0 else None
    prior_gross = prior_weighted / prior_volume if prior_volume > 0 else None
    trend_change = (
        (recent_gross / prior_gross - Decimal("1")) * Decimal("100")
        if recent_gross is not None and prior_gross is not None and prior_gross > 0
        else None
    )
    coverage_days = 0.0
    valid_times = []
    for row in buckets:
        try:
            valid_times.append(
                datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00")).astimezone(UTC)
            )
        except (KeyError, TypeError, ValueError):
            continue
    if len(valid_times) > 1:
        coverage_days = max(0.0, (max(valid_times) - min(valid_times)).total_seconds() / 86400)
    if status != "OK":
        trend_status = status
    elif recent_volume <= 0:
        trend_status = "NO_VOLUME"
    elif prior_gross is None or coverage_days < 2:
        trend_status = "WARMING_UP"
    elif trend_change is not None and trend_change >= TRADE_TREND_MIN_CHANGE_PCT:
        trend_status = "UP"
    elif trend_change is not None and trend_change <= -TRADE_TREND_MIN_CHANGE_PCT:
        trend_status = "DOWN"
    else:
        trend_status = "FLAT"
    return {"data_status": status, "fetched_at": fetched, "age_seconds": age_seconds,
            "sample_count": recent_count,
            "prior_sample_count": prior_count,
            "coverage_days": Decimal(str(round(coverage_days, 3))),
            "trend_status": trend_status,
            "trend_change_pct": trend_change if status == "OK" else None,
            "recent_bucket_mean_gross_gp": recent_gross if status == "OK" else None,
            "prior_bucket_mean_gross_gp": prior_gross if status == "OK" else None,
            "trade_volume": recent_volume if status == "OK" else None,
            "volume_unit": "items" if status == "OK" else None,
            "historical_bucket_mean_gross_gp": recent_gross if status == "OK" else None,
            "historical_bucket_mean_net_gp": recent_gross * (Decimal("1") - tax) if status == "OK" and recent_gross is not None else None,
            "observed_competitive_ask_gp": lowest_ask}


def liquidation_advice(
    *, quantity: int, bids: list[dict[str, Any]], tax: Decimal,
    asks: list[dict[str, Any]] | None = None,
    history: dict[str, Any], profile: str = "BALANCED", book_status: str = "fresh",
    tradeable: bool = True, tax_status: str = "OK", now: datetime | None = None,
) -> dict[str, Any]:
    """Produce separate liquidation, history-reference, coverage, and action statuses."""
    profile = profile.upper()
    if profile not in {"FAST CASH", "BALANCED", "PATIENT"}:
        raise ValueError("profile must be FAST CASH, BALANCED or PATIENT")
    reference = history_reference(history, tax, now=now)
    sweep = sweep_bids(bids, quantity, tax)
    current_competitive_ask: Decimal | None = None
    for level in asks or []:
        try:
            price = decimal_value(level.get("price"), "ask price")
            if price > 0 and (current_competitive_ask is None or price < current_competitive_ask):
                current_competitive_ask = price
        except ValueError:
            continue
    book_valid = book_status == "fresh"
    covered = sweep["q_sellable"] if book_valid else 0
    gross = Decimal("0")
    remaining = covered
    bid_rows: list[tuple[Decimal, int]] = []
    for level in bids if book_valid else []:
        try:
            price = decimal_value(level.get("price"), "bid price")
            units = decimal_value(level.get("quantity"), "bid quantity")
            if price >= 0 and units >= 0 and units == units.to_integral_value():
                bid_rows.append((price, int(units)))
        except ValueError:
            continue
    for bid_price, bid_units in sorted(bid_rows, key=lambda pair: pair[0], reverse=True):
        take = min(remaining, bid_units)
        gross += take * bid_price
        remaining -= take
        if remaining <= 0:
            break
    quick_net = gross * (Decimal("1") - tax) if book_valid and tax_status == "OK" else None
    patient_reference = reference["historical_bucket_mean_net_gp"]
    patient_net: Decimal | None
    if quantity == 0:
        patient_net = Decimal("0")
    elif patient_reference is not None:
        patient_net = patient_reference * quantity
    else:
        patient_net = None
    if not tradeable or not book_valid:
        liquidity = "UNKNOWN"
    elif covered >= quantity:
        liquidity = "LIQUID"
    elif covered > 0:
        liquidity = "PARTIAL"
    else:
        liquidity = "ILLIQUID"
    profile_rules = {
        "FAST CASH": (Decimal("0.40"), Decimal("0.15"), Decimal("0.90")),
        "BALANCED": (Decimal("0.75"), Decimal("0.08"), Decimal("0.95")),
        "PATIENT": (Decimal("0.95"), Decimal("0.03"), Decimal("1.00")),
    }
    min_sell_coverage, sell_discount, list_discount = profile_rules[profile]
    coverage_ratio = Decimal(covered) / Decimal(quantity) if quantity > 0 else Decimal("0")
    bid_unit_net = quick_net / Decimal(covered) if quick_net is not None and covered > 0 else None
    recent_net = reference["historical_bucket_mean_net_gp"]
    recent_gross = reference["historical_bucket_mean_gross_gp"]
    history_ready = (
        reference["data_status"] == "OK"
        and recent_net is not None
        and recent_gross is not None
        and reference["trade_volume"] is not None
        and reference["trade_volume"] > 0
    )
    sell_now_supported = (
        history_ready
        and bid_unit_net is not None
        and coverage_ratio >= min_sell_coverage
        and bid_unit_net >= recent_net * (Decimal("1") - sell_discount)
    )
    list_supported = (
        history_ready
        and current_competitive_ask is not None
        and current_competitive_ask >= recent_gross * (Decimal("1") - list_discount)
    )
    reason_codes: list[str] = []
    if not tradeable or not book_valid or tax_status != "OK":
        recommended_action = "INSUFFICIENT_DATA"
        reason_codes.append("FRESH_TRADEABLE_BOOK_AND_TAX_REQUIRED")
    elif sell_now_supported:
        recommended_action = "SELL_NOW"
        reason_codes.append("BID_COVERAGE_AND_NET_PRICE_ACCEPTABLE")
    elif reference["trend_status"] == "UP" and history_ready:
        recommended_action = "HOLD"
        reason_codes.append("RECENT_BUCKET_MEAN_RISING_VS_PRIOR_WINDOW")
    elif list_supported and reference["trend_status"] != "DOWN":
        recommended_action = "LIST_AND_WAIT"
        reason_codes.append("ASK_COMPETES_NEAR_RECENT_BUCKET_MEAN")
    elif reference["trend_status"] == "DOWN" and covered > 0:
        recommended_action = "SELL_NOW"
        reason_codes.append("FALLING_BUCKET_TREND_AND_VISIBLE_BID")
    elif list_supported:
        recommended_action = "LIST_AND_WAIT"
        reason_codes.append("ASK_COMPETES_NEAR_RECENT_BUCKET_MEAN")
    else:
        recommended_action = "INSUFFICIENT_DATA"
        reason_codes.append("NO_ACTION_HAS_ENOUGH_MARKET_EVIDENCE")
    if reference["trend_status"] == "WARMING_UP":
        reason_codes.append("TREND_CACHE_WARMING_UP")
    elif reference["trend_status"] == "NO_VOLUME":
        reason_codes.append("NO_RECENT_TRADE_VOLUME")
    elif reference["trend_status"] in {"MISSING", "PARTIAL", "ERROR", "STALE"}:
        reason_codes.append("HISTORY_NOT_CURRENT_AND_COMPLETE")
    legacy_recommendation = {
        "SELL_NOW": "SELL_NOW" if covered >= quantity else "REDUCE",
        "LIST_AND_WAIT": "LIST",
        "HOLD": "HOLD",
        "INSUFFICIENT_DATA": "NO_DATA",
    }[recommended_action]
    decision_quality = (
        "HIGH" if history_ready and reference["trend_status"] in {"UP", "DOWN", "FLAT"}
        else "MEDIUM" if history_ready
        else "LOW"
    )
    data_status = reference["data_status"]
    if tax_status == "MISSING":
        data_status = "MISSING"
    elif tax_status == "STALE" and data_status == "OK":
        data_status = "STALE"
    if not book_valid and book_status in {"stale", "invalid"} and data_status == "OK":
        data_status = "STALE"
    elif not tradeable and data_status == "OK":
        data_status = "PARTIAL"
    volume = reference["trade_volume"]
    stock_vs_daily_volume = Decimal(quantity) / volume if volume is not None and volume > 0 else None
    return {"profile": profile, "data_status": data_status,
            "history_status": reference["data_status"], "liquidity_status": liquidity,
            "recommendation": legacy_recommendation,
            "recommended_action": recommended_action,
            "recommended_quantity": covered if recommended_action == "SELL_NOW" else quantity
            if recommended_action in {"LIST_AND_WAIT", "HOLD"} else None,
            "decision_quality": decision_quality,
            "reason_codes": reason_codes,
            "trend_status": reference["trend_status"],
            "trend_change_pct": reference["trend_change_pct"],
            "history_coverage_days": reference["coverage_days"],
            "recent_bucket_mean_gross_gp": reference["recent_bucket_mean_gross_gp"],
            "prior_bucket_mean_gross_gp": reference["prior_bucket_mean_gross_gp"],
            "bid_unit_net_gp": bid_unit_net,
            "listing_quote_gross_gp": current_competitive_ask,
            "listing_quote_net_gp": current_competitive_ask * Decimal(quantity) * (Decimal("1") - tax)
            if current_competitive_ask is not None and tax_status == "OK" else None,
            "coverage_ratio": coverage_ratio,
            "quantity": quantity,
            "covered_quantity": covered if book_valid else None,
            "uncovered_quantity": max(0, quantity - covered) if book_valid else None,
            "quick_liquidation_covered_net_gp": quick_net,
            "historical_bucket_mean_gross_gp": reference["historical_bucket_mean_gross_gp"],
            "estimated_patient_net_gp": patient_net if tax_status == "OK" and reference["data_status"] == "OK" else None,
            "historical_bucket_mean_net_gp": reference["historical_bucket_mean_net_gp"] if tax_status == "OK" else None,
            "observed_competitive_ask_gp": current_competitive_ask,
            "trade_volume_1d": volume, "stock_to_daily_volume": stock_vs_daily_volume,
            "tax_rate": tax, "history_sample_count": reference["sample_count"],
            "history_fetched_at": reference["fetched_at"],
            "book_status": book_status, "limitations": [
                "Visible BID coverage is a point-in-time liquidation estimate, not a fill guarantee.",
                "Historical values are volume-weighted bucket averages, not individual trade prices or percentiles.",
                "Stock-to-volume is a relative scale only; it is not an ETA.",
            ]}


def recipe_catalog(recipe_path: str | Path) -> list[dict[str, Any]]:
    """Build a conservative selectable catalogue from canonical crafting recipes."""
    from idleclans_market_flipper.crafting_recipes import load_recipes

    names: dict[int, str] = {}
    for recipe in load_recipes(Path(recipe_path)):
        if recipe.output_item_id is not None:
            names.setdefault(recipe.output_item_id, recipe.output_name)
        for ingredient in recipe.inputs:
            if ingredient.item_id is not None:
                names.setdefault(ingredient.item_id, ingredient.name)
    return [{"item_id": item_id, "item_name": name, "tradeable": None,
             "discontinued": None, "catalog_known": False}
            for item_id, name in sorted(names.items(), key=lambda pair: pair[1].casefold())]


def seed_recipe_catalog(db_path: str | Path, recipe_path: str | Path) -> int:
    """Insert missing recipe items atomically without overwriting API metadata."""
    rows = recipe_catalog(recipe_path)
    timestamp = datetime.now(UTC).isoformat()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.executemany(
            "INSERT OR IGNORE INTO helm_item_catalog(item_id,item_name,tradeable,discontinued,updated_at) VALUES(?,?,NULL,NULL,?)",
            [(row["item_id"], row["item_name"], timestamp) for row in rows],
        )
    return len(rows)


def replace_item_catalog(db_path: str | Path, metadata: object) -> int:
    """Validate and atomically replace catalogue rows from Items/metadata."""
    if not isinstance(metadata, list):
        raise ValueError("Invalid item metadata response")
    rows: dict[int, tuple[str, int | None, int | None]] = {}
    for item in metadata:
        if not isinstance(item, dict) or isinstance(item.get("id"), bool):
            continue
        try:
            item_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if item_id < 0:
            continue
        rows[item_id] = (str(item.get("name") or f"Item #{item_id}"),
                         int(item["tradeable"]) if isinstance(item.get("tradeable"), bool) else None,
                         int(item["discontinued"]) if isinstance(item.get("discontinued"), bool) else None)
    if not rows:
        return 0
    timestamp = datetime.now(UTC).isoformat()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.executemany(
            "INSERT INTO helm_item_catalog(item_id,item_name,tradeable,discontinued,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(item_id) DO UPDATE SET item_name=excluded.item_name,tradeable=excluded.tradeable,discontinued=excluded.discontinued,updated_at=excluded.updated_at",
            [(item_id, name, tradeable, discontinued, timestamp)
             for item_id, (name, tradeable, discontinued) in rows.items()],
        )
    return len(rows)


def cached_tax(db_path: str | Path, *, now: datetime | None = None) -> dict[str, Any]:
    """Return the freshest valid tax, retaining stale last-known-good data safely."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    try:
        with _connection(db_path) as connection:
            row = connection.execute(
                "SELECT setting_value,fetched_at FROM helm_market_settings "
                "WHERE setting_key='sell_tax_rate'"
            ).fetchone()
    except (sqlite3.Error, OSError):
        return {"rate": TAX_FALLBACK, "source": "fallback",
                "fallback_reason": "cache_unavailable", "fetched_at": None}

    if row is None:
        return {"rate": TAX_FALLBACK, "source": "fallback",
                "fallback_reason": "cache_missing", "fetched_at": None}
    try:
        fetched = datetime.fromisoformat(str(row["fetched_at"]).replace("Z", "+00:00"))
        if fetched.tzinfo is None:
            raise ValueError("cached timestamp has no timezone")
        tax = decimal_value(row["setting_value"], "cached tax")
        if not Decimal("0") <= tax <= Decimal("1"):
            raise ValueError("cached tax is outside 0..1")
        age = (current - fetched.astimezone(UTC)).total_seconds()
        if age < 0:
            raise ValueError("cached timestamp is in the future")
    except (TypeError, ValueError):
        return {"rate": TAX_FALLBACK, "source": "fallback",
                "fallback_reason": "cache_invalid", "fetched_at": None}

    if age < TAX_TTL_SECONDS:
        return {"rate": tax, "source": "api_cache",
                "fallback_reason": None, "fetched_at": str(row["fetched_at"])}
    return {"rate": tax, "source": "stale_cache",
            "fallback_reason": "cache_expired", "fetched_at": str(row["fetched_at"])}


def save_tax(db_path: str | Path, percentage: object, *, now: datetime | None = None) -> Decimal:
    tax = normalize_tax(percentage)
    timestamp = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    with _connection(db_path) as connection:
        connection.execute(
            "INSERT INTO helm_market_settings(setting_key,setting_value,fetched_at) "
            "VALUES('sell_tax_rate',?,?) ON CONFLICT(setting_key) DO UPDATE SET "
            "setting_value=excluded.setting_value,fetched_at=excluded.fetched_at",
            (str(tax), timestamp),
        )
    return tax


def percentiles(db_path: str | Path, item_id: int, *, now: datetime | None = None) -> dict[str, Any]:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    try:
        connection = connect_read_only(db_path)
        try:
            rows = connection.execute(
                "SELECT timestamp,lowest_sell FROM price_history WHERE item_id=? "
                "AND timestamp>=? AND lowest_sell IS NOT NULL ORDER BY timestamp",
                (item_id, (current - timedelta(days=14)).isoformat()),
            ).fetchall()
        finally:
            connection.close()
    except (OSError, sqlite3.Error) as exc:
        result: dict[str, Any] = {
            "history_status": "unavailable",
            "samples": None,
            "window_days": None,
            "data_quality": "HISTORY_UNAVAILABLE",
            "p25": None,
            "p50": None,
            "p60": None,
            "p75": None,
            "p85": None,
            "history_error_type": type(exc).__name__,
        }
        if isinstance(exc, sqlite3.Error):
            result["sqlite_errorcode"] = getattr(exc, "sqlite_errorcode", None)
            result["sqlite_errorname"] = getattr(exc, "sqlite_errorname", None)
        return result
    parsed: list[tuple[datetime, Decimal]] = []
    for row in rows:
        try:
            stamp = datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
            value = decimal_value(row["lowest_sell"], "lowest_sell")
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            if value >= 0:
                parsed.append((stamp.astimezone(UTC), value))
        except (ValueError, TypeError):
            continue
    seven = [value for stamp, value in parsed if stamp >= current - timedelta(days=7)]
    values = seven if len(seven) >= 10 else [value for _, value in parsed]
    window = 7 if values is seven else 14
    values.sort()
    count = len(values)
    quality = "OK" if count >= 30 else "LOW_CONFIDENCE" if count >= 10 else "LOW_DATA"

    def percentile(percent: int) -> Decimal | None:
        if not values:
            return None
        # Nearest-rank percentile, deterministic and free of float arithmetic.
        index = max(0, (count * percent + 99) // 100 - 1)
        return values[index]

    return {"history_status": "ok", "samples": count, "window_days": window,
            "data_quality": quality, "p25": percentile(25), "p50": percentile(50),
            "p60": percentile(60), "p75": percentile(75), "p85": percentile(85)}


def sweep_bids(levels: list[dict[str, Any]], quantity: int, tax: Decimal) -> dict[str, Any]:
    remaining = Decimal(quantity)
    filled = Decimal("0")
    gross = Decimal("0")
    total_qty = 0
    normalized: list[tuple[Decimal, int]] = []
    for level in levels:
        price = decimal_value(level.get("price"), "bid price")
        raw_qty = decimal_value(level.get("quantity"), "bid quantity")
        if price < 0 or raw_qty < 0 or raw_qty != raw_qty.to_integral_value():
            continue
        qty = int(raw_qty)
        normalized.append((price, qty))
        total_qty += qty
    for price, available in sorted(normalized, key=lambda pair: pair[0], reverse=True):
        take = min(remaining, Decimal(available))
        filled += take
        gross += take * price
        remaining -= take
        if remaining <= 0:
            break
    net = gross * (Decimal("1") - tax)
    return {"q_sellable": int(filled), "total_bid_qty": total_qty,
            "net_proceeds": net, "net_average": net / filled if filled else None}


def decide(*, quantity: int, levels: list[dict[str, Any]], stats: dict[str, Any],
           tax: Decimal, previous_state: str = "HOLD", alert_armed: bool = True,
           tradeable: bool = True) -> dict[str, Any]:
    sweep = sweep_bids(levels, quantity, tax)
    q_max = sweep["total_bid_qty"]
    quality = stats["data_quality"]
    p: dict[str, Decimal | None] = {}
    for key in ("p50", "p60", "p75", "p85"):
        value = stats.get(key)
        p[key] = value * (Decimal("1") - tax) if isinstance(value, Decimal) else None
    price = sweep["net_average"]
    if not tradeable or quality == "HISTORY_UNAVAILABLE":
        state = "HOLD"
    elif quality != "OK":
        state = previous_state
    elif previous_state in {"SELL_NOW", "SELL_NOW_STRONG"}:
        if p["p60"] is not None and price is not None and price >= p["p60"]:
            state = "SELL_NOW_STRONG" if quality == "OK" and p["p85"] is not None and price >= p["p85"] else "SELL_NOW"
        else:
            state = "HOLD"
    elif price is None or q_max == 0:
        state = "HOLD"
    elif p["p85"] is not None and price >= p["p85"] and quality == "OK":
        state = "SELL_NOW_STRONG"
    elif p["p75"] is not None and price >= p["p75"] and sweep["q_sellable"] > 0:
        state = "SELL_NOW"
    elif p["p50"] is not None and price >= p["p50"]:
        state = "LIMIT_SELL"
    else:
        state = "HOLD"
    if quality == "OK" and p["p60"] is not None and price is not None and price < p["p60"] or quality == "OK" and previous_state == "HOLD" and state == "HOLD":
        alert_armed = True
    return {**sweep, "q_max": q_max, "signal_state": state,
            "data_quality": quality, "alert_armed": alert_armed,
            "reference_net": price, "p50_net": p["p50"], "p60_net": p["p60"],
            "p75_net": p["p75"], "p85_net": p["p85"],
            "potential_p75": p["p75"] * quantity if p["p75"] is not None else None}


def upsert_inventory(db_path: str | Path, item_id: int, item_name: str, quantity: int) -> None:
    if quantity < 0:
        raise ValueError("quantity must be non-negative")
    timestamp = datetime.now(UTC).isoformat()
    with _connection(db_path) as connection:
        if quantity == 0:
            connection.execute("DELETE FROM player_inventory WHERE item_id=?", (item_id,))
        else:
            connection.execute(
                "INSERT INTO player_inventory(item_id,item_name,quantity,added_at,updated_at) "
                "VALUES(?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET "
                "item_name=excluded.item_name,quantity=excluded.quantity,updated_at=excluded.updated_at",
                (item_id, item_name, quantity, timestamp, timestamp),
            )


def sell_inventory(db_path: str | Path, item_id: int, quantity: int,
                   net_total: object, tax_rate: Decimal) -> int:
    net = decimal_value(net_total, "net_total_gp")
    if quantity <= 0 or net < 0:
        raise ValueError("sale quantity must be positive and net total non-negative")
    timestamp = datetime.now(UTC).isoformat()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT item_name,quantity FROM player_inventory WHERE item_id=?", (item_id,)).fetchone()
        if row is None or int(row["quantity"]) < quantity:
            raise ValueError("sale quantity exceeds inventory")
        connection.execute("UPDATE player_inventory SET quantity=quantity-?,updated_at=? WHERE item_id=?", (quantity, timestamp, item_id))
        cursor = connection.execute(
            "INSERT INTO player_inventory_sales(item_id,item_name,quantity_sold,net_total_gp,tax_rate_applied,sold_at) VALUES(?,?,?,?,?,?)",
            (item_id, row["item_name"], quantity, str(net), str(tax_rate), timestamp),
        )
        if cursor.lastrowid is None:
            raise RuntimeError("sale insert did not return an id")
        return cursor.lastrowid


def undo_sale(db_path: str | Path, sale_id: int) -> bool:
    timestamp = datetime.now(UTC).isoformat()
    with _connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        sale = connection.execute("SELECT * FROM player_inventory_sales WHERE id=?", (sale_id,)).fetchone()
        if sale is None:
            raise ValueError("sale not found")
        cursor = connection.execute("UPDATE player_inventory_sales SET undone_at=? WHERE id=? AND undone_at IS NULL", (timestamp, sale_id))
        if cursor.rowcount != 1:
            return False
        existing = connection.execute("SELECT item_id FROM player_inventory WHERE item_id=?", (sale["item_id"],)).fetchone()
        if existing is None:
            connection.execute("INSERT INTO player_inventory(item_id,item_name,quantity,added_at,updated_at) VALUES(?,?,?,?,?)",
                               (sale["item_id"], sale["item_name"], sale["quantity_sold"], timestamp, timestamp))
        else:
            connection.execute("UPDATE player_inventory SET quantity=quantity+?,updated_at=? WHERE item_id=?",
                               (sale["quantity_sold"], timestamp, sale["item_id"]))
        return True
