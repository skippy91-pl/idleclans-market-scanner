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
    connection = sqlite3.connect(path)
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

    with _connection(db_path) as conn:
        offer = conn.execute(
            "SELECT * FROM offers WHERE offer_id = ?", (offer_id,)
        ).fetchone()
        if offer is None:
            raise ValueError(f"Unknown offer_id: {offer_id}.")
        status = offer["status"]
        if status in TERMINAL_STATUSES and event_type != "COLLECTED":
            raise ValueError(f"Offer {offer_id} is already {status}.")
        latest_event = conn.execute(
            "SELECT event_at FROM offer_events WHERE offer_id = ? ORDER BY event_at DESC, event_id DESC LIMIT 1",
            (offer_id,),
        ).fetchone()
        if timestamp < offer["listed_at"] or (
            latest_event and timestamp < latest_event["event_at"]
        ):
            raise ValueError(
                "Offer event timestamps must not precede listing or a previously recorded event."
            )
        if gold_delta is not None:
            prior_settlement = conn.execute(
                "SELECT event_type FROM offer_events WHERE offer_id = ? AND actual_gold_delta IS NOT NULL",
                (offer_id,),
            ).fetchall()
            if event_type == "COLLECTED" and prior_settlement:
                raise ValueError(
                    "COLLECTED settlement cannot be combined with gold deltas already recorded on fills."
                )
            if event_type in {"PARTIAL_FILL", "COMPLETED"} and any(
                row["event_type"] == "COLLECTED" for row in prior_settlement
            ):
                raise ValueError(
                    "Fill settlement cannot be added after a COLLECTED total settlement."
                )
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
        if (
            event_type in {"CANCELLED", "COLLECTED", "PRICE_CHANGED"}
            and fill_delta != 0
        ):
            raise ValueError(f"{event_type} cannot change filled quantity.")

        current_price = float(price) if price is not None else offer["limit_price"]
        new_status = status
        closed_at = offer["closed_at"]
        if event_type == "PARTIAL_FILL":
            new_status = "PARTIAL"
        elif event_type == "COMPLETED":
            new_status = "COMPLETED"
            closed_at = timestamp
        elif event_type == "CANCELLED":
            new_status = "CANCELLED"
            closed_at = timestamp

        conn.execute(
            """INSERT INTO offer_events
               (offer_id, event_type, event_at, limit_price, fill_quantity_delta, actual_gold_delta, note)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                offer_id,
                event_type,
                timestamp,
                current_price
                if event_type in {"PRICE_CHANGED", "PARTIAL_FILL", "COMPLETED"}
                else None,
                float(fill_delta),
                float(gold_delta) if gold_delta is not None else None,
                note,
            ),
        )
        conn.execute(
            "UPDATE offers SET limit_price = ?, filled_quantity = ?, status = ?, closed_at = ? WHERE offer_id = ?",
            (current_price, float(new_filled), new_status, closed_at, offer_id),
        )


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

    events_by_offer: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        events_by_offer.setdefault(event["offer_id"], []).append(event)
    offers_by_cycle: dict[str, list[dict[str, Any]]] = {}
    for offer in offers:
        offers_by_cycle.setdefault(offer["cycle_id"], []).append(offer)

    cycles: list[dict[str, Any]] = []
    for cycle_id, cycle_offers in sorted(offers_by_cycle.items()):
        buy_filled = sum(
            float(row["filled_quantity"])
            for row in cycle_offers
            if row["side"] == "BUY"
        )
        sell_filled = sum(
            float(row["filled_quantity"])
            for row in cycle_offers
            if row["side"] == "SELL"
        )
        all_closed = all(row["status"] in TERMINAL_STATUSES for row in cycle_offers)
        settlement_complete = True
        gold_deltas: list[float] = []
        for offer in cycle_offers:
            offer_events = events_by_offer.get(offer["offer_id"], [])
            filled_quantity = float(offer["filled_quantity"])
            settlement_events = [
                event
                for event in offer_events
                if event["actual_gold_delta"] is not None
            ]
            collected_events = [
                event
                for event in settlement_events
                if event["event_type"] == "COLLECTED"
            ]
            if filled_quantity <= 0:
                offer_settled = True
            elif len(collected_events) == 1 and len(settlement_events) == 1:
                # One COLLECTED entry may record the complete actual gold movement for the offer.
                offer_settled = True
            else:
                settled_fill_quantity = sum(
                    float(event["fill_quantity_delta"])
                    for event in settlement_events
                    if event["event_type"] in {"PARTIAL_FILL", "COMPLETED"}
                )
                offer_settled = not collected_events and math.isclose(
                    settled_fill_quantity, filled_quantity, rel_tol=1e-9, abs_tol=1e-9
                )
            if offer_settled:
                gold_deltas.extend(
                    float(event["actual_gold_delta"]) for event in settlement_events
                )
            else:
                settlement_complete = False
        net_profit = sum(gold_deltas) if settlement_complete else None
        slot_hours = 0.0
        if all_closed:
            for row in cycle_offers:
                start = datetime.fromisoformat(row["listed_at"].replace("Z", "+00:00"))
                end = datetime.fromisoformat(row["closed_at"].replace("Z", "+00:00"))
                elapsed = (end - start).total_seconds() / 3600
                if elapsed < 0:
                    raise RuntimeError(
                        f"Negative offer duration found for {row['offer_id']}."
                    )
                slot_hours += elapsed

        same_item = len({row["item_id"] for row in cycle_offers}) == 1
        balanced = buy_filled > 0 and math.isclose(
            buy_filled, sell_filled, rel_tol=1e-9, abs_tol=1e-9
        )
        if not same_item:
            cycle_status = "mixed_items"
        elif not all_closed:
            cycle_status = "open_offers"
        elif not balanced:
            cycle_status = "not_round_tripped"
        elif not settlement_complete:
            cycle_status = "settlement_missing"
        else:
            cycle_status = "complete"

        pph = None
        if cycle_status == "complete" and net_profit is not None and slot_hours > 0:
            pph = net_profit / slot_hours
        cycles.append(
            {
                "cycle_id": cycle_id,
                "item_id": cycle_offers[0]["item_id"],
                "offer_count": len(cycle_offers),
                "buy_filled_quantity": buy_filled,
                "sell_filled_quantity": sell_filled,
                "active_slot_hours": slot_hours if all_closed else None,
                "realized_net_gold_delta": net_profit,
                "profit_per_slot_hour": pph,
                "status": cycle_status,
            }
        )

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
