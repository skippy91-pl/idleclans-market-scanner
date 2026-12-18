"""Regression checks for the isolated HELM player inventory ledger."""

from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import tools.helm_dashboard as helm_dashboard_module
import tools.helm_inventory as inventory_module
from tools.helm_dashboard_storage import connect_read_only, market_history_status
from tools.helm_inventory import (
    cached_tax,
    decide,
    history_reference,
    init_inventory,
    init_market_cache,
    liquidation_advice,
    load_inventory_refresh_states,
    load_trade_history,
    normalize_tax,
    parse_trade_history,
    percentiles,
    recipe_catalog,
    replace_item_catalog,
    save_inventory_refresh_state,
    save_tax,
    save_trade_history,
    seed_recipe_catalog,
    sell_inventory,
    sweep_bids,
    undo_sale,
    upsert_inventory,
)
from tools.market_flipper import persist_helm_market_tax


class InventoryLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.helm_db = Path(self.temporary.name) / "helm.sqlite"
        self.cache_db = Path(self.temporary.name) / "cache.sqlite"
        self.history_db = Path(self.temporary.name) / "market_history.db"
        init_inventory(self.helm_db)
        init_market_cache(self.cache_db)
        with helm_dashboard_module._inventory_alert_queue_lock:
            helm_dashboard_module._pending_inventory_alerts.clear()
            helm_dashboard_module._pending_inventory_alert_ids.clear()

    def tearDown(self) -> None:
        with helm_dashboard_module._inventory_alert_queue_lock:
            helm_dashboard_module._pending_inventory_alerts.clear()
            helm_dashboard_module._pending_inventory_alert_ids.clear()
        self.temporary.cleanup()

    def test_tax_normalization_validation_cache_ttl_and_fallback(self) -> None:
        self.assertEqual(normalize_tax(5), Decimal("0.05"))
        self.assertEqual(normalize_tax("100"), Decimal("1"))
        for invalid in (None, "NaN", "Infinity", -1, 101):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_tax(invalid)
        now = datetime(2026, 11, 24, tzinfo=UTC)
        self.assertEqual(cached_tax(self.cache_db, now=now)["rate"], Decimal("0.05"))
        save_tax(self.cache_db, "7.5", now=now)
        self.assertEqual(cached_tax(self.cache_db, now=now + timedelta(seconds=10))["rate"], Decimal("0.075"))
        stale = cached_tax(self.cache_db, now=now + timedelta(hours=2))
        self.assertEqual(stale["source"], "stale_cache")
        self.assertEqual(stale["rate"], Decimal("0.075"))
        self.assertEqual(stale["fallback_reason"], "cache_expired")

    def test_inventory_closes_connections_after_success_and_error(self) -> None:
        connections: list[sqlite3.Connection] = []
        original_connect = inventory_module._connect

        def tracked_connect(path: str | Path) -> sqlite3.Connection:
            connection = original_connect(path)
            connections.append(connection)
            return connection

        with patch.object(inventory_module, "_connect", side_effect=tracked_connect):
            upsert_inventory(self.helm_db, 17, "Pine plank", 10)
            with self.assertRaises(ValueError):
                sell_inventory(self.helm_db, 999, 1, "1", Decimal("0.05"))

        self.assertEqual(len(connections), 2)
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

    def test_flipper_tax_is_synchronized_to_helm_cache_without_inventory(self) -> None:
        report = {"settings": {"sell_tax_percentage": 1.0}}
        persist_helm_market_tax(report, str(self.cache_db))
        tax = cached_tax(self.cache_db)
        self.assertEqual(tax["rate"], Decimal("0.01"))
        self.assertEqual(tax["source"], "api_cache")
        self.assertIsNone(tax["fallback_reason"])

    def test_flipper_report_without_tax_does_not_overwrite_cached_rate(self) -> None:
        now = datetime(2026, 11, 24, tzinfo=UTC)
        save_tax(self.cache_db, "2", now=now)
        persisted = persist_helm_market_tax({"settings": {}}, str(self.cache_db))
        self.assertFalse(persisted)
        tax = cached_tax(self.cache_db, now=now)
        self.assertEqual(tax["rate"], Decimal("0.02"))
        self.assertEqual(tax["source"], "api_cache")

    def test_tax_fallback_reports_missing_and_invalid_cache_reasons(self) -> None:
        now = datetime(2026, 11, 24, tzinfo=UTC)
        missing = cached_tax(self.cache_db, now=now)
        self.assertEqual(missing["source"], "fallback")
        self.assertEqual(missing["fallback_reason"], "cache_missing")
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_market_settings(setting_key,setting_value,fetched_at) "
                "VALUES('sell_tax_rate','NaN',?)",
                (now.isoformat(),),
            )
        invalid = cached_tax(self.cache_db, now=now)
        self.assertEqual(invalid["source"], "fallback")
        self.assertEqual(invalid["fallback_reason"], "cache_invalid")
        self.assertEqual(invalid["rate"], Decimal("0.05"))

    def test_inventory_ledger_and_market_cache_are_separate(self) -> None:
        with sqlite3.connect(self.helm_db) as inventory_db:
            inventory_tables = {row[0] for row in inventory_db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        with sqlite3.connect(self.cache_db) as cache_db:
            cache_tables = {row[0] for row in cache_db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("player_inventory", inventory_tables)
        self.assertIn("player_inventory_sales", inventory_tables)
        self.assertNotIn("helm_market_settings", inventory_tables)
        self.assertIn("helm_market_settings", cache_tables)
        self.assertIn("helm_item_catalog", cache_tables)
        self.assertIn("helm_inventory_books", cache_tables)

    def test_recipe_catalog_fallback_and_atomic_metadata_refresh(self) -> None:
        recipe_path = Path(__file__).resolve().parents[1] / "data" / "crafting_recipes.json"
        fallback = recipe_catalog(recipe_path)
        self.assertTrue(fallback)
        self.assertTrue(any(row["item_name"] == "Chestnut plank" for row in fallback))
        seed_recipe_catalog(self.cache_db, recipe_path)
        with sqlite3.connect(self.cache_db) as connection:
            before = connection.execute("SELECT COUNT(*) FROM helm_item_catalog").fetchone()[0]
        self.assertEqual(replace_item_catalog(self.cache_db, []), 0)
        with sqlite3.connect(self.cache_db) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM helm_item_catalog").fetchone()[0], before)
        self.assertEqual(replace_item_catalog(self.cache_db, [
            {"id": 101, "name": "Spruce Plank", "tradeable": True, "discontinued": False},
        ]), 1)
        with sqlite3.connect(self.cache_db) as connection:
            row = connection.execute("SELECT item_name,tradeable,discontinued FROM helm_item_catalog WHERE item_id=101").fetchone()
        self.assertEqual(row, ("Spruce Plank", 1, 0))

    def test_inventory_alert_requires_timestamped_api_tax(self) -> None:
        self.assertTrue(helm_dashboard_module._inventory_tax_allows_alert({
            "source": "api_cache", "fetched_at": "2026-12-12T12:00:00+00:00",
        }))
        for tax_info in (
            {"source": "api_cache", "fetched_at": None},
            {"source": "stale_cache", "fetched_at": "2026-12-12T11:00:00+00:00"},
            {"source": "fallback", "fetched_at": None},
        ):
            with self.subTest(tax_info=tax_info):
                self.assertFalse(helm_dashboard_module._inventory_tax_allows_alert(tax_info))

    def test_inventory_book_refresh_fetches_missing_and_expired_books_only(self) -> None:
        upsert_inventory(self.helm_db, 17, "Pine plank", 10)
        now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
        calls: list[str] = []

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object, retry_on_rate_limit: bool = True) -> object:
            calls.append(path)
            if path == "/api/Items/metadata":
                return [{"id": 17, "name": "Pine plank", "tradeable": True, "discontinued": False}]
            if "/prices/history/" in path:
                return [{"itemId": 17, "timestamp": now.isoformat(),
                         "averagePrice": 105, "tradeVolume": 50,
                         "lowesSellPrice": 100, "highestSellPrice": 110}]
            return {
                "itemId": 17,
                "highestBuyPricesWithVolume": [{"key": "100", "value": "5"}],
                "lowestSellPricesWithVolume": [{"key": "110", "value": "4"}],
            }

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            self.assertEqual(helm_dashboard_module._refresh_inventory_market_data(now=now), 1)
            self.assertEqual(len(calls), 3)
            with sqlite3.connect(self.cache_db) as connection:
                first = connection.execute(
                    "SELECT bids_json,captured_at FROM helm_inventory_books WHERE item_id=17"
                ).fetchone()
            self.assertEqual(first[0], '[{"price": "100", "quantity": "5"}]')
            self.assertEqual(first[1], now.isoformat())
            history = load_trade_history(self.cache_db, 17)
            self.assertEqual(history["status"], "OK")
            self.assertEqual(history["row_count"], 1)

            calls.clear()
            self.assertEqual(
                helm_dashboard_module._refresh_inventory_market_data(
                    now=now + timedelta(seconds=60)
                ),
                0,
            )
            self.assertEqual(calls, [])

            self.assertEqual(
                helm_dashboard_module._refresh_inventory_market_data(
                    now=now + timedelta(seconds=helm_dashboard_module.INVENTORY_BOOK_TTL_SECONDS + 1)
                ),
                1,
            )
            self.assertEqual(len(calls), 2)

    def test_inventory_book_refresh_failure_preserves_last_known_good_cache(self) -> None:
        upsert_inventory(self.helm_db, 18, "Spruce plank", 7)
        captured_at = "2026-11-25T11:00:00+00:00"
        original_bids = '[{"price": "90", "quantity": "3"}]'
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?)",
                (18, original_bids, "[]", captured_at),
            )

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object, retry_on_rate_limit: bool = True) -> object:
            if path == "/api/Items/metadata":
                return [{"id": 18, "name": "Spruce plank", "tradeable": True, "discontinued": False}]
            raise OSError("simulated market API outage")

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            refreshed = helm_dashboard_module._refresh_inventory_market_data(
                now=datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
            )
        self.assertEqual(refreshed, 0)
        with sqlite3.connect(self.cache_db) as connection:
            cached = connection.execute(
                "SELECT bids_json,captured_at FROM helm_inventory_books WHERE item_id=18"
            ).fetchone()
        self.assertEqual(cached, (original_bids, captured_at))


    def test_inventory_book_and_history_ttl_boundaries_fail_closed(self) -> None:
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        self.assertTrue(helm_dashboard_module._inventory_book_is_stale(None, now=now))
        self.assertFalse(helm_dashboard_module._inventory_book_is_stale(
            (now - timedelta(seconds=299)).isoformat(), now=now
        ))
        self.assertTrue(helm_dashboard_module._inventory_book_is_stale(
            (now - timedelta(seconds=300)).isoformat(), now=now
        ))
        self.assertTrue(helm_dashboard_module._inventory_book_is_stale(
            (now + timedelta(seconds=6)).isoformat(), now=now
        ))
        self.assertTrue(helm_dashboard_module._inventory_book_is_stale("invalid", now=now))
        self.assertFalse(helm_dashboard_module._inventory_history_is_stale(
            (now - timedelta(seconds=helm_dashboard_module.TRADE_HISTORY_TTL_SECONDS - 1)).isoformat(),
            now=now,
        ))
        self.assertTrue(helm_dashboard_module._inventory_history_is_stale(
            (now - timedelta(seconds=helm_dashboard_module.TRADE_HISTORY_TTL_SECONDS)).isoformat(),
            now=now,
        ))
        self.assertTrue(helm_dashboard_module._inventory_history_is_stale("invalid", now=now))

    def test_inventory_retry_backoff_is_bounded_and_success_resets_failures(self) -> None:
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        expected_delays = (60, 120, 300, 600, 900, 900)
        for attempt, delay in enumerate(expected_delays):
            attempted_at = now + timedelta(minutes=attempt * 20)
            state = save_inventory_refresh_state(
                self.cache_db, 41, "book", attempted_at=attempted_at,
                success=False, error_type="RateLimited",
            )
            self.assertEqual(state["consecutive_failures"], min(attempt + 1, 5))
            self.assertEqual(
                state["next_retry_at"],
                (attempted_at + timedelta(seconds=delay)).isoformat(),
            )
            self.assertEqual(state["status"], "RETRY_WAIT")
        success_at = now + timedelta(hours=3)
        recovered = save_inventory_refresh_state(
            self.cache_db, 41, "book", attempted_at=success_at, success=True
        )
        self.assertEqual(recovered["consecutive_failures"], 0)
        self.assertIsNone(recovered["next_retry_at"])
        self.assertIsNone(recovered["error_type"])
        self.assertEqual(recovered["status"], "OK")

    def test_inventory_retry_honors_retry_after_and_caps_it_at_fifteen_minutes(self) -> None:
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        rate_limited = save_inventory_refresh_state(
            self.cache_db, 42, "history", attempted_at=now, success=False,
            error_type="RateLimited", retry_after_seconds=120,
        )
        self.assertEqual(
            rate_limited["next_retry_at"], (now + timedelta(seconds=120)).isoformat()
        )
        no_header = save_inventory_refresh_state(
            self.cache_db, 43, "history", attempted_at=now, success=False,
            error_type="ServerError",
        )
        self.assertEqual(
            no_header["next_retry_at"], (now + timedelta(seconds=60)).isoformat()
        )
        long_header = save_inventory_refresh_state(
            self.cache_db, 44, "history", attempted_at=now, success=False,
            error_type="RateLimited", retry_after_seconds=3600,
        )
        self.assertEqual(
            long_header["next_retry_at"], (now + timedelta(minutes=15)).isoformat()
        )

    def test_history_error_preserves_last_good_timestamp_and_buckets(self) -> None:
        fetched_at = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
        attempted_at = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
        valid = parse_trade_history(
            [{
                "itemId": 51, "timestamp": fetched_at.isoformat(),
                "averagePrice": 105, "tradeVolume": 50,
                "lowesSellPrice": 100, "highestSellPrice": 110,
            }],
            51, available_at=fetched_at,
        )
        save_trade_history(self.cache_db, valid)
        previous = load_trade_history(self.cache_db, 51)
        save_trade_history(self.cache_db, {
            "item_id": 51, "period": "1d", "status": "ERROR",
            "fetched_at": attempted_at.isoformat(), "row_count": 0,
            "buckets": [], "error_type": "RateLimited",
        })
        failed = load_trade_history(self.cache_db, 51)
        self.assertEqual(failed["status"], "ERROR")
        self.assertEqual(failed["fetched_at"], previous["fetched_at"])
        self.assertEqual(failed["row_count"], previous["row_count"])
        self.assertEqual(failed["buckets"], previous["buckets"])

    def test_history_error_retries_before_six_hour_ttl_and_recovers(self) -> None:
        item_id = 52
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        previous_at = now - timedelta(hours=1)
        upsert_inventory(self.helm_db, item_id, "History retry item", 5)
        previous = parse_trade_history(
            [{
                "itemId": item_id, "timestamp": previous_at.isoformat(),
                "averagePrice": 105, "tradeVolume": 50,
                "lowesSellPrice": 100, "highestSellPrice": 110,
            }],
            item_id, available_at=previous_at,
        )
        save_trade_history(self.cache_db, previous)
        save_trade_history(self.cache_db, {
            "item_id": item_id, "period": "1d", "status": "ERROR",
            "fetched_at": now.isoformat(), "row_count": 0,
            "buckets": [], "error_type": "Timeout",
        })
        save_inventory_refresh_state(
            self.cache_db, item_id, "history",
            attempted_at=now - timedelta(minutes=2), success=False,
            error_type="Timeout",
        )
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?)",
                (item_id, '[{"price":"100","quantity":"5"}]', "[]", now.isoformat()),
            )
        calls: list[str] = []

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object, retry_on_rate_limit: bool = True) -> object:
            calls.append(path)
            return [{
                "itemId": item_id, "timestamp": now.isoformat(),
                "averagePrice": 110, "tradeVolume": 60,
                "lowesSellPrice": 105, "highestSellPrice": 115,
            }]

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            helm_dashboard_module._refresh_inventory_market_data(now=now)

        self.assertEqual(calls, [
            f"/api/PlayerMarket/items/prices/history/{item_id}?period=1d"
        ])
        history = load_trade_history(self.cache_db, item_id)
        self.assertEqual(history["status"], "OK")
        self.assertEqual(history["fetched_at"], now.isoformat())
        state = load_inventory_refresh_states(self.cache_db)[(item_id, "history")]
        self.assertEqual(state["status"], "OK")
        self.assertEqual(state["consecutive_failures"], 0)

    def test_partial_history_is_retryable_and_preserves_last_good_snapshot(self) -> None:
        item_id = 53
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        previous_at = now - timedelta(hours=1)
        upsert_inventory(self.helm_db, item_id, "Partial history retry item", 5)
        previous = parse_trade_history(
            [{
                "itemId": item_id,
                "timestamp": previous_at.isoformat(),
                "averagePrice": 105,
                "tradeVolume": 50,
                "lowesSellPrice": 100,
                "highestSellPrice": 110,
            }],
            item_id,
            available_at=previous_at,
        )
        save_trade_history(self.cache_db, previous)
        last_good = load_trade_history(self.cache_db, item_id)
        partial_payload = [
            {
                "itemId": item_id,
                "timestamp": now.isoformat(),
                "averagePrice": 110,
                "tradeVolume": 60,
                "lowesSellPrice": 105,
                "highestSellPrice": 115,
            },
            {"itemId": item_id},
        ]

        with patch.object(helm_dashboard_module, "get_json", return_value=partial_payload):
            refreshed = helm_dashboard_module._refresh_inventory_history(
                item_id,
                current=now,
                session=unittest.mock.MagicMock(),
                limiter=unittest.mock.MagicMock(),
                cache_db=str(self.cache_db),
            )

        self.assertFalse(refreshed)
        history = load_trade_history(self.cache_db, item_id)
        self.assertEqual(history["status"], "PARTIAL")
        self.assertEqual(history["error_type"], "InvalidResponse")
        self.assertEqual(history["fetched_at"], last_good["fetched_at"])
        self.assertEqual(history["row_count"], last_good["row_count"])
        self.assertEqual(history["buckets"], last_good["buckets"])

        retry_state = load_inventory_refresh_states(self.cache_db)[(item_id, "history")]
        self.assertEqual(retry_state["status"], "RETRY_WAIT")
        self.assertEqual(retry_state["error_type"], "InvalidResponse")
        self.assertEqual(retry_state["consecutive_failures"], 1)
        self.assertEqual(
            retry_state["next_retry_at"],
            (now + timedelta(seconds=60)).isoformat(),
        )

        books = {item_id: (now - timedelta(seconds=30)).isoformat()}
        history_states = {item_id: ("PARTIAL", history["fetched_at"])}
        refresh_states = {(item_id, "history"): retry_state}
        candidates, skipped = helm_dashboard_module._inventory_refresh_candidates(
            [(item_id, 1)],
            books,
            history_states,
            refresh_states,
            now=now + timedelta(seconds=30),
            force=False,
        )
        self.assertEqual(candidates, [])
        self.assertEqual(skipped, 1)

        candidates, skipped = helm_dashboard_module._inventory_refresh_candidates(
            [(item_id, 1)],
            books,
            history_states,
            refresh_states,
            now=now + timedelta(seconds=61),
            force=False,
        )
        self.assertEqual(skipped, 0)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["resources"], ("history",))

    def test_inventory_refresh_batch_prioritizes_armed_then_oldest_and_item_id(self) -> None:
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        ages_hours = {1: 10, 2: 20, 3: 30, 4: 50, 5: 50, 6: 60, 7: 70}
        for item_id, age_hours in ages_hours.items():
            upsert_inventory(self.helm_db, item_id, f"Item {item_id}", 5)
            with sqlite3.connect(self.helm_db) as connection:
                connection.execute(
                    "UPDATE player_inventory SET alert_armed=? WHERE item_id=?",
                    (int(item_id in {6, 7}), item_id),
                )
            captured_at = now - timedelta(hours=age_hours)
            with sqlite3.connect(self.cache_db) as connection:
                connection.execute(
                    "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                    "VALUES(?,?,?,?)",
                    (item_id, '[{"price":"100","quantity":"5"}]', "[]", captured_at.isoformat()),
                )
            history = parse_trade_history(
                [{
                    "itemId": item_id, "timestamp": captured_at.isoformat(),
                    "averagePrice": 105, "tradeVolume": 50,
                    "lowesSellPrice": 100, "highestSellPrice": 110,
                }],
                item_id, available_at=captured_at,
            )
            save_trade_history(self.cache_db, history)

        calls: list[str] = []

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object, retry_on_rate_limit: bool = True) -> object:
            calls.append(path)
            if path == "/api/Items/metadata":
                return [
                    {"id": item_id, "name": f"Item {item_id}", "tradeable": True, "discontinued": False}
                    for item_id in ages_hours
                ]
            if "/prices/history/" in path:
                item_id = int(path.split("/history/")[1].split("?")[0])
                return [{
                    "itemId": item_id, "timestamp": now.isoformat(),
                    "averagePrice": 110, "tradeVolume": 60,
                    "lowesSellPrice": 105, "highestSellPrice": 115,
                }]
            item_id = int(path.rsplit("/", 1)[1])
            return {
                "itemId": item_id,
                "highestBuyPricesWithVolume": [{"key": "100", "value": "5"}],
                "lowestSellPricesWithVolume": [{"key": "110", "value": "5"}],
            }

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            refreshed = helm_dashboard_module._refresh_inventory_market_data(now=now)

        book_ids = [
            int(path.rsplit("/", 1)[1]) for path in calls
            if "/prices/latest/comprehensive/" in path
        ]
        self.assertEqual(refreshed, 4)
        self.assertEqual(book_ids, [7, 6, 4, 5])
        self.assertEqual(helm_dashboard_module.INVENTORY_REFRESH_LAST_METRICS["batch_size"], 4)
        self.assertEqual(helm_dashboard_module.INVENTORY_REFRESH_LAST_METRICS["pending"], 3)
        self.assertEqual(helm_dashboard_module.INVENTORY_REFRESH_LAST_METRICS["refreshed"], 4)

    def test_inventory_refresh_worker_does_not_duplicate_parallel_requests(self) -> None:
        upsert_inventory(self.helm_db, 61, "Single flight item", 5)
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        started = threading.Event()
        release = threading.Event()
        calls: list[str] = []
        results: list[int] = []

        def fake_get_json(session: object, *, base_url: str, path: str,
                          request_limiter: object, retry_on_rate_limit: bool = True) -> object:
            calls.append(path)
            if path == "/api/Items/metadata":
                return [{"id": 61, "name": "Single flight item", "tradeable": True, "discontinued": False}]
            if "/prices/latest/comprehensive/" in path:
                started.set()
                if not release.wait(timeout=2):
                    raise TimeoutError("test release timed out")
                return {
                    "itemId": 61,
                    "highestBuyPricesWithVolume": [{"key": "100", "value": "5"}],
                    "lowestSellPricesWithVolume": [{"key": "110", "value": "5"}],
                }
            return [{
                "itemId": 61, "timestamp": now.isoformat(),
                "averagePrice": 110, "tradeVolume": 60,
                "lowesSellPrice": 105, "highestSellPrice": 115,
            }]

        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        with patch.object(helm_dashboard_module, "_paths", return_value=paths), patch.object(
            helm_dashboard_module, "get_json", side_effect=fake_get_json
        ):
            worker = threading.Thread(
                target=lambda: results.append(
                    helm_dashboard_module._refresh_inventory_market_data(now=now)
                )
            )
            worker.start()
            self.assertTrue(started.wait(timeout=1))
            self.assertEqual(helm_dashboard_module._refresh_inventory_market_data(now=now), 0)
            release.set()
            worker.join(timeout=3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(results, [1])
        self.assertEqual(
            sum("/prices/latest/comprehensive/" in path for path in calls), 1
        )

    def test_scan_alert_survives_refresh_lock_collision_without_forcing_market_get(self) -> None:
        item_id = 63
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        upsert_inventory(self.helm_db, item_id, "Queued alert item", 5)
        previous_at = now - timedelta(hours=1)
        history = parse_trade_history(
            [{
                "itemId": item_id,
                "timestamp": previous_at.isoformat(),
                "averagePrice": 105,
                "tradeVolume": 50,
                "lowesSellPrice": 100,
                "highestSellPrice": 110,
            }],
            item_id,
            available_at=previous_at,
        )
        save_trade_history(self.cache_db, history)
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?)",
                (
                    item_id,
                    '[{"price":"100","quantity":"5"}]',
                    '[{"price":"110","quantity":"5"}]',
                    (now - timedelta(seconds=30)).isoformat(),
                ),
            )

        paths = (
            str(self.helm_db),
            str(self.helm_db),
            str(self.cache_db),
            str(self.history_db),
        )
        self.assertTrue(helm_dashboard_module._inventory_market_refresh_lock.acquire(False))
        try:
            with patch.object(helm_dashboard_module, "_paths", return_value=paths):
                skipped = helm_dashboard_module._refresh_inventory_market_data(
                    now=now,
                    send_alerts=True,
                )
        finally:
            helm_dashboard_module._inventory_market_refresh_lock.release()

        self.assertEqual(skipped, 0)
        with helm_dashboard_module._inventory_alert_queue_lock:
            self.assertIn(item_id, helm_dashboard_module._pending_inventory_alert_ids)

        with (
            patch.object(helm_dashboard_module, "_paths", return_value=paths),
            patch.object(helm_dashboard_module, "_evaluate_inventory_item", return_value=True) as evaluate,
            patch.object(
                helm_dashboard_module,
                "get_json",
                side_effect=AssertionError("alert delivery must not force another market GET"),
            ),
        ):
            refreshed = helm_dashboard_module._refresh_inventory_market_data(
                now=now + timedelta(seconds=1),
            )

        self.assertEqual(refreshed, 0)
        evaluate.assert_called_once()
        self.assertEqual(evaluate.call_args.args[0], item_id)
        self.assertTrue(evaluate.call_args.kwargs["send_alerts"])
        with helm_dashboard_module._inventory_alert_queue_lock:
            self.assertNotIn(item_id, helm_dashboard_module._pending_inventory_alert_ids)

    def test_inventory_payload_exposes_retry_state_and_fails_closed_after_book_error(self) -> None:
        item_id = 62
        now = datetime.now(UTC).replace(microsecond=0)
        upsert_inventory(self.helm_db, item_id, "Stale after failed refresh", 4)
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?)",
                (item_id, '[{"price":"100","quantity":"4"}]', "[]", now.isoformat()),
            )
        save_inventory_refresh_state(
            self.cache_db, item_id, "book", attempted_at=now, success=False,
            error_type="RateLimited", retry_after_seconds=120,
        )
        paths = (str(self.helm_db), str(self.helm_db), str(self.cache_db), str(self.history_db))
        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz is None else now.astimezone(tz)

        with patch.object(helm_dashboard_module, "datetime", FixedDateTime), patch.object(
            helm_dashboard_module, "_paths", return_value=paths
        ):
            payload = helm_dashboard_module._inventory_payload()

        item = next(row for row in payload["items"] if row["item_id"] == item_id)
        self.assertEqual(item["book_status"], "stale")
        self.assertEqual(item["book_age_seconds"], 0)
        self.assertEqual(item["refresh_status"]["book"]["error_type"], "RateLimited")
        self.assertEqual(
            item["refresh_status"]["book"]["next_retry_at"],
            (now + timedelta(seconds=120)).isoformat(),
        )
        self.assertEqual(payload["refresh_telemetry"]["batch_limit"], 4)

    def test_bid_sweep_uses_depth_and_never_invents_liquidity(self) -> None:
        levels = [{"price": "100", "quantity": "2"}, {"price": "80", "quantity": "3"}]
        result = sweep_bids(levels, 4, Decimal("0.05"))
        self.assertEqual(result["q_sellable"], 4)
        self.assertEqual(result["net_proceeds"], Decimal("342.00"))
        self.assertEqual(result["net_average"], Decimal("85.50"))
        shallow = sweep_bids(levels, 9, Decimal("0"))
        self.assertEqual(shallow["q_sellable"], 5)
        empty = sweep_bids([], 9, Decimal("0.05"))
        self.assertEqual(empty["total_bid_qty"], 0)
        self.assertIsNone(empty["net_average"])
        self.assertEqual(empty["net_proceeds"], 0)

    def test_fail_closed_transitions_and_transient_low_data_preserves_hysteresis(self) -> None:
        stats = {"data_quality": "OK", "p50": Decimal("50"), "p60": Decimal("60"),
                 "p75": Decimal("75"), "p85": Decimal("85")}
        strong = decide(quantity=5, levels=[{"price": "90", "quantity": "5"}],
                        stats=stats, tax=Decimal("0"))
        self.assertEqual(strong["signal_state"], "SELL_NOW_STRONG")
        self.assertEqual(strong["q_max"], 5)
        no_bid = decide(quantity=5, levels=[], stats=stats, tax=Decimal("0"))
        self.assertEqual(no_bid["q_max"], 0)
        self.assertEqual(no_bid["signal_state"], "HOLD")
        uncertain = decide(quantity=5, levels=[], stats={**stats, "data_quality": "LOW_CONFIDENCE"},
                            tax=Decimal("0"), previous_state="SELL_NOW", alert_armed=False)
        self.assertEqual(uncertain["signal_state"], "SELL_NOW")
        self.assertFalse(uncertain["alert_armed"])

    def test_percentiles_use_read_only_offer_history_and_quality_sample_count(self) -> None:
        with sqlite3.connect(self.history_db) as connection:
            connection.execute("CREATE TABLE price_history(item_id INTEGER,timestamp TEXT,lowest_sell TEXT)")
            now = datetime(2026, 11, 24, tzinfo=UTC)
            for index in range(12):
                connection.execute("INSERT INTO price_history VALUES(?,?,?)",
                                   (17, (now - timedelta(hours=index)).isoformat(), str(100 + index)))
        result = percentiles(self.history_db, 17, now=now)
        self.assertEqual(result["history_status"], "ok")
        self.assertEqual(result["data_quality"], "LOW_CONFIDENCE")
        self.assertEqual(result["samples"], 12)
        self.assertEqual(result["window_days"], 7)
        self.assertIsInstance(result["p75"], Decimal)

    def test_trade_history_parser_distinguishes_empty_partial_and_error_shapes(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        sample = {"itemId": 17, "timestamp": "2026-12-12T11:30:00Z",
                  "averagePrice": 110, "tradeVolume": 25,
                  "lowesSellPrice": 100, "highestSellPrice": 120}
        parsed = parse_trade_history([sample], 17, available_at=now)
        self.assertEqual(parsed["status"], "OK")
        self.assertEqual(parsed["buckets"][0]["lowest_sell_price"], "100")
        partial = parse_trade_history([sample, {"itemId": 17}], 17, available_at=now)
        self.assertEqual(partial["status"], "PARTIAL")
        self.assertEqual(parse_trade_history([], 17, available_at=now)["status"], "MISSING")
        with self.assertRaises(ValueError):
            parse_trade_history({"17": [sample]}, 17, available_at=now)

    def test_history_cache_is_idempotent_and_reference_is_bucket_mean_not_percentile(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        payload = [
            {"itemId": 17, "timestamp": "2026-12-12T11:00:00Z", "averagePrice": 100,
             "tradeVolume": 1000, "lowesSellPrice": 80, "highestSellPrice": 150},
            {"itemId": 17, "timestamp": "2026-12-12T11:30:00Z", "averagePrice": 10000,
             "tradeVolume": 1, "lowesSellPrice": 9000, "highestSellPrice": 11000},
        ]
        result = parse_trade_history(payload, 17, available_at=now)
        save_trade_history(self.cache_db, result)
        save_trade_history(self.cache_db, result)
        loaded = load_trade_history(self.cache_db, 17)
        self.assertEqual(loaded["row_count"], 2)
        reference = history_reference(loaded, Decimal("0.05"), now=now)
        expected = (Decimal("100") * 1000 + Decimal("10000")) / 1001
        self.assertEqual(reference["historical_bucket_mean_gross_gp"], expected)
        self.assertNotEqual(reference["historical_bucket_mean_gross_gp"], Decimal("10000"))
        self.assertEqual(reference["trade_volume"], Decimal("1001"))

    def test_liquidation_advice_separates_partial_coverage_and_profiles(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        history = parse_trade_history([
            {"itemId": 17, "timestamp": "2026-12-12T11:30:00Z", "averagePrice": 100,
             "tradeVolume": 50, "lowesSellPrice": 110, "highestSellPrice": 130},
        ], 17, available_at=now)
        common = {"quantity": 200, "bids": [{"price": "100", "quantity": "180"}],
                  "asks": [{"price": "115", "quantity": "10"}, {"price": "120", "quantity": "20"}],
                  "tax": Decimal("0.05"), "history": history, "book_status": "fresh",
                  "tradeable": True, "now": now}
        balanced = liquidation_advice(**common, profile="BALANCED")
        patient = liquidation_advice(**common, profile="PATIENT")
        self.assertEqual(balanced["covered_quantity"], 180)
        self.assertEqual(balanced["uncovered_quantity"], 20)
        self.assertEqual(balanced["liquidity_status"], "PARTIAL")
        self.assertEqual(balanced["recommendation"], "REDUCE")
        self.assertEqual(patient["recommendation"], "LIST")
        self.assertEqual(patient["observed_competitive_ask_gp"], Decimal("115"))
        stale_tax = liquidation_advice(**{**common, "tax_status": "STALE"}, profile="FAST CASH")
        self.assertIsNone(stale_tax["quick_liquidation_covered_net_gp"])

    def test_history_cache_accumulates_seven_day_window_and_expires_old_buckets(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)
        old = parse_trade_history([
            {"itemId": 17, "timestamp": "2026-12-04T11:00:00Z", "averagePrice": 80,
             "tradeVolume": 4},
        ], 17, available_at=now - timedelta(days=7, hours=1))
        recent = parse_trade_history([
            {"itemId": 17, "timestamp": "2026-12-12T11:00:00Z", "averagePrice": 100,
             "tradeVolume": 10},
        ], 17, available_at=now)
        save_trade_history(self.cache_db, old)
        save_trade_history(self.cache_db, recent)
        loaded = load_trade_history(self.cache_db, 17)
        self.assertEqual(len(loaded["buckets"]), 1)
        self.assertEqual(loaded["buckets"][0]["average_price"], "100")

    def test_trend_and_three_way_advice_distinguish_rising_falling_flat_and_warmup(self) -> None:
        now = datetime(2026, 12, 12, 12, tzinfo=UTC)

        def make_history(recent_price: int, prior_price: int | None) -> dict[str, Any]:
            rows = [{"itemId": 17, "timestamp": "2026-12-12T11:00:00Z",
                     "averagePrice": recent_price, "tradeVolume": 100}]
            if prior_price is not None:
                rows.append({"itemId": 17, "timestamp": "2026-12-08T11:00:00Z",
                             "averagePrice": prior_price, "tradeVolume": 100})
            return parse_trade_history(rows, 17, available_at=now)

        bid = [{"price": 90, "quantity": 100}]
        common = {"quantity": 100, "bids": bid, "asks": [{"price": 110, "quantity": 100}],
                  "tax": Decimal("0.05"), "book_status": "fresh", "tradeable": True, "now": now}
        rising = liquidation_advice(**common, history=make_history(120, 100))
        falling = liquidation_advice(**common, history=make_history(80, 100))
        flat = liquidation_advice(**common, history=make_history(100, 100))
        warming = liquidation_advice(**common, history=make_history(100, None))
        self.assertEqual(rising["trend_status"], "UP")
        self.assertEqual(rising["recommended_action"], "HOLD")
        self.assertEqual(falling["trend_status"], "DOWN")
        self.assertEqual(falling["recommended_action"], "SELL_NOW")
        self.assertEqual(flat["trend_status"], "FLAT")
        self.assertEqual(flat["recommended_action"], "LIST_AND_WAIT")
        self.assertEqual(warming["trend_status"], "WARMING_UP")
        self.assertEqual(warming["recommended_action"], "LIST_AND_WAIT")
        missing = liquidation_advice(**common, history={"status": "MISSING", "buckets": []})
        self.assertEqual(missing["recommended_action"], "INSUFFICIENT_DATA")

    def test_read_only_connection_encodes_special_path_characters(self) -> None:
        database = Path(self.temporary.name) / "market history #1?.db"
        connection = sqlite3.connect(database)
        try:
            connection.execute("CREATE TABLE sample(value TEXT)")
            connection.execute("INSERT INTO sample(value) VALUES ('readable')")
            connection.commit()
        finally:
            connection.close()
        connection = connect_read_only(database)
        try:
            self.assertEqual(connection.execute("SELECT value FROM sample").fetchone()["value"], "readable")
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("CREATE TABLE forbidden(value TEXT)")
        finally:
            connection.close()

    def test_history_status_exposes_safe_sqlite_diagnostics(self) -> None:
        database = Path(self.temporary.name) / "invalid-history.db"
        database.write_text("not a sqlite database", encoding="utf-8")
        result = market_history_status(database)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["error_type"], "DatabaseError")
        self.assertEqual(result["sqlite_errorname"], "SQLITE_NOTADB")
        self.assertNotIn(str(database), str(result))

    def test_missing_history_is_not_created_and_inventory_fails_closed(self) -> None:
        database = Path(self.temporary.name) / "missing history.db"
        stats = percentiles(database, 17, now=datetime(2026, 11, 24, tzinfo=UTC))
        self.assertFalse(database.exists())
        self.assertEqual(stats["history_status"], "unavailable")
        self.assertEqual(stats["data_quality"], "HISTORY_UNAVAILABLE")
        self.assertIsNone(stats["samples"])
        advice = decide(
            quantity=5,
            levels=[{"price": "200", "quantity": 5}],
            stats=stats,
            tax=Decimal("0.05"),
            previous_state="SELL_NOW",
        )
        self.assertEqual(advice["signal_state"], "HOLD")

    def test_inventory_upsert_sets_exact_quantity_preserves_metadata_and_keeps_sales_separate(self) -> None:
        upsert_inventory(self.helm_db, 91, "Ore", 20)
        with sqlite3.connect(self.helm_db) as connection:
            connection.execute(
                "UPDATE player_inventory SET signal_state='LIMIT_SELL',data_quality='OK',"
                "alert_armed=0,last_alert_at=?,added_at=? WHERE item_id=?",
                ("2026-11-20T10:00:00+00:00", "2026-11-01T10:00:00+00:00", 91),
            )

        sale_id = sell_inventory(self.helm_db, 91, 5, "125.50", Decimal("0.05"))
        upsert_inventory(self.helm_db, 91, "Ore corrected", 12)

        with sqlite3.connect(self.helm_db) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT item_name,quantity,signal_state,data_quality,alert_armed,"
                "last_alert_at,added_at FROM player_inventory WHERE item_id=?",
                (91,),
            ).fetchone()
            sales = connection.execute(
                "SELECT id,quantity_sold,net_total_gp,undone_at "
                "FROM player_inventory_sales WHERE item_id=?",
                (91,),
            ).fetchall()

        self.assertIsNotNone(row)
        self.assertEqual(
            tuple(row),
            (
                "Ore corrected",
                12,
                "LIMIT_SELL",
                "OK",
                0,
                "2026-11-20T10:00:00+00:00",
                "2026-11-01T10:00:00+00:00",
            ),
        )
        self.assertEqual(len(sales), 1)
        self.assertEqual(tuple(sales[0]), (sale_id, 5, "125.50", None))

        self.assertTrue(undo_sale(self.helm_db, sale_id))
        with sqlite3.connect(self.helm_db) as connection:
            restored = connection.execute(
                "SELECT quantity FROM player_inventory WHERE item_id=?", (91,)
            ).fetchone()
        self.assertEqual(restored[0], 17)

        upsert_inventory(self.helm_db, 91, "Ore corrected", 0)
        with sqlite3.connect(self.helm_db) as connection:
            removed = connection.execute(
                "SELECT 1 FROM player_inventory WHERE item_id=?", (91,)
            ).fetchone()
            sales_count = connection.execute(
                "SELECT COUNT(*) FROM player_inventory_sales WHERE item_id=?", (91,)
            ).fetchone()[0]
            undone_at = connection.execute(
                "SELECT undone_at FROM player_inventory_sales WHERE id=?", (sale_id,)
            ).fetchone()[0]
        self.assertIsNone(removed)
        self.assertEqual(sales_count, 1)
        self.assertIsNotNone(undone_at)
        self.assertFalse(undo_sale(self.helm_db, sale_id))

    def test_sale_is_atomic_idempotent_and_separate_from_ledger_tables(self) -> None:
        with sqlite3.connect(self.helm_db) as connection:
            connection.execute("CREATE TABLE helm_cycles(cycle_id TEXT PRIMARY KEY)")
            connection.execute("CREATE TABLE helm_buy_tranches(id INTEGER PRIMARY KEY)")
        upsert_inventory(self.helm_db, 9, "Ore", 20)
        sale_id = sell_inventory(self.helm_db, 9, 7, "1234.50", Decimal("0.05"))
        self.assertEqual(undo_sale(self.helm_db, sale_id), True)
        self.assertEqual(undo_sale(self.helm_db, sale_id), False)
        with sqlite3.connect(self.helm_db) as connection:
            quantity = connection.execute("SELECT quantity FROM player_inventory WHERE item_id=9").fetchone()[0]
            cycle_count = connection.execute("SELECT COUNT(*) FROM helm_cycles").fetchone()[0]
            tranche_count = connection.execute("SELECT COUNT(*) FROM helm_buy_tranches").fetchone()[0]
        self.assertEqual(quantity, 20)
        self.assertEqual(cycle_count, 0)
        self.assertEqual(tranche_count, 0)


if __name__ == "__main__":
    unittest.main()
