"""Deterministic regression tests for sequential Crafting book freshness."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from idleclans_market_flipper.crafting_fast_scan import (
    CACHE_PARAMS_HASH,
    CACHE_SCHEMA_VERSION,
    SQLiteMarketCache,
)
from tools import fetch_crafting_snapshot


class SimulatedClock:
    def __init__(self) -> None:
        self.value = 1_000.0

    def advance(self, seconds: float) -> None:
        self.value += seconds

    def time(self) -> float:
        return self.value

    def monotonic(self) -> float:
        return self.value


class SequentialPacer:
    def __init__(self, clock: SimulatedClock, interval: float) -> None:
        self.clock = clock
        self.interval = interval

    def get_json(self, *_args: object, **_kwargs: object) -> dict[str, object]:
        self.clock.advance(self.interval)
        return {}


class CraftingSnapshotFreshnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = SimulatedClock()
        self.time_patch = patch.object(
            fetch_crafting_snapshot,
            "time",
            SimpleNamespace(time=self.clock.time, monotonic=self.clock.monotonic),
        )
        self.time_patch.start()
        self.addCleanup(self.time_patch.stop)

    def _capture(self, count: int, interval: float) -> dict[str, dict[str, object]]:
        diagnostics: dict[str, dict[str, object]] = {}
        item_ids = {f"Item {index:03d}": index + 1 for index in range(count)}
        with patch.object(
            fetch_crafting_snapshot,
            "parse_depth_payload",
            return_value={"sell_levels": [], "buy_levels": []},
        ):
            fetch_crafting_snapshot._fetch_books(
                session=object(),  # type: ignore[arg-type]
                item_ids=item_ids,
                base_url="https://example.invalid",
                pacer=SequentialPacer(self.clock, interval),  # type: ignore[arg-type]
                retry_delay_seconds=0,
                cache=None,
                book_diagnostics=diagnostics,
            )
        return diagnostics

    def test_simulates_162_sequential_books_without_sleep_or_network(self) -> None:
        diagnostics = self._capture(162, 1.6)
        summary = diagnostics["_summary"]
        self.assertEqual(summary["measured_book_count"], 162)
        self.assertAlmostEqual(summary["max_age_seconds"], 259.2)
        self.assertEqual(summary["stale_count"], 50)
        self.assertEqual(summary["fresh_count"], 112)
        self.assertEqual(diagnostics["Item 000"]["cache_status"], "cache_disabled")
        self.assertFalse(diagnostics["Item 000"]["fresh_at_selection"])
        self.assertTrue(diagnostics["Item 161"]["fresh_at_selection"])

    def test_freshness_guard_accepts_180_seconds_and_rejects_180_point_01(self) -> None:
        at_boundary = self._capture(2, 180.0)
        self.assertEqual(at_boundary["Item 000"]["age_at_selection_seconds"], 180.0)
        self.assertTrue(at_boundary["Item 000"]["fresh_at_selection"])

        self.clock.value = 1_000.0
        over_boundary = self._capture(2, 180.01)
        self.assertEqual(over_boundary["Item 000"]["age_at_selection_seconds"], 180.01)
        self.assertFalse(over_boundary["Item 000"]["fresh_at_selection"])


class CacheMissDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 2_000.0
        self.path = Path(self.temp.name) / "cache.sqlite"
        self.cache = SQLiteMarketCache(
            self.path,
            clock=lambda: self.now,
            sleeper=lambda _seconds: None,
        )

    def _insert(self, item_id: int, fetched_at: float, payload: str, version: int = CACHE_SCHEMA_VERSION) -> None:
        self.cache._immediate(
            lambda connection: connection.execute(
                "INSERT INTO book_cache VALUES (?,?,?,?,?,?)",
                (item_id, CACHE_PARAMS_HASH, fetched_at, payload, version, "test"),
            )
        )

    def test_reports_not_found_expired_and_negative_ttl(self) -> None:
        self.assertEqual(self.cache._read_with_reason(1, 75)[1], "miss_not_found")
        self._insert(2, 1_900.0, '{"sell_levels":[{"price":2,"quantity":1}]}')
        self.assertEqual(self.cache._read_with_reason(2, 75)[1], "miss_expired")
        self._insert(3, 1_900.0, '{"sell_levels":[],"buy_levels":[]}')
        self.assertEqual(self.cache._read_with_reason(3, 240)[1], "miss_negative_ttl")

    def test_reports_invalid_payload_and_preserves_cache_availability(self) -> None:
        self._insert(4, 1_999.0, "[]")
        self.assertEqual(self.cache._read_with_reason(4, 75)[1], "miss_invalid_payload")
        self.assertTrue(self.cache._available)

    def test_get_or_fetch_records_cache_miss_reason_and_refetches(self) -> None:
        fetched: list[int] = []

        def fetch() -> dict[str, object]:
            fetched.append(1)
            return {"sell_levels": [{"price": 2, "quantity": 1}], "buy_levels": []}

        self.cache.get_or_fetch(5, fetch, ttl_seconds=75)
        self.assertEqual(fetched, [1])
        self.assertEqual(self.cache.cache_status_by_item[5], "miss_not_found")
        self.assertEqual(self.cache.cache_diagnostics["miss_not_found"], 1)


if __name__ == "__main__":
    unittest.main()
