"""Local SQLite journal for manually observed Player Market offers."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .sqlite_utils import connect_sqlite

DEFAULT_DB_PATH = Path.home() / ".idleclans-market-flipper" / "market_flipper.db"
SCHEMA_VERSION = 1
TERMINAL_STATUSES = {"COMPLETED", "CANCELLED"}
EVENT_TYPES = {"PARTIAL_FILL", "PRICE_CHANGED", "CANCELLED", "COMPLETED", "COLLECTED"}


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


def init_journal(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
    """Create or validate the journal schema and return its database path."""
    path = Path(db_path).expanduser()
    with _connection(path) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"Journal schema version {version} is newer than this application supports."
            )
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS offers (
                offer_id TEXT PRIMARY KEY,
                cycle_id TEXT NOT NULL,
                item_id INTEGER NOT NULL CHECK(item_id > 0),
                side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
                listed_at TEXT NOT NULL,
                limit_price REAL NOT NULL CHECK(limit_price > 0),
                quantity REAL NOT NULL CHECK(quantity > 0),
                filled_quantity REAL NOT NULL DEFAULT 0 CHECK(filled_quantity >= 0),
                status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'PARTIAL', 'COMPLETED', 'CANCELLED')),
                closed_at TEXT,
                note TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_flipper_offers_cycle ON offers(cycle_id);
            CREATE TABLE IF NOT EXISTS offer_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                offer_id TEXT NOT NULL REFERENCES offers(offer_id) ON DELETE RESTRICT,
                event_type TEXT NOT NULL CHECK(event_type IN ('LISTED', 'PARTIAL_FILL', 'PRICE_CHANGED', 'CANCELLED', 'COMPLETED', 'COLLECTED')),
                event_at TEXT NOT NULL,
                limit_price REAL,
                fill_quantity_delta REAL NOT NULL DEFAULT 0 CHECK(fill_quantity_delta >= 0),
                actual_gold_delta REAL,
                note TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_flipper_events_offer ON offer_events(offer_id, event_at);
            PRAGMA user_version = 1;
            """
        )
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
                float(qty),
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
            float(fill_delta),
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
            (current_price, float(new_filled), new_status, closed_at, offer_id),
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
