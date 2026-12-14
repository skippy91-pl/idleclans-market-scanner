"""Local SQLite journal for manually observed Player Market offers."""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from .sqlite_utils import connect_sqlite

DEFAULT_DB_PATH = Path.home() / ".idleclans-market-flipper" / "market_flipper.db"
SCHEMA_VERSION = 1
HELM_SCHEMA_VERSION = 7
TERMINAL_STATUSES = {"COMPLETED", "CANCELLED"}
EVENT_TYPES = {"PARTIAL_FILL", "PRICE_CHANGED", "CANCELLED", "COMPLETED", "COLLECTED"}


class CycleConflictError(ValueError):
    """Raised when a cycle edit conflicts with the current cycle state."""


def utc_timestamp(value: str | None = None) -> str:
    """Normalize an ISO-8601 timestamp to UTC; default to the current time."""
    if value is None:
        dt = datetime.now(UTC)
    else:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Timestamp must be ISO-8601 with a timezone, e.g. 2026-11-09T12:30:00Z."
            ) from exc
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError("Timestamp must include a timezone offset.")
        dt = dt.astimezone(UTC)
    return dt.isoformat().replace("+00:00", "Z")


def _decimal(
    value: Any, *, field: str, positive: bool = False, nonnegative: bool = False
) -> Decimal:
    """Parse a finite decimal and enforce optional sign constraints."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        raise ValueError(f"{field} must be numeric.")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be numeric.") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite.")
    if positive and result <= 0:
        raise ValueError(f"{field} must be greater than zero.")
    if nonnegative and result < 0:
        raise ValueError(f"{field} cannot be negative.")
    return result


def _connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = connect_sqlite(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def _connection(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Commit/rollback and always close a SQLite connection."""
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _create_journal_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE offers (
            offer_id TEXT PRIMARY KEY,
            cycle_id TEXT NOT NULL,
            item_id INTEGER NOT NULL CHECK(item_id > 0),
            side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
            listed_at TEXT NOT NULL,
            limit_price REAL NOT NULL CHECK(limit_price > 0),
            quantity INTEGER NOT NULL CHECK(typeof(quantity) = 'integer' AND quantity > 0),
            filled_quantity INTEGER NOT NULL DEFAULT 0
                CHECK(typeof(filled_quantity) = 'integer' AND filled_quantity >= 0),
            status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'PARTIAL', 'COMPLETED', 'CANCELLED')),
            closed_at TEXT,
            note TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE offer_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            offer_id TEXT NOT NULL REFERENCES offers(offer_id) ON DELETE RESTRICT,
            event_type TEXT NOT NULL CHECK(event_type IN ('LISTED', 'PARTIAL_FILL', 'PRICE_CHANGED', 'CANCELLED', 'COMPLETED', 'COLLECTED')),
            event_at TEXT NOT NULL,
            limit_price REAL,
            fill_quantity_delta INTEGER NOT NULL DEFAULT 0
                CHECK(typeof(fill_quantity_delta) = 'integer' AND fill_quantity_delta >= 0),
            actual_gold_delta REAL,
            note TEXT
        )"""
    )
    conn.execute(
        "CREATE INDEX idx_flipper_offers_cycle ON offers(cycle_id)"
    )
    conn.execute(
        "CREATE INDEX idx_flipper_events_offer ON offer_events(offer_id, event_at)"
    )


def _legacy_integer_quantity(value: Any, *, field: str, record_id: Any) -> int:
    try:
        quantity = _decimal(value, field=field, nonnegative=True)
    except ValueError as exc:
        raise RuntimeError(
            f"Cannot migrate Journal: {field} in record {record_id!r} is invalid."
        ) from exc
    if quantity != quantity.to_integral_value():
        raise RuntimeError(
            f"Cannot migrate Journal: {field} in record {record_id!r} is fractional; "
            "preserve the database and resolve this value explicitly before retrying."
        )
    integer = int(quantity)
    if integer > 9_223_372_036_854_775_807:
        raise RuntimeError(
            f"Cannot migrate Journal: {field} in record {record_id!r} exceeds SQLite INTEGER."
        )
    return integer


def _validate_legacy_quantities(conn: sqlite3.Connection) -> None:
    for row in conn.execute(
        "SELECT offer_id, quantity, filled_quantity FROM offers"
    ):
        _legacy_integer_quantity(
            row["quantity"], field="offers.quantity", record_id=row["offer_id"]
        )
        _legacy_integer_quantity(
            row["filled_quantity"],
            field="offers.filled_quantity",
            record_id=row["offer_id"],
        )
    for row in conn.execute(
        "SELECT event_id, fill_quantity_delta FROM offer_events"
    ):
        _legacy_integer_quantity(
            row["fill_quantity_delta"],
            field="offer_events.fill_quantity_delta",
            record_id=row["event_id"],
        )


def _migrate_journal_v1_to_v2(conn: sqlite3.Connection) -> None:
    _validate_legacy_quantities(conn)
    sequence = conn.execute(
        "SELECT seq FROM sqlite_sequence WHERE name='offer_events'"
    ).fetchone()
    last_event_id = 0 if sequence is None else int(sequence["seq"])
    conn.execute(
        """CREATE TABLE offers_v2 (
            offer_id TEXT PRIMARY KEY,
            cycle_id TEXT NOT NULL,
            item_id INTEGER NOT NULL CHECK(item_id > 0),
            side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
            listed_at TEXT NOT NULL,
            limit_price REAL NOT NULL CHECK(limit_price > 0),
            quantity INTEGER NOT NULL CHECK(typeof(quantity) = 'integer' AND quantity > 0),
            filled_quantity INTEGER NOT NULL DEFAULT 0
                CHECK(typeof(filled_quantity) = 'integer' AND filled_quantity >= 0),
            status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'PARTIAL', 'COMPLETED', 'CANCELLED')),
            closed_at TEXT,
            note TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE offer_events_v2 (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            offer_id TEXT NOT NULL REFERENCES offers_v2(offer_id) ON DELETE RESTRICT,
            event_type TEXT NOT NULL CHECK(event_type IN ('LISTED', 'PARTIAL_FILL', 'PRICE_CHANGED', 'CANCELLED', 'COMPLETED', 'COLLECTED')),
            event_at TEXT NOT NULL,
            limit_price REAL,
            fill_quantity_delta INTEGER NOT NULL DEFAULT 0
                CHECK(typeof(fill_quantity_delta) = 'integer' AND fill_quantity_delta >= 0),
            actual_gold_delta REAL,
            note TEXT
        )"""
    )
    conn.execute(
        """INSERT INTO offers_v2
           (offer_id, cycle_id, item_id, side, listed_at, limit_price, quantity,
            filled_quantity, status, closed_at, note)
           SELECT offer_id, cycle_id, item_id, side, listed_at, limit_price,
                  CAST(quantity AS INTEGER), CAST(filled_quantity AS INTEGER),
                  status, closed_at, note FROM offers"""
    )
    conn.execute(
        """INSERT INTO offer_events_v2
           (event_id, offer_id, event_type, event_at, limit_price,
            fill_quantity_delta, actual_gold_delta, note)
           SELECT event_id, offer_id, event_type, event_at, limit_price,
                  CAST(fill_quantity_delta AS INTEGER), actual_gold_delta, note
           FROM offer_events"""
    )
    conn.execute("DROP TABLE offer_events")
    conn.execute("DROP TABLE offers")
    conn.execute("ALTER TABLE offers_v2 RENAME TO offers")
    conn.execute("ALTER TABLE offer_events_v2 RENAME TO offer_events")
    conn.execute(
        "CREATE INDEX idx_flipper_offers_cycle ON offers(cycle_id)"
    )
    conn.execute(
        "CREATE INDEX idx_flipper_events_offer ON offer_events(offer_id, event_at)"
    )
    updated_sequence = conn.execute(
        "SELECT seq FROM sqlite_sequence WHERE name='offer_events'"
    ).fetchone()
    if updated_sequence is None:
        conn.execute(
            "INSERT INTO sqlite_sequence(name, seq) VALUES ('offer_events', ?)",
            (last_event_id,),
        )
    elif int(updated_sequence["seq"]) < last_event_id:
        conn.execute(
            "UPDATE sqlite_sequence SET seq=? WHERE name='offer_events'",
            (last_event_id,),
        )


def _journal_schema_version(conn: sqlite3.Connection) -> int | None:
    table_exists = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='flipper_journal_schema'"""
    ).fetchone()
    if table_exists is None:
        return None
    row = conn.execute(
        """SELECT version FROM flipper_journal_schema
           WHERE schema_name='manual_offer_journal'"""
    ).fetchone()
    if row is None or type(row["version"]) is not int:
        raise RuntimeError("Journal schema version metadata is invalid.")
    return row["version"]


def _set_journal_schema_version(conn: sqlite3.Connection, version: int) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS flipper_journal_schema (
            schema_name TEXT PRIMARY KEY,
            version INTEGER NOT NULL CHECK(version > 0)
        )"""
    )
    conn.execute(
        """INSERT INTO flipper_journal_schema (schema_name, version)
           VALUES ('manual_offer_journal', ?)
           ON CONFLICT(schema_name) DO UPDATE SET version=excluded.version""",
        (version,),
    )


def init_journal(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
    """Create or safely migrate the journal schema and return its database path."""
    path = Path(db_path).expanduser()
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if user_version > SCHEMA_VERSION:
            raise RuntimeError(
                f"SQLite user_version {user_version} is newer than this application supports."
            )
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        has_offers = "offers" in tables
        has_events = "offer_events" in tables
        journal_version = _journal_schema_version(conn)

        if journal_version is None:
            if has_offers != has_events:
                raise RuntimeError(
                    "Journal schema is incomplete; refusing an unsafe migration."
                )
            if has_offers:
                if user_version != 1:
                    raise RuntimeError(
                        "Journal tables exist without version metadata; refusing an unsafe migration."
                    )
                _migrate_journal_v1_to_v2(conn)
            else:
                _create_journal_tables(conn)
            _set_journal_schema_version(conn, 2)
        elif journal_version > 2:
            raise RuntimeError(
                f"Journal schema version {journal_version} is newer than this application supports."
            )
        elif journal_version == 1:
            if not has_offers or not has_events:
                raise RuntimeError(
                    "Journal schema version 1 is missing expected tables; refusing migration."
                )
            _migrate_journal_v1_to_v2(conn)
            _set_journal_schema_version(conn, 2)
        elif not has_offers or not has_events:
            raise RuntimeError(
                "Journal schema version 2 is missing expected tables."
            )

        # SQLite user_version is shared with the HELM database contract. Keep its
        # legacy value stable and version this journal in its own metadata table.
        if user_version == 0:
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return path

def create_offer(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    offer_id: str,
    cycle_id: str,
    item_id: int,
    side: str,
    limit_price: Any,
    quantity: Any,
    listed_at: str | None = None,
    note: str | None = None,
) -> None:
    """Record a manually listed offer and its initial LISTED event atomically."""
    init_journal(db_path)
    offer_id = str(offer_id).strip()
    cycle_id = str(cycle_id).strip()
    side = str(side).upper()
    if not offer_id or not cycle_id:
        raise ValueError("offer_id and cycle_id are required.")
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0:
        raise ValueError("item_id must be a positive integer.")
    if side not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY or SELL.")
    price = _decimal(limit_price, field="limit_price", positive=True)
    qty = _decimal(quantity, field="quantity", positive=True)
    if qty != qty.to_integral_value():
        raise ValueError("quantity must be a whole number.")
    timestamp = utc_timestamp(listed_at)
    with _connection(db_path) as conn:
        conn.execute(
            """INSERT INTO offers
               (offer_id, cycle_id, item_id, side, listed_at, limit_price, quantity, status, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?)""",
            (
                offer_id,
                cycle_id,
                item_id,
                side,
                timestamp,
                float(price),
                int(qty),
                note,
            ),
        )
        conn.execute(
            """INSERT INTO offer_events
               (offer_id, event_type, event_at, limit_price, fill_quantity_delta, note)
               VALUES (?, 'LISTED', ?, ?, 0, ?)""",
            (offer_id, timestamp, float(price), note),
        )


def _validate_event_values(
    event_type: str,
    event_at: str | None,
    limit_price: Any | None,
    fill_quantity_delta: Any,
    actual_gold_delta: Any | None,
) -> tuple[str, Decimal, Decimal | None, Decimal | None]:
    if event_type not in EVENT_TYPES:
        raise ValueError(
            f"event_type must be one of: {', '.join(sorted(EVENT_TYPES))}."
        )
    timestamp = utc_timestamp(event_at)
    fill_delta = _decimal(
        fill_quantity_delta, field="fill_quantity_delta", nonnegative=True
    )
    if fill_delta != fill_delta.to_integral_value():
        raise ValueError("fill_quantity_delta must be a whole number.")
    gold_delta = (
        None
        if actual_gold_delta is None
        else _decimal(actual_gold_delta, field="actual_gold_delta")
    )
    price = (
        None
        if limit_price is None
        else _decimal(limit_price, field="limit_price", positive=True)
    )
    if event_type == "PRICE_CHANGED" and price is None:
        raise ValueError("PRICE_CHANGED requires limit_price.")
    if event_type == "PARTIAL_FILL" and fill_delta <= 0:
        raise ValueError("PARTIAL_FILL requires a positive fill_quantity_delta.")
    if gold_delta is not None and event_type not in {
        "PARTIAL_FILL",
        "COMPLETED",
        "COLLECTED",
    }:
        raise ValueError(
            "actual_gold_delta is allowed only on fill or COLLECTED events."
        )
    return timestamp, fill_delta, gold_delta, price


def _load_offer_for_event(
    conn: sqlite3.Connection, offer_id: str
) -> tuple[sqlite3.Row, sqlite3.Row | None]:
    offer = conn.execute(
        "SELECT * FROM offers WHERE offer_id = ?", (offer_id,)
    ).fetchone()
    if offer is None:
        raise ValueError(f"Unknown offer_id: {offer_id}.")
    latest_event = conn.execute(
        "SELECT event_at FROM offer_events WHERE offer_id = ? ORDER BY event_at DESC, event_id DESC LIMIT 1",
        (offer_id,),
    ).fetchone()
    return offer, latest_event


def _validate_event_chronology(
    offer: sqlite3.Row,
    latest_event: sqlite3.Row | None,
    timestamp: str,
    event_type: str,
) -> None:
    if timestamp < offer["listed_at"] or (
        latest_event is not None and timestamp < latest_event["event_at"]
    ):
        raise ValueError(
            "Offer event timestamps must not precede listing or a previously recorded event."
        )
    if offer["status"] in TERMINAL_STATUSES and event_type != "COLLECTED":
        raise ValueError(f"Offer {offer['offer_id']} is already {offer['status']}.")


def _validate_settlement_compatibility(
    conn: sqlite3.Connection,
    offer_id: str,
    event_type: str,
    gold_delta: Decimal | None,
) -> None:
    if gold_delta is None:
        return
    prior_settlement = conn.execute(
        "SELECT event_type FROM offer_events WHERE offer_id = ? AND actual_gold_delta IS NOT NULL",
        (offer_id,),
    ).fetchall()
    has_collected = any(row["event_type"] == "COLLECTED" for row in prior_settlement)
    if event_type == "COLLECTED" and prior_settlement:
        raise ValueError(
            "COLLECTED settlement cannot be combined with gold deltas already recorded on fills."
        )
    if event_type in {"PARTIAL_FILL", "COMPLETED"} and has_collected:
        raise ValueError(
            "Fill settlement cannot be added after a COLLECTED total settlement."
        )


def _updated_offer_values(
    offer: sqlite3.Row,
    event_type: str,
    timestamp: str,
    price: Decimal | None,
    fill_delta: Decimal,
) -> tuple[Decimal, float, str, str | None]:
    new_filled = Decimal(str(offer["filled_quantity"])) + fill_delta
    total_qty = Decimal(str(offer["quantity"]))
    if new_filled > total_qty:
        raise ValueError(
            "Cumulative filled quantity cannot exceed the listed quantity."
        )
    if event_type == "PARTIAL_FILL" and new_filled >= total_qty:
        raise ValueError(
            "Use COMPLETED when this fill reaches the full listed quantity."
        )
    if event_type == "COMPLETED" and new_filled != total_qty:
        raise ValueError(
            "COMPLETED must account for the full listed quantity; include the final fill delta."
        )
    if event_type in {"CANCELLED", "COLLECTED", "PRICE_CHANGED"} and fill_delta != 0:
        raise ValueError(f"{event_type} cannot change filled quantity.")

    current_price = float(price) if price is not None else offer["limit_price"]
    new_status = offer["status"]
    closed_at = offer["closed_at"]
    if event_type == "PARTIAL_FILL":
        new_status = "PARTIAL"
    elif event_type == "COMPLETED":
        new_status = "COMPLETED"
        closed_at = timestamp
    elif event_type == "CANCELLED":
        new_status = "CANCELLED"
        closed_at = timestamp
    return new_filled, current_price, new_status, closed_at


def _insert_journal_event(
    conn: sqlite3.Connection,
    *,
    offer_id: str,
    event_type: str,
    timestamp: str,
    current_price: float,
    fill_delta: Decimal,
    gold_delta: Decimal | None,
    note: str | None,
) -> None:
    event_price = (
        current_price
        if event_type in {"PRICE_CHANGED", "PARTIAL_FILL", "COMPLETED"}
        else None
    )
    conn.execute(
        """INSERT INTO offer_events
           (offer_id, event_type, event_at, limit_price, fill_quantity_delta, actual_gold_delta, note)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            offer_id,
            event_type,
            timestamp,
            event_price,
            int(fill_delta),
            float(gold_delta) if gold_delta is not None else None,
            note,
        ),
    )


def append_event(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    offer_id: str,
    event_type: str,
    event_at: str | None = None,
    limit_price: Any | None = None,
    fill_quantity_delta: Any = 0,
    actual_gold_delta: Any | None = None,
    note: str | None = None,
) -> None:
    """Append a manual offer event after validating its chronology and accounting."""
    init_journal(db_path)
    event_type = str(event_type).upper()
    offer_id = str(offer_id)
    timestamp, fill_delta, gold_delta, price = _validate_event_values(
        event_type, event_at, limit_price, fill_quantity_delta, actual_gold_delta
    )
    with _connection(db_path) as conn:
        offer, latest_event = _load_offer_for_event(conn, offer_id)
        _validate_event_chronology(offer, latest_event, timestamp, event_type)
        _validate_settlement_compatibility(conn, offer_id, event_type, gold_delta)
        new_filled, current_price, new_status, closed_at = _updated_offer_values(
            offer, event_type, timestamp, price, fill_delta
        )
        _insert_journal_event(
            conn,
            offer_id=offer_id,
            event_type=event_type,
            timestamp=timestamp,
            current_price=current_price,
            fill_delta=fill_delta,
            gold_delta=gold_delta,
            note=note,
        )
        conn.execute(
            "UPDATE offers SET limit_price = ?, filled_quantity = ?, status = ?, closed_at = ? WHERE offer_id = ?",
            (current_price, int(new_filled), new_status, closed_at, offer_id),
        )


