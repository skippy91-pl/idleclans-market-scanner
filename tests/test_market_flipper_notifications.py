import sqlite3
import tempfile
import unittest
from pathlib import Path

from idleclans_market_flipper.notification_state import (
    DEFAULT_CHANGE_THRESHOLD_PCT,
    DEFAULT_COOLDOWN_SECONDS,
    _liquidity_status,
    _report_liquidity_states,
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


def liquidity_candidate(status, *, item_id=42, net_profit=6.75, quantity=1000):
    row = candidate(item_id=item_id, net_profit=net_profit)
    row["quantity_scenarios"] = {
        str(quantity): {
            "execution_feasibility": {
                "requested_quantity": quantity,
                "liquidity_status": status,
                "visible_depth_covers_requested_quantity": (
                    status == "sufficient_visible_liquidity"
                ),
            }
        }
    }
    return row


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
        self.assertEqual(
            self.prepare(
                report(candidate()), now=1000 + DEFAULT_COOLDOWN_SECONDS + 1
            ),
            [],
        )

    def test_profit_change_must_reach_five_percent_from_last_sent_baseline(self):
        first = self.prepare(report(candidate(net_profit=10)), now=1000)
        self.mark(first, now=1000)

        cooldown_end = 1000 + DEFAULT_COOLDOWN_SECONDS
        self.assertEqual(
            self.prepare(report(candidate(net_profit=10.49)), now=cooldown_end), []
        )
        changed = self.prepare(report(candidate(net_profit=10.5)), now=cooldown_end + 1)
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["notification_reason"], "changed")

    def test_small_changes_do_not_accumulate_between_scans(self):
        first = self.prepare(report(candidate(net_profit=10)), now=1000)
        self.mark(first, now=1000)

        self.assertEqual(self.prepare(report(candidate(net_profit=10.4)), now=1100), [])
        self.assertEqual(self.prepare(report(candidate(net_profit=10.4)), now=1200), [])
        self.assertEqual(
            self.prepare(
                report(candidate(net_profit=10.4)), now=1000 + DEFAULT_COOLDOWN_SECONDS
            ),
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
        returned = self.prepare(
            report(candidate()), now=1000 + DEFAULT_COOLDOWN_SECONDS
        )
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
        rows = [
            candidate(item_id=n, net_profit=float(n), name=f"Item {n}")
            for n in range(1, 8)
        ]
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

    def test_liquidity_limited_and_incomplete_books_do_not_start_cooldown(self):
        limited = liquidity_candidate("liquidity_limited")
        incomplete = liquidity_candidate("incomplete_book")
        sufficient = liquidity_candidate("sufficient_visible_liquidity")

        self.assertEqual(self.prepare(report(limited), now=1000), [])
        self.assertEqual(self.prepare(report(incomplete), now=1050), [])

        with sqlite3.connect(self.db) as connection:
            state = connection.execute(
                """
                SELECT active, last_notified_at, liquidity_status
                FROM recommendation_state_v2
                WHERE item_id = 42 AND quantity = 1000
                """
            ).fetchone()
        self.assertEqual(state, (0, None, "incomplete_book"))

        first_real_recommendation = self.prepare(report(sufficient), now=1100)
        self.assertEqual(len(first_real_recommendation), 1)
        self.assertEqual(
            first_real_recommendation[0]["notification_reason"],
            "new",
        )

    def test_cooldown_starts_after_real_alert_and_applies_after_liquidity_returns(self):
        sufficient = liquidity_candidate("sufficient_visible_liquidity")
        limited = liquidity_candidate("liquidity_limited")

        first = self.prepare(report(sufficient), now=1000)
        self.mark(first, now=1000)
        self.assertEqual(self.prepare(report(limited), now=1100), [])
        self.assertEqual(
            self.prepare(report(sufficient), now=1000 + DEFAULT_COOLDOWN_SECONDS - 1),
            [],
        )

        returned = self.prepare(
            report(sufficient),
            now=1000 + DEFAULT_COOLDOWN_SECONDS,
        )
        self.assertEqual(len(returned), 1)
        self.assertEqual(returned[0]["notification_reason"], "return")

    def test_notification_state_is_isolated_by_target_quantity(self):
        row = liquidity_candidate("sufficient_visible_liquidity")
        first = self.prepare(report(row), now=1000, quantity=1000)
        self.mark(first, now=1000)
        second = self.prepare(report(row), now=1001, quantity=250)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["notification_reason"], "new")
        self.mark(second, now=1001)
        self.assertEqual(
            self.prepare(report(row), now=1002, quantity=250),
            [],
        )

    def test_legacy_state_table_is_migrated_and_preserves_sent_cooldown(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute(
                """
                CREATE TABLE recommendation_state (
                    item_id INTEGER PRIMARY KEY,
                    active INTEGER NOT NULL DEFAULT 0,
                    last_notified_at REAL,
                    last_notified_net_profit_per_unit REAL,
                    pending_reason TEXT
                )
                """
            )
            connection.execute(
                """
                INSERT INTO recommendation_state
                VALUES (42, 1, 1000, 6.75, NULL)
                """
            )

        selected = self.prepare(report(candidate()), now=1100)
        self.assertEqual(selected, [])
        with sqlite3.connect(self.db) as connection:
            migrated = connection.execute(
                """
                SELECT active, last_notified_at,
                       last_notified_net_profit_per_unit, liquidity_status
                FROM recommendation_state_v2
                WHERE item_id = 42 AND quantity = 1000
                """
            ).fetchone()
        self.assertEqual(migrated, (1, 1000.0, 6.75, "legacy_top1"))

    def test_invalid_report_options_and_timestamps_are_rejected(self):
        for payload in (None, [], "report"):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.prepare(payload, now=1000)
        invalid_options = (
            {"max_items": 0},
            {"max_items": 11},
            {"max_items": True},
            {"max_items": 1.5},
            {"quantity": 0},
            {"quantity": True},
            {"change_threshold_pct": 0},
            {"change_threshold_pct": True},
            {"change_threshold_pct": float("nan")},
            {"change_threshold_pct": float("inf")},
            {"change_threshold_pct": "5"},
            {"cooldown_seconds": -1},
            {"cooldown_seconds": True},
            {"cooldown_seconds": float("nan")},
            {"cooldown_seconds": float("inf")},
            {"cooldown_seconds": "10"},
        )
        for options in invalid_options:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.prepare(report(candidate()), now=1000, **options)
        for invalid_now in (float("nan"), float("inf"), True, "not-a-time"):
            with self.subTest(now=invalid_now), self.assertRaises(ValueError):
                self.prepare(report(candidate()), now=invalid_now)

    def test_liquidity_parser_is_fail_closed_and_ignores_invalid_candidate_ids(self):
        payload = report(
            liquidity_candidate("unknown"),
            {"item_id": True, "opportunity_status": "positive_after_tax"},
            None,
        )
        selected = self.prepare(payload, now=1000)
        self.assertEqual(selected, [])
        with sqlite3.connect(self.db) as connection:
            states = connection.execute(
                "SELECT item_id, liquidity_status FROM recommendation_state_v2"
            ).fetchall()
        self.assertEqual(states, [(42, "unknown")])

    def test_invalid_eligible_item_id_and_sent_records_are_rejected(self):
        invalid_id = candidate()
        invalid_id["item_id"] = True
        with self.assertRaisesRegex(ValueError, "invalid item_id"):
            self.prepare(report(invalid_id), now=1000)

        for rows, now in (
            ([{}], 1000),
            ([{"item_id": 42, "net_profit_per_unit": -1}], 1000),
            ([{"item_id": 42, "net_profit_per_unit": float("nan")}], 1000),
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.mark(rows, now=now)
        with self.assertRaises(ValueError):
            self.mark([candidate()], now=float("nan"))
        self.mark([], now=float("nan"))

    def test_profit_change_percentage_handles_missing_and_invalid_baselines(self):
        from idleclans_market_flipper.notification_state import _profit_change_pct

        for baseline in (None, 0, -1, float("nan"), float("inf")):
            with self.subTest(baseline=baseline):
                self.assertIsNone(_profit_change_pct(10, baseline))
        self.assertAlmostEqual(_profit_change_pct(10, 10.5), 100 / 21)

    def test_malformed_legacy_schema_is_marked_migrated_without_copying_rows(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute(
                "CREATE TABLE recommendation_state (unrelated TEXT)"
            )
            connection.execute(
                "INSERT INTO recommendation_state VALUES ('legacy')"
            )
        self.assertEqual(self.prepare(report(), now=1000), [])
        with sqlite3.connect(self.db) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM recommendation_state_v2"
            ).fetchone()[0]
            marker = connection.execute(
                """
                SELECT value FROM notification_state_meta
                WHERE key = 'legacy_state_v1_migrated'
                """
            ).fetchone()
        self.assertEqual(count, 0)
        self.assertEqual(marker, ("1",))

    def test_mark_sent_infers_quantity_from_execution_scenario_when_metadata_missing(self):
        row = candidate()
        row["quantity_scenarios"] = {
            "ignored": None,
            "250": {
                "execution_feasibility": {
                    "requested_quantity": 250,
                    "liquidity_status": "sufficient_visible_liquidity",
                }
            },
        }
        self.mark([row], now=1234)
        with sqlite3.connect(self.db) as connection:
            state = connection.execute(
                """
                SELECT quantity, last_notified_at, liquidity_status
                FROM recommendation_state_v2
                WHERE item_id = 42
                """
            ).fetchone()
        self.assertEqual(
            state,
            (250, 1234.0, "sufficient_visible_liquidity"),
        )

    def test_mark_sent_legacy_fallback_uses_default_quantity(self):
        self.mark([candidate()], now=2000)
        with sqlite3.connect(self.db) as connection:
            state = connection.execute(
                """
                SELECT quantity, liquidity_status
                FROM recommendation_state_v2
                WHERE item_id = 42
                """
            ).fetchone()
        self.assertEqual(state, (1000, "legacy_top1"))

    def test_liquidity_helpers_cover_legacy_malformed_and_invalid_report_paths(self):
        self.assertEqual(_liquidity_status(candidate(), 1000), "legacy_top1")
        self.assertEqual(
            _liquidity_status({"quantity_scenarios": []}, 1000),
            "legacy_top1",
        )
        self.assertEqual(
            _liquidity_status(
                {"quantity_scenarios": {"1000": {"execution_feasibility": None}}},
                1000,
            ),
            "unknown",
        )
        self.assertEqual(
            _report_liquidity_states(report(candidate(), None), 1000),
            {42: "legacy_top1"},
        )
        with self.assertRaisesRegex(ValueError, "candidates array"):
            _report_liquidity_states({"candidates": None}, 1000)


if __name__ == "__main__":
    unittest.main()
