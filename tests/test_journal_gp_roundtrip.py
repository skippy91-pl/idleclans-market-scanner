from __future__ import annotations

import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from idleclans_market_flipper.journal import append_event, create_offer


class JournalGpRoundTripTests(unittest.TestCase):
    def test_integer_gp_boundary_round_trips_exactly_through_sqlite_real(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            database = Path(temporary_directory) / "journal.sqlite"
            maximum_offer_price = 2_000_000_000
            for index, (side, actual_gold_delta) in enumerate(
                (("BUY", -maximum_offer_price), ("SELL", maximum_offer_price))
            ):
                offer_id = f"offer-{index}"
                create_offer(
                    db_path=database,
                    offer_id=offer_id,
                    cycle_id=f"cycle-{index}",
                    item_id=42,
                    side=side,
                    limit_price=maximum_offer_price,
                    quantity=2,
                    listed_at="2026-12-12T10:00:00Z",
                )
                append_event(
                    db_path=database,
                    offer_id=offer_id,
                    event_type="PARTIAL_FILL",
                    event_at="2026-12-12T10:01:00Z",
                    fill_quantity_delta=1,
                    actual_gold_delta=Decimal(actual_gold_delta),
                )

            with sqlite3.connect(database) as connection:
                rows = connection.execute(
                    """SELECT o.limit_price, e.actual_gold_delta
                       FROM offers AS o
                       JOIN offer_events AS e USING (offer_id)
                       WHERE e.event_type='PARTIAL_FILL'
                       ORDER BY o.offer_id"""
                ).fetchall()

            self.assertEqual(len(rows), 2)
            for limit_price, actual_gold_delta in rows:
                self.assertEqual(Decimal(str(limit_price)), Decimal(maximum_offer_price))
                self.assertIn(
                    Decimal(str(actual_gold_delta)),
                    {Decimal(-maximum_offer_price), Decimal(maximum_offer_price)},
                )
                self.assertEqual(
                    float(Decimal(str(actual_gold_delta))),
                    actual_gold_delta,
                )


if __name__ == "__main__":
    unittest.main()