def _events_by_offer(events: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        grouped.setdefault(event["offer_id"], []).append(event)
    return grouped


def _offers_by_cycle(offers: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for offer in offers:
        grouped.setdefault(offer["cycle_id"], []).append(offer)
    return grouped


def _offer_settlement(
    offer: dict[str, Any], events: list[dict[str, Any]]
) -> tuple[bool, list[float]]:
    filled_quantity = float(offer["filled_quantity"])
    settlements = [event for event in events if event["actual_gold_delta"] is not None]
    collected = [
        event for event in settlements if event["event_type"] == "COLLECTED"
    ]
    if filled_quantity <= 0:
        return True, [float(event["actual_gold_delta"]) for event in settlements]
    if len(collected) == 1 and len(settlements) == 1:
        return True, [float(event["actual_gold_delta"]) for event in settlements]
    settled_fill_quantity = sum(
        float(event["fill_quantity_delta"])
        for event in settlements
        if event["event_type"] in {"PARTIAL_FILL", "COMPLETED"}
    )
    settled = not collected and math.isclose(
        settled_fill_quantity, filled_quantity, rel_tol=1e-9, abs_tol=1e-9
    )
    deltas = [float(event["actual_gold_delta"]) for event in settlements] if settled else []
    return settled, deltas


def _cycle_settlement(
    cycle_offers: list[dict[str, Any]],
    events_by_offer: dict[str, list[dict[str, Any]]],
) -> tuple[bool, float | None]:
    complete = True
    gold_deltas: list[float] = []
    for offer in cycle_offers:
        settled, deltas = _offer_settlement(
            offer, events_by_offer.get(offer["offer_id"], [])
        )
        complete = complete and settled
        gold_deltas.extend(deltas)
    return complete, sum(gold_deltas) if complete else None


def _cycle_slot_hours(cycle_offers: list[dict[str, Any]], all_closed: bool) -> float:
    if not all_closed:
        return 0.0
    slot_hours = 0.0
    for offer in cycle_offers:
        start = datetime.fromisoformat(offer["listed_at"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(offer["closed_at"].replace("Z", "+00:00"))
        elapsed = (end - start).total_seconds() / 3600
        if elapsed < 0:
            raise RuntimeError(
                f"Negative offer duration found for {offer['offer_id']}."
            )
        slot_hours += elapsed
    return slot_hours


def _cycle_status(
    same_item: bool,
    all_closed: bool,
    balanced: bool,
    settlement_complete: bool,
) -> str:
    if not same_item:
        return "mixed_items"
    if not all_closed:
        return "open_offers"
    if not balanced:
        return "not_round_tripped"
    if not settlement_complete:
        return "settlement_missing"
    return "complete"


def _summarize_cycle(
    cycle_id: str,
    cycle_offers: list[dict[str, Any]],
    events_by_offer: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    buy_filled = sum(
        float(offer["filled_quantity"])
        for offer in cycle_offers
        if offer["side"] == "BUY"
    )
    sell_filled = sum(
        float(offer["filled_quantity"])
        for offer in cycle_offers
        if offer["side"] == "SELL"
    )
    all_closed = all(
        offer["status"] in TERMINAL_STATUSES for offer in cycle_offers
    )
    settlement_complete, net_profit = _cycle_settlement(
        cycle_offers, events_by_offer
    )
    slot_hours = _cycle_slot_hours(cycle_offers, all_closed)
    same_item = len({offer["item_id"] for offer in cycle_offers}) == 1
    balanced = buy_filled > 0 and math.isclose(
        buy_filled, sell_filled, rel_tol=1e-9, abs_tol=1e-9
    )
    status = _cycle_status(same_item, all_closed, balanced, settlement_complete)
    profit_per_slot_hour = (
        net_profit / slot_hours
        if status == "complete" and net_profit is not None and slot_hours > 0
        else None
    )
    return {
        "cycle_id": cycle_id,
        "item_id": cycle_offers[0]["item_id"],
        "offer_count": len(cycle_offers),
        "buy_filled_quantity": buy_filled,
        "sell_filled_quantity": sell_filled,
        "active_slot_hours": slot_hours if all_closed else None,
        "realized_net_gold_delta": net_profit,
        "profit_per_slot_hour": profit_per_slot_hour,
        "status": status,
    }


def build_journal_report(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Summarize offer cycles using recorded fills and actual gold movements only."""
    init_journal(db_path)
    with _connection(db_path) as conn:
        offers = [
            dict(row)
            for row in conn.execute("SELECT * FROM offers ORDER BY listed_at, offer_id")
        ]
        events = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM offer_events ORDER BY event_at, event_id"
            )
        ]
    events_by_offer = _events_by_offer(events)
    offers_by_cycle = _offers_by_cycle(offers)
    cycles = [
        _summarize_cycle(cycle_id, cycle_offers, events_by_offer)
        for cycle_id, cycle_offers in sorted(offers_by_cycle.items())
    ]
    return {
        "schema_version": 1,
        "offer_count": len(offers),
        "event_count": len(events),
        "cycles": cycles,
        "accounting_note": (
            "Record actual_gold_delta once per real gold movement, including seller tax in the received net amount. "
            "Do not enter the same movement on both a fill and a collection event. "
            "Profit per slot hour is reported only for closed, quantity-balanced cycles with settlement amounts."
        ),
    }

# ---------------------------------------------------------------------------
# HELM two-click cycle ledger. Monetary values are stored as Decimal strings
# in an additive table; the existing offer journal schema remains unchanged.
# ---------------------------------------------------------------------------


def _backfill_helm_crafting_cost_sources(conn: sqlite3.Connection) -> None:
    """Mark legacy Crafting costs as tranche-derived only when evidence matches."""
    cycles = conn.execute(
        """SELECT cycle_id,actual_cost_gp FROM helm_cycles
           WHERE scanner='crafting' AND cost_source='UNKNOWN'"""
    ).fetchall()
    for cycle in cycles:
        if cycle["actual_cost_gp"] is None:
            continue
        try:
            recorded_cost = Decimal(str(cycle["actual_cost_gp"]))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if not recorded_cost.is_finite() or recorded_cost < 0:
            continue

        tranches = conn.execute(
            """SELECT total_cost_gp FROM helm_buy_tranches
               WHERE cycle_id=? ORDER BY tranche_id""",
            (cycle["cycle_id"],),
        ).fetchall()
        if not tranches:
            continue

        tranche_total: Decimal | None = Decimal("0")
        for tranche in tranches:
            try:
                tranche_cost = Decimal(str(tranche["total_cost_gp"]))
            except (InvalidOperation, TypeError, ValueError):
                tranche_total = None
                break
            if not tranche_cost.is_finite() or tranche_cost < 0:
                tranche_total = None
                break
            if tranche_total is not None:
                tranche_total += tranche_cost

        if (
            tranche_total is None
            or not tranche_total.is_finite()
            or tranche_total != recorded_cost
        ):
            continue

        cursor = conn.execute(
            """UPDATE helm_cycles SET cost_source='CRAFTING_BUY_TRANCHES'
               WHERE cycle_id=? AND scanner='crafting'
                 AND cost_source='UNKNOWN' AND actual_cost_gp=?""",
            (cycle["cycle_id"], cycle["actual_cost_gp"]),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(
                "HELM cost-source backfill lost its compare-and-swap condition."
            )


def _helm_flipper_buy_ledger_ready(conn: sqlite3.Connection) -> bool:
    """Return whether the Flipper BUY ledger has its required constraints."""
    table_exists = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_flipper_buy_fills'"""
    ).fetchone()
    if table_exists is None:
        return False

    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(helm_flipper_buy_fills)").fetchall()
    }
    required_columns = {
        "fill_id",
        "cycle_id",
        "quantity",
        "total_cost_gp",
        "occurred_at",
        "recorded_at",
        "event_source",
        "reason",
        "evidence",
        "idempotency_key",
    }
    if not required_columns.issubset(columns):
        return False

    foreign_keys = conn.execute(
        "PRAGMA foreign_key_list(helm_flipper_buy_fills)"
    ).fetchall()
    if not any(
        row["table"] == "helm_cycles"
        and row["from"] == "cycle_id"
        and row["to"] == "cycle_id"
        for row in foreign_keys
    ):
        return False

    has_idempotency_constraint = False
    for index in conn.execute("PRAGMA index_list(helm_flipper_buy_fills)").fetchall():
        if int(index["unique"]) != 1:
            continue
        index_name = str(index["name"]).replace('"', '""')
        indexed_columns = [
            str(row["name"])
            for row in conn.execute(
                f'PRAGMA index_info("{index_name}")'
            ).fetchall()
        ]
        if indexed_columns == ["cycle_id", "event_source", "idempotency_key"]:
            has_idempotency_constraint = True
            break
    if not has_idempotency_constraint:
        return False

    triggers = {
        str(row["name"])
        for row in conn.execute(
            """SELECT name FROM sqlite_master
               WHERE type='trigger' AND tbl_name='helm_flipper_buy_fills'"""
        ).fetchall()
    }
    required_triggers = {
        "trg_helm_flipper_buy_fills_flipper_only",
        "trg_helm_flipper_buy_fills_require_reconciliation_evidence",
        "trg_helm_flipper_buy_fills_no_update",
        "trg_helm_flipper_buy_fills_no_delete",
    }
    return required_triggers.issubset(triggers)


def _create_helm_flipper_buy_ledger(conn: sqlite3.Connection) -> None:
    """Create the append-only, event-level BUY ledger for Flipper cycles."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_flipper_buy_fills (
            fill_id TEXT PRIMARY KEY NOT NULL,
            cycle_id TEXT NOT NULL
                REFERENCES helm_cycles(cycle_id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            total_cost_gp TEXT NOT NULL
                CHECK(length(trim(total_cost_gp)) > 0),
            occurred_at TEXT,
            recorded_at TEXT NOT NULL
                CHECK(length(trim(recorded_at)) > 0),
            event_source TEXT NOT NULL CHECK(event_source IN (
                'OBSERVED_FILL',
                'MANUAL_ENTRY',
                'LEGACY_RECONCILIATION'
            )),
            reason TEXT,
            evidence TEXT,
            idempotency_key TEXT NOT NULL
                CHECK(length(trim(idempotency_key)) BETWEEN 1 AND 128),
            CHECK(
                event_source='LEGACY_RECONCILIATION'
                OR (occurred_at IS NOT NULL AND length(trim(occurred_at)) > 0)
            ),
            CHECK(
                event_source NOT IN ('MANUAL_ENTRY','LEGACY_RECONCILIATION')
                OR (reason IS NOT NULL AND length(trim(reason)) > 0)
            ),
            CHECK(
                event_source != 'LEGACY_RECONCILIATION'
                OR (evidence IS NOT NULL AND length(trim(evidence)) > 0)
            ),
            UNIQUE(cycle_id,event_source,idempotency_key)
        )"""
    )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_helm_flipper_buy_fills_cycle_time
           ON helm_flipper_buy_fills(cycle_id,occurred_at,fill_id)"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_flipper_buy_fills_flipper_only
           BEFORE INSERT ON helm_flipper_buy_fills
           WHEN (
               SELECT scanner FROM helm_cycles WHERE cycle_id=NEW.cycle_id
           ) IS NOT 'flipper'
           BEGIN
               SELECT RAISE(ABORT, 'Flipper BUY fills require a Flipper cycle.');
           END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_flipper_buy_fills_require_reconciliation_evidence
           BEFORE INSERT ON helm_flipper_buy_fills
           WHEN NEW.event_source='LEGACY_RECONCILIATION'
             AND (NEW.evidence IS NULL OR length(trim(NEW.evidence))=0)
           BEGIN
               SELECT RAISE(ABORT, 'Legacy BUY reconciliation requires evidence.');
           END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_flipper_buy_fills_no_update
           BEFORE UPDATE ON helm_flipper_buy_fills
           BEGIN
               SELECT RAISE(ABORT, 'Flipper BUY fill events are immutable.');
           END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_flipper_buy_fills_no_delete
           BEFORE DELETE ON helm_flipper_buy_fills
           BEGIN
               SELECT RAISE(ABORT, 'Flipper BUY fill events are immutable.');
           END"""
    )


def _helm_buy_tranches_schema_is_current(conn: sqlite3.Connection) -> bool:
    """Return whether Crafting BUY tranches retain separate event and record times."""
    table = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_buy_tranches'"""
    ).fetchone()
    if table is None:
        return False
    columns = {
        str(row["name"]): row
        for row in conn.execute("PRAGMA table_info(helm_buy_tranches)").fetchall()
    }
    required = {
        "tranche_id",
        "cycle_id",
        "ingredient_item_id",
        "quantity",
        "total_cost_gp",
        "bought_at",
        "recorded_at",
        "provenance",
        "reason",
        "evidence",
        "idempotency_key",
    }
    return required.issubset(columns) and int(columns["bought_at"]["notnull"]) == 0


def _create_helm_cost_adjustments_ledger(conn: sqlite3.Connection) -> None:
    """Create the append-only, cycle-level cost adjustment ledger."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_cost_adjustments (
            adjustment_id TEXT PRIMARY KEY NOT NULL
                CHECK(length(trim(adjustment_id)) BETWEEN 1 AND 128),
            cycle_id TEXT NOT NULL
                REFERENCES helm_cycles(cycle_id) ON DELETE RESTRICT,
            created_at_utc TEXT NOT NULL
                CHECK(length(trim(created_at_utc)) > 0),
            old_actual_cost_gp TEXT NOT NULL
                CHECK(length(trim(old_actual_cost_gp)) > 0),
            new_actual_cost_gp TEXT NOT NULL
                CHECK(length(trim(new_actual_cost_gp)) > 0),
            cost_delta_gp TEXT NOT NULL
                CHECK(length(trim(cost_delta_gp)) > 0),
            old_cogs_gp TEXT,
            new_cogs_gp TEXT,
            reason TEXT NOT NULL
                CHECK(length(trim(reason)) BETWEEN 1 AND 1000),
            source TEXT NOT NULL
                CHECK(length(trim(source)) BETWEEN 1 AND 64),
            operation_type TEXT NOT NULL DEFAULT 'CYCLE_ADJUSTMENT'
                CHECK(operation_type='CYCLE_ADJUSTMENT'),
            operation_id TEXT NOT NULL
                CHECK(length(trim(operation_id)) BETWEEN 1 AND 128),
            expected_state TEXT NOT NULL
                CHECK(length(trim(expected_state)) > 0),
            UNIQUE(cycle_id,operation_type,operation_id)
        )"""
    )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_helm_cost_adjustments_cycle_time
           ON helm_cost_adjustments(cycle_id,created_at_utc,adjustment_id)"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_cost_adjustments_no_update
           BEFORE UPDATE ON helm_cost_adjustments
           BEGIN
               SELECT RAISE(ABORT, 'HELM cost adjustment events are immutable.');
           END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_cost_adjustments_no_delete
           BEFORE DELETE ON helm_cost_adjustments
           BEGIN
               SELECT RAISE(ABORT, 'HELM cost adjustment events are immutable.');
           END"""
    )


def _migrate_helm_buy_tranches_v4(conn: sqlite3.Connection) -> None:
    """Preserve legacy BUY timestamps as record times without inventing event times."""
    if _helm_buy_tranches_schema_is_current(conn):
        return

    conn.execute(
        """CREATE TABLE helm_buy_tranches_v4 (
            tranche_id INTEGER PRIMARY KEY AUTOINCREMENT,
            cycle_id TEXT NOT NULL
                REFERENCES helm_cycles(cycle_id) ON DELETE CASCADE,
            ingredient_item_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            total_cost_gp TEXT NOT NULL,
            bought_at TEXT,
            recorded_at TEXT NOT NULL,
            provenance TEXT NOT NULL CHECK(provenance IN (
                'OBSERVED_BUY',
                'LEGACY_RECONCILIATION'
            )),
            reason TEXT,
            evidence TEXT,
            idempotency_key TEXT,
            CHECK(
                provenance != 'LEGACY_RECONCILIATION'
                OR (
                    reason IS NOT NULL AND length(trim(reason)) > 0
                    AND evidence IS NOT NULL AND length(trim(evidence)) > 0
                    AND idempotency_key IS NOT NULL
                    AND length(trim(idempotency_key)) BETWEEN 1 AND 128
                )
            )
        )"""
    )
    old_table = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_buy_tranches'"""
    ).fetchone()
    if old_table is not None:
        old_columns = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(helm_buy_tranches)").fetchall()
        }
        if not {
            "tranche_id",
            "cycle_id",
            "ingredient_item_id",
            "quantity",
            "total_cost_gp",
            "bought_at",
        }.issubset(old_columns):
            raise RuntimeError("Crafting BUY tranche schema is not recognized.")
        conn.execute(
            """INSERT INTO helm_buy_tranches_v4 (
                tranche_id,cycle_id,ingredient_item_id,quantity,total_cost_gp,
                bought_at,recorded_at,provenance,reason,evidence,idempotency_key
            )
            SELECT tranche_id,cycle_id,ingredient_item_id,quantity,total_cost_gp,
                   NULL,bought_at,'OBSERVED_BUY',NULL,NULL,NULL
            FROM helm_buy_tranches ORDER BY tranche_id"""
        )
        conn.execute("DROP TABLE helm_buy_tranches")
    conn.execute("ALTER TABLE helm_buy_tranches_v4 RENAME TO helm_buy_tranches")
    conn.execute(
        """CREATE INDEX idx_helm_buy_tranches_cycle_ingredient
           ON helm_buy_tranches(cycle_id,ingredient_item_id,recorded_at,tranche_id)"""
    )
    conn.execute(
        """CREATE UNIQUE INDEX idx_helm_buy_tranches_reconcile_idempotency
           ON helm_buy_tranches(cycle_id,idempotency_key)
           WHERE provenance='LEGACY_RECONCILIATION'"""
    )


def _create_helm_sell_ledger(conn: sqlite3.Connection) -> None:
    """Create the append-only ledger for observed SELL fills."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_sell_fills (
            sell_fill_id TEXT PRIMARY KEY NOT NULL
                CHECK(length(trim(sell_fill_id)) BETWEEN 1 AND 128),
            cycle_id TEXT NOT NULL
                REFERENCES helm_cycles(cycle_id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            total_revenue_gp TEXT NOT NULL
                CHECK(length(trim(total_revenue_gp)) > 0),
            sold_at_utc TEXT NOT NULL
                CHECK(length(trim(sold_at_utc)) > 0),
            idempotency_key TEXT NOT NULL
                CHECK(length(trim(idempotency_key)) BETWEEN 1 AND 128),
            UNIQUE(cycle_id, idempotency_key)
        )"""
    )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_helm_sell_fills_cycle_time
           ON helm_sell_fills(cycle_id, sold_at_utc, sell_fill_id)"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_sell_fills_no_update
           BEFORE UPDATE ON helm_sell_fills
           BEGIN
               SELECT RAISE(ABORT, 'HELM SELL events are immutable.');
           END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_sell_fills_no_delete
           BEFORE DELETE ON helm_sell_fills
           BEGIN
               SELECT RAISE(ABORT, 'HELM SELL events are immutable.');
           END"""
    )


def _helm_sell_ledger_ready(conn: sqlite3.Connection) -> bool:
    """Return whether the append-only SELL ledger has its required constraints."""
    table = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_sell_fills'"""
    ).fetchone()
    if table is None:
        return False
    required = {
        "sell_fill_id",
        "cycle_id",
        "quantity",
        "total_revenue_gp",
        "sold_at_utc",
        "idempotency_key",
    }
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(helm_sell_fills)").fetchall()
    }
    if not required.issubset(columns):
        return False
    foreign_keys = conn.execute("PRAGMA foreign_key_list(helm_sell_fills)").fetchall()
    if not any(
        row["table"] == "helm_cycles"
        and row["from"] == "cycle_id"
        and row["to"] == "cycle_id"
        and row["on_delete"] == "RESTRICT"
        for row in foreign_keys
    ):
        return False
    unique_key = False
    for index in conn.execute("PRAGMA index_list(helm_sell_fills)").fetchall():
        if int(index["unique"]) != 1:
            continue
        name = str(index["name"]).replace('"', '""')
        indexed = [
            str(row["name"])
            for row in conn.execute(f'PRAGMA index_info("{name}")').fetchall()
        ]
        if indexed == ["cycle_id", "idempotency_key"]:
            unique_key = True
            break
    if not unique_key:
        return False
    triggers = {
        str(row["name"])
        for row in conn.execute(
            """SELECT name FROM sqlite_master
               WHERE type='trigger' AND tbl_name='helm_sell_fills'"""
        ).fetchall()
    }
    return {
        "trg_helm_sell_fills_no_update",
        "trg_helm_sell_fills_no_delete",
    }.issubset(triggers)


def _create_helm_cycle_reopen_ledger(conn: sqlite3.Connection) -> None:
    """Create the append-only audit ledger for closed-cycle reopen operations."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_cycle_reopen_events (
            reopen_event_id TEXT PRIMARY KEY NOT NULL
                CHECK(length(trim(reopen_event_id)) BETWEEN 1 AND 128),
            cycle_id TEXT NOT NULL
                REFERENCES helm_cycles(cycle_id) ON DELETE RESTRICT,
            previous_status TEXT NOT NULL
                CHECK(previous_status IN ('CLOSED_FULL', 'CLOSED_PARTIAL')),
            previous_closed_at TEXT NOT NULL,
            reopened_at_utc TEXT NOT NULL,
            previous_phase TEXT NOT NULL CHECK(previous_phase IN ('BUY', 'SELL')),
            previous_sell_quantity INTEGER,
            previous_sell_price_gp TEXT,
            previous_sold_quantity INTEGER NOT NULL CHECK(previous_sold_quantity >= 0),
            previous_actual_received_net_gp TEXT,
            previous_actual_cost_gp TEXT,
            previous_cogs_gp TEXT,
            previous_realized_profit_gp TEXT,
            previous_realized_roi_pct TEXT,
            previous_slot_hours TEXT,
            previous_realized_gp_per_hour TEXT,
            previous_forecast_deviation_gp TEXT,
            previous_forecast_deviation_pct TEXT,
            reason TEXT NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 1000)
        )"""
    )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_helm_cycle_reopen_events_cycle_time
           ON helm_cycle_reopen_events(cycle_id, reopened_at_utc, reopen_event_id)"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_cycle_reopen_events_no_update
           BEFORE UPDATE ON helm_cycle_reopen_events
           BEGIN
               SELECT RAISE(ABORT, 'HELM cycle reopen events are immutable.');
           END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_helm_cycle_reopen_events_no_delete
           BEFORE DELETE ON helm_cycle_reopen_events
           BEGIN
               SELECT RAISE(ABORT, 'HELM cycle reopen events are immutable.');
           END"""
    )


def _helm_cycle_reopen_ledger_ready(conn: sqlite3.Connection) -> bool:
    """Return whether the cycle reopen audit ledger has its required constraints."""
    table = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_cycle_reopen_events'"""
    ).fetchone()
    if table is None:
        return False
    required = {
        "reopen_event_id",
        "cycle_id",
        "previous_status",
        "previous_closed_at",
        "reopened_at_utc",
        "previous_phase",
        "previous_sell_quantity",
        "previous_sell_price_gp",
        "previous_sold_quantity",
        "previous_actual_received_net_gp",
        "previous_actual_cost_gp",
        "previous_cogs_gp",
        "previous_realized_profit_gp",
        "previous_realized_roi_pct",
        "previous_slot_hours",
        "previous_realized_gp_per_hour",
        "previous_forecast_deviation_gp",
        "previous_forecast_deviation_pct",
        "reason",
    }
    columns = {
        str(row["name"])
        for row in conn.execute(
            "PRAGMA table_info(helm_cycle_reopen_events)"
        ).fetchall()
    }
    if not required.issubset(columns):
        return False
    foreign_keys = conn.execute(
        "PRAGMA foreign_key_list(helm_cycle_reopen_events)"
    ).fetchall()
    if not any(
        row["table"] == "helm_cycles"
        and row["from"] == "cycle_id"
        and row["to"] == "cycle_id"
        and row["on_delete"] == "RESTRICT"
        for row in foreign_keys
    ):
        return False
    triggers = {
        str(row["name"])
        for row in conn.execute(
            """SELECT name FROM sqlite_master
               WHERE type='trigger' AND tbl_name='helm_cycle_reopen_events'"""
        ).fetchall()
    }
    return {
        "trg_helm_cycle_reopen_events_no_update",
        "trg_helm_cycle_reopen_events_no_delete",
    }.issubset(triggers)


def _helm_ledger_schema_is_current(conn: sqlite3.Connection) -> bool:
    """Return whether an existing HELM ledger already has the supported schema."""
    metadata_exists = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_schema_versions'"""
    ).fetchone()
    if metadata_exists is None:
        return False

    version_row = conn.execute(
        """SELECT version FROM helm_schema_versions
           WHERE schema_name='helm_ledger'"""
    ).fetchone()
    if version_row is None:
        return False

    stored_version = version_row["version"]
    if type(stored_version) is not int or stored_version != HELM_SCHEMA_VERSION:
        return False

    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(helm_cycles)").fetchall()
    }
    required_columns = {
        "actual_cost_gp",
        "cogs_gp",
        "filled_quantity",
        "phase",
        "phase_changed_at",
        "sell_price_gp",
        "predicted_sell_price_gp",
        "sell_units_per_cycle",
        "sell_quantity",
        "sold_quantity",
        "ingredients_json",
        "cost_source",
    }
    return (
        required_columns.issubset(columns)
        and _helm_flipper_buy_ledger_ready(conn)
        and _helm_buy_tranches_schema_is_current(conn)
        and _helm_cost_adjustments_ready(conn)
        and _helm_sell_ledger_ready(conn)
        and _helm_cycle_reopen_ledger_ready(conn)
    )


