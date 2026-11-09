import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.notification_state import (
    DEFAULT_CHANGE_THRESHOLD_PCT,
    DEFAULT_COOLDOWN_SECONDS,
    mark_notifications_sent,
    prepare_notification_candidates,
)


def candidate(item_id=42, net_profit=6.75, bid=95, ask=110, name="Item"):
    return {
        "item_id": item_id,
        "name": name,
        "opportunity_status": "positive_after_tax",
        "best_bid_price": bid,
        "best_bid_quantity": 3000,
        "best_ask_price": ask,
        "best_ask_quantity": 3000,
        "net_profit_per_unit": net_profit,
    }


def report(*rows):
    return {"candidates": list(rows), "captured_at_utc": "2026-11-09T18:00:00+00:00"}


class MarketFlipperNotificationStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "notifications.db"

    def tearDown(self):
        self.temp.cleanup()

    def prepare(self, payload, now, **kwargs):
        return prepare_notification_candidates(self.db, payload, now=now, **kwargs)

    def mark(self, rows, now):
        mark_notifications_sent(self.db, rows, now=now)

    def test_first_eligible_recommendation_is_sent_once(self):
        selected = self.prepare(report(candidate()), now=1000)
        self.assertEqual([row["item_id"] for row in selected], [42])
        self.assertEqual(selected[0]["notification_reason"], "new")
        self.mark(selected, now=1000)

        self.assertEqual(self.prepare(report(candidate()), now=1100), [])
        self.assertEqual(self.prepare(report(candidate()), now=1000 + DEFAULT_COOLDOWN_SECONDS + 1), [])

    def test_profit_change_must_reach_five_percent_from_last_sent_baseline(self):
        first = self.prepare(report(candidate(net_profit=10)), now=1000)
        self.mark(first, now=1000)

        cooldown_end = 1000 + DEFAULT_COOLDOWN_SECONDS
        self.assertEqual(self.prepare(report(candidate(net_profit=10.49)), now=cooldown_end), [])
        changed = self.prepare(report(candidate(net_profit=10.5)), now=cooldown_end + 1)
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["notification_reason"], "changed")

    def test_small_changes_do_not_accumulate_between_scans(self):
        first = self.prepare(report(candidate(net_profit=10)), now=1000)
        self.mark(first, now=1000)

        self.assertEqual(self.prepare(report(candidate(net_profit=10.4)), now=1100), [])
        self.assertEqual(self.prepare(report(candidate(net_profit=10.4)), now=1200), [])
        self.assertEqual(
            self.prepare(report(candidate(net_profit=10.4)), now=1000 + DEFAULT_COOLDOWN_SECONDS),
            [],
        )

    def test_changed_alert_waits_for_per_item_two_hour_cooldown(self):
        first = self.prepare(report(candidate(net_profit=10)), now=1000)
        self.mark(first, now=1000)

        changed_report = report(candidate(net_profit=11))
        self.assertEqual(self.prepare(changed_report, now=1000 + 3600), [])
        selected = self.prepare(changed_report, now=1000 + DEFAULT_COOLDOWN_SECONDS)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["notification_reason"], "changed")

    def test_returning_candidate_is_deferred_until_cooldown_expires(self):
        first = self.prepare(report(candidate()), now=1000)
        self.mark(first, now=1000)

        self.assertEqual(self.prepare(report(), now=1100), [])
        self.assertEqual(self.prepare(report(candidate()), now=1200), [])
        self.assertEqual(
            self.prepare(report(candidate()), now=1000 + DEFAULT_COOLDOWN_SECONDS - 1),
            [],
        )
        returned = self.prepare(report(candidate()), now=1000 + DEFAULT_COOLDOWN_SECONDS)
        self.assertEqual(len(returned), 1)
        self.assertEqual(returned[0]["notification_reason"], "return")

    def test_new_event_remains_pending_until_successful_delivery(self):
        first = self.prepare(report(candidate()), now=1000)
        self.assertEqual(first[0]["notification_reason"], "new")
        # No mark-as-sent call simulates a webhook failure.
        retry = self.prepare(report(candidate()), now=1100)
        self.assertEqual(len(retry), 1)
        self.assertEqual(retry[0]["notification_reason"], "new")

    def test_state_survives_reopening_database_and_mark_advances_baseline(self):
        first = self.prepare(report(candidate(net_profit=10)), now=1000)
        self.mark(first, now=1000)
        # A fresh call opens the same SQLite file and sees the previous state.
        self.assertEqual(self.prepare(report(candidate(net_profit=10.4)), now=1001), [])
        cooldown_end = 1000 + DEFAULT_COOLDOWN_SECONDS
        changed = self.prepare(report(candidate(net_profit=10.5)), now=cooldown_end)
        self.mark(changed, now=cooldown_end)
        self.assertEqual(self.prepare(report(candidate(net_profit=10.5)), now=9000), [])

    def test_only_five_best_eligible_candidates_are_considered(self):
        rows = [candidate(item_id=n, net_profit=float(n), name=f"Item {n}") for n in range(1, 8)]
        selected = self.prepare(report(*rows), now=1000)
        self.assertEqual([row["item_id"] for row in selected], [7, 6, 5, 4, 3])

    def test_threshold_and_cooldown_are_validated(self):
        with self.assertRaises(ValueError):
            self.prepare(report(candidate()), now=1000, change_threshold_pct=0)
        with self.assertRaises(ValueError):
            self.prepare(report(candidate()), now=1000, cooldown_seconds=-1)

    def test_default_threshold_and_cooldown_match_accepted_policy(self):
        self.assertEqual(DEFAULT_CHANGE_THRESHOLD_PCT, 5.0)
        self.assertEqual(DEFAULT_COOLDOWN_SECONDS, 7200)


if __name__ == "__main__":
    unittest.main()
