"""Deterministic regression tests for sequential Crafting book freshness."""

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from idleclans_market_flipper.crafting_fast_scan import (
    CACHE_PARAMS_HASH,
    CACHE_SCHEMA_VERSION,
    GLOBAL_REQUEST_LIMIT,
    GLOBAL_WINDOW_SECONDS,
    SQLiteMarketCache,
    select_actionable_opportunities,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, RecipeIngredient
from tools import fetch_crafting_snapshot, run_crafting_alert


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
        self.assertAlmostEqual(summary["max_age_seconds"], 257.6)
        self.assertEqual(summary["stale_count"], 49)
        self.assertEqual(summary["fresh_count"], 113)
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


class InMemoryBatchCache:
    """Cache fixture that records deterministic fetch timestamps."""

    def __init__(self, clock: SimulatedClock) -> None:
        self.clock = clock
        self.cache_hits = 0
        self.cache_diagnostics: dict[str, int] = {}
        self.cache_status_by_item: dict[int, str] = {}
        self.request_times: list[float] = []
        self.max_requests_in_window = 0

    def acquire_request_slot(self) -> bool:
        now = self.clock.time()
        recent = [
            requested_at
            for requested_at in self.request_times
            if now - requested_at < GLOBAL_WINDOW_SECONDS
        ]
        if len(recent) >= GLOBAL_REQUEST_LIMIT:
            wait = (
                recent[0]
                + GLOBAL_WINDOW_SECONDS
                - now
            )
            self.clock.advance(wait)
            now = self.clock.time()
            recent = [
                requested_at
                for requested_at in self.request_times
                if now - requested_at < GLOBAL_WINDOW_SECONDS
            ]
        self.request_times.append(now)
        self.max_requests_in_window = max(
            self.max_requests_in_window,
            len(recent) + 1,
        )
        return True

    def get_or_fetch(
        self,
        item_id: int,
        fetcher: Callable[[], dict[str, object]],
        *,
        ttl_seconds: float,
        source: str = "idleclans_public_api_get_only",
    ) -> tuple[dict[str, object], bool, float]:
        del ttl_seconds, source
        payload = fetcher()
        fetched_at = self.clock.time()
        self.cache_status_by_item[item_id] = "miss_not_found"
        self.cache_diagnostics["miss_not_found"] = (
            self.cache_diagnostics.get("miss_not_found", 0) + 1
        )
        return payload, False, fetched_at


class BatchedCraftingSnapshotTests(unittest.TestCase):
    def test_long_capture_evaluates_each_batch_before_its_books_expire(self) -> None:
        clock = SimulatedClock()
        recipes: list[CraftingRecipe] = []
        metadata: list[dict[str, object]] = []
        item_names: dict[int, str] = {}
        for index in range(80):
            input_id = 20_000 + index * 2
            output_id = input_id + 1
            input_name = f"Batch input {index:03d}"
            output_name = f"Batch output {index:03d}"
            recipes.append(
                CraftingRecipe(
                    f"batch-recipe-{index:03d}",
                    output_name,
                    Decimal("1"),
                    (RecipeIngredient(input_name, 1, item_id=input_id),),
                    output_item_id=output_id,
                )
            )
            for item_id, name in ((input_id, input_name), (output_id, output_name)):
                item_names[item_id] = name
                metadata.append(
                    {
                        "id": item_id,
                        "name": name,
                        "tradeable": True,
                        "discontinued": False,
                    }
                )

        graph = {recipe.recipe_id: recipe for recipe in recipes}
        selected_ids: list[str] = []
        selected_batches: list[dict[str, object]] = []
        pacer_instances: set[int] = set()
        request_cache = InMemoryBatchCache(clock)

        def fake_get_json(
            pacer: Any,
            _session: object,
            *,
            path: str,
            **_kwargs: object,
        ) -> Any:
            pacer_instances.add(id(pacer))
            pacer.wait_for_request_slot()
            self.assertTrue(pacer.request_limiter.acquire_request_slot())
            self.assertAlmostEqual(pacer.request_delay, 1.35)
            self.assertAlmostEqual(pacer.request_jitter, 0.10)
            pacer.http_requests_made += 1
            clock.advance(0.1)
            pacer.last_response_completed_at = clock.monotonic()
            if path == "/api/Configuration/market-settings":
                timing = _kwargs.get("timing")
                if isinstance(timing, dict):
                    timing["response_received_at_utc"] = "2026-12-10T00:00:00+00:00"
                return {
                    "sellTaxPercentage": 1.0,
                    "maxOfferSlotsFree": 3,
                    "maxOfferSlotsPremium": 6,
                }
            if path == "/api/Items/metadata":
                return metadata
            if path == "/api/PlayerMarket/items/prices/latest":
                return {"items": []}
            item_id = int(path.rsplit("/", maxsplit=1)[-1])
            name = item_names[item_id]
            is_output = name.startswith("Batch output")
            ask = 110 if is_output else 10
            bid = 100 if is_output else 9
            return {
                "itemId": item_id,
                "lowestSellPricesWithVolume": [{"key": ask, "value": 10_000}],
                "highestBuyPricesWithVolume": [{"key": bid, "value": 10_000}],
            }

        def evaluate_batch(batch: dict[str, object]) -> None:
            batch_recipes = [
                graph[recipe_id]
                for recipe_id in batch["kept_recipe_ids"]  # type: ignore[index]
            ]
            now = clock.time()
            rows = select_actionable_opportunities(
                batch_recipes,
                graph,
                batch["books"],  # type: ignore[arg-type]
                tax_rate=Decimal(str(batch["tax_rate"])),
                top_n=len(batch_recipes),
                now=now,
                max_batch=500,
            )
            selected_ids.extend(row.recipe.recipe_id for row in rows)
            selected_batches.append(batch)

        self.time_patch = patch.object(
            fetch_crafting_snapshot,
            "time",
            SimpleNamespace(
                time=clock.time,
                monotonic=clock.monotonic,
                perf_counter=clock.monotonic,
                sleep=clock.advance,
            ),
        )
        self.alert_time_patch = patch.object(
            run_crafting_alert,
            "time",
            SimpleNamespace(
                time=clock.time,
                perf_counter=clock.monotonic,
            ),
        )
        with (
            self.time_patch,
            self.alert_time_patch,
            patch.object(
                fetch_crafting_snapshot._RequestPacer,
                "get_json",
                new=fake_get_json,
            ),
            patch.object(
                fetch_crafting_snapshot.random,
                "SystemRandom",
                return_value=SimpleNamespace(uniform=lambda _low, _high: 1.0),
            ),
        ):
            snapshot = fetch_crafting_snapshot.capture_snapshot(
                recipes,
                object(),  # type: ignore[arg-type]
                cache=request_cache,  # type: ignore[arg-type]
                batch_callback=evaluate_batch,
            )

        telemetry = snapshot["telemetry"]
        baseline_diagnostics: dict[str, int] = {}
        baseline_opportunities = select_actionable_opportunities(
            recipes,
            graph,
            snapshot["books"],
            tax_rate=Decimal("0.01"),
            top_n=len(recipes),
            now=clock.time(),
            max_batch=500,
            diagnostics=baseline_diagnostics,
        )
        self.assertGreater(clock.time() - 1_000.0, 180.0)
        self.assertEqual(len(pacer_instances), 1)
        self.assertEqual(
            len(request_cache.request_times),
            snapshot["telemetry"]["http_requests_made"],
        )
        self.assertLessEqual(request_cache.max_requests_in_window, GLOBAL_REQUEST_LIMIT)
        self.assertTrue(
            all(
                current - previous >= 1.35
                for previous, current in zip(
                    request_cache.request_times[:-1],
                    request_cache.request_times[1:],
                    strict=True,
                )
            )
        )
        self.assertEqual(len(selected_ids), 80)
        self.assertGreater(
            len(selected_ids),
            len(baseline_opportunities),
            "Per-batch evaluation must retain more recipes with a fresh complete path "
            "than end-of-snapshot evaluation.",
        )
        self.assertGreater(baseline_diagnostics["recipes_without_fresh_path"], 0)
        self.assertEqual(len(set(selected_ids)), 80)
        self.assertGreater(telemetry["batch_count"], 1)
        self.assertEqual(telemetry["book_freshness"]["fresh_count"], 160)
        self.assertEqual(telemetry["book_freshness"]["stale_count"], 0)
        self.assertEqual(len(selected_batches), telemetry["batch_count"])
        for batch in selected_batches:
            self.assertLessEqual(len(batch["books"]), 24)
            freshness = batch["telemetry"]["book_freshness"]
            self.assertEqual(freshness["stale_count"], 0)
            self.assertLessEqual(freshness["max_age_seconds"], 180.0)
            self.assertGreater(batch["telemetry"]["duration_seconds"], 0)
        self.assertEqual(
            len(telemetry["batch_diagnostics"]),
            telemetry["batch_count"],
        )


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