def _helm_cost_adjustments_ready(conn: sqlite3.Connection) -> bool:
    """Return whether the cycle cost-adjustment ledger has its required constraints."""
    table_exists = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_cost_adjustments'"""
    ).fetchone()
    if table_exists is None:
        return False

    required_columns = {
        "adjustment_id",
        "cycle_id",
        "created_at_utc",
        "old_actual_cost_gp",
        "new_actual_cost_gp",
        "cost_delta_gp",
        "old_cogs_gp",
        "new_cogs_gp",
        "reason",
        "source",
        "operation_type",
        "operation_id",
        "expected_state",
    }
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(helm_cost_adjustments)").fetchall()
    }
    if not required_columns.issubset(columns):
        return False

    foreign_keys = conn.execute(
        "PRAGMA foreign_key_list(helm_cost_adjustments)"
    ).fetchall()
    if not any(
        row["table"] == "helm_cycles"
        and row["from"] == "cycle_id"
        and row["to"] == "cycle_id"
        and row["on_delete"] == "RESTRICT"
        for row in foreign_keys
    ):
        return False

    has_idempotency_constraint = False
    for index in conn.execute("PRAGMA index_list(helm_cost_adjustments)").fetchall():
        if int(index["unique"]) != 1:
            continue
        index_name = str(index["name"]).replace('"', '""')
        indexed_columns = [
            str(row["name"])
            for row in conn.execute(
                f'PRAGMA index_info("{index_name}")'
            ).fetchall()
        ]
        if indexed_columns == ["cycle_id", "operation_type", "operation_id"]:
            has_idempotency_constraint = True
            break
    if not has_idempotency_constraint:
        return False

    triggers = {
        str(row["name"])
        for row in conn.execute(
            """SELECT name FROM sqlite_master
               WHERE type='trigger' AND tbl_name='helm_cost_adjustments'"""
        ).fetchall()
    }
    return {
        "trg_helm_cost_adjustments_no_update",
        "trg_helm_cost_adjustments_no_delete",
    }.issubset(triggers)


def _prepare_helm_schema_metadata(conn: sqlite3.Connection) -> int:
    """Read and validate the currently recorded HELM schema version."""
    metadata_exists = conn.execute(
        """SELECT 1 FROM sqlite_master
           WHERE type='table' AND name='helm_schema_versions'"""
    ).fetchone()
    version_row = None
    current_version = 1
    if metadata_exists is not None:
        version_row = conn.execute(
            """SELECT version FROM helm_schema_versions
               WHERE schema_name='helm_ledger'"""
        ).fetchone()
        if version_row is not None:
            stored_version = version_row["version"]
            if type(stored_version) is not int:
                raise RuntimeError("HELM ledger schema version is invalid.")
            current_version = stored_version
    if current_version < 1:
        raise RuntimeError("HELM ledger schema version is invalid.")
    if current_version > HELM_SCHEMA_VERSION:
        raise RuntimeError(
            f"HELM ledger schema version {current_version} is newer than "
            f"this application supports ({HELM_SCHEMA_VERSION})."
        )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_schema_versions (
            schema_name TEXT PRIMARY KEY,
            version INTEGER NOT NULL CHECK(version >= 1)
        )"""
    )
    if version_row is None:
        conn.execute(
            """INSERT INTO helm_schema_versions (schema_name,version)
               VALUES ('helm_ledger',1)"""
        )
    return current_version


def _ensure_helm_cycles_table(conn: sqlite3.Connection) -> None:
    """Create the HELM cycle table and add columns from prior ledger versions."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_cycles (
            cycle_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            opportunity_id TEXT NOT NULL,
            scanner TEXT NOT NULL CHECK(scanner IN ('crafting', 'flipper')),
            item_id INTEGER,
            item_name TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            predicted_cost_gp TEXT NOT NULL,
            predicted_profit_gp TEXT NOT NULL,
            sell_tax_percentage TEXT NOT NULL,
            reserved_slots INTEGER NOT NULL DEFAULT 1 CHECK(reserved_slots > 0),
            started_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'CLOSED_FULL', 'CLOSED_PARTIAL', 'SKIPPED')),
            closed_at TEXT,
            actual_received_net_gp TEXT,
            sold_quantity INTEGER NOT NULL DEFAULT 0,
            actual_cost_gp TEXT,
            cost_source TEXT NOT NULL DEFAULT 'UNKNOWN'
                CHECK(cost_source IN (
                    'FLIPPER_BUY_FILLS',
                    'CRAFTING_BUY_TRANCHES',
                    'MANUAL_BUY',
                    'MIXED',
                    'UNKNOWN'
                )),
            cogs_gp TEXT,
            realized_profit_gp TEXT,
            realized_roi_pct TEXT,
            slot_hours TEXT,
            realized_gp_per_hour TEXT,
            forecast_deviation_gp TEXT,
            forecast_deviation_pct TEXT,
            skip_reason TEXT,
            ingredients_json TEXT
        )"""
    )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_helm_cycles_account_status
           ON helm_cycles(account_id, status, started_at)"""
    )
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(helm_cycles)").fetchall()
    }
    migrations = {
        "actual_cost_gp": "TEXT",
        "cogs_gp": "TEXT",
        "filled_quantity": "INTEGER NOT NULL DEFAULT 0",
        "phase": "TEXT NOT NULL DEFAULT 'BUY'",
        "phase_changed_at": "TEXT",
        "sell_price_gp": "TEXT",
        "predicted_sell_price_gp": "TEXT",
        "sell_units_per_cycle": "INTEGER NOT NULL DEFAULT 1",
        "sell_quantity": "INTEGER",
        "sold_quantity": "INTEGER NOT NULL DEFAULT 0",
        "ingredients_json": "TEXT",
    }
    for column, definition in migrations.items():
        if column not in columns:
            conn.execute(f"ALTER TABLE helm_cycles ADD COLUMN {column} {definition}")


def _ensure_legacy_helm_buy_tranches_table(conn: sqlite3.Connection) -> None:
    """Ensure the pre-v4 Crafting tranche table exists before its migration."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS helm_buy_tranches (
            tranche_id INTEGER PRIMARY KEY AUTOINCREMENT,
            cycle_id TEXT NOT NULL REFERENCES helm_cycles(cycle_id) ON DELETE CASCADE,
            ingredient_item_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            total_cost_gp TEXT NOT NULL,
            bought_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE INDEX IF NOT EXISTS idx_helm_buy_tranches_cycle_ingredient
           ON helm_buy_tranches(cycle_id, ingredient_item_id, bought_at)"""
    )


def _apply_helm_schema_migrations(
    conn: sqlite3.Connection,
    *,
    current_version: int,
) -> None:
    """Apply versioned HELM migrations and update schema metadata atomically."""
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(helm_cycles)").fetchall()
    }
    if current_version >= HELM_SCHEMA_VERSION:
        if "cost_source" not in columns:
            raise RuntimeError(
                "HELM ledger schema metadata reports a version without cost_source."
            )
        if not _helm_cycle_reopen_ledger_ready(conn):
            raise RuntimeError(
                "HELM ledger schema metadata reports a version without a valid cycle reopen audit ledger."
            )
        return
    if "cost_source" not in columns:
        conn.execute(
            """ALTER TABLE helm_cycles ADD COLUMN cost_source TEXT NOT NULL
               DEFAULT 'UNKNOWN' CHECK(cost_source IN (
                   'FLIPPER_BUY_FILLS',
                   'CRAFTING_BUY_TRANCHES',
                   'MANUAL_BUY',
                   'MIXED',
                   'UNKNOWN'
               ))"""
        )
    _backfill_helm_crafting_cost_sources(conn)
    _create_helm_flipper_buy_ledger(conn)
    event_columns = {
        str(row["name"])
        for row in conn.execute(
            "PRAGMA table_info(helm_flipper_buy_fills)"
        ).fetchall()
    }
    if "evidence" not in event_columns:
        conn.execute(
            "ALTER TABLE helm_flipper_buy_fills ADD COLUMN evidence TEXT"
        )
    _migrate_helm_buy_tranches_v4(conn)
    _create_helm_cost_adjustments_ledger(conn)
    _create_helm_sell_ledger(conn)
    _create_helm_cycle_reopen_ledger(conn)
    cursor = conn.execute(
        """UPDATE helm_schema_versions SET version=?
           WHERE schema_name='helm_ledger' AND version=?""",
        (HELM_SCHEMA_VERSION, current_version),
    )
    if cursor.rowcount != 1:
        raise RuntimeError("HELM ledger schema version changed during migration.")


def _validate_helm_ledger_integrity(conn: sqlite3.Connection) -> None:
    """Validate all required ledger tables, triggers and foreign keys after migration."""
    if not _helm_flipper_buy_ledger_ready(conn):
        raise RuntimeError(
            "HELM ledger schema metadata reports a version without a valid Flipper BUY ledger."
        )
    if not _helm_buy_tranches_schema_is_current(conn):
        raise RuntimeError(
            "HELM ledger schema metadata reports an invalid Crafting BUY tranche ledger."
        )
    if not _helm_cost_adjustments_ready(conn):
        raise RuntimeError(
            "HELM ledger schema metadata reports an invalid cost adjustment ledger."
        )
    if not _helm_sell_ledger_ready(conn):
        raise RuntimeError(
            "HELM ledger schema metadata reports an invalid SELL ledger."
        )
    if not _helm_cycle_reopen_ledger_ready(conn):
        raise RuntimeError(
            "HELM ledger schema metadata reports an invalid cycle reopen audit ledger."
        )
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        raise RuntimeError("HELM ledger migration detected foreign-key violations.")


