"""Offline tests for the live crafting snapshot fetcher."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import requests

from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
    load_recipes,
)

ROOT = Path(__file__).resolve().parents[1]
RECIPES_PATH = ROOT / "data" / "crafting_recipes.json"


def _load_module(module_name: str, source_path: Path) -> Any:
    """Load a standalone project CLI by its source path."""
    spec = importlib.util.spec_from_file_location(module_name, source_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {source_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


crafting_arbitrage = _load_module(
    "crafting_arbitrage_cli",
    ROOT / "tools" / "crafting_arbitrage.py",
)
fetch_crafting_snapshot = _load_module(
    "fetch_crafting_snapshot",
    ROOT / "tools" / "fetch_crafting_snapshot.py",
)


class FakeResponse:
    """Minimal requests.Response replacement for deterministic HTTP mocks."""

    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return self.payload


class FakeSession:
    """Route mocked GET requests to generated metadata and depth payloads."""

    def __init__(
        self,
        item_names: list[str],
        *,
        missing_name: str | None = None,
        duplicate_name: str | None = None,
        item_ids_by_name: dict[str, int] | None = None,
        metadata_name_overrides: dict[str, str] | None = None,
        invalid_book_names: set[str] | None = None,
        discontinued_name: str | None = None,
        transient_failures_by_id: dict[int, int] | None = None,
        timeout_failures_by_id: dict[int, int] | None = None,
        rate_limit_failures_by_id: dict[int, int] | None = None,
    ) -> None:
        self.headers: dict[str, str] = {}
        self.calls: list[tuple[str, int]] = []
        self.item_ids: dict[int, str] = {}
        self.invalid_book_names = invalid_book_names or set()
        self.transient_failures_by_id = dict(transient_failures_by_id or {})
        self.timeout_failures_by_id = dict(timeout_failures_by_id or {})
        self.rate_limit_failures_by_id = dict(rate_limit_failures_by_id or {})
        self.book_attempts_by_id: dict[int, int] = {}
        explicit_ids = item_ids_by_name or {}
        name_overrides = metadata_name_overrides or {}
        metadata: list[dict[str, Any]] = []
        used_ids: set[int] = set()
        next_id = 10000
        for name in item_names:
            if name == missing_name:
                continue
            item_id = explicit_ids.get(name)
            if item_id is None:
                while next_id in used_ids:
                    next_id += 1
                item_id = next_id
                next_id += 1
            if item_id in used_ids:
                raise AssertionError(f"Duplicate fixture item ID: {item_id}")
            used_ids.add(item_id)
            metadata.append(
                {
                    "id": item_id,
                    "name": name_overrides.get(name, name),
                    "tradeable": True,
                    "discontinued": name == discontinued_name,
                }
            )
            self.item_ids[item_id] = name
        if duplicate_name is not None:
            duplicate_id = max(used_ids, default=10000) + 1
            metadata.append(
                {"id": duplicate_id, "name": duplicate_name, "tradeable": True, "discontinued": False}
            )
            self.item_ids[duplicate_id] = duplicate_name
        self.metadata = metadata

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(
        self,
        exc_type: Any,
        exc_value: Any,
        traceback: Any,
    ) -> bool:
        return False

    def get(self, url: str, *, timeout: int) -> FakeResponse:
        self.calls.append((url, timeout))
        if url.endswith("/api/Configuration/market-settings"):
            return FakeResponse({
                "sellTaxPercentage": 1.0,
                "maxOfferSlotsFree": 3,
                "maxOfferSlotsPremium": 6,
            })
        if url.endswith("/api/Items/metadata"):
            return FakeResponse(self.metadata)
        if url.endswith("/api/PlayerMarket/items/prices/latest"):
            return FakeResponse({
                "items": [
                    {
                        "itemId": item_id,
                        "lowestSellPrice": 1,
                        "lowestPriceVolume": 10000,
                        "highestBuyPrice": 100000,
                        "highestPriceVolume": 10000,
                    }
                    for item_id in self.item_ids
                ]
            })

        if "/comprehensive/" not in url:
            raise AssertionError(f"Unexpected API URL: {url}")
        item_id = int(url.rsplit("/", maxsplit=1)[-1])
        if item_id not in self.item_ids:
            raise AssertionError(f"Unexpected market item ID: {item_id}")
        self.book_attempts_by_id[item_id] = self.book_attempts_by_id.get(item_id, 0) + 1
        if self.book_attempts_by_id[item_id] <= self.rate_limit_failures_by_id.get(item_id, 0):
            raise requests.HTTPError("429 Too Many Requests")
        if self.book_attempts_by_id[item_id] <= self.transient_failures_by_id.get(item_id, 0):
            raise requests.ConnectionError("simulated transient connection reset")
        if self.book_attempts_by_id[item_id] <= self.timeout_failures_by_id.get(item_id, 0):
            raise requests.Timeout("simulated market-book timeout")
        if self.item_ids[item_id] in self.invalid_book_names:
            return FakeResponse({"itemId": item_id})
        return FakeResponse(
            {
                "itemId": item_id,
                "lowestSellPricesWithVolume": [{"key": 100, "value": 10000}],
                "highestBuyPricesWithVolume": [{"key": 140, "value": 10000}],
            }
        )


class InMemoryMarketCache:
    """Minimal per-test cache adapter; SQLite behavior is covered separately."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = path
        self.cache_hits = 0
        self.entries: dict[int, tuple[dict[str, Any], float]] = {}

    def acquire_request_slot(self) -> bool:
        return True

    def get_or_fetch(
        self,
        item_id: int,
        fetcher: Any,
        *,
        ttl_seconds: float,
        source: str = "idleclans_public_api_get_only",
    ) -> tuple[dict[str, Any], bool, float]:
        cached = self.entries.get(item_id)
        now = time.time()
        if cached is not None and now - cached[1] <= ttl_seconds:
            self.cache_hits += 1
            return cached[0], True, cached[1]
        payload = fetcher()
        fetched_at = time.time()
        self.entries[item_id] = (payload, fetched_at)
        return payload, False, fetched_at