def init_helm_ledger(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
    """Create or migrate the HELM ledger using a versioned, atomic schema change."""
    path = Path(db_path).expanduser()
    with _connection(path) as conn:
        if _helm_ledger_schema_is_current(conn):
            return path

    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        current_version = _prepare_helm_schema_metadata(conn)
        _ensure_helm_cycles_table(conn)
        _ensure_legacy_helm_buy_tranches_table(conn)
        _apply_helm_schema_migrations(conn, current_version=current_version)
        _validate_helm_ledger_integrity(conn)
    return path


def _validate_helm_cycle_identity(
    *,
    cycle_id: str,
    account_id: str,
    opportunity_id: str,
    scanner: str,
    item_name: str,
) -> None:
    """Validate required identifiers and display metadata for a HELM cycle."""
    if scanner not in {"crafting", "flipper"}:
        raise ValueError("scanner must be crafting or flipper.")
    if not all(str(value).strip() for value in (cycle_id, account_id, opportunity_id)):
        raise ValueError("cycle_id, account_id and opportunity_id are required.")
    if not str(item_name).strip():
        raise ValueError("item_name is required.")


def _validate_helm_cycle_quantities(
    *,
    quantity: int,
    item_id: int | None,
    reserved_slots: int,
    sell_units_per_cycle: int,
) -> None:
    """Validate integer lot size, optional item ID, slot reservation and output yield."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    if item_id is not None and (
        isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 0
    ):
        raise ValueError("item_id must be a non-negative integer or None.")
    if isinstance(reserved_slots, bool) or not isinstance(reserved_slots, int) or reserved_slots < 1:
        raise ValueError("reserved_slots must be a positive integer.")
    if isinstance(sell_units_per_cycle, bool) or not isinstance(sell_units_per_cycle, int) or sell_units_per_cycle < 1:
        raise ValueError("sell_units_per_cycle must be a positive integer.")


def _helm_cycle_financial_values(
    *,
    predicted_cost_gp: Any,
    predicted_profit_gp: Any,
    sell_tax_percentage: Any,
    predicted_sell_price_gp: Any | None,
) -> tuple[Decimal, Decimal, Decimal, Decimal | None]:
    """Normalize and validate every monetary field before creating a HELM cycle."""
    cost = _decimal(predicted_cost_gp, field="predicted_cost_gp", positive=True)
    profit = _decimal(predicted_profit_gp, field="predicted_profit_gp")
    tax = _decimal(sell_tax_percentage, field="sell_tax_percentage", nonnegative=True)
    if tax > Decimal("100"):
        raise ValueError("sell_tax_percentage must be in the range 0..100.")
    sell_price = (
        _decimal(predicted_sell_price_gp, field="predicted_sell_price_gp", positive=True)
        if predicted_sell_price_gp is not None
        else None
    )
    return cost, profit, tax, sell_price


def _normalize_helm_ingredient(
    ingredient: Any,
    *,
    quantity: int,
    seen_item_ids: set[int],
) -> dict[str, Any]:
    """Validate one ingredient's identifier, quantity, ratio, and estimate."""
    if not isinstance(ingredient, dict):
        raise ValueError("Each Crafting ingredient must be an object.")
    item_id = ingredient.get("item_id")
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 0:
        raise ValueError("Ingredient item_id must be a non-negative integer.")
    if item_id in seen_item_ids:
        raise ValueError("Ingredient item_id values must be unique.")
    seen_item_ids.add(item_id)

    required_qty = ingredient.get("required_qty")
    if isinstance(required_qty, bool) or not isinstance(required_qty, int) or required_qty < 1:
        raise ValueError("Ingredient required_qty must be a positive integer.")
    item_name = str(ingredient.get("item_name", "")).strip()
    if not item_name:
        raise ValueError("Ingredient item_name is required.")
    ratio = _decimal(
        ingredient.get("qty_per_craft"),
        field="ingredient qty_per_craft",
        positive=True,
    )
    estimate_value = ingredient.get("est_unit_buy_price_gp")
    estimate = (
        _decimal(estimate_value, field="ingredient est_unit_buy_price_gp", nonnegative=True)
        if estimate_value is not None
        else None
    )
    if ratio != Decimal(required_qty) / Decimal(quantity):
        raise ValueError("Ingredient ratio does not match the planned batch quantity.")
    return {
        "item_id": item_id,
        "item_name": item_name,
        "required_qty": required_qty,
        "qty_per_craft": str(ratio),
        "est_unit_buy_price_gp": str(estimate) if estimate is not None else None,
    }


def _normalize_helm_cycle_ingredients(
    ingredients: list[dict[str, Any]] | None,
    *,
    scanner: str,
    quantity: int,
) -> list[dict[str, Any]] | None:
    """Validate and canonicalize the per-cycle Crafting shopping list."""
    if ingredients is None:
        return None
    if scanner != "crafting":
        raise ValueError("Only Crafting cycles can have ingredient shopping lists.")
    if not ingredients:
        raise ValueError("Crafting ingredient shopping list cannot be empty.")
    seen_item_ids: set[int] = set()
    return [
        _normalize_helm_ingredient(
            ingredient,
            quantity=quantity,
            seen_item_ids=seen_item_ids,
        )
        for ingredient in ingredients
    ]


def create_helm_cycle(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    account_id: str,
    opportunity_id: str,
    scanner: str,
    item_id: int | None,
    item_name: str,
    quantity: int,
    predicted_cost_gp: Any,
    predicted_profit_gp: Any,
    sell_tax_percentage: Any,
    reserved_slots: int = 1,
    started_at: str | None = None,
    predicted_sell_price_gp: Any | None = None,
    sell_units_per_cycle: int = 1,
    ingredients: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Record an accepted scanner opportunity as a manual, not automated, cycle."""
    _validate_helm_cycle_identity(
        cycle_id=cycle_id,
        account_id=account_id,
        opportunity_id=opportunity_id,
        scanner=scanner,
        item_name=item_name,
    )
    _validate_helm_cycle_quantities(
        quantity=quantity,
        item_id=item_id,
        reserved_slots=reserved_slots,
        sell_units_per_cycle=sell_units_per_cycle,
    )
    if scanner == "flipper" and sell_units_per_cycle != 1:
        raise ValueError("Flipper cycles must use sell_units_per_cycle=1.")
    normalized_ingredients = _normalize_helm_cycle_ingredients(
        ingredients,
        scanner=scanner,
        quantity=quantity,
    )
    cost, profit, tax_percentage, predicted_sell_price = _helm_cycle_financial_values(
        predicted_cost_gp=predicted_cost_gp,
        predicted_profit_gp=predicted_profit_gp,
        sell_tax_percentage=sell_tax_percentage,
        predicted_sell_price_gp=predicted_sell_price_gp,
    )
    timestamp = utc_timestamp(started_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute(
            """INSERT INTO helm_cycles (
                cycle_id,account_id,opportunity_id,scanner,item_id,item_name,quantity,
                predicted_cost_gp,predicted_profit_gp,sell_tax_percentage,reserved_slots,
                started_at,status,phase_changed_at,predicted_sell_price_gp,sell_units_per_cycle,ingredients_json
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,?,?)""",
            (
                cycle_id,
                account_id,
                opportunity_id,
                scanner,
                item_id,
                str(item_name).strip(),
                quantity,
                str(cost),
                str(profit),
                str(tax_percentage),
                reserved_slots,
                timestamp,
                timestamp,
                str(predicted_sell_price) if predicted_sell_price is not None else None,
                sell_units_per_cycle,
                json.dumps(normalized_ingredients, ensure_ascii=False, separators=(",", ":"))
                if normalized_ingredients is not None
                else None,
            ),
        )
    return get_helm_cycle(cycle_id, db_path=db_path)


def edit_active_helm_cycle_buy_plan(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    expected_quantity: int,
    quantity: int,
) -> dict[str, Any]:
    """Correct an ACTIVE BUY target and its Crafting requirements atomically."""
    for value, field in ((expected_quantity, "expected_quantity"), (quantity, "quantity")):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field} must be a positive integer.")
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?", (cycle_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] != "ACTIVE" or str(row["phase"] or "BUY") != "BUY":
            raise CycleConflictError("Only an ACTIVE cycle in BUY can be corrected.")
        previous_quantity = int(row["quantity"])
        if previous_quantity != expected_quantity:
            raise CycleConflictError("Cycle quantity changed; reload and retry.")
        previous_filled = int(row["filled_quantity"] or 0)
        if quantity < previous_filled:
            raise ValueError("quantity cannot be lower than the already filled BUY quantity.")

        normalized_ingredients: list[dict[str, Any]] | None = None
        new_filled = previous_filled
        if row["ingredients_json"] is not None:
            ingredients = _parse_cycle_ingredients(row)
            if ingredients is None:
                raise ValueError("Crafting ingredient metadata is unavailable.")
            progress = _component_buy_progress(conn, cycle_id)
            normalized_ingredients = []
            new_filled = quantity
            for ingredient in ingredients:
                item_id = int(ingredient["item_id"])
                stored_ratio = _decimal(
                    ingredient.get("qty_per_craft"),
                    field="ingredient qty_per_craft",
                    positive=True,
                )
                previous_required = int(ingredient["required_qty"])
                ratio = Decimal(previous_required) / Decimal(previous_quantity)
                if stored_ratio != ratio:
                    raise ValueError("Crafting ingredient ratio does not match its current plan.")
                required_qty = int(
                    (
                        Decimal(previous_required)
                        * Decimal(quantity)
                        / Decimal(previous_quantity)
                    ).to_integral_value(rounding=ROUND_CEILING)
                )
                bought_qty, _ = progress.get(item_id, (0, Decimal("0")))
                if bought_qty > required_qty:
                    raise ValueError(
                        "New ingredient requirements cannot be lower than quantities already bought."
                    )
                possible_crafts = (bought_qty * quantity) // required_qty
                new_filled = min(new_filled, possible_crafts)
                normalized = dict(ingredient)
                normalized["required_qty"] = required_qty
                normalized["qty_per_craft"] = str(
                    Decimal(required_qty) / Decimal(quantity)
                )
                normalized_ingredients.append(normalized)
            if new_filled < previous_filled:
                raise ValueError(
                    "New ingredient requirements cannot reduce already filled Crafting quantity."
                )

        ratio = Decimal(quantity) / Decimal(previous_quantity)
        predicted_cost = Decimal(str(row["predicted_cost_gp"])) * ratio
        predicted_profit = Decimal(str(row["predicted_profit_gp"])) * ratio
        ingredients_json = (
            json.dumps(normalized_ingredients, ensure_ascii=False, separators=(",", ":"))
            if normalized_ingredients is not None
            else None
        )
        cursor = conn.execute(
            """UPDATE helm_cycles
               SET quantity=?,filled_quantity=?,predicted_cost_gp=?,predicted_profit_gp=?,ingredients_json=?
               WHERE cycle_id=? AND status='ACTIVE' AND phase='BUY'
                 AND quantity=? AND filled_quantity=? AND ingredients_json IS ?
                 AND actual_cost_gp IS ? AND predicted_cost_gp=? AND predicted_profit_gp=?""",
            (
                quantity,
                new_filled,
                str(predicted_cost),
                str(predicted_profit),
                ingredients_json,
                cycle_id,
                previous_quantity,
                previous_filled,
                row["ingredients_json"],
                row["actual_cost_gp"],
                row["predicted_cost_gp"],
                row["predicted_profit_gp"],
            ),
        )
        if cursor.rowcount != 1:
            raise CycleConflictError("Cycle changed while correcting the BUY plan; reload and retry.")
    return get_helm_cycle(cycle_id, db_path=db_path)



def _parse_cycle_ingredients(row: sqlite3.Row | dict[str, Any]) -> list[dict[str, Any]] | None:
    """Decode optional Crafting metadata; None preserves legacy cycle behavior."""
    raw = row["ingredients_json"]
    if raw is None:
        return None
    try:
        ingredients = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Crafting cycle has invalid ingredients_json metadata.") from exc
    if not isinstance(ingredients, list) or not ingredients:
        raise ValueError("Crafting cycle has invalid ingredients_json metadata.")
    return ingredients


def _component_buy_progress(
    conn: sqlite3.Connection,
    cycle_id: str,
) -> dict[int, tuple[int, Decimal]]:
    """Aggregate actual component quantities and Decimal tranche costs."""
    rows = conn.execute(
        """SELECT ingredient_item_id,quantity,total_cost_gp
           FROM helm_buy_tranches WHERE cycle_id=? ORDER BY tranche_id""",
        (cycle_id,),
    ).fetchall()
    progress: dict[int, tuple[int, Decimal]] = {}
    for tranche in rows:
        item_id = int(tranche["ingredient_item_id"])
        prior_qty, prior_cost = progress.get(item_id, (0, Decimal("0")))
        progress[item_id] = (
            prior_qty + int(tranche["quantity"]),
            prior_cost + Decimal(str(tranche["total_cost_gp"])),
        )
    return progress


def _component_cogs_consumed(
    row: sqlite3.Row | dict[str, Any],
    progress: dict[int, tuple[int, Decimal]],
) -> Decimal:
    """Value the ingredient quantities consumed by the crafts actually produced."""
    ingredients = _parse_cycle_ingredients(row)
    if ingredients is None:
        return Decimal("0")
    planned_crafts = int(row["quantity"])
    produced_crafts = int(row["filled_quantity"] or 0)
    if planned_crafts < 1 or produced_crafts < 0 or produced_crafts > planned_crafts:
        raise ValueError("Crafting cycle has invalid planned or produced craft quantity.")
    if produced_crafts == 0:
        return Decimal("0")

    consumed_cost = Decimal("0")
    for ingredient in ingredients:
        item_id = int(ingredient["item_id"])
        required_qty = int(ingredient["required_qty"])
        bought_qty, bought_cost = progress.get(item_id, (0, Decimal("0")))
        consumed_qty = Decimal(required_qty) * Decimal(produced_crafts) / Decimal(planned_crafts)
        if consumed_qty == 0:
            continue
        if bought_qty <= 0 or consumed_qty > Decimal(bought_qty):
            raise ValueError("Recorded ingredient BUY quantities do not cover produced Crafting output.")
        consumed_cost += bought_cost * consumed_qty / Decimal(bought_qty)
    return consumed_cost


def _add_helm_cycle_component_buy(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_cost: Decimal,
    ingredient_item_id: int | None,
    occurred_at: str | None,
    recorded_at: str,
) -> None:
    """Record a component-specific BUY and recalculate cycle COGS and craft capacity."""
    ingredients = _parse_cycle_ingredients(row)
    if ingredients is None:
        raise ValueError("Crafting ingredient metadata is unavailable.")
    if ingredient_item_id is None:
        if len(ingredients) != 1:
            raise ValueError("ingredient_item_id is required for multi-component Crafting cycles.")
        ingredient_item_id = int(ingredients[0]["item_id"])
    selected = next(
        (item for item in ingredients if int(item["item_id"]) == ingredient_item_id),
        None,
    )
    if selected is None:
        raise ValueError("ingredient_item_id is not part of this Crafting cycle.")
    occurred_at = _normalize_flipper_fill_time(
        occurred_at,
        started_at=str(row["started_at"]),
        recorded_at=recorded_at,
    )
    if row["cost_source"] == "UNKNOWN":
        existing_tranches = conn.execute(
            "SELECT COUNT(*) FROM helm_buy_tranches WHERE cycle_id=?",
            (cycle_id,),
        ).fetchone()[0]
        if (
            int(row["filled_quantity"] or 0) > 0
            or row["actual_cost_gp"] is not None
            or int(existing_tranches) > 0
        ):
            raise CycleConflictError(
                "Legacy Crafting BUY history is UNKNOWN; reconcile it before recording another BUY."
            )
    before = _component_buy_progress(conn, cycle_id)
    bought_qty, _ = before.get(ingredient_item_id, (0, Decimal("0")))
    required_qty = int(selected["required_qty"])
    if bought_qty + quantity > required_qty:
        raise ValueError("Partial BUY quantity exceeds the remaining ingredient requirement.")
    conn.execute(
        """INSERT INTO helm_buy_tranches (
               cycle_id,ingredient_item_id,quantity,total_cost_gp,bought_at,
               recorded_at,provenance
           ) VALUES (?,?,?,?,?,?,'OBSERVED_BUY')""",
        (
            cycle_id,
            ingredient_item_id,
            quantity,
            str(total_cost),
            occurred_at,
            recorded_at,
        ),
    )
    after = _component_buy_progress(conn, cycle_id)
    total_cost_gp = sum(
        (component_cost for _, component_cost in after.values()),
        Decimal("0"),
    )
    achievable_crafts = int(row["quantity"])
    for ingredient in ingredients:
        current_qty, _ = after.get(int(ingredient["item_id"]), (0, Decimal("0")))
        achievable_crafts = min(
            achievable_crafts,
            (current_qty * int(row["quantity"])) // int(ingredient["required_qty"]),
        )
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET filled_quantity=?,actual_cost_gp=?,cost_source='CRAFTING_BUY_TRANCHES'
           WHERE cycle_id=? AND status='ACTIVE' AND phase='BUY' AND filled_quantity=?
             AND actual_cost_gp IS ? AND cost_source IN ('UNKNOWN','CRAFTING_BUY_TRANCHES')""",
        (
            achievable_crafts,
            str(total_cost_gp),
            cycle_id,
            row["filled_quantity"],
            row["actual_cost_gp"],
        ),
    )
    if cursor.rowcount != 1:
        raise ValueError("Cycle changed while recording the component BUY.")


def _hydrate_helm_cycle(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
) -> dict[str, Any]:
    """Attach per-ingredient BUY progress while leaving old cycles untouched."""
    result = dict(row)
    if result.pop("ingredients_json", None) is None:
        result["ingredients"] = None
        return result
    ingredients = _parse_cycle_ingredients(row)
    if ingredients is None:
        result["ingredients"] = None
        return result
    progress = _component_buy_progress(conn, str(result["cycle_id"]))
    hydrated: list[dict[str, Any]] = []
    for ingredient in ingredients:
        item_id = int(ingredient["item_id"])
        bought_qty, realized_cost = progress.get(item_id, (0, Decimal("0")))
        required_qty = int(ingredient["required_qty"])
        hydrated.append({
            **ingredient,
            "bought_qty": bought_qty,
            "remaining_qty": max(0, required_qty - bought_qty),
            "realized_buy_cost_gp": str(realized_cost),
            "avg_unit_buy_price_gp": (
                str(realized_cost / Decimal(bought_qty)) if bought_qty > 0 else None
            ),
        })
    result["ingredients"] = hydrated
    result["buy_tranches"] = [
        dict(tranche)
        for tranche in conn.execute(
            """SELECT tranche_id,ingredient_item_id,quantity,total_cost_gp,
                      bought_at,recorded_at,provenance,reason,evidence,idempotency_key
               FROM helm_buy_tranches WHERE cycle_id=? ORDER BY tranche_id""",
            (str(result["cycle_id"]),),
        ).fetchall()
    ]
    return result


def _normalize_buy_fill_idempotency_key(value: str | None) -> str:
    """Normalize a cycle-scoped idempotency key or create one for legacy clients."""
    if value is None:
        return uuid4().hex
    if not isinstance(value, str):
        raise ValueError("idempotency_key must be a string.")
    normalized = value.strip()
    if not normalized or len(normalized) > 128:
        raise ValueError("idempotency_key must contain 1..128 non-whitespace characters.")
    return normalized


def _flipper_buy_ledger_snapshot(
    conn: sqlite3.Connection,
    cycle_id: str,
) -> tuple[int, Decimal, set[str]]:
    """Return the quantity, exact Decimal cost and event sources for one Flipper cycle."""
    rows = conn.execute(
        """SELECT quantity,total_cost_gp,event_source
           FROM helm_flipper_buy_fills WHERE cycle_id=?
           ORDER BY recorded_at,fill_id""",
        (cycle_id,),
    ).fetchall()
    total_quantity = 0
    total_cost = Decimal("0")
    event_sources: set[str] = set()
    allowed_sources = {"OBSERVED_FILL", "MANUAL_ENTRY", "LEGACY_RECONCILIATION"}
    for fill in rows:
        quantity_value = fill["quantity"]
        if type(quantity_value) is not int or quantity_value <= 0:
            raise RuntimeError("Flipper BUY ledger contains an invalid quantity.")
        try:
            cost_value = Decimal(str(fill["total_cost_gp"]))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise RuntimeError("Flipper BUY ledger contains an invalid Decimal cost.") from exc
        if not cost_value.is_finite() or cost_value < 0:
            raise RuntimeError("Flipper BUY ledger contains an invalid Decimal cost.")
        source = str(fill["event_source"])
        if source not in allowed_sources:
            raise RuntimeError("Flipper BUY ledger contains an unsupported event source.")
        total_quantity += quantity_value
        total_cost += cost_value
        event_sources.add(source)
    return total_quantity, total_cost, event_sources


def _flipper_buy_cost_source(event_sources: set[str]) -> str:
    """Derive cycle-level cost provenance from the recorded BUY event types."""
    has_manual = "MANUAL_ENTRY" in event_sources
    has_flipper_fill = bool(event_sources & {"OBSERVED_FILL", "LEGACY_RECONCILIATION"})
    if has_manual and has_flipper_fill:
        return "MIXED"
    if has_manual:
        return "MANUAL_BUY"
    if has_flipper_fill:
        return "FLIPPER_BUY_FILLS"
    return "UNKNOWN"


def _normalize_flipper_fill_time(
    occurred_at: str | None,
    *,
    started_at: str,
    recorded_at: str,
) -> str:
    """Normalize an event time and ensure it is within the cycle's chronology."""
    normalized_occurred_at = utc_timestamp(occurred_at) if occurred_at is not None else recorded_at
    normalized_started_at = utc_timestamp(started_at)
    occurred_dt = datetime.fromisoformat(normalized_occurred_at.replace("Z", "+00:00"))
    started_dt = datetime.fromisoformat(normalized_started_at.replace("Z", "+00:00"))
    recorded_dt = datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
    if occurred_dt < started_dt:
        raise ValueError("BUY fill occurred_at cannot precede the cycle start.")
    if occurred_dt > recorded_dt:
        raise ValueError("BUY fill occurred_at cannot be in the future.")
    return normalized_occurred_at


def _flipper_buy_fill_is_duplicate(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
    idempotency_key: str,
    quantity: int,
    total_cost: Decimal,
    occurred_at: str | None,
    event_source: str = "OBSERVED_FILL",
    reason: str | None = None,
    evidence: str | None = None,
) -> bool:
    """Return whether an identical event already exists for the idempotency key."""
    existing = conn.execute(
        """SELECT quantity,total_cost_gp,occurred_at,reason,evidence
           FROM helm_flipper_buy_fills
           WHERE cycle_id=? AND event_source=? AND idempotency_key=?""",
        (cycle_id, event_source, idempotency_key),
    ).fetchone()
    if existing is None:
        return False

    same_event_time = existing["occurred_at"] == occurred_at
    if event_source == "OBSERVED_FILL" and occurred_at is None:
        same_event_time = True
    same_payload = (
        int(existing["quantity"]) == quantity
        and Decimal(str(existing["total_cost_gp"])) == total_cost
        and same_event_time
        and existing["reason"] == reason
        and existing["evidence"] == evidence
    )
    if not same_payload:
        raise CycleConflictError(
            "Idempotency key was already used with different BUY event data."
        )
    return True


def _validate_flipper_cycle_aggregates(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
) -> tuple[int, Decimal, set[str]]:
    """Require the Flipper aggregates and provenance to match recorded events."""
    filled_quantity, actual_cost, event_sources = _flipper_buy_ledger_snapshot(
        conn, cycle_id
    )
    if not event_sources:
        if row["cost_source"] != "UNKNOWN":
            raise RuntimeError(
                "Flipper cycle provenance declares BUY fills, but its event ledger is empty."
            )
        if row["filled_quantity"] is None or int(row["filled_quantity"]) != 0:
            raise CycleConflictError(
                "Legacy Flipper BUY history is UNKNOWN; reconcile it before recording another fill."
            )
        if row["actual_cost_gp"] is not None:
            raise CycleConflictError(
                "Legacy Flipper BUY history is UNKNOWN; reconcile it before recording another fill."
            )
        return filled_quantity, actual_cost, event_sources

    if row["filled_quantity"] is None or int(row["filled_quantity"]) != filled_quantity:
        raise RuntimeError(
            "Flipper BUY ledger quantity does not match its cycle aggregate."
        )
    if row["actual_cost_gp"] is None:
        raise RuntimeError("Flipper BUY ledger cost does not match its cycle aggregate.")

    try:
        aggregate_cost = Decimal(str(row["actual_cost_gp"]))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise RuntimeError(
            "Flipper cycle contains an invalid aggregate Decimal cost."
        ) from exc
    if not aggregate_cost.is_finite() or aggregate_cost != actual_cost:
        raise RuntimeError("Flipper BUY ledger cost does not match its cycle aggregate.")

    expected_source = _flipper_buy_cost_source(event_sources)
    if row["cost_source"] != expected_source:
        raise RuntimeError(
            "Flipper BUY ledger provenance does not match its cycle aggregate."
        )
    return filled_quantity, actual_cost, event_sources


def _insert_flipper_buy_fill(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_cost: Decimal,
    idempotency_key: str,
    occurred_at: str | None,
    previous_quantity: int,
    previous_cost: Decimal,
    previous_sources: set[str],
    event_source: str = "OBSERVED_FILL",
    reason: str | None = None,
    evidence: str | None = None,
) -> None:
    """Insert one event and CAS-update its compatibility aggregates atomically."""
    recorded_at = utc_timestamp()
    if event_source == "LEGACY_RECONCILIATION" and occurred_at is None:
        normalized_occurred_at = None
    else:
        normalized_occurred_at = _normalize_flipper_fill_time(
            occurred_at,
            started_at=str(row["started_at"]),
            recorded_at=recorded_at,
        )
    conn.execute(
        """INSERT INTO helm_flipper_buy_fills (
            fill_id,cycle_id,quantity,total_cost_gp,occurred_at,recorded_at,
            event_source,reason,evidence,idempotency_key
        ) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            uuid4().hex,
            cycle_id,
            quantity,
            str(total_cost),
            normalized_occurred_at,
            recorded_at,
            event_source,
            reason,
            evidence,
            idempotency_key,
        ),
    )
    next_sources = previous_sources | {event_source}
    next_cost_source = _flipper_buy_cost_source(next_sources)
    next_cost = previous_cost + total_cost
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET filled_quantity=?,actual_cost_gp=?,cost_source=?
           WHERE cycle_id=? AND scanner='flipper' AND status='ACTIVE' AND phase IS ?
             AND filled_quantity IS ? AND actual_cost_gp IS ?
             AND cost_source=? AND quantity=?""",
        (
            previous_quantity + quantity,
            str(next_cost),
            next_cost_source,
            cycle_id,
            row["phase"],
            row["filled_quantity"],
            row["actual_cost_gp"],
            row["cost_source"],
            row["quantity"],
        ),
    )
    if cursor.rowcount != 1:
        raise CycleConflictError("Cycle changed while recording the partial BUY.")


def _add_helm_flipper_buy_fill(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_cost: Decimal,
    occurred_at: str | None,
    idempotency_key: str | None,
) -> None:
    """Validate, deduplicate and record one observed Flipper BUY event."""
    normalized_key = _normalize_buy_fill_idempotency_key(idempotency_key)
    if _flipper_buy_fill_is_duplicate(
        conn,
        cycle_id=cycle_id,
        idempotency_key=normalized_key,
        quantity=quantity,
        total_cost=total_cost,
        occurred_at=occurred_at,
    ):
        return
    if row["status"] != "ACTIVE":
        raise ValueError("Partial BUY fills are allowed only for ACTIVE cycles.")
    if str(row["phase"] or "BUY") != "BUY":
        raise ValueError("Partial BUY fills are allowed only during the BUY phase.")

    previous_quantity, previous_cost, previous_sources = (
        _validate_flipper_cycle_aggregates(conn, row, cycle_id=cycle_id)
    )
    if previous_quantity + quantity > int(row["quantity"]):
        raise ValueError("Partial BUY quantity exceeds the outstanding BUY quantity.")

    _insert_flipper_buy_fill(
        conn,
        row,
        cycle_id=cycle_id,
        quantity=quantity,
        total_cost=total_cost,
        idempotency_key=normalized_key,
        occurred_at=occurred_at,
        previous_quantity=previous_quantity,
        previous_cost=previous_cost,
        previous_sources=previous_sources,
    )


def _add_non_flipper_partial_fill(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_cost: Decimal,
    ingredient_item_id: int | None,
    occurred_at: str | None,
    recorded_at: str,
) -> None:
    """Preserve the existing non-Flipper and Crafting partial BUY behavior."""
    if row["status"] != "ACTIVE":
        raise ValueError("Partial BUY fills are allowed only for ACTIVE cycles.")
    if str(row["phase"] or "BUY") != "BUY":
        raise ValueError("Partial BUY fills are allowed only during the BUY phase.")
    if total_cost <= 0:
        raise ValueError("total_cost_gp must be greater than zero.")

    if row["scanner"] == "crafting" and row["ingredients_json"] is not None:
        if ingredient_item_id is not None and (
            isinstance(ingredient_item_id, bool)
            or not isinstance(ingredient_item_id, int)
            or ingredient_item_id < 0
        ):
            raise ValueError("ingredient_item_id must be a non-negative integer.")
        _add_helm_cycle_component_buy(
            conn,
            row,
            cycle_id=cycle_id,
            quantity=quantity,
            total_cost=total_cost,
            ingredient_item_id=ingredient_item_id,
            occurred_at=occurred_at,
            recorded_at=recorded_at,
        )
        return

    filled_quantity = int(row["filled_quantity"] or 0)
    if filled_quantity + quantity > int(row["quantity"]):
        raise ValueError("Partial BUY quantity exceeds the outstanding BUY quantity.")
    previous_cost = (
        Decimal(str(row["actual_cost_gp"]))
        if row["actual_cost_gp"] is not None
        else Decimal("0")
    )
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET filled_quantity=?,actual_cost_gp=?
           WHERE cycle_id=? AND status='ACTIVE' AND phase='BUY' AND filled_quantity=?""",
        (
            filled_quantity + quantity,
            str(previous_cost + total_cost),
            cycle_id,
            filled_quantity,
        ),
    )
    if cursor.rowcount != 1:
        raise ValueError("Cycle changed while recording the partial BUY.")


def add_helm_cycle_partial_fill(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    quantity: int,
    total_cost_gp: Any,
    ingredient_item_id: int | None = None,
    occurred_at: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Record a Flipper BUY fill event or an existing Crafting BUY tranche."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("Partial BUY quantity must be a positive integer.")
    total_cost = _decimal(total_cost_gp, field="total_cost_gp", nonnegative=True)
    requested_occurred_at = utc_timestamp(occurred_at) if occurred_at is not None else None
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?", (cycle_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        recorded_at = utc_timestamp()
        if row["scanner"] == "flipper":
            _add_helm_flipper_buy_fill(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                total_cost=total_cost,
                occurred_at=requested_occurred_at,
                idempotency_key=idempotency_key,
            )
        else:
            _add_non_flipper_partial_fill(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                total_cost=total_cost,
                ingredient_item_id=ingredient_item_id,
                occurred_at=requested_occurred_at,
                recorded_at=recorded_at,
            )
    return get_helm_cycle(cycle_id, db_path=db_path)


def _validate_helm_cycle_sell_transition(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    allow_partial: bool,
) -> None:
    """Reject invalid transitions before moving an active cycle into SELL."""
    if not isinstance(allow_partial, bool):
        raise ValueError("allow_partial must be a boolean.")
    if row["scanner"] == "flipper" and int(row["sell_units_per_cycle"] or 1) != 1:
        raise ValueError("Flipper cycles must use sell_units_per_cycle=1.")
    if str(row["phase"] or "BUY") != "BUY":
        raise ValueError("Cycle is already in the SELL phase.")
    if row["scanner"] != "crafting" or row["ingredients_json"] is None:
        return
    ingredients = _parse_cycle_ingredients(row)
    if ingredients is None:
        return
    progress = _component_buy_progress(conn, cycle_id)
    incomplete = any(
        progress.get(int(ingredient["item_id"]), (0, Decimal("0")))[0]
        < int(ingredient["required_qty"])
        for ingredient in ingredients
    )
    if incomplete and not allow_partial:
        raise ValueError(
            "Crafting ingredients are incomplete; explicit allow_partial confirmation is required."
        )


def _helm_cycle_sell_quantity(
    row: sqlite3.Row,
    quantity: int | None,
    filled_quantity: int,
) -> int:
    """Return and validate a SELL quantity within the actual available output."""
    if filled_quantity < 1:
        raise ValueError("Record at least one actual BUY fill before moving to SELL.")
    max_sell_quantity = filled_quantity * int(row["sell_units_per_cycle"] or 1)
    sell_quantity = max_sell_quantity if quantity is None else quantity
    if (
        isinstance(sell_quantity, bool)
        or not isinstance(sell_quantity, int)
        or sell_quantity < 1
    ):
        raise ValueError("sell quantity must be a positive integer.")
    if sell_quantity > max_sell_quantity:
        raise ValueError("sell quantity cannot exceed the actual BUY output quantity.")
    return sell_quantity


def advance_helm_cycle_to_sell(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    sell_price_gp: Any,
    quantity: int | None = None,
    phase_changed_at: str | None = None,
    allow_partial: bool = False,
) -> dict[str, Any]:
    """Record the operator's manual transition from BUY to SELL."""
    sell_price = _decimal(sell_price_gp, field="sell_price_gp", positive=True)
    timestamp = utc_timestamp(phase_changed_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?", (cycle_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] != "ACTIVE":
            raise ValueError("Only an ACTIVE cycle can move to SELL.")
        _validate_helm_cycle_sell_transition(
            conn,
            row,
            cycle_id=cycle_id,
            allow_partial=allow_partial,
        )
        filled_quantity = int(row["filled_quantity"] or 0)
        sell_quantity = _helm_cycle_sell_quantity(row, quantity, filled_quantity)
        cursor = conn.execute(
            """UPDATE helm_cycles
               SET phase='SELL',phase_changed_at=?,sell_price_gp=?,sell_quantity=?
               WHERE cycle_id=? AND status='ACTIVE' AND phase IS ?
                 AND quantity IS ? AND filled_quantity IS ? AND sold_quantity IS ?
                 AND sell_quantity IS ? AND phase_changed_at IS ? AND sell_price_gp IS ?
                 AND ingredients_json IS ?""",
            (
                timestamp,
                str(sell_price),
                sell_quantity,
                cycle_id,
                row["phase"],
                row["quantity"],
                row["filled_quantity"],
                row["sold_quantity"],
                row["sell_quantity"],
                row["phase_changed_at"],
                row["sell_price_gp"],
                row["ingredients_json"],
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("Cycle changed while advancing to SELL.")
    return get_helm_cycle(cycle_id, db_path=db_path)


def _elapsed_hours(started_at: str, closed_at: str) -> Decimal:
    start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    end = datetime.fromisoformat(closed_at.replace("Z", "+00:00"))
    elapsed = end - start
    seconds = (
        Decimal(elapsed.days * 86400 + elapsed.seconds)
        + Decimal(elapsed.microseconds) / Decimal("1000000")
    )
    if seconds < 0:
        raise ValueError("closed_at cannot precede started_at.")
    return seconds / Decimal("3600")


def _required_buy_idempotency_key(value: str | None) -> str:
    """Validate an explicit idempotency key for operator-entered BUY events."""
    if value is None:
        raise ValueError("idempotency_key is required.")
    return _normalize_buy_fill_idempotency_key(value)


def _normalize_legacy_reconciliation_time(
    occurred_at: str | None,
    *,
    recorded_at: str,
) -> str | None:
    """Normalize a known historical event time without imposing cycle-start chronology."""
    if occurred_at is None:
        return None
    normalized = utc_timestamp(occurred_at)
    event_time = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    registration_time = datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
    if event_time > registration_time:
        raise ValueError("Historical event time cannot be later than its UTC registration time.")
    return normalized


def add_helm_flipper_manual_buy(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    quantity: int,
    total_cost_gp: Any,
    occurred_at: str,
    reason: str,
    idempotency_key: str,
) -> dict[str, Any]:
    """Append one operator-confirmed Flipper MANUAL_ENTRY BUY event."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("Manual BUY quantity must be a positive integer.")
    total_cost = _decimal(total_cost_gp, field="total_cost_gp", nonnegative=True)
    normalized_reason = reason.strip() if isinstance(reason, str) else ""
    if not normalized_reason:
        raise ValueError("reason is required for a manual BUY.")
    normalized_key = _required_buy_idempotency_key(idempotency_key)
    init_helm_ledger(db_path)

    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?",
            (cycle_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        recorded_at = utc_timestamp()
        normalized_occurred_at = _normalize_flipper_fill_time(
            occurred_at,
            started_at=str(row["started_at"]),
            recorded_at=recorded_at,
        )
        if row["scanner"] != "flipper":
            raise ValueError("MANUAL_BUY is supported only for Flipper cycles.")

        duplicate = _flipper_buy_fill_is_duplicate(
            conn,
            cycle_id=cycle_id,
            idempotency_key=normalized_key,
            quantity=quantity,
            total_cost=total_cost,
            occurred_at=normalized_occurred_at,
            event_source="MANUAL_ENTRY",
            reason=normalized_reason,
        )
        if not duplicate:
            if row["status"] != "ACTIVE":
                raise ValueError("Manual BUY is allowed only for ACTIVE cycles.")
            if str(row["phase"] or "BUY") != "BUY":
                raise ValueError("Manual BUY is allowed only during the BUY phase.")
            previous_quantity, previous_cost, previous_sources = (
                _validate_flipper_cycle_aggregates(conn, row, cycle_id=cycle_id)
            )
            if previous_quantity + quantity > int(row["quantity"]):
                raise ValueError("Manual BUY quantity exceeds the remaining cycle quantity.")
            _insert_flipper_buy_fill(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                total_cost=total_cost,
                idempotency_key=normalized_key,
                occurred_at=normalized_occurred_at,
                previous_quantity=previous_quantity,
                previous_cost=previous_cost,
                previous_sources=previous_sources,
                event_source="MANUAL_ENTRY",
                reason=normalized_reason,
            )
    return get_helm_cycle(cycle_id, db_path=db_path)


def _reconcile_flipper_cycle_buy(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_cost: Decimal,
    occurred_at: str | None,
    recorded_at: str,
    reason: str,
    evidence: str,
    idempotency_key: str,
    complete: bool,
) -> None:
    """Append one evidence-backed Flipper reconciliation and optionally finalize."""
    duplicate = _flipper_buy_fill_is_duplicate(
        conn,
        cycle_id=cycle_id,
        idempotency_key=idempotency_key,
        quantity=quantity,
        total_cost=total_cost,
        occurred_at=occurred_at,
        event_source="LEGACY_RECONCILIATION",
        reason=reason,
        evidence=evidence,
    )
    if not duplicate:
        if row["cost_source"] != "UNKNOWN":
            raise CycleConflictError(
                "BUY reconciliation is allowed only while cost_source is UNKNOWN."
            )
        existing_quantity, existing_cost, _ = _flipper_buy_ledger_snapshot(
            conn, cycle_id
        )
        if existing_quantity + quantity > int(row["quantity"]):
            raise ValueError("Reconciled BUY quantity exceeds the planned cycle quantity.")
        if existing_quantity + quantity > int(row["filled_quantity"] or 0):
            raise ValueError(
                "Reconciled BUY quantity exceeds the legacy recorded fill quantity."
            )
        if row["actual_cost_gp"] is not None:
            legacy_cost = _decimal(
                row["actual_cost_gp"],
                field="legacy actual BUY cost",
                nonnegative=True,
            )
            if existing_cost + total_cost > legacy_cost:
                raise ValueError(
                    "Reconciled BUY cost exceeds the legacy recorded actual cost."
                )
        conn.execute(
            """INSERT INTO helm_flipper_buy_fills (
                fill_id,cycle_id,quantity,total_cost_gp,occurred_at,recorded_at,
                event_source,reason,evidence,idempotency_key
            ) VALUES (?,?,?,?,?,?,'LEGACY_RECONCILIATION',?,?,?)""",
            (
                uuid4().hex,
                cycle_id,
                quantity,
                str(total_cost),
                occurred_at,
                recorded_at,
                reason,
                evidence,
                idempotency_key,
            ),
        )

    total_quantity, ledger_cost, event_sources = _flipper_buy_ledger_snapshot(
        conn, cycle_id
    )
    if total_quantity > int(row["quantity"]):
        raise ValueError("Reconciled BUY quantity exceeds the planned cycle quantity.")
    if complete and row["cost_source"] == "UNKNOWN":
        _finalize_flipper_reconciliation(
            conn,
            row,
            cycle_id=cycle_id,
            total_quantity=total_quantity,
            ledger_cost=ledger_cost,
            event_sources=event_sources,
        )


def _finalize_flipper_reconciliation(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    total_quantity: int,
    ledger_cost: Decimal,
    event_sources: set[str],
) -> None:
    """Promote a Flipper cycle only after its complete legacy totals reconcile."""
    expected_quantity = int(row["filled_quantity"] or 0)
    if total_quantity != expected_quantity:
        raise ValueError(
            "Reconciliation is incomplete: event quantity does not match the legacy cycle quantity."
        )
    if row["actual_cost_gp"] is None and row["status"] != "ACTIVE":
        raise ValueError(
            "A closed legacy cycle without a recorded actual cost cannot be finalized by BUY reconciliation."
        )
    if row["actual_cost_gp"] is not None:
        expected_cost = _decimal(
            row["actual_cost_gp"],
            field="legacy actual BUY cost",
            nonnegative=True,
        )
        if ledger_cost != expected_cost:
            raise ValueError(
                "Reconciliation is incomplete: event cost does not match the legacy cycle cost."
            )
    confirmed_cost = (
        str(ledger_cost)
        if row["actual_cost_gp"] is None
        else str(row["actual_cost_gp"])
    )
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET actual_cost_gp=?,cost_source=?
           WHERE cycle_id=? AND status=? AND cost_source='UNKNOWN'
             AND filled_quantity IS ? AND actual_cost_gp IS ?""",
        (
            confirmed_cost,
            _flipper_buy_cost_source(event_sources),
            cycle_id,
            row["status"],
            row["filled_quantity"],
            row["actual_cost_gp"],
        ),
    )
    if cursor.rowcount != 1:
        raise CycleConflictError(
            "Cycle changed while finalizing Flipper reconciliation."
        )


def _crafting_reconciliation_ingredient(
    row: sqlite3.Row,
    ingredient_item_id: int | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve the requested component from the cycle's stored recipe metadata."""
    if (
        isinstance(ingredient_item_id, bool)
        or not isinstance(ingredient_item_id, int)
        or ingredient_item_id < 0
    ):
        raise ValueError(
            "ingredient_item_id is required to reconcile a Crafting component BUY."
        )
    ingredients = _parse_cycle_ingredients(row)
    if ingredients is None:
        raise ValueError(
            "Crafting ingredient metadata is unavailable; component cost cannot be assigned."
        )
    selected = next(
        (
            ingredient
            for ingredient in ingredients
            if int(ingredient["item_id"]) == ingredient_item_id
        ),
        None,
    )
    if selected is None:
        raise ValueError("ingredient_item_id is not part of this Crafting cycle.")
    return ingredients, selected


def _crafting_reconciliation_duplicate(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
    ingredient_item_id: int,
    quantity: int,
    total_cost: Decimal,
    occurred_at: str | None,
    reason: str,
    evidence: str,
    idempotency_key: str,
) -> bool:
    """Return whether the exact Crafting component reconciliation already exists."""
    existing = conn.execute(
        """SELECT ingredient_item_id,quantity,total_cost_gp,bought_at,reason,evidence
           FROM helm_buy_tranches
           WHERE cycle_id=? AND provenance='LEGACY_RECONCILIATION'
             AND idempotency_key=?""",
        (cycle_id, idempotency_key),
    ).fetchone()
    if existing is None:
        return False
    same_payload = (
        int(existing["ingredient_item_id"]) == ingredient_item_id
        and int(existing["quantity"]) == quantity
        and Decimal(str(existing["total_cost_gp"])) == total_cost
        and existing["bought_at"] == occurred_at
        and existing["reason"] == reason
        and existing["evidence"] == evidence
    )
    if not same_payload:
        raise CycleConflictError(
            "Idempotency key was already used with different Crafting reconciliation data."
        )
    return True


def _crafting_achievable_crafts(
    row: sqlite3.Row,
    ingredients: list[dict[str, Any]],
    progress: dict[int, tuple[int, Decimal]],
) -> int:
    """Calculate output quantity supported by every recorded component."""
    achievable_crafts = int(row["quantity"])
    for ingredient in ingredients:
        component_quantity, _ = progress.get(
            int(ingredient["item_id"]),
            (0, Decimal("0")),
        )
        achievable_crafts = min(
            achievable_crafts,
            (
                component_quantity * int(row["quantity"])
            ) // int(ingredient["required_qty"]),
        )
    return achievable_crafts


def _finalize_crafting_reconciliation(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    total_cost: Decimal,
    achievable_crafts: int,
) -> None:
    """Promote Crafting provenance only when all component totals match legacy data."""
    expected_quantity = int(row["filled_quantity"] or 0)
    if achievable_crafts != expected_quantity:
        raise ValueError(
            "Reconciliation is incomplete: component quantities do not match the legacy Crafting output quantity."
        )
    if row["actual_cost_gp"] is None and row["status"] != "ACTIVE":
        raise ValueError(
            "A closed legacy Crafting cycle without a recorded actual cost cannot be finalized by BUY reconciliation."
        )
    if row["actual_cost_gp"] is not None:
        expected_cost = _decimal(
            row["actual_cost_gp"],
            field="legacy actual component BUY cost",
            nonnegative=True,
        )
        if total_cost != expected_cost:
            raise ValueError(
                "Reconciliation is incomplete: component tranche costs do not match the legacy cycle cost."
            )
    confirmed_cost = (
        str(total_cost)
        if row["actual_cost_gp"] is None
        else str(row["actual_cost_gp"])
    )
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET actual_cost_gp=?,cost_source='CRAFTING_BUY_TRANCHES'
           WHERE cycle_id=? AND status=? AND cost_source='UNKNOWN'
             AND filled_quantity IS ? AND actual_cost_gp IS ?""",
        (
            confirmed_cost,
            cycle_id,
            row["status"],
            row["filled_quantity"],
            row["actual_cost_gp"],
        ),
    )
    if cursor.rowcount != 1:
        raise CycleConflictError(
            "Cycle changed while finalizing Crafting reconciliation."
        )


def _reconcile_crafting_cycle_buy(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_cost: Decimal,
    occurred_at: str | None,
    recorded_at: str,
    ingredient_item_id: int | None,
    reason: str,
    evidence: str,
    idempotency_key: str,
    complete: bool,
) -> None:
    """Append an ingredient-specific Crafting reconciliation tranche."""
    ingredients, selected = _crafting_reconciliation_ingredient(
        row, ingredient_item_id
    )
    resolved_ingredient_id = int(selected["item_id"])
    duplicate = _crafting_reconciliation_duplicate(
        conn,
        cycle_id=cycle_id,
        ingredient_item_id=resolved_ingredient_id,
        quantity=quantity,
        total_cost=total_cost,
        occurred_at=occurred_at,
        reason=reason,
        evidence=evidence,
        idempotency_key=idempotency_key,
    )
    if not duplicate:
        if row["cost_source"] != "UNKNOWN":
            raise CycleConflictError(
                "BUY reconciliation is allowed only while cost_source is UNKNOWN."
            )
        before = _component_buy_progress(conn, cycle_id)
        bought_quantity, _ = before.get(
            resolved_ingredient_id,
            (0, Decimal("0")),
        )
        if bought_quantity + quantity > int(selected["required_qty"]):
            raise ValueError(
                "Reconciled quantity exceeds the remaining ingredient requirement."
            )
        conn.execute(
            """INSERT INTO helm_buy_tranches (
                cycle_id,ingredient_item_id,quantity,total_cost_gp,bought_at,
                recorded_at,provenance,reason,evidence,idempotency_key
            ) VALUES (?,?,?,?,?,?,'LEGACY_RECONCILIATION',?,?,?)""",
            (
                cycle_id,
                resolved_ingredient_id,
                quantity,
                str(total_cost),
                occurred_at,
                recorded_at,
                reason,
                evidence,
                idempotency_key,
            ),
        )

    progress = _component_buy_progress(conn, cycle_id)
    combined_cost = sum(
        (component_cost for _, component_cost in progress.values()),
        Decimal("0"),
    )
    if row["actual_cost_gp"] is not None:
        legacy_cost = _decimal(
            row["actual_cost_gp"],
            field="legacy actual component BUY cost",
            nonnegative=True,
        )
        if combined_cost > legacy_cost:
            raise ValueError(
                "Reconciled component cost exceeds the legacy recorded actual cost."
            )
    achievable_crafts = _crafting_achievable_crafts(row, ingredients, progress)
    if (
        not complete
        and int(row["filled_quantity"] or 0) > 0
        and achievable_crafts > int(row["filled_quantity"])
    ):
        raise ValueError(
            "Reconciled component quantities exceed the legacy recorded output quantity."
        )
    if complete and row["cost_source"] == "UNKNOWN":
        _finalize_crafting_reconciliation(
            conn,
            row,
            cycle_id=cycle_id,
            total_cost=combined_cost,
            achievable_crafts=achievable_crafts,
        )


def reconcile_helm_cycle_buy(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    quantity: int,
    total_cost_gp: Any,
    reason: str,
    evidence: str,
    idempotency_key: str,
    occurred_at: str | None = None,
    ingredient_item_id: int | None = None,
    complete: bool = False,
) -> dict[str, Any]:
    """Append an explicit, evidence-backed reconciliation for an UNKNOWN BUY ledger."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("Reconciliation quantity must be a positive integer.")
    total_cost = _decimal(total_cost_gp, field="total_cost_gp", nonnegative=True)
    normalized_reason = reason.strip() if isinstance(reason, str) else ""
    normalized_evidence = evidence.strip() if isinstance(evidence, str) else ""
    if not normalized_reason:
        raise ValueError("reason is required for reconciliation.")
    if not normalized_evidence:
        raise ValueError("evidence is required for reconciliation.")
    if not isinstance(complete, bool):
        raise ValueError("complete must be a boolean.")
    normalized_key = _required_buy_idempotency_key(idempotency_key)
    init_helm_ledger(db_path)

    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?",
            (cycle_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] not in {"ACTIVE", "CLOSED_FULL", "CLOSED_PARTIAL"}:
            raise ValueError(
                "Only active or previously closed cycles can be reconciled."
            )
        recorded_at = utc_timestamp()
        normalized_occurred_at = _normalize_legacy_reconciliation_time(
            occurred_at,
            recorded_at=recorded_at,
        )
        scanner = str(row["scanner"])
        if scanner == "flipper":
            _reconcile_flipper_cycle_buy(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                total_cost=total_cost,
                occurred_at=normalized_occurred_at,
                recorded_at=recorded_at,
                reason=normalized_reason,
                evidence=normalized_evidence,
                idempotency_key=normalized_key,
                complete=complete,
            )
        elif scanner == "crafting":
            _reconcile_crafting_cycle_buy(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                total_cost=total_cost,
                occurred_at=normalized_occurred_at,
                recorded_at=recorded_at,
                ingredient_item_id=ingredient_item_id,
                reason=normalized_reason,
                evidence=normalized_evidence,
                idempotency_key=normalized_key,
                complete=complete,
            )
        else:
            raise ValueError(f"Unsupported HELM scanner: {scanner}.")
    return get_helm_cycle(cycle_id, db_path=db_path)


def _helm_cycle_slot_hours(
    conn: sqlite3.Connection,
    row: sqlite3.Row | dict[str, Any],
    closed_at: str,
) -> Decimal | None:
    """Accumulate only the periods during which the cycle reserved its slots."""
    reopened = conn.execute(
        """SELECT reopened_at_utc,previous_slot_hours
           FROM helm_cycle_reopen_events
           WHERE cycle_id=?
           ORDER BY rowid DESC LIMIT 1""",
        (str(row["cycle_id"]),),
    ).fetchone()
    reserved_slots = int(row["reserved_slots"])
    if reopened is None:
        return _elapsed_hours(str(row["started_at"]), closed_at) * reserved_slots
    if reopened["previous_slot_hours"] is None:
        return None
    reopened_at = str(reopened["reopened_at_utc"])
    if datetime.fromisoformat(closed_at.replace("Z", "+00:00")) < datetime.fromisoformat(
        reopened_at.replace("Z", "+00:00")
    ):
        raise ValueError("closed_at cannot precede the latest cycle reopen timestamp.")
    previous_hours = _decimal(
        reopened["previous_slot_hours"],
        field="previous_slot_hours",
        nonnegative=True,
    )
    return previous_hours + (
        _elapsed_hours(reopened_at, closed_at) * reserved_slots
    )


def _close_helm_cycle_in_transaction(
    conn: sqlite3.Connection,
    row: sqlite3.Row | dict[str, Any],
    *,
    actual_received: Decimal,
    actual_cost: Decimal,
    cogs: Decimal,
    timestamp: str,
    status: str,
    sold_quantity: int,
    expected_sold_quantity: int | None,
) -> None:
    """Persist final accounting fields with a compare-and-swap guard."""
    accounting_cost = cogs
    realized_profit = actual_received - accounting_cost
    roi = realized_profit / accounting_cost * Decimal("100") if accounting_cost > 0 else None
    slot_hours = _helm_cycle_slot_hours(conn, row, timestamp)
    gp_per_hour = (
        realized_profit / slot_hours
        if slot_hours is not None and slot_hours > 0
        else None
    )
    predicted_profit = Decimal(str(row["predicted_profit_gp"]))
    deviation = abs(realized_profit - predicted_profit)
    deviation_pct = (
        deviation / abs(predicted_profit) * Decimal("100")
        if predicted_profit != 0
        else None
    )
    cursor = conn.execute(
        """UPDATE helm_cycles SET
            status=?,closed_at=?,actual_received_net_gp=?,actual_cost_gp=?,cogs_gp=?,
            realized_profit_gp=?,realized_roi_pct=?,slot_hours=?,realized_gp_per_hour=?,
            forecast_deviation_gp=?,forecast_deviation_pct=?,sold_quantity=?
           WHERE cycle_id=? AND status='ACTIVE' AND filled_quantity IS ?
             AND sold_quantity IS ? AND phase IS ? AND sell_quantity IS ?""",
        (
            "CLOSED_FULL" if status == "FULL" else "CLOSED_PARTIAL",
            timestamp,
            str(actual_received),
            str(actual_cost),
            str(cogs),
            str(realized_profit),
            str(roi) if roi is not None else None,
            str(slot_hours) if slot_hours is not None else None,
            str(gp_per_hour) if gp_per_hour is not None else None,
            str(deviation),
            str(deviation_pct) if deviation_pct is not None else None,
            sold_quantity,
            str(row["cycle_id"]),
            row["filled_quantity"],
            expected_sold_quantity,
            row["phase"],
            row["sell_quantity"],
        ),
    )
    if cursor.rowcount != 1:
        raise ValueError("Cycle is no longer ACTIVE.")


def _partial_sell_quantities(
    row: sqlite3.Row,
    cycle_id: str,
) -> tuple[int, int]:
    """Validate an active SELL-phase row and return its target and progress."""
    if row["status"] != "ACTIVE":
        raise ValueError("Partial sells are allowed only for ACTIVE cycles.")
    if str(row["phase"] or "BUY") != "SELL":
        raise ValueError("Partial sells are allowed only during the SELL phase.")
    if row["sell_quantity"] is None:
        raise ValueError("SELL quantity must be set before recording a partial sell.")
    return int(row["sell_quantity"]), int(row["sold_quantity"] or 0)


def _record_partial_sell_tranche(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    total_revenue: Decimal,
    target_quantity: int,
    sold_quantity: int,
) -> tuple[int, Decimal]:
    """Accumulate net proceeds and update sold quantity with a CAS guard."""
    remaining_quantity = target_quantity - sold_quantity
    if remaining_quantity <= 0:
        raise ValueError("No remaining SELL quantity is available.")
    if quantity > remaining_quantity:
        raise ValueError("Partial SELL quantity exceeds the remaining SELL quantity.")
    previous_revenue = (
        Decimal(str(row["actual_received_net_gp"]))
        if row["actual_received_net_gp"] is not None
        else Decimal("0")
    )
    actual_received = previous_revenue + total_revenue
    new_sold_quantity = sold_quantity + quantity
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET sold_quantity=?,actual_received_net_gp=?
           WHERE cycle_id=? AND status='ACTIVE' AND phase='SELL' AND sold_quantity=?""",
        (new_sold_quantity, str(actual_received), cycle_id, sold_quantity),
    )
    if cursor.rowcount != 1:
        raise ValueError("Cycle changed while recording the partial SELL.")
    return new_sold_quantity, actual_received


def _auto_close_partial_sell(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    new_sold_quantity: int,
    target_quantity: int,
    actual_received: Decimal,
    timestamp: str,
    partial_when_underfilled: bool = False,
) -> None:
    """Close a completed SELL target and allocate COGS only to sold output."""
    if row["actual_cost_gp"] is None:
        raise ValueError(
            "Cannot auto-close: actual BUY cost is missing. "
            "Record partial BUY fills or close manually."
        )
    actual_cost = _decimal(
        row["actual_cost_gp"],
        field="actual_cost_gp",
        nonnegative=True,
    )
    max_sell_quantity = int(row["filled_quantity"] or 0) * int(
        row["sell_units_per_cycle"] or 1
    )
    if target_quantity > max_sell_quantity:
        raise ValueError("SELL quantity cannot exceed the actual BUY output quantity.")
    planned_output = int(row["quantity"]) * int(row["sell_units_per_cycle"] or 1)
    partial_output = target_quantity < max_sell_quantity or (
        row["ingredients_json"] is not None and target_quantity < planned_output
    ) or (partial_when_underfilled and target_quantity < planned_output)
    component_progress = (
        _component_buy_progress(conn, str(row["cycle_id"]))
        if row["ingredients_json"] is not None
        else None
    )
    cogs = _allocate_helm_close_cost(
        row,
        actual_cost,
        sold_quantity=new_sold_quantity,
        max_output_quantity=max_sell_quantity,
        component_progress=component_progress,
    )
    _close_helm_cycle_in_transaction(
        conn,
        row,
        actual_received=actual_received,
        actual_cost=actual_cost,
        cogs=cogs,
        timestamp=timestamp,
        status="PARTIAL" if partial_output else "FULL",
        sold_quantity=new_sold_quantity,
        expected_sold_quantity=new_sold_quantity,
    )


def add_helm_cycle_partial_sell(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    quantity: int,
    total_revenue_gp: Any,
    sold_at: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Preserve the legacy SELL-phase API while recording an immutable event."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("Partial SELL quantity must be a positive integer.")
    revenue = _decimal(
        total_revenue_gp,
        field="total_revenue_gp",
        positive=True,
    )
    normalized_key = idempotency_key or uuid4().hex
    timestamp = utc_timestamp(sold_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        is_retry = _helm_sell_fill_is_retry(
            conn,
            cycle_id=cycle_id,
            quantity=quantity,
            revenue=revenue,
            idempotency_key=normalized_key,
        )
        if not is_retry:
            row = conn.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id=?",
                (cycle_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
            if row["status"] != "ACTIVE":
                raise ValueError("Only an ACTIVE cycle can record a SELL.")
            if str(row["phase"] or "BUY") != "SELL":
                raise ValueError("Partial sells are allowed only during the SELL phase.")
            target_quantity, sold_quantity = _partial_sell_quantities(row, cycle_id)
            if quantity > target_quantity - sold_quantity:
                raise ValueError("Partial SELL quantity exceeds the remaining SELL quantity.")
            conn.execute(
                """INSERT INTO helm_sell_fills (
                    sell_fill_id,cycle_id,quantity,total_revenue_gp,
                    sold_at_utc,idempotency_key
                ) VALUES (?,?,?,?,?,?)""",
                (
                    uuid4().hex,
                    cycle_id,
                    quantity,
                    str(revenue),
                    timestamp,
                    normalized_key,
                ),
            )
            new_sold_quantity, actual_received = _record_partial_sell_tranche(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                total_revenue=revenue,
                target_quantity=target_quantity,
                sold_quantity=sold_quantity,
            )
            if new_sold_quantity == target_quantity:
                _auto_close_partial_sell(
                    conn,
                    row,
                    new_sold_quantity=new_sold_quantity,
                    target_quantity=target_quantity,
                    actual_received=actual_received,
                    timestamp=timestamp,
                )
    return get_helm_cycle(cycle_id, db_path=db_path)


def _normalize_helm_sale_input(
    *,
    quantity: int,
    total_revenue_gp: Any,
    idempotency_key: str,
) -> tuple[Decimal, str]:
    """Validate and normalize the operator-supplied SELL facts."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("SELL quantity must be a positive integer.")
    revenue = _decimal(
        total_revenue_gp,
        field="total_revenue_gp",
        positive=True,
    )
    normalized_key = str(idempotency_key).strip() if isinstance(idempotency_key, str) else ""
    if not normalized_key or len(normalized_key) > 128:
        raise ValueError("idempotency_key must contain 1 to 128 characters.")
    return revenue, normalized_key


def _helm_sell_fill_is_retry(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
    quantity: int,
    revenue: Decimal,
    idempotency_key: str,
) -> bool:
    """Check a per-cycle idempotency key and reject payload mismatches."""
    existing = conn.execute(
        """SELECT quantity,total_revenue_gp FROM helm_sell_fills
           WHERE cycle_id=? AND idempotency_key=?""",
        (cycle_id, idempotency_key),
    ).fetchone()
    if existing is None:
        return False
    same_payload = (
        int(existing["quantity"]) == quantity
        and Decimal(str(existing["total_revenue_gp"])) == revenue
    )
    if not same_payload:
        raise CycleConflictError(
            "Idempotency key was already used with different SELL data."
        )
    return True


def _get_active_helm_cycle_for_sale(
    conn: sqlite3.Connection,
    cycle_id: str,
) -> sqlite3.Row:
    """Load the active cycle required for a SELL write."""
    row = conn.execute(
        "SELECT * FROM helm_cycles WHERE cycle_id=?",
        (cycle_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
    if row["status"] != "ACTIVE":
        raise ValueError("Only an ACTIVE cycle can record a SELL.")
    return row


def _start_helm_cycle_sell_if_needed(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    timestamp: str,
    start_sell_if_needed: bool,
) -> sqlite3.Row:
    """Atomically move a confirmed BUY cycle into its actual SELL phase."""
    if str(row["phase"] or "BUY") != "BUY":
        return row
    if not start_sell_if_needed:
        raise ValueError("Partial sells are allowed only during the SELL phase.")
    _validate_helm_cycle_sell_transition(
        conn,
        row,
        cycle_id=cycle_id,
        allow_partial=True,
    )
    target_quantity = _helm_cycle_sell_quantity(
        row,
        None,
        int(row["filled_quantity"] or 0),
    )
    cursor = conn.execute(
        """UPDATE helm_cycles
           SET phase='SELL',phase_changed_at=?,sell_quantity=?
           WHERE cycle_id=? AND status='ACTIVE' AND phase IS ?
             AND filled_quantity IS ? AND sold_quantity IS ?
             AND sell_quantity IS ?""",
        (
            timestamp,
            target_quantity,
            cycle_id,
            row["phase"],
            row["filled_quantity"],
            row["sold_quantity"],
            row["sell_quantity"],
        ),
    )
    if cursor.rowcount != 1:
        raise CycleConflictError("Cycle changed while starting the SELL operation.")
    updated_row = conn.execute(
        "SELECT * FROM helm_cycles WHERE cycle_id=?",
        (cycle_id,),
    ).fetchone()
    if updated_row is None:
        raise CycleConflictError("Cycle disappeared while starting the SELL operation.")
    return updated_row


def _apply_helm_cycle_sell_fill(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    quantity: int,
    revenue: Decimal,
    idempotency_key: str,
    timestamp: str,
) -> None:
    """Append one SELL event, update the projection and close a completed target."""
    target_quantity, sold_quantity = _partial_sell_quantities(row, cycle_id)
    if quantity > target_quantity - sold_quantity:
        raise ValueError("Partial SELL quantity exceeds the remaining SELL quantity.")
    conn.execute(
        """INSERT INTO helm_sell_fills (
            sell_fill_id,cycle_id,quantity,total_revenue_gp,
            sold_at_utc,idempotency_key
        ) VALUES (?,?,?,?,?,?)""",
        (
            uuid4().hex,
            cycle_id,
            quantity,
            str(revenue),
            timestamp,
            idempotency_key,
        ),
    )
    new_sold_quantity, actual_received = _record_partial_sell_tranche(
        conn,
        row,
        cycle_id=cycle_id,
        quantity=quantity,
        total_revenue=revenue,
        target_quantity=target_quantity,
        sold_quantity=sold_quantity,
    )
    if new_sold_quantity != target_quantity:
        return
    if row["actual_cost_gp"] is not None:
        _resolve_confirmed_cycle_close_cost(
            conn,
            row,
            cycle_id=cycle_id,
            supplied_cost=None,
        )
    _auto_close_partial_sell(
        conn,
        row,
        new_sold_quantity=new_sold_quantity,
        target_quantity=target_quantity,
        actual_received=actual_received,
        timestamp=timestamp,
        partial_when_underfilled=True,
    )


def record_helm_cycle_sale(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    quantity: int,
    total_revenue_gp: Any,
    idempotency_key: str,
    sold_at: str | None = None,
    start_sell_if_needed: bool = True,
) -> dict[str, Any]:
    """Record an observed SELL fill and atomically close a fully sold cycle."""
    revenue, normalized_key = _normalize_helm_sale_input(
        quantity=quantity,
        total_revenue_gp=total_revenue_gp,
        idempotency_key=idempotency_key,
    )
    timestamp = utc_timestamp(sold_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        is_retry = _helm_sell_fill_is_retry(
            conn,
            cycle_id=cycle_id,
            quantity=quantity,
            revenue=revenue,
            idempotency_key=normalized_key,
        )
        if not is_retry:
            row = _get_active_helm_cycle_for_sale(conn, cycle_id)
            row = _start_helm_cycle_sell_if_needed(
                conn,
                row,
                cycle_id=cycle_id,
                timestamp=timestamp,
                start_sell_if_needed=start_sell_if_needed,
            )
            _apply_helm_cycle_sell_fill(
                conn,
                row,
                cycle_id=cycle_id,
                quantity=quantity,
                revenue=revenue,
                idempotency_key=normalized_key,
                timestamp=timestamp,
            )
    return get_helm_cycle(cycle_id, db_path=db_path)


def _manual_close_final_sold_quantity(
    row: sqlite3.Row,
    *,
    status: str,
    sold_quantity: int | None,
    sell_target: int,
) -> int:
    """Resolve and validate the operator-supplied final sold quantity."""
    if status == "FULL":
        if sold_quantity is not None and (
            isinstance(sold_quantity, bool)
            or not isinstance(sold_quantity, int)
            or sold_quantity != sell_target
        ):
            raise ValueError("sold_quantity must match the full-close target.")
        return sell_target

    final_sold_quantity = (
        int(row["sold_quantity"] or 0)
        if sold_quantity is None
        else sold_quantity
    )
    if (
        isinstance(final_sold_quantity, bool)
        or not isinstance(final_sold_quantity, int)
        or final_sold_quantity < 0
    ):
        raise ValueError("sold_quantity must be a non-negative integer.")
    if final_sold_quantity > sell_target:
        raise ValueError("sold_quantity cannot exceed target_quantity.")
    return final_sold_quantity


def _manual_close_effective_status(
    row: sqlite3.Row,
    *,
    status: str,
    sell_target: int,
    max_output_quantity: int,
) -> str:
    """Preserve partial status when the SELL target is below the planned output."""
    if status == "FULL" and str(row["phase"] or "BUY") == "SELL":
        planned_output = int(row["quantity"]) * int(row["sell_units_per_cycle"] or 1)
        if sell_target < max_output_quantity or (
            row["ingredients_json"] is not None and sell_target < planned_output
        ):
            return "PARTIAL"
    return status


def _validate_manual_close_proceeds(
    *,
    sold_quantity: int,
    actual_received: Decimal,
) -> None:
    """Reject proceeds that cannot be attributed to a positive sold quantity."""
    if sold_quantity == 0 and actual_received > 0:
        raise ValueError("sold_quantity must be positive when proceeds were received.")


def _validate_manual_close_full_quantities(
    *,
    status: str,
    filled_quantity: int | None,
    sold_quantity: int,
) -> None:
    """Require recorded positive BUY and SELL quantities for a full close."""
    if status == "FULL" and (
        filled_quantity is None or filled_quantity <= 0 or sold_quantity <= 0
    ):
        raise ValueError(
            "FULL close requires positive, recorded BUY and SELL quantities."
        )


def _manual_close_quantity_state(
    row: sqlite3.Row,
    *,
    status: str,
    sold_quantity: int | None,
    actual_received: Decimal,
) -> tuple[int, str, int]:
    """Resolve the operator's sold quantity and prevent a false full close."""
    recorded_filled_quantity = row["filled_quantity"]
    filled_quantity = int(recorded_filled_quantity or 0)
    max_output_quantity = filled_quantity * int(row["sell_units_per_cycle"] or 1)
    sell_target = (
        int(row["sell_quantity"])
        if row["sell_quantity"] is not None
        else filled_quantity
    )
    final_sold_quantity = _manual_close_final_sold_quantity(
        row,
        status=status,
        sold_quantity=sold_quantity,
        sell_target=sell_target,
    )
    effective_status = _manual_close_effective_status(
        row,
        status=status,
        sell_target=sell_target,
        max_output_quantity=max_output_quantity,
    )
    if final_sold_quantity > max_output_quantity:
        raise ValueError("sold_quantity cannot exceed the actual BUY output quantity.")
    _validate_manual_close_proceeds(
        sold_quantity=final_sold_quantity,
        actual_received=actual_received,
    )
    _validate_manual_close_full_quantities(
        status=status,
        filled_quantity=recorded_filled_quantity,
        sold_quantity=final_sold_quantity,
    )
    return final_sold_quantity, effective_status, max_output_quantity


def _allocate_helm_close_cost(
    row: sqlite3.Row | dict[str, Any],
    cost: Decimal,
    *,
    sold_quantity: int,
    max_output_quantity: int,
    component_progress: dict[int, tuple[int, Decimal]] | None = None,
) -> Decimal:
    """Allocate purchased input cost only to the output quantity actually sold."""
    if sold_quantity < 0:
        raise ValueError("sold_quantity must be a non-negative integer.")

    if row["ingredients_json"] is not None:
        if component_progress is None:
            raise ValueError("Component BUY progress is required for Crafting COGS allocation.")
        consumed_cost = _component_cogs_consumed(row, component_progress)
        if max_output_quantity <= 0:
            if sold_quantity > 0:
                raise ValueError("Sold quantity cannot exceed zero available Crafting output.")
            return Decimal("0")
        if sold_quantity > max_output_quantity:
            raise ValueError("Sold quantity cannot exceed the actual BUY output quantity.")
        if sold_quantity == 0:
            return Decimal("0")
        if sold_quantity == max_output_quantity:
            return consumed_cost
        return consumed_cost * Decimal(sold_quantity) / Decimal(max_output_quantity)

    if max_output_quantity <= 0:
        if sold_quantity > 0:
            raise ValueError("Sold quantity cannot exceed zero available BUY output.")
        return Decimal("0")
    if sold_quantity > max_output_quantity:
        raise ValueError("Sold quantity cannot exceed the actual BUY output quantity.")
    if sold_quantity == 0:
        return Decimal("0")
    if sold_quantity == max_output_quantity:
        return cost
    return cost * Decimal(sold_quantity) / Decimal(max_output_quantity)


def _validate_close_cost_assertion(
    supplied_cost: Any | None,
    confirmed_cost: Decimal,
    *,
    error_message: str,
) -> None:
    """Treat a request cost as an assertion against the confirmed BUY ledger."""
    if supplied_cost is None:
        return
    parsed_cost = _decimal(
        supplied_cost,
        field="actual_cost_gp",
        nonnegative=True,
    )
    if parsed_cost != confirmed_cost:
        raise ValueError(error_message)


def _confirmed_flipper_close_cost(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    supplied_cost: Any | None,
) -> tuple[Decimal, None]:
    """Resolve and verify Flipper cost from the immutable BUY event ledger."""
    allowed_sources = {"FLIPPER_BUY_FILLS", "MANUAL_BUY", "MIXED"}
    if row["cost_source"] not in allowed_sources:
        raise ValueError(
            "Cannot close Flipper cycle: BUY ledger is UNKNOWN or incomplete; reconcile it first."
        )
    if row["actual_cost_gp"] is None:
        raise ValueError(
            "Cannot close Flipper cycle: actual BUY cost is missing from the confirmed ledger."
        )
    try:
        ledger_quantity, ledger_cost, event_sources = (
            _validate_flipper_cycle_aggregates(conn, row, cycle_id=cycle_id)
        )
    except RuntimeError as exc:
        raise ValueError(
            "Cannot close Flipper cycle: BUY ledger aggregates are inconsistent or incomplete."
        ) from exc
    if not event_sources or ledger_quantity <= 0:
        raise ValueError("Cannot close Flipper cycle without confirmed BUY ledger events.")
    _validate_close_cost_assertion(
        supplied_cost,
        ledger_cost,
        error_message="actual_cost_gp must match the cost recorded in the Flipper BUY ledger.",
    )
    return ledger_cost, None


def _validate_crafting_tranche_provenance(tranches: list[sqlite3.Row]) -> None:
    """Reject Crafting BUY tranches without valid event provenance."""
    allowed_provenance = {"OBSERVED_BUY", "LEGACY_RECONCILIATION"}
    for tranche in tranches:
        if not str(tranche["recorded_at"] or "").strip():
            raise ValueError(
                "Cannot close Crafting cycle: component BUY provenance is incomplete."
            )
        if tranche["provenance"] not in allowed_provenance:
            raise ValueError(
                "Cannot close Crafting cycle: component BUY provenance is incomplete."
            )
        if tranche["provenance"] == "LEGACY_RECONCILIATION" and (
            not str(tranche["reason"] or "").strip()
            or not str(tranche["evidence"] or "").strip()
        ):
            raise ValueError(
                "Cannot close Crafting cycle: component BUY provenance is incomplete."
            )


def _confirmed_crafting_tranche_cost(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
) -> Decimal:
    """Sum confirmed Crafting component BUY tranches after provenance validation."""
    tranches = conn.execute(
        """SELECT total_cost_gp,recorded_at,provenance,reason,evidence
           FROM helm_buy_tranches WHERE cycle_id=? ORDER BY tranche_id""",
        (cycle_id,),
    ).fetchall()
    if not tranches:
        raise ValueError(
            "Cannot close Crafting cycle: actual component BUY cost is missing."
        )
    _validate_crafting_tranche_provenance(tranches)
    return sum(
        (
            _decimal(
                tranche["total_cost_gp"],
                field="actual component BUY tranche cost",
                nonnegative=True,
            )
            for tranche in tranches
        ),
        Decimal("0"),
    )


def _validate_crafting_close_quantity(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
) -> dict[int, tuple[int, Decimal]]:
    """Require ingredient BUY quantities to support the recorded output quantity."""
    component_progress = _component_buy_progress(conn, cycle_id)
    ingredients = _parse_cycle_ingredients(row) or []
    achievable_crafts = _crafting_achievable_crafts(row, ingredients, component_progress)
    if achievable_crafts != int(row["filled_quantity"] or 0):
        raise ValueError(
            "Crafting component BUY quantities do not match the recorded output quantity."
        )
    return component_progress


def _confirmed_crafting_close_cost(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    supplied_cost: Any | None,
) -> tuple[Decimal, dict[int, tuple[int, Decimal]]]:
    """Resolve complete Crafting cost and component progress from BUY tranches."""
    if row["ingredients_json"] is None:
        raise ValueError(
            "Cannot close legacy Crafting cycle without component BUY provenance."
        )
    if row["cost_source"] != "CRAFTING_BUY_TRANCHES":
        raise ValueError(
            "Cannot close Crafting cycle: component BUY ledger is UNKNOWN or incomplete; reconcile it first."
        )
    tranche_cost = _confirmed_crafting_tranche_cost(conn, cycle_id=cycle_id)
    if row["actual_cost_gp"] is None:
        confirmed_cost = tranche_cost
    else:
        confirmed_cost = _decimal(
            row["actual_cost_gp"],
            field="actual component COGS",
            nonnegative=True,
        )
        if confirmed_cost != tranche_cost:
            raise ValueError(
                "actual_cost_gp must match the sum of recorded ingredient BUY tranches."
            )
    component_progress = _validate_crafting_close_quantity(
        conn,
        row,
        cycle_id=cycle_id,
    )
    _validate_close_cost_assertion(
        supplied_cost,
        confirmed_cost,
        error_message="actual_cost_gp must match the sum of recorded ingredient BUY tranches.",
    )
    return confirmed_cost, component_progress


def _resolve_confirmed_cycle_close_cost(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    supplied_cost: Any | None,
) -> tuple[Decimal, dict[int, tuple[int, Decimal]] | None]:
    """Resolve the only permitted cost source for the selected HELM scanner."""
    scanner = str(row["scanner"])
    if scanner == "flipper":
        return _confirmed_flipper_close_cost(
            conn,
            row,
            cycle_id=cycle_id,
            supplied_cost=supplied_cost,
        )
    if scanner == "crafting":
        return _confirmed_crafting_close_cost(
            conn,
            row,
            cycle_id=cycle_id,
            supplied_cost=supplied_cost,
        )
    raise ValueError(f"Unsupported HELM scanner: {scanner}.")


def close_helm_cycle(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    actual_received_net_gp: Any,
    status: str,
    actual_cost_gp: Any | None = None,
    sold_quantity: int | None = None,
    closed_at: str | None = None,
) -> dict[str, Any]:
    """Close a cycle using observed proceeds and quantity-aware cost allocation."""
    if status not in {"FULL", "PARTIAL"}:
        raise ValueError("status must be FULL or PARTIAL.")
    actual_received = _decimal(
        actual_received_net_gp,
        field="actual_received_net_gp",
        nonnegative=True,
    )
    timestamp = utc_timestamp(closed_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?",
            (cycle_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] != "ACTIVE":
            raise ValueError("Only an ACTIVE cycle can be closed.")
        final_sold_quantity, effective_status, max_output_quantity = (
            _manual_close_quantity_state(
                row,
                status=status,
                sold_quantity=sold_quantity,
                actual_received=actual_received,
            )
        )
        cost, component_progress = _resolve_confirmed_cycle_close_cost(
            conn,
            row,
            cycle_id=cycle_id,
            supplied_cost=actual_cost_gp,
        )
        cogs = _allocate_helm_close_cost(
            row,
            cost,
            sold_quantity=final_sold_quantity,
            max_output_quantity=max_output_quantity,
            component_progress=component_progress,
        )
        _close_helm_cycle_in_transaction(
            conn,
            row,
            actual_received=actual_received,
            actual_cost=cost,
            cogs=cogs,
            timestamp=timestamp,
            status=effective_status,
            sold_quantity=final_sold_quantity,
            expected_sold_quantity=row["sold_quantity"],
        )
    return get_helm_cycle(cycle_id, db_path=db_path)


def _closed_edit_decimal(value: Any, field: str) -> Decimal:
    """Parse a finite GP amount without accepting binary floating-point input."""
    if isinstance(value, float):
        raise ValueError(f"{field} must be supplied as an exact decimal value.")
    return _decimal(value, field=field, nonnegative=True)


def _validate_closed_edit_request(changes: dict[str, Any]) -> None:
    allowed_fields = {
        "filled_quantity",
        "actual_cost_gp",
        "sold_quantity",
        "sell_quantity",
        "actual_received_net_gp",
        "sell_price_gp",
        "closed_at",
        "status",
    }
    if not isinstance(changes, dict) or not changes:
        raise ValueError("At least one closed-cycle field must be supplied.")
    unknown_fields = set(changes) - allowed_fields
    if unknown_fields:
        raise ValueError("Unsupported closed-cycle fields: " + ", ".join(sorted(unknown_fields)))


def _closed_edit_timestamp(row: sqlite3.Row, changes: dict[str, Any]) -> str:
    started_at = str(row["started_at"])
    raw_closed_at = changes.get("closed_at", row["closed_at"] or started_at)
    if not isinstance(raw_closed_at, str) or "T" not in raw_closed_at:
        raise ValueError("closed_at must be an ISO-8601 date-time.")
    try:
        parsed_closed_at = datetime.fromisoformat(raw_closed_at.replace("Z", "+00:00"))
        parsed_started_at = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("closed_at and started_at must be valid ISO-8601 date-times.") from exc
    if parsed_closed_at.tzinfo is None:
        parsed_closed_at = parsed_closed_at.replace(tzinfo=UTC)
    if parsed_started_at.tzinfo is None:
        parsed_started_at = parsed_started_at.replace(tzinfo=UTC)
    if parsed_closed_at.astimezone(UTC) < parsed_started_at.astimezone(UTC):
        raise ValueError("closed_at cannot precede started_at.")
    return utc_timestamp(raw_closed_at)


def _closed_edit_status(
    row: sqlite3.Row,
    changes: dict[str, Any],
    *,
    status: str,
    filled_quantity: int,
    sold_quantity: int,
    sell_target: int,
    max_output_quantity: int,
    planned_quantity: int,
    sell_units: int,
) -> None:
    if status not in {"CLOSED_FULL", "CLOSED_PARTIAL", "SKIPPED"}:
        raise ValueError("status must be CLOSED_FULL, CLOSED_PARTIAL or SKIPPED.")
    if status == "CLOSED_FULL":
        if filled_quantity <= 0 or sold_quantity <= 0:
            raise ValueError(
                "CLOSED_FULL requires positive, recorded BUY and SELL quantities."
            )
        if sold_quantity != sell_target:
            raise ValueError("CLOSED_FULL requires sold_quantity to match the SELL target.")
        if str(row["phase"] or "BUY") == "SELL" and (
            sell_target < max_output_quantity
            or (
                row["ingredients_json"] is not None
                and sell_target < planned_quantity * sell_units
            )
        ):
            raise ValueError("Use CLOSED_PARTIAL when the SELL target is below the planned output.")
    raw_received = changes.get("actual_received_net_gp", row["actual_received_net_gp"])
    if (
        status in {"CLOSED_FULL", "CLOSED_PARTIAL"}
        and sold_quantity == 0
        and raw_received is not None
        and _closed_edit_decimal(raw_received, "actual_received_net_gp") > 0
    ):
        raise ValueError("sold_quantity must be positive when proceeds were received.")


def _closed_edit_quantities(
    row: sqlite3.Row,
    changes: dict[str, Any],
) -> dict[str, Any]:
    planned_quantity = int(row["quantity"])
    filled_quantity = int(row["filled_quantity"] or 0)
    if "filled_quantity" in changes:
        value = changes["filled_quantity"]
        if type(value) is not int or value < 0:
            raise ValueError("filled_quantity must be a non-negative integer.")
        filled_quantity = value
    if filled_quantity > planned_quantity:
        raise ValueError("filled_quantity cannot exceed the planned quantity.")

    sell_units = int(row["sell_units_per_cycle"] or 1)
    max_output_quantity = filled_quantity * sell_units
    sell_quantity = row["sell_quantity"]
    if "sell_quantity" in changes:
        value = changes["sell_quantity"]
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("sell_quantity must be null or a non-negative integer.")
        sell_quantity = value
    if sell_quantity is not None and int(sell_quantity) > max_output_quantity:
        raise ValueError("sell_quantity cannot exceed the actual BUY output quantity.")

    sold_quantity = int(row["sold_quantity"] or 0)
    if "sold_quantity" in changes:
        value = changes["sold_quantity"]
        if type(value) is not int or value < 0:
            raise ValueError("sold_quantity must be a non-negative integer.")
        sold_quantity = value
    sell_target = int(sell_quantity) if sell_quantity is not None else max_output_quantity
    if sold_quantity > max_output_quantity or sold_quantity > sell_target:
        raise ValueError("sold_quantity cannot exceed the actual SELL target.")

    status = str(changes.get("status", row["status"]))
    _closed_edit_status(
        row,
        changes,
        status=status,
        filled_quantity=filled_quantity,
        sold_quantity=sold_quantity,
        sell_target=sell_target,
        max_output_quantity=max_output_quantity,
        planned_quantity=planned_quantity,
        sell_units=sell_units,
    )
    return {
        "filled_quantity": filled_quantity,
        "sell_quantity": sell_quantity,
        "sold_quantity": sold_quantity,
        "sell_target": sell_target,
        "max_output_quantity": max_output_quantity,
        "status": status,
    }



def _helm_cycle_cost_source(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
) -> tuple[Decimal, dict[int, tuple[int, Decimal]] | None]:
    """Resolve immutable BUY source cost and optional Crafting component progress."""
    scanner = str(row["scanner"])
    if scanner == "flipper":
        allowed_sources = {"FLIPPER_BUY_FILLS", "MANUAL_BUY", "MIXED"}
        if row["cost_source"] not in allowed_sources:
            raise CycleConflictError(
                "Cannot adjust cost: Flipper BUY history is UNKNOWN or incomplete; reconcile it first."
            )
        quantity, source_cost, event_sources = _flipper_buy_ledger_snapshot(
            conn,
            cycle_id,
        )
        if not event_sources or quantity != int(row["filled_quantity"] or 0):
            raise CycleConflictError(
                "Cannot adjust cost: Flipper BUY ledger does not match the recorded cycle quantity."
            )
        if row["cost_source"] != _flipper_buy_cost_source(event_sources):
            raise CycleConflictError(
                "Cannot adjust cost: Flipper BUY provenance does not match its event ledger."
            )
        return source_cost, None

    if scanner == "crafting":
        if row["ingredients_json"] is None:
            raise ValueError(
                "Cannot adjust legacy Crafting cycle without component BUY provenance."
            )
        if row["cost_source"] != "CRAFTING_BUY_TRANCHES":
            raise CycleConflictError(
                "Cannot adjust cost: Crafting BUY history is UNKNOWN or incomplete; reconcile it first."
            )
        source_cost = _confirmed_crafting_tranche_cost(
            conn,
            cycle_id=cycle_id,
        )
        component_progress = _validate_crafting_close_quantity(
            conn,
            row,
            cycle_id=cycle_id,
        )
        return source_cost, component_progress

    raise ValueError(f"Unsupported HELM scanner: {scanner}.")


def _helm_cycle_cost_ratio(
    row: sqlite3.Row,
) -> tuple[int, int, Decimal]:
    """Return sold-output allocation ratio without imputing missing quantities."""
    filled_quantity = int(row["filled_quantity"] or 0)
    sell_units = int(row["sell_units_per_cycle"] or 1)
    if filled_quantity < 0 or sell_units <= 0:
        raise ValueError("Cycle output quantities are invalid.")
    max_output_quantity = filled_quantity * sell_units
    sold_quantity = int(row["sold_quantity"] or 0)
    if sold_quantity < 0 or sold_quantity > max_output_quantity:
        raise ValueError("sold_quantity cannot exceed the actual BUY output quantity.")
    ratio = (
        Decimal(sold_quantity) / Decimal(max_output_quantity)
        if max_output_quantity > 0
        else Decimal("0")
    )
    return max_output_quantity, sold_quantity, ratio


def _validate_helm_adjustment_snapshot_quantities(
    snapshot: dict[str, Any],
    row: sqlite3.Row,
    *,
    sell_units: int,
) -> None:
    """Validate the immutable BUY/output quantity dimensions in an adjustment snapshot."""
    filled_quantity = snapshot["filled_quantity"]
    sold_quantity = snapshot["sold_quantity"]
    max_output_quantity = snapshot["max_output_quantity"]
    if (
        type(filled_quantity) is not int
        or type(sold_quantity) is not int
        or type(max_output_quantity) is not int
    ):
        raise RuntimeError("HELM cost adjustment expected_state quantities must be integers.")
    if filled_quantity != int(row["filled_quantity"] or 0):
        raise RuntimeError("HELM cost adjustment expected_state BUY quantity is inconsistent.")
    if max_output_quantity != filled_quantity * sell_units:
        raise RuntimeError("HELM cost adjustment expected_state output quantity is inconsistent.")
    if sold_quantity < 0 or sold_quantity > max_output_quantity:
        raise RuntimeError("HELM cost adjustment expected_state sold quantity is inconsistent.")
    sell_quantity = snapshot["sell_quantity"]
    if sell_quantity is not None and (
        type(sell_quantity) is not int
        or sell_quantity < sold_quantity
        or sell_quantity > max_output_quantity
    ):
        raise RuntimeError("HELM cost adjustment expected_state SELL target is inconsistent.")


def _validate_helm_adjustment_snapshot_metadata(
    snapshot: dict[str, Any],
    row: sqlite3.Row,
) -> None:
    """Validate the non-quantity fields captured when the adjustment was appended."""
    status = snapshot["status"]
    if not isinstance(status, str) or status not in {"CLOSED_FULL", "CLOSED_PARTIAL"}:
        raise RuntimeError("HELM cost adjustment expected_state status is invalid.")
    closed_at = snapshot["closed_at"]
    if not isinstance(closed_at, str) or not closed_at:
        raise RuntimeError("HELM cost adjustment expected_state closed_at is invalid.")
    if snapshot["cost_source"] != row["cost_source"] or snapshot["phase"] != row["phase"]:
        raise RuntimeError("HELM cost adjustment expected_state source or phase is inconsistent.")
    _closed_edit_decimal(
        snapshot["actual_received_net_gp"],
        "expected_state.actual_received_net_gp",
    )
    if snapshot["sell_price_gp"] is not None:
        _closed_edit_decimal(snapshot["sell_price_gp"], "expected_state.sell_price_gp")


def _validated_helm_adjustment_snapshot(
    adjustment: sqlite3.Row,
    row: sqlite3.Row,
    *,
    sell_units: int,
) -> dict[str, Any]:
    """Parse and validate the immutable cycle-state snapshot stored with an adjustment."""
    try:
        snapshot = json.loads(str(adjustment["expected_state"]))
    except (TypeError, ValueError) as exc:
        raise RuntimeError("HELM cost adjustment has an invalid expected_state snapshot.") from exc
    required_fields = {
        "status", "closed_at", "filled_quantity", "sold_quantity",
        "actual_cost_gp", "cogs_gp", "actual_received_net_gp",
        "sell_quantity", "sell_price_gp", "cost_source", "phase",
        "max_output_quantity",
    }
    if not isinstance(snapshot, dict) or set(snapshot) != required_fields:
        raise RuntimeError("HELM cost adjustment has an incomplete expected_state snapshot.")
    _validate_helm_adjustment_snapshot_quantities(
        snapshot,
        row,
        sell_units=sell_units,
    )
    _validate_helm_adjustment_snapshot_metadata(snapshot, row)
    return snapshot


def _validate_helm_cost_adjustment_entry(
    adjustment: sqlite3.Row,
    snapshot: dict[str, Any],
    row: sqlite3.Row,
    *,
    source_cost: Decimal,
    effective_cost: Decimal,
    cumulative_delta: Decimal,
    component_progress: dict[int, tuple[int, Decimal]] | None,
) -> tuple[Decimal, Decimal]:
    """Verify one adjustment's cost chain and its historical COGS allocation."""
    old_cost = _decimal(
        adjustment["old_actual_cost_gp"],
        field="adjustment old_actual_cost_gp",
        nonnegative=True,
    )
    new_cost = _decimal(
        adjustment["new_actual_cost_gp"],
        field="adjustment new_actual_cost_gp",
        nonnegative=True,
    )
    cost_delta = _decimal(adjustment["cost_delta_gp"], field="adjustment cost_delta_gp")
    old_cogs = _decimal(
        adjustment["old_cogs_gp"],
        field="adjustment old_cogs_gp",
        nonnegative=True,
    )
    new_cogs = _decimal(
        adjustment["new_cogs_gp"],
        field="adjustment new_cogs_gp",
        nonnegative=True,
    )
    snapshot_cost = _closed_edit_decimal(
        snapshot["actual_cost_gp"],
        "expected_state.actual_cost_gp",
    )
    snapshot_cogs = _closed_edit_decimal(
        snapshot["cogs_gp"],
        "expected_state.cogs_gp",
    )
    if (
        old_cost != effective_cost
        or snapshot_cost != old_cost
        or snapshot_cogs != old_cogs
        or new_cost - old_cost != cost_delta
    ):
        raise RuntimeError("HELM cost adjustment ledger contains a broken cost/state chain.")

    max_output_quantity = snapshot["max_output_quantity"]
    sold_quantity = snapshot["sold_quantity"]
    ratio = (
        Decimal(sold_quantity) / Decimal(max_output_quantity)
        if max_output_quantity > 0 else Decimal("0")
    )
    snapshot_row = dict(row)
    snapshot_row["filled_quantity"] = snapshot["filled_quantity"]
    source_cogs = _allocate_helm_close_cost(
        snapshot_row,
        source_cost,
        sold_quantity=sold_quantity,
        max_output_quantity=max_output_quantity,
        component_progress=component_progress,
    )
    expected_old_cogs = source_cogs + cumulative_delta * ratio
    expected_new_cogs = old_cogs + cost_delta * ratio
    if old_cogs != expected_old_cogs or new_cogs != expected_new_cogs:
        raise RuntimeError("HELM cost adjustment expected_state does not match its COGS allocation.")
    return new_cost, cost_delta


def _helm_cycle_projected_cogs(
    row: sqlite3.Row,
    *,
    source_cost: Decimal,
    cumulative_delta: Decimal,
    allocation_ratio: Decimal,
    component_progress: dict[int, tuple[int, Decimal]] | None,
) -> Decimal:
    """Rebuild current COGS from immutable BUY cost and all cycle adjustments."""
    max_output_quantity = int(row["filled_quantity"] or 0) * int(
        row["sell_units_per_cycle"] or 1
    )
    source_cogs = _allocate_helm_close_cost(
        row,
        source_cost,
        sold_quantity=int(row["sold_quantity"] or 0),
        max_output_quantity=max_output_quantity,
        component_progress=component_progress,
    )
    return source_cogs + cumulative_delta * allocation_ratio


def _helm_cycle_effective_cost_state(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    source_cost: Decimal,
    component_progress: dict[int, tuple[int, Decimal]] | None,
    allocation_ratio: Decimal,
) -> tuple[Decimal, Decimal]:
    """Verify immutable BUY cost, adjustment snapshots and the current COGS projection."""
    effective_cost = source_cost
    cumulative_delta = Decimal("0")
    adjustments = conn.execute(
        """SELECT old_actual_cost_gp,new_actual_cost_gp,cost_delta_gp,
                  old_cogs_gp,new_cogs_gp,expected_state
           FROM helm_cost_adjustments
           WHERE cycle_id=? AND operation_type='CYCLE_ADJUSTMENT'
           ORDER BY rowid""",
        (cycle_id,),
    ).fetchall()
    sell_units = int(row["sell_units_per_cycle"] or 1)
    for adjustment in adjustments:
        snapshot = _validated_helm_adjustment_snapshot(
            adjustment,
            row,
            sell_units=sell_units,
        )
        effective_cost, cost_delta = _validate_helm_cost_adjustment_entry(
            adjustment,
            snapshot,
            row,
            source_cost=source_cost,
            effective_cost=effective_cost,
            cumulative_delta=cumulative_delta,
            component_progress=component_progress,
        )
        cumulative_delta += cost_delta

    if row["actual_cost_gp"] is None:
        raise CycleConflictError("Closed cycle has no confirmed actual_cost_gp.")
    if _closed_edit_decimal(row["actual_cost_gp"], "actual_cost_gp") != effective_cost:
        raise CycleConflictError(
            "Cycle actual_cost_gp does not match immutable BUY cost plus recorded adjustments."
        )
    expected_cogs = _helm_cycle_projected_cogs(
        row,
        source_cost=source_cost,
        cumulative_delta=cumulative_delta,
        allocation_ratio=allocation_ratio,
        component_progress=component_progress,
    )
    if row["status"] == "SKIPPED":
        if row["cogs_gp"] is not None:
            raise CycleConflictError("Skipped cycle must not retain realized COGS.")
    elif row["cogs_gp"] is None or (
        _closed_edit_decimal(row["cogs_gp"], "cogs_gp") != expected_cogs
    ):
        raise CycleConflictError(
            "Cycle cogs_gp does not match source COGS plus recorded cycle adjustments."
        )
    return effective_cost, expected_cogs


def _helm_cost_adjustment_retry_matches(
    existing: sqlite3.Row,
    *,
    expected_cost: Decimal,
    new_cost: Decimal,
    reason: str,
    source: str,
) -> bool:
    """Compare an idempotent retry with the immutable original request."""
    return (
        _closed_edit_decimal(existing["old_actual_cost_gp"], "old_actual_cost_gp")
        == expected_cost
        and _closed_edit_decimal(existing["new_actual_cost_gp"], "new_actual_cost_gp")
        == new_cost
        and existing["reason"] == reason
        and existing["source"] == source
    )


def _helm_cost_adjustment_metrics(
    row: sqlite3.Row,
    *,
    new_cogs: Decimal,
) -> dict[str, Decimal | None]:
    """Rebuild realized metrics from corrected COGS and unchanged proceeds."""
    if row["actual_received_net_gp"] is None:
        raise CycleConflictError("Closed cycle has no confirmed actual proceeds.")
    actual_received = _closed_edit_decimal(
        row["actual_received_net_gp"],
        "actual_received_net_gp",
    )
    realized_profit = actual_received - new_cogs
    roi = (
        realized_profit / new_cogs * Decimal("100")
        if new_cogs > 0
        else None
    )
    slot_hours = (
        _decimal(row["slot_hours"], field="slot_hours", nonnegative=True)
        if row["slot_hours"] is not None
        else Decimal("0")
    )
    gp_per_hour = realized_profit / slot_hours if slot_hours > 0 else None
    predicted_profit = _decimal(
        row["predicted_profit_gp"],
        field="predicted_profit_gp",
    )
    deviation = abs(realized_profit - predicted_profit)
    deviation_pct = (
        deviation / abs(predicted_profit) * Decimal("100")
        if predicted_profit != 0
        else None
    )
    return {
        "realized_profit": realized_profit,
        "roi": roi,
        "gp_per_hour": gp_per_hour,
        "deviation": deviation,
        "deviation_pct": deviation_pct,
    }


def _helm_cost_adjustment_expected_state(
    row: sqlite3.Row,
    *,
    sold_quantity: int,
    max_output_quantity: int,
) -> dict[str, Any]:
    """Build the exact cycle snapshot used as the adjustment compare-and-swap token."""
    return {
        "status": row["status"],
        "closed_at": row["closed_at"],
        "filled_quantity": int(row["filled_quantity"] or 0),
        "sold_quantity": sold_quantity,
        "actual_cost_gp": row["actual_cost_gp"],
        "cogs_gp": row["cogs_gp"],
        "actual_received_net_gp": row["actual_received_net_gp"],
        "sell_quantity": row["sell_quantity"],
        "sell_price_gp": row["sell_price_gp"],
        "cost_source": row["cost_source"],
        "phase": row["phase"],
        "max_output_quantity": max_output_quantity,
    }


def _persist_helm_cost_adjustment(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    old_cost: Decimal,
    new_cost: Decimal,
    cost_delta: Decimal,
    old_cogs: Decimal,
    new_cogs: Decimal,
    reason: str,
    source: str,
    operation_id: str,
    sold_quantity: int,
    max_output_quantity: int,
    metrics: dict[str, Decimal | None],
) -> None:
    """Append the audit event only after enforcing its expected-state CAS snapshot."""
    expected_snapshot = _helm_cost_adjustment_expected_state(
        row,
        sold_quantity=sold_quantity,
        max_output_quantity=max_output_quantity,
    )
    current_row = conn.execute(
        "SELECT * FROM helm_cycles WHERE cycle_id=?",
        (cycle_id,),
    ).fetchone()
    if current_row is None or _helm_cost_adjustment_expected_state(
        current_row,
        sold_quantity=int(current_row["sold_quantity"] or 0),
        max_output_quantity=int(current_row["filled_quantity"] or 0)
        * int(current_row["sell_units_per_cycle"] or 1),
    ) != expected_snapshot:
        raise CycleConflictError(
            "Closed cycle no longer matches the cost adjustment expected_state; reload and retry."
        )
    expected_state = json.dumps(
        expected_snapshot,
        sort_keys=True,
        separators=(",", ":"),
    )
    conn.execute(
        """INSERT INTO helm_cost_adjustments (
            adjustment_id,cycle_id,created_at_utc,old_actual_cost_gp,
            new_actual_cost_gp,cost_delta_gp,old_cogs_gp,new_cogs_gp,
            reason,source,operation_type,operation_id,expected_state
        ) VALUES (?,?,?,?,?,?,?,?,?,?,'CYCLE_ADJUSTMENT',?,?)""",
        (
            uuid4().hex,
            cycle_id,
            utc_timestamp(),
            str(old_cost),
            str(new_cost),
            str(cost_delta),
            str(old_cogs),
            str(new_cogs),
            reason,
            source,
            operation_id,
            expected_state,
        ),
    )
    cursor = conn.execute(
        """UPDATE helm_cycles SET
               actual_cost_gp=?,cogs_gp=?,realized_profit_gp=?,
               realized_roi_pct=?,realized_gp_per_hour=?,
               forecast_deviation_gp=?,forecast_deviation_pct=?
           WHERE cycle_id=? AND status=? AND closed_at IS ?
             AND filled_quantity IS ? AND sold_quantity IS ?
             AND actual_cost_gp IS ? AND cogs_gp IS ?
             AND actual_received_net_gp IS ? AND sell_quantity IS ?
             AND sell_price_gp IS ? AND cost_source IS ? AND phase IS ?""",
        (
            str(new_cost),
            str(new_cogs),
            str(metrics["realized_profit"]),
            str(metrics["roi"]) if metrics["roi"] is not None else None,
            str(metrics["gp_per_hour"])
            if metrics["gp_per_hour"] is not None
            else None,
            str(metrics["deviation"]),
            str(metrics["deviation_pct"])
            if metrics["deviation_pct"] is not None
            else None,
            cycle_id,
            row["status"],
            row["closed_at"],
            row["filled_quantity"],
            row["sold_quantity"],
            row["actual_cost_gp"],
            row["cogs_gp"],
            row["actual_received_net_gp"],
            row["sell_quantity"],
            row["sell_price_gp"],
            row["cost_source"],
            row["phase"],
        ),
    )
    if cursor.rowcount != 1:
        raise CycleConflictError(
            "Closed cycle changed during cost adjustment; reload and retry."
        )


def adjust_closed_helm_cycle_cost(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    expected_actual_cost_gp: Any,
    new_actual_cost_gp: Any,
    reason: str,
    idempotency_key: str,
    source: str = "OPERATOR",
) -> dict[str, Any]:
    """Append a cycle-level cost correction without mutating historical BUY events."""
    normalized_cycle_id = cycle_id.strip() if isinstance(cycle_id, str) else ""
    if not normalized_cycle_id:
        raise ValueError("cycle_id is required.")
    expected_cost = _closed_edit_decimal(
        expected_actual_cost_gp,
        "expected_actual_cost_gp",
    )
    new_cost = _closed_edit_decimal(new_actual_cost_gp, "new_actual_cost_gp")
    normalized_reason = reason.strip() if isinstance(reason, str) else ""
    if not normalized_reason or len(normalized_reason) > 1000:
        raise ValueError("reason must contain 1 to 1000 characters.")
    normalized_key = idempotency_key.strip() if isinstance(idempotency_key, str) else ""
    if not normalized_key or len(normalized_key) > 128:
        raise ValueError("idempotency_key must contain 1 to 128 characters.")
    normalized_source = source.strip() if isinstance(source, str) else ""
    if not normalized_source or len(normalized_source) > 64:
        raise ValueError("source must contain 1 to 64 characters.")
    if new_cost == expected_cost:
        raise ValueError("new_actual_cost_gp must differ from expected_actual_cost_gp.")

    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?",
            (normalized_cycle_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {normalized_cycle_id}.")
        existing = conn.execute(
            """SELECT old_actual_cost_gp,new_actual_cost_gp,reason,source
               FROM helm_cost_adjustments
               WHERE cycle_id=? AND operation_type='CYCLE_ADJUSTMENT'
                 AND operation_id=?""",
            (normalized_cycle_id, normalized_key),
        ).fetchone()
        if existing is not None:
            if not _helm_cost_adjustment_retry_matches(
                existing,
                expected_cost=expected_cost,
                new_cost=new_cost,
                reason=normalized_reason,
                source=normalized_source,
            ):
                raise CycleConflictError(
                    "Cost adjustment idempotency key was already used with a different payload."
                )
        else:
            if row["status"] not in {"CLOSED_FULL", "CLOSED_PARTIAL"}:
                raise CycleConflictError(
                    "Cost adjustments are allowed only for realized, closed cycles."
                )
            source_cost, component_progress = _helm_cycle_cost_source(
                conn,
                row,
                cycle_id=normalized_cycle_id,
            )
            max_output_quantity, sold_quantity, allocation_ratio = (
                _helm_cycle_cost_ratio(row)
            )
            effective_cost, old_cogs = _helm_cycle_effective_cost_state(
                conn,
                row,
                cycle_id=normalized_cycle_id,
                source_cost=source_cost,
                component_progress=component_progress,
                allocation_ratio=allocation_ratio,
            )
            if effective_cost != expected_cost:
                raise CycleConflictError(
                    "expected_actual_cost_gp does not match the current cycle state; reload and retry."
                )
            cost_delta = new_cost - effective_cost
            new_cogs = old_cogs + cost_delta * allocation_ratio
            if new_cogs < 0:
                raise ValueError("Cost adjustment would make realized COGS negative.")
            metrics = _helm_cost_adjustment_metrics(row, new_cogs=new_cogs)
            _persist_helm_cost_adjustment(
                conn,
                row,
                cycle_id=normalized_cycle_id,
                old_cost=effective_cost,
                new_cost=new_cost,
                cost_delta=cost_delta,
                old_cogs=old_cogs,
                new_cogs=new_cogs,
                reason=normalized_reason,
                source=normalized_source,
                operation_id=normalized_key,
                sold_quantity=sold_quantity,
                max_output_quantity=max_output_quantity,
                metrics=metrics,
            )

    return get_helm_cycle(normalized_cycle_id, db_path=db_path)


def _closed_edit_cost_state(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    cycle_id: str,
) -> dict[str, Any]:
    component_cycle = row["ingredients_json"] is not None
    if component_cycle:
        has_tranches = conn.execute(
            "SELECT 1 FROM helm_buy_tranches WHERE cycle_id=? LIMIT 1",
            (cycle_id,),
        ).fetchone() is not None
        progress = _component_buy_progress(conn, cycle_id)
        actual_cost = (
            sum(
                (component_cost for _, component_cost in progress.values()),
                Decimal("0"),
            )
            if has_tranches
            else None
        )
        return {
            "component_cycle": True,
            "actual_cost": actual_cost,
            "stored_actual_cost": str(actual_cost) if actual_cost is not None else None,
            "component_progress": progress,
        }

    raw_cost = row["actual_cost_gp"]
    actual_cost = (
        _closed_edit_decimal(raw_cost, "actual_cost_gp")
        if raw_cost is not None
        else None
    )
    stored_cost = str(actual_cost) if actual_cost is not None else None
    return {
        "component_cycle": False,
        "actual_cost": actual_cost,
        "stored_actual_cost": stored_cost,
        "component_progress": None,
    }


def _closed_edit_money_state(
    row: sqlite3.Row,
    changes: dict[str, Any],
    *,
    status: str,
) -> dict[str, Decimal | None]:
    raw_received = changes.get("actual_received_net_gp", row["actual_received_net_gp"])
    if raw_received is None and status != "SKIPPED":
        raise ValueError("actual_received_net_gp is required for a realized closed cycle.")
    actual_received = (
        _closed_edit_decimal(raw_received, "actual_received_net_gp")
        if raw_received is not None
        else None
    )
    raw_sell_price = changes.get("sell_price_gp", row["sell_price_gp"])
    sell_price = (
        _closed_edit_decimal(raw_sell_price, "sell_price_gp")
        if raw_sell_price is not None
        else None
    )
    return {"actual_received": actual_received, "sell_price": sell_price}


def _closed_edit_metrics(
    row: sqlite3.Row,
    row_values: dict[str, Any],
    *,
    status: str,
    actual_cost: Decimal | None,
    actual_received: Decimal | None,
    sold_quantity: int,
    max_output_quantity: int,
    component_progress: dict[int, tuple[int, Decimal]] | None,
    closed_at: str,
    conn: sqlite3.Connection | None = None,
    cycle_id: str | None = None,
    cogs_override: Decimal | None = None,
) -> dict[str, Decimal | None]:
    component_cycle = row["ingredients_json"] is not None
    if status == "SKIPPED":
        return {
            "cogs": None,
            "realized_profit": None,
            "roi": None,
            "slot_hours": None,
            "gp_per_hour": None,
            "deviation": None,
            "deviation_pct": None,
        }
    if actual_received is None:
        raise ValueError("actual_received_net_gp is required for a realized closed cycle.")
    if actual_cost is None:
        raise ValueError("actual_cost_gp is required for a realized closed cycle.")
    if component_cycle and component_progress is not None:
        _component_cogs_consumed(row_values, component_progress)
    cogs = (
        cogs_override
        if cogs_override is not None
        else _allocate_helm_close_cost(
            row_values,
            actual_cost,
            sold_quantity=sold_quantity,
            max_output_quantity=max_output_quantity,
            component_progress=component_progress,
        )
    )
    realized_profit = actual_received - cogs
    roi = realized_profit / cogs * Decimal("100") if cogs > 0 else None
    slot_hours: Decimal | None
    if conn is None or cycle_id is None:
        slot_hours = _elapsed_hours(str(row["started_at"]), closed_at) * int(
            row["reserved_slots"]
        )
    else:
        slot_hours = _helm_cycle_slot_hours(
            conn,
            {**dict(row), "cycle_id": cycle_id},
            closed_at,
        )
    gp_per_hour = (
        realized_profit / slot_hours
        if slot_hours is not None and slot_hours > 0
        else None
    )
    predicted_profit = Decimal(str(row["predicted_profit_gp"]))
    deviation = abs(realized_profit - predicted_profit)
    deviation_pct = (
        deviation / abs(predicted_profit) * Decimal("100")
        if predicted_profit != 0
        else None
    )
    return {
        "cogs": cogs,
        "realized_profit": realized_profit,
        "roi": roi,
        "slot_hours": slot_hours,
        "gp_per_hour": gp_per_hour,
        "deviation": deviation,
        "deviation_pct": deviation_pct,
    }


def _persist_closed_helm_cycle_edit(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    closed_at: str,
    status: str,
    filled_quantity: int,
    stored_actual_cost: str | None,
    actual_received: Decimal | None,
    sold_quantity: int,
    sell_quantity: int | None,
    sell_price: Decimal | None,
    metrics: dict[str, Decimal | None],
) -> None:
    skip_reason = (
        (row["skip_reason"] or "operator status correction")
        if status == "SKIPPED"
        else None
    )
    cursor = conn.execute(
        """UPDATE helm_cycles SET
               status=?,closed_at=?,filled_quantity=?,actual_cost_gp=?,
               actual_received_net_gp=?,sold_quantity=?,sell_quantity=?,sell_price_gp=?,
               cogs_gp=?,realized_profit_gp=?,realized_roi_pct=?,slot_hours=?,
               realized_gp_per_hour=?,forecast_deviation_gp=?,forecast_deviation_pct=?,
               skip_reason=?
           WHERE cycle_id=? AND status=? AND closed_at IS ?
             AND filled_quantity IS ? AND sold_quantity IS ?
             AND actual_cost_gp IS ? AND actual_received_net_gp IS ?
             AND sell_quantity IS ? AND sell_price_gp IS ? AND cost_source IS ? AND phase IS ?""",
        (
            status,
            closed_at,
            filled_quantity,
            stored_actual_cost,
            str(actual_received) if actual_received is not None else None,
            sold_quantity,
            sell_quantity,
            str(sell_price) if sell_price is not None else None,
            str(metrics["cogs"]) if metrics["cogs"] is not None else None,
            str(metrics["realized_profit"]) if metrics["realized_profit"] is not None else None,
            str(metrics["roi"]) if metrics["roi"] is not None else None,
            str(metrics["slot_hours"]) if metrics["slot_hours"] is not None else None,
            str(metrics["gp_per_hour"]) if metrics["gp_per_hour"] is not None else None,
            str(metrics["deviation"]) if metrics["deviation"] is not None else None,
            str(metrics["deviation_pct"]) if metrics["deviation_pct"] is not None else None,
            skip_reason,
            cycle_id,
            row["status"],
            row["closed_at"],
            row["filled_quantity"],
            row["sold_quantity"],
            row["actual_cost_gp"],
            row["actual_received_net_gp"],
            row["sell_quantity"],
            row["sell_price_gp"],
            row["cost_source"],
            row["phase"],
        ),
    )
    if cursor.rowcount != 1:
        raise CycleConflictError("Closed cycle changed during correction; reload and retry.")


def _validate_closed_cycle_edit_ledger(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    cycle_id: str,
    changes: dict[str, Any],
) -> None:
    requested_cost = changes.get("actual_cost_gp")
    if "actual_cost_gp" in changes:
        stored_cost = row["actual_cost_gp"]
        if requested_cost is None:
            if stored_cost is not None:
                raise CycleConflictError(
                    "actual_cost_gp cannot be cleared through edit-closed; "
                    "use the audited cost adjustment operation."
                )
        else:
            normalized_cost = _closed_edit_decimal(requested_cost, "actual_cost_gp")
            if stored_cost is None or normalized_cost != _closed_edit_decimal(
                stored_cost,
                "actual_cost_gp",
            ):
                raise CycleConflictError(
                    "actual_cost_gp cannot be changed through edit-closed; "
                    "use adjust_closed_helm_cycle_cost()."
                )


def edit_closed_helm_cycle(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    changes: dict[str, Any],
) -> dict[str, Any]:
    """Correct a completed cycle while preserving immutable BUY and adjustment ledgers."""
    _validate_closed_edit_request(changes)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?",
            (cycle_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] == "ACTIVE":
            raise CycleConflictError("Only a closed cycle can be edited.")
        if row["status"] not in {"CLOSED_FULL", "CLOSED_PARTIAL", "SKIPPED"}:
            raise ValueError("Cycle has an unsupported closed status.")

        _validate_closed_cycle_edit_ledger(
            conn,
            row,
            cycle_id=cycle_id,
            changes=changes,
        )
        adjustment_exists = conn.execute(
            "SELECT 1 FROM helm_cost_adjustments WHERE cycle_id=? LIMIT 1",
            (cycle_id,),
        ).fetchone() is not None
        source_cost: Decimal | None = None
        component_progress: dict[int, tuple[int, Decimal]] | None = None
        actual_cost: Decimal | None
        stored_actual_cost: str | None
        if adjustment_exists:
            source_cost, component_progress = _helm_cycle_cost_source(
                conn,
                row,
                cycle_id=cycle_id,
            )
            _old_max_output, _old_sold, old_ratio = _helm_cycle_cost_ratio(row)
            effective_cost, _old_cogs = _helm_cycle_effective_cost_state(
                conn,
                row,
                cycle_id=cycle_id,
                source_cost=source_cost,
                component_progress=component_progress,
                allocation_ratio=old_ratio,
            )
            actual_cost = effective_cost
            stored_actual_cost = str(effective_cost)
        else:
            legacy_cost_state = _closed_edit_cost_state(
                conn,
                row,
                cycle_id,
            )
            actual_cost = cast(Decimal | None, legacy_cost_state["actual_cost"])
            stored_actual_cost = cast(str | None, legacy_cost_state["stored_actual_cost"])
            component_progress = cast(
                dict[int, tuple[int, Decimal]] | None,
                legacy_cost_state["component_progress"],
            )

        closed_at = _closed_edit_timestamp(row, changes)
        quantity_state = _closed_edit_quantities(row, changes)
        if adjustment_exists and quantity_state["filled_quantity"] != int(
            row["filled_quantity"] or 0
        ):
            raise CycleConflictError(
                "filled_quantity is fixed by the immutable BUY ledger after a cost adjustment."
            )
        money_state = _closed_edit_money_state(
            row,
            changes,
            status=quantity_state["status"],
        )
        row_values = dict(row)
        row_values["filled_quantity"] = quantity_state["filled_quantity"]
        row_values["sell_quantity"] = quantity_state["sell_quantity"]

        adjusted_cogs: Decimal | None = None
        if adjustment_exists:
            if source_cost is None or actual_cost is None:
                raise RuntimeError("Adjusted cycle is missing its confirmed cost state.")
            new_ratio = (
                Decimal(quantity_state["sold_quantity"])
                / Decimal(quantity_state["max_output_quantity"])
                if quantity_state["max_output_quantity"] > 0
                else Decimal("0")
            )
            source_cogs = _allocate_helm_close_cost(
                row_values,
                source_cost,
                sold_quantity=quantity_state["sold_quantity"],
                max_output_quantity=quantity_state["max_output_quantity"],
                component_progress=component_progress,
            )
            adjustment_delta = actual_cost - source_cost
            adjusted_cogs = source_cogs + adjustment_delta * new_ratio
            if adjusted_cogs < 0:
                raise ValueError("Cost adjustment would make realized COGS negative.")

        metrics = _closed_edit_metrics(
            row,
            row_values,
            status=quantity_state["status"],
            actual_cost=actual_cost,
            actual_received=money_state["actual_received"],
            sold_quantity=quantity_state["sold_quantity"],
            max_output_quantity=quantity_state["max_output_quantity"],
            component_progress=component_progress,
            closed_at=closed_at,
            conn=conn,
            cycle_id=cycle_id,
            cogs_override=adjusted_cogs,
        )
        _persist_closed_helm_cycle_edit(
            conn,
            row,
            cycle_id=cycle_id,
            closed_at=closed_at,
            status=quantity_state["status"],
            filled_quantity=quantity_state["filled_quantity"],
            stored_actual_cost=stored_actual_cost,
            actual_received=money_state["actual_received"],
            sold_quantity=quantity_state["sold_quantity"],
            sell_quantity=quantity_state["sell_quantity"],
            sell_price=money_state["sell_price"],
            metrics=metrics,
        )
    return get_helm_cycle(cycle_id, db_path=db_path)

def reopen_helm_cycle(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    reopened_at: str | None = None,
) -> dict[str, Any]:
    """Reopen a closed cycle while preserving every original BUY and SELL event."""
    timestamp = utc_timestamp(reopened_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?",
            (cycle_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] not in {"CLOSED_FULL", "CLOSED_PARTIAL"}:
            raise CycleConflictError(
                "Only CLOSED_FULL or CLOSED_PARTIAL cycles can be reopened."
            )
        if row["closed_at"] is None:
            raise CycleConflictError("Closed cycle is missing closed_at.")
        closed_at = utc_timestamp(str(row["closed_at"]))
        if datetime.fromisoformat(timestamp.replace("Z", "+00:00")) < datetime.fromisoformat(
            closed_at.replace("Z", "+00:00")
        ):
            raise ValueError("reopened_at cannot precede closed_at.")
        adjustment = conn.execute(
            "SELECT 1 FROM helm_cost_adjustments WHERE cycle_id=? LIMIT 1",
            (cycle_id,),
        ).fetchone()
        if adjustment is not None:
            raise CycleConflictError(
                "Cycles with audited cost adjustments cannot be reopened; "
                "the adjustment snapshot chain must remain closed."
            )
        previous_phase = str(row["phase"] or "BUY")
        if previous_phase not in {"BUY", "SELL"}:
            raise CycleConflictError("Closed cycle has an unsupported phase.")
        conn.execute(
            """INSERT INTO helm_cycle_reopen_events (
                reopen_event_id,cycle_id,previous_status,previous_closed_at,
                reopened_at_utc,previous_phase,previous_sell_quantity,
                previous_sell_price_gp,previous_sold_quantity,
                previous_actual_received_net_gp,previous_actual_cost_gp,
                previous_cogs_gp,previous_realized_profit_gp,
                previous_realized_roi_pct,previous_slot_hours,
                previous_realized_gp_per_hour,previous_forecast_deviation_gp,
                previous_forecast_deviation_pct,reason
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                uuid4().hex,
                cycle_id,
                str(row["status"]),
                closed_at,
                timestamp,
                previous_phase,
                row["sell_quantity"],
                row["sell_price_gp"],
                int(row["sold_quantity"] or 0),
                row["actual_received_net_gp"],
                row["actual_cost_gp"],
                row["cogs_gp"],
                row["realized_profit_gp"],
                row["realized_roi_pct"],
                row["slot_hours"],
                row["realized_gp_per_hour"],
                row["forecast_deviation_gp"],
                row["forecast_deviation_pct"],
                "operator reopened cycle",
            ),
        )
        cursor = conn.execute(
            """UPDATE helm_cycles SET
                   status='ACTIVE',closed_at=NULL,phase='BUY',phase_changed_at=?,
                   sell_quantity=NULL,sell_price_gp=NULL,cogs_gp=NULL,
                   realized_profit_gp=NULL,realized_roi_pct=NULL,slot_hours=NULL,
                   realized_gp_per_hour=NULL,forecast_deviation_gp=NULL,
                   forecast_deviation_pct=NULL,skip_reason=NULL
               WHERE cycle_id=? AND status=? AND closed_at IS ?
                 AND filled_quantity IS ? AND sold_quantity IS ?
                 AND actual_received_net_gp IS ? AND actual_cost_gp IS ?
                 AND cogs_gp IS ? AND phase IS ? AND sell_quantity IS ?""",
            (
                timestamp,
                cycle_id,
                row["status"],
                row["closed_at"],
                row["filled_quantity"],
                row["sold_quantity"],
                row["actual_received_net_gp"],
                row["actual_cost_gp"],
                row["cogs_gp"],
                row["phase"],
                row["sell_quantity"],
            ),
        )
        if cursor.rowcount != 1:
            raise CycleConflictError(
                "Cycle changed while reopening; reload and retry."
            )
    return get_helm_cycle(cycle_id, db_path=db_path)


def skip_helm_cycle(
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
    cycle_id: str,
    reason: str = "manually skipped by operator",
    skipped_at: str | None = None,
) -> dict[str, Any]:
    """Manually skip an ACTIVE cycle while preserving its recorded transaction history."""
    if not isinstance(reason, str):
        raise ValueError("skip reason must be a string.")
    normalized_reason = reason.strip()
    if not normalized_reason or len(normalized_reason) > 250:
        raise ValueError("skip reason must contain 1 to 250 characters.")
    timestamp = utc_timestamp(skipped_at)
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        row = conn.execute(
            "SELECT status FROM helm_cycles WHERE cycle_id=?", (cycle_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        if row["status"] != "ACTIVE":
            raise CycleConflictError("Only an ACTIVE cycle can be skipped.")
        cursor = conn.execute(
            """UPDATE helm_cycles SET
                   status='SKIPPED',closed_at=?,skip_reason=?,
                   cogs_gp=NULL,realized_profit_gp=NULL,realized_roi_pct=NULL,
                   slot_hours=NULL,realized_gp_per_hour=NULL,
                   forecast_deviation_gp=NULL,forecast_deviation_pct=NULL
               WHERE cycle_id=? AND status='ACTIVE'""",
            (timestamp, normalized_reason, cycle_id),
        )
        if cursor.rowcount != 1:
            raise CycleConflictError("Cycle changed while it was being skipped.")
    return get_helm_cycle(cycle_id, db_path=db_path)

def get_helm_cycle(
    cycle_id: str,
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Return one ledger record with optional per-ingredient BUY progress."""
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM helm_cycles WHERE cycle_id=?", (cycle_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
        return _hydrate_helm_cycle(conn, row)


def list_helm_cycles(
    db_path: str | Path = DEFAULT_DB_PATH,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List recent HELM cycles with component progress when metadata exists."""
    init_helm_ledger(db_path)
    with _connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM helm_cycles ORDER BY started_at DESC LIMIT ?",
            (max(1, min(limit, 500)),),
        ).fetchall()
        return [_hydrate_helm_cycle(conn, row) for row in rows]