class FetchCraftingSnapshotTests(unittest.TestCase):
    """Exercise the complete snapshot-to-valuation flow without network access."""

    def setUp(self) -> None:
        self.recipes = load_recipes(RECIPES_PATH)
        self.item_names = sorted(
            {recipe.output_name for recipe in self.recipes}
            | {
                ingredient.name
                for recipe in self.recipes
                for ingredient in recipe.inputs
            }
        )
        self.item_ids_by_name: dict[str, int] = {}
        for recipe in self.recipes:
            if recipe.output_item_id is not None:
                self.item_ids_by_name[recipe.output_name] = recipe.output_item_id
            for ingredient in recipe.inputs:
                if ingredient.item_id is not None:
                    self.item_ids_by_name[ingredient.name] = ingredient.item_id

    def _run_fetcher(
        self,
        session: FakeSession,
        output_path: Path,
        cli_args: list[str] | None = None,
        cache_class: Any | None = None,
    ) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        selected_cache_class = cache_class or fetch_crafting_snapshot.SQLiteMarketCache
        with (
            patch.object(fetch_crafting_snapshot.requests, "Session", return_value=session),
            patch.object(fetch_crafting_snapshot.time, "sleep"),
            patch.object(fetch_crafting_snapshot, "SQLiteMarketCache", selected_cache_class),
            patch.object(selected_cache_class, "acquire_request_slot", return_value=True),
            patch.object(fetch_crafting_snapshot, "BOOK_RETRY_DELAY_SECONDS", 0.001),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            status = fetch_crafting_snapshot.main(
                [
                    "--recipes",
                    str(RECIPES_PATH),
                    "--output",
                    str(output_path),
                    "--cache-db",
                    str(output_path.with_suffix(".cache.sqlite")),
                    *(cli_args or []),
                ]
            )
        return status, stdout.getvalue(), stderr.getvalue()

    def test_snapshot_runs_through_cli_and_recipe_engine(self) -> None:
        """The mocked GET capture produces the exact books map used by V3/V3.1."""
        self.assertEqual(len(self.recipes), 168)
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "nested" / "snapshot.json"
            status, stdout, stderr = self._run_fetcher(
                session,
                output_path,
                cache_class=InMemoryMarketCache,
            )

            self.assertEqual(status, 0, stderr)
            self.assertTrue(output_path.is_file())
            self.assertIn("Market items captured:", stdout)
            self.assertEqual(session.headers["User-Agent"], fetch_crafting_snapshot.USER_AGENT)
            self.assertEqual(len(session.calls), len(self.item_names) + 3)
            self.assertTrue(session.calls[0][0].endswith("/api/Configuration/market-settings"))
            self.assertTrue(session.calls[1][0].endswith("/api/Items/metadata"))
            self.assertTrue(
                all("/api/PlayerMarket/items/prices/latest/comprehensive/" in url
                    for url, _ in session.calls[3:])
            )
            self.assertTrue(all(timeout == 15 for _, timeout in session.calls))

            snapshot = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(snapshot["source"], "idleclans_public_api_get_only")
            self.assertEqual(snapshot["market_settings"]["sellTaxPercentage"], 1.0)
            self.assertEqual(snapshot["market_settings"]["maxOfferSlotsFree"], 3)
            self.assertEqual(snapshot["market_settings"]["maxOfferSlotsPremium"], 6)
            self.assertIn("fetched_at", snapshot["market_settings"])
            self.assertEqual(set(snapshot["books"]), set(self.item_names))
            for book in snapshot["books"].values():
                self.assertEqual(
                    set(book),
                    {
                        "sell_levels", "buy_levels", "level_quality", "item_id",
                        "tradeable", "discontinued", "fetched_at",
                    },
                )
                self.assertEqual(
                    set(book["level_quality"]),
                    {"sell_levels", "buy_levels"},
                )
                for side_quality in book["level_quality"].values():
                    self.assertEqual(
                        side_quality["input_count"],
                        side_quality["accepted_count"] + side_quality["rejected_count"],
                    )
                    self.assertFalse(side_quality["invalid_shape"])
                for side in ("sell_levels", "buy_levels"):
                    for level in book[side]:
                        self.assertEqual(set(level), {"price", "quantity"})

            books = crafting_arbitrage._load_snapshot(output_path)
            self.assertEqual(set(books), set(self.item_names))

            evaluation_counts: list[int] = []
            original_evaluate = crafting_arbitrage.evaluate_recipes

            def track_evaluation(*args: Any, **kwargs: Any) -> Any:
                results = original_evaluate(*args, **kwargs)
                evaluation_counts.append(len(results))
                return results

            report = io.StringIO()
            with (
                patch.object(
                    crafting_arbitrage,
                    "evaluate_recipes",
                    side_effect=track_evaluation,
                ),
                contextlib.redirect_stdout(report),
            ):
                cli_status = crafting_arbitrage.main(
                    [
                        "--recipes",
                        str(RECIPES_PATH),
                        "--snapshot",
                        str(output_path),
                        "--crafts",
                        "10",
                        "--mode",
                        "both",
                        "--tax-rate",
                        "0.01",
                        "--sensitivity",
                    ]
                )
            self.assertEqual(cli_status, 0)
            self.assertEqual(evaluation_counts, [len(self.recipes)])
            self.assertIn("# | Recipe | Mode | Net profit", report.getvalue())
            self.assertIn("V3.1 sensitivity scenarios", report.getvalue())

    def test_transient_book_failures_are_retried_including_item_id_zero(self) -> None:
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
            transient_failures_by_id={0: 1, 6: 1},
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 0, stderr)
            snapshot = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertIn("Normal log", snapshot["books"])
            self.assertIn("Oak log", snapshot["books"])
            self.assertEqual(session.book_attempts_by_id[0], 2)
            self.assertEqual(session.book_attempts_by_id[6], 2)

    def test_discontinued_metadata_item_is_skipped_and_remaining_books_survive(self) -> None:
        discontinued_name = self.item_names[0]
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
            discontinued_name=discontinued_name,
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 0, stderr)
            snapshot = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertTrue(snapshot["funnel"]["nontradeable_rejected_recipe_ids"])
            self.assertNotIn(discontinued_name, snapshot["books"])
            self.assertTrue(snapshot["books"])
            self.assertTrue(
                all(
                    book["tradeable"] is True and book["discontinued"] is False
                    for book in snapshot["books"].values()
                )
            )

    def test_fetcher_bootstraps_runtime_package_from_external_working_directory(self) -> None:
        """The copied CLI imports its sibling package when launched outside its root."""
        with tempfile.TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            runtime_root = temporary_path / "ic_crafting_probe"
            (runtime_root / "tools").mkdir(parents=True)
            shutil.copytree(
                ROOT / "idleclans_market_flipper",
                runtime_root / "idleclans_market_flipper",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            shutil.copy2(
                ROOT / "tools" / "fetch_crafting_snapshot.py",
                runtime_root / "tools" / "fetch_crafting_snapshot.py",
            )
            external_cwd = temporary_path / "outside"
            external_cwd.mkdir()

            environment = os.environ.copy()
            environment.pop("PYTHONPATH", None)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(runtime_root / "tools" / "fetch_crafting_snapshot.py"),
                    "--help",
                ],
                cwd=external_cwd,
                env=environment,
                capture_output=True,
                check=False,
                text=True,
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("--output", completed.stdout)
            self.assertNotIn("ModuleNotFoundError", completed.stderr)

    def test_item_ids_take_precedence_over_normalized_metadata_names(self) -> None:
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
            metadata_name_overrides={
                "Basilisk scale": "API Basilisk Scale",
                "Basilisk scale coat": "API Basilisk Scale Coat",
                "Pine log": "  PINE   LOG  ",
            },
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 0, stderr)
            snapshot = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertIn("Basilisk scale", snapshot["books"])
            self.assertIn("Basilisk scale coat", snapshot["books"])
            self.assertIn("Pine log", snapshot["books"])
            requested_ids = {
                int(url.rsplit("/", maxsplit=1)[-1])
                for url, _ in session.calls
                if "/comprehensive/" in url
            }
            self.assertIn(832, requested_ids)
            self.assertIn(834, requested_ids)
            pine_log_id = next(
                item_id
                for item_id, name in session.item_ids.items()
                if name == "Pine log"
            )
            self.assertIn(pine_log_id, requested_ids)

    def test_missing_metadata_item_warns_and_fetches_remaining_books(self) -> None:
        missing_name = self.item_names[0]
        session = FakeSession(
            self.item_names,
            missing_name=missing_name,
            item_ids_by_name=self.item_ids_by_name,
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 0, stderr)
            self.assertIn(
                "warning: items missing or not uniquely market-resolvable; recipes using them pass through the funnel but cannot be fully priced: ",
                stderr,
            )
            self.assertIn(missing_name, stderr)
            self.assertTrue(output_path.exists())
            snapshot = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertNotIn(missing_name, snapshot["books"])
            self.assertGreater(len(snapshot["books"]), 0)
            self.assertLess(len(snapshot["books"]), len(self.item_names))
            self.assertEqual(len(session.calls), len(snapshot["books"]) + 3)
            unresolved_recipe_ids = {
                recipe.recipe_id
                for recipe in self.recipes
                if recipe.output_name == missing_name
                or any(ingredient.name == missing_name for ingredient in recipe.inputs)
            }
            self.assertTrue(
                unresolved_recipe_ids.issubset(
                    set(snapshot["funnel"]["kept_recipe_ids"])
                )
            )

    def test_ambiguous_metadata_name_is_skipped_without_blocking_other_books(self) -> None:
        recipe = CraftingRecipe(
            "synthetic_recipe",
            "Synthetic output",
            1.0,
            (RecipeIngredient("Ambiguous input", 1),),
        )
        catalog = {
            100: {"name": "Synthetic output", "tradeable": True, "discontinued": False},
            101: {"name": "Ambiguous input", "tradeable": True, "discontinued": False},
            102: {"name": "Ambiguous input", "tradeable": True, "discontinued": False},
        }

        resolved, missing = fetch_crafting_snapshot._resolve_item_ids(catalog, [recipe])

        self.assertEqual(resolved, {"Synthetic output": 100})
        self.assertEqual(missing, ["Ambiguous input"])

    def test_timeout_exhaustion_fails_snapshot_and_lists_item_id(self) -> None:
        failed_name = self.item_names[0]
        failed_id = self.item_ids_by_name[failed_name]
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
            timeout_failures_by_id={
                failed_id: fetch_crafting_snapshot.BOOK_RETRY_ATTEMPTS
            },
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 2)
            self.assertIn(f"item_id(s): {failed_id}", stderr)
            self.assertEqual(
                session.book_attempts_by_id[failed_id],
                fetch_crafting_snapshot.BOOK_RETRY_ATTEMPTS,
            )
            self.assertFalse(output_path.exists())

    def test_failed_book_is_not_hidden_by_other_successful_books(self) -> None:
        failed_name = self.item_names[0]
        failed_id = self.item_ids_by_name[failed_name]
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
            invalid_book_names={failed_name},
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 2)
            self.assertIn(f"item_id(s): {failed_id}", stderr)
            self.assertFalse(output_path.exists())

    def test_fetcher_fails_and_lists_all_uncollected_item_ids(self) -> None:
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
            invalid_book_names=set(self.item_names),
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(session, output_path)

            self.assertEqual(status, 2)
            self.assertIn("uncollected item_id(s):", stderr)
            self.assertFalse(output_path.exists())

    def test_request_delay_sleep_is_end_to_start(self) -> None:
        pacer = fetch_crafting_snapshot._RequestPacer(1.35, 0.0)
        pacer.last_response_completed_at = 100.0
        with (
            patch.object(fetch_crafting_snapshot.time, "monotonic", return_value=100.25),
            patch.object(fetch_crafting_snapshot.time, "sleep") as sleep,
        ):
            pacer.wait_for_request_slot()
        sleep.assert_called_once()
        self.assertAlmostEqual(sleep.call_args.args[0], 1.10)

    def test_request_delay_zero_warns_explicitly(self) -> None:
        session = FakeSession(
            self.item_names,
            item_ids_by_name=self.item_ids_by_name,
        )
        with tempfile.TemporaryDirectory() as temporary:
            output_path = Path(temporary) / "snapshot.json"
            status, _, stderr = self._run_fetcher(
                session,
                output_path,
                cli_args=["--request-delay", "0"],
            )
        self.assertEqual(status, 0, stderr)
        self.assertIn(
            "WARNING: --request-delay=0 disables rate limiting; only for testing",
            stderr,
        )

    def test_429_backoff_uses_exponential_delays_and_recovers(self) -> None:
        session = FakeSession(
            ["Raw"],
            item_ids_by_name={"Raw": 123},
            rate_limit_failures_by_id={123: 4},
        )
        pacer = fetch_crafting_snapshot._RequestPacer(0, 0)
        with patch.object(fetch_crafting_snapshot.time, "sleep") as sleep:
            payload = pacer.get_json(
                session,
                base_url=fetch_crafting_snapshot.DEFAULT_BASE_URL,
                path="/api/PlayerMarket/items/prices/latest/comprehensive/123",
                retry_delay_seconds=0,
            )
        self.assertEqual(payload["itemId"], 123)
        self.assertEqual(session.book_attempts_by_id[123], 5)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [1.0, 2.0, 4.0, 8.0],
        )

    def test_429_retry_limit_is_five_http_attempts(self) -> None:
        session = FakeSession(
            ["Raw"],
            item_ids_by_name={"Raw": 123},
            rate_limit_failures_by_id={123: 10},
        )
        pacer = fetch_crafting_snapshot._RequestPacer(0, 0)
        with (
            patch.object(fetch_crafting_snapshot.time, "sleep"),
            self.assertRaises(fetch_crafting_snapshot.MarketApiError),
        ):
            pacer.get_json(
                session,
                base_url=fetch_crafting_snapshot.DEFAULT_BASE_URL,
                path="/api/PlayerMarket/items/prices/latest/comprehensive/123",
                retry_delay_seconds=0,
            )
        self.assertEqual(session.book_attempts_by_id[123], 5)


if __name__ == "__main__":
    unittest.main()
