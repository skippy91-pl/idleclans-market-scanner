"""HELM API, C-lite, ledger, SQLite telemetry and Tailscale boundary tests."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import idleclans_market_flipper.journal as journal_module
import tools.helm_dashboard as helm_dashboard_module
import tools.helm_dashboard_storage as helm_storage_module
from idleclans_market_flipper.core import analyze_order_book, parse_depth_payload
from idleclans_market_flipper.crafting_fast_scan import SQLiteMarketCache
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, RecipeIngredient
from idleclans_market_flipper.journal import (
    add_helm_cycle_partial_fill,
    add_helm_cycle_partial_sell,
    advance_helm_cycle_to_sell,
    close_helm_cycle,
    create_helm_cycle,
    edit_closed_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
    list_helm_cycles,
    skip_helm_cycle,
)
from tools.helm_dashboard import _daily_trade_volume, app, calculate_c_lite
from tools.helm_dashboard_server import resolve_bind_host
from tools.helm_dashboard_storage import (
    cache_telemetry,
    init_helm_storage,
    latest_opportunities,
    list_accounts,
    recent_scan_runs,
    save_scan_run,
    update_account,
    update_scan_run_metrics,
)
from tools.helm_inventory import (
    cached_tax,
    init_inventory,
    init_market_cache,
    parse_trade_history,
    save_tax,
    save_trade_history,
    upsert_inventory,
)
from tools.market_flipper import persist_helm_flipper_run, persist_helm_market_tax


class HelmStorageAndSizingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.helm_db = self.root / "helm.sqlite"
        self.journal_db = self.root / "journal.sqlite"
        self.cache_db = self.root / "cache.sqlite"
        self.history_db = self.root / "market_history.db"
        self.environment = patch.dict(
            os.environ,
            {
                "HELM_DB_PATH": str(self.helm_db),
                "HELM_JOURNAL_DB_PATH": str(self.journal_db),
                "IDLECLANS_CACHE_DB": str(self.cache_db),
                "MARKET_HISTORY_DB_PATH": str(self.history_db),
                "HELM_SYSTEMD_UNITS": "",
            },
        )
        self.environment.start()
        init_helm_storage(self.helm_db)

    def tearDown(self) -> None:
        self.environment.stop()
        self.temporary.cleanup()


    def test_tax_cache_sync_is_independent_of_active_inventory(self) -> None:
        persist_helm_market_tax(
            {"settings": {"sell_tax_percentage": 1.0}}, str(self.cache_db)
        )
        with patch.object(helm_dashboard_module, "get_json") as get_json:
            self.assertEqual(helm_dashboard_module._refresh_inventory_market_data(), 0)
            get_json.assert_not_called()
        tax = cached_tax(self.cache_db)
        self.assertEqual(tax["rate"], Decimal("0.01"))
        self.assertEqual(tax["source"], "api_cache")

    def test_helm_storage_closes_connections_after_success_and_error(self) -> None:
        connections: list[sqlite3.Connection] = []
        original_connect = helm_storage_module._connect

        def tracked_connect(path: str | Path) -> sqlite3.Connection:
            connection = original_connect(path)
            connections.append(connection)
            return connection

        with patch.object(helm_storage_module, "_connect", side_effect=tracked_connect):
            save_scan_run("flipper", metrics={}, opportunities=[], db_path=self.helm_db)
            with self.assertRaises(ValueError):
                update_account("missing", budget_gp="1", max_slots=1, db_path=self.helm_db)

        self.assertEqual(len(connections), 3)
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

    def test_fleet_slots_derive_from_limit_and_active_ledger_reservations(self) -> None:
        update_account("main", budget_gp="1000", max_slots=6, db_path=self.helm_db)
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="slot-reservation",
            account_id="main",
            opportunity_id="flipper:slot-reservation",
            scanner="flipper",
            item_id=7,
            item_name="Slot item",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="0",
            reserved_slots=2,
        )
        fleet, reserved = helm_dashboard_module._fleet_accounts(
            list_accounts(self.helm_db),
            list_helm_cycles(self.journal_db),
        )
        main = next(account for account in fleet if account["account_id"] == "main")
        self.assertEqual(reserved["main"], 2)
        self.assertEqual(main["occupied_slots"], 2)
        self.assertEqual(main["available_slots"], 4)
        self.assertEqual(main["free_slots"], 4)
        sized = calculate_c_lite(
            {
                "scanner": "flipper",
                "sell_tax_percentage": "0",
                "visible_ask_levels": [{"price": "10", "quantity": "10"}],
                "visible_bid_levels": [{"price": "15", "quantity": "10"}],
            },
            {**main, "budget_gp": main["free_budget_gp"]},
            occupied_slots=2,
        )
        self.assertEqual(sized["free_slots"], 4, "active reservations must not be deducted twice")
        update_account("main", budget_gp="1000", max_slots=1, db_path=self.helm_db)
        reduced_fleet, _ = helm_dashboard_module._fleet_accounts(
            list_accounts(self.helm_db),
            list_helm_cycles(self.journal_db),
        )
        reduced = next(account for account in reduced_fleet if account["account_id"] == "main")
        self.assertEqual(reduced["occupied_slots"], 2)
        self.assertEqual(reduced["available_slots"], 0)
        self.assertEqual(reduced["free_slots"], 0)

    def test_three_accounts_default_to_six_plus_three_plus_three_slots(self) -> None:
        ordered_accounts = list_accounts(self.helm_db)
        self.assertEqual([row["account_id"] for row in ordered_accounts], ["main", "alt1", "alt2"])
        accounts = {row["account_id"]: row for row in ordered_accounts}
        self.assertEqual(accounts["main"]["max_slots"], 6)
        self.assertEqual(accounts["alt1"]["max_slots"], 3)
        self.assertEqual(accounts["alt2"]["max_slots"], 3)
        self.assertEqual(sum(row["max_slots"] for row in accounts.values()), 12)

    def test_flipper_c_lite_sizes_all_three_accounts_with_decimal_tax(self) -> None:
        budgets = {"main": "100", "alt1": "30", "alt2": "40"}
        accounts = {}
        for account_id, budget in budgets.items():
            accounts[account_id] = update_account(
                account_id,
                budget_gp=budget,
                free_slots={"main": 6, "alt1": 3, "alt2": 3}[account_id],
                db_path=self.helm_db,
            )
        opportunity = {
            "scanner": "flipper",
            "sell_tax_percentage": "5",
            "visible_ask_levels": [{"price": "15", "quantity": "10"}],
            "visible_bid_levels": [{"price": "10", "quantity": "10"}],
        }
        main = calculate_c_lite(opportunity, accounts["main"])
        alt1 = calculate_c_lite(opportunity, accounts["alt1"])
        alt2 = calculate_c_lite(opportunity, accounts["alt2"])
        self.assertEqual(main["max_qty"], 10)
        self.assertEqual(main["optimal_qty"], 10)
        self.assertEqual(Decimal(main["invested_gp"]), Decimal("100"))
        self.assertEqual(Decimal(main["net_profit_gp"]), Decimal("42.50"))
        self.assertEqual(alt1["max_qty"], 3)
        self.assertEqual(alt1["optimal_qty"], 3)
        self.assertEqual(Decimal(alt1["net_profit_gp"]), Decimal("12.75"))
        self.assertEqual(alt2["max_qty"], 4)
        self.assertEqual(alt2["optimal_qty"], 4)
        self.assertEqual(Decimal(alt2["net_profit_gp"]), Decimal("17.00"))

    def test_flipper_c_lite_caps_single_cycle_at_top_two_book_levels(self) -> None:
        account = update_account(
            "main", budget_gp="1000000", free_slots=6, db_path=self.helm_db
        )
        opportunity = {
            "scanner": "flipper",
            "sell_tax_percentage": "0",
            "visible_bid_levels": [
                {"price": "20", "quantity": "10"},
                {"price": "19", "quantity": "20"},
                {"price": "18", "quantity": "10000"},
            ],
            "visible_ask_levels": [
                {"price": "30", "quantity": "40"},
                {"price": "31", "quantity": "40"},
                {"price": "32", "quantity": "10000"},
            ],
        }

        result = calculate_c_lite(opportunity, account)

        self.assertEqual(result["max_qty"], 30)
        self.assertEqual(result["optimal_qty"], 30)
        self.assertEqual(
            Decimal(result["buy_unit_price_gp"]),
            (Decimal("20") * 10 + Decimal("19") * 20) / Decimal("30"),
        )
        self.assertEqual(
            Decimal(result["sell_unit_price_gp"]),
            (Decimal("30") * 30) / Decimal("30"),
        )

    def test_flipper_c_lite_caps_single_cycle_at_fifteen_percent_of_daily_volume(self) -> None:
        account = update_account(
            "main", budget_gp="1000000", free_slots=6, db_path=self.helm_db
        )
        book = {
            "scanner": "flipper",
            "sell_tax_percentage": "0",
            "visible_bid_levels": [
                {"price": "10", "quantity": "500"},
                {"price": "9", "quantity": "500"},
            ],
            "visible_ask_levels": [
                {"price": "20", "quantity": "500"},
                {"price": "21", "quantity": "500"},
            ],
        }
        cases = (
            ({"trade_volume_1d_raw": "1000", "trade_volume_unit": "items"}, 150),
            (
                {"trade_volume_1d_raw": "1000", "trade_volume_unit": "unverified"},
                1000,
            ),
            (
                {
                    "trade_volume_1d_raw": "0",
                    "volume_24h": "6",
                    "trade_volume_unit": "items",
                },
                1000,
            ),
            ({"volume_24h": "6", "trade_volume_unit": "items"}, 1),
        )
        for volume_fields, expected_quantity in cases:
            with self.subTest(volume_fields=volume_fields):
                result = calculate_c_lite({**book, **volume_fields}, account)
                self.assertEqual(result["max_qty"], expected_quantity)
                self.assertEqual(result["optimal_qty"], expected_quantity)

    def test_daily_trade_volume_preserves_zero_and_rejects_unknown_units(self) -> None:
        self.assertEqual(
            _daily_trade_volume(
                {"trade_volume_1d_raw": "0", "trade_volume_unit": "items"}
            ),
            Decimal("0"),
        )
        self.assertIsNone(
            _daily_trade_volume(
                {"trade_volume_1d_raw": "1000", "trade_volume_unit": "unverified"}
            )
        )
        self.assertIsNone(_daily_trade_volume({"trade_volume_1d_raw": "1000"}))
        self.assertIsNone(
            _daily_trade_volume(
                {"trade_volume_1d_raw": "invalid", "trade_volume_unit": "items"}
            )
        )
        self.assertIsNone(
            _daily_trade_volume(
                {"trade_volume_1d_raw": "-1", "trade_volume_unit": "items"}
            )
        )

    def test_flipper_c_lite_finds_profit_when_deeper_passive_spread_covers_tax(self) -> None:
        account = update_account(
            "main", budget_gp="100000", free_slots=6, db_path=self.helm_db
        )
        opportunity = {
            "scanner": "flipper",
            "sell_tax_percentage": "5",
            "visible_ask_levels": [
                {"price": "10.4", "quantity": "200"},
                {"price": "12", "quantity": "800"},
            ],
            "visible_bid_levels": [
                {"price": "10", "quantity": "200"},
                {"price": "5", "quantity": "800"},
            ],
        }
        result = calculate_c_lite(opportunity, account)
        self.assertEqual(result["max_qty"], 1000)
        self.assertEqual(result["optimal_qty"], 1000)
        self.assertEqual(Decimal(result["optimal_invested_gp"]), Decimal("6000"))
        self.assertEqual(Decimal(result["optimal_net_profit_gp"]), Decimal("5096"))
        self.assertEqual(Decimal(result["max_net_profit_gp"]), Decimal("5096"))
        self.assertTrue(result["sizable"])
        self.assertTrue(result["profitable"])

    def test_flipper_c_lite_reports_no_positive_after_tax_volume(self) -> None:
        account = update_account(
            "main", budget_gp="100", free_slots=6, db_path=self.helm_db
        )
        opportunity = {
            "scanner": "flipper",
            "sell_tax_percentage": "5",
            "visible_ask_levels": [{"price": "10", "quantity": "5"}],
            "visible_bid_levels": [{"price": "9.6", "quantity": "5"}],
        }
        result = calculate_c_lite(opportunity, account)
        self.assertEqual(result["max_qty"], 5)
        self.assertEqual(result["optimal_qty"], 0)
        self.assertEqual(result["optimal_net_profit_gp"], "0")
        self.assertTrue(result["sizable"])
        self.assertFalse(result["profitable"])

    def test_crafting_c_lite_uses_exact_decimal_quote_for_budget_limit(self) -> None:
        account = update_account(
            "main", budget_gp="75", free_slots=6, db_path=self.helm_db
        )
        opportunity = {
            "scanner": "crafting",
            "max_qty": 10,
            "sell_tax_percentage": "5",
            "recipe_id": "fixture-recipe",
            "path": "direct",
            "market_books": {},
        }
        with (
            patch(
                "tools.helm_dashboard._crafting_quote",
                side_effect=lambda row, quantity: (
                    Decimal(quantity) * Decimal("30"),
                    Decimal(quantity) * Decimal("10"),
                ),
            ),
            patch(
                "tools.helm_dashboard._crafting_optimal_candidates",
                return_value={1, 2},
            ),
            patch(
                "tools.helm_dashboard._crafting_catalog",
                return_value={
                    "fixture-recipe": CraftingRecipe(
                        recipe_id="fixture-recipe",
                        output_name="Fixture output",
                        craft_time_seconds=Decimal("1"),
                        inputs=(RecipeIngredient(name="Fixture input", qty=1),),
                    )
                },
            ),
        ):
            result = calculate_c_lite(opportunity, account)
        self.assertEqual(result["max_qty"], 2)
        self.assertEqual(result["optimal_qty"], 2)
        self.assertEqual(Decimal(result["invested_gp"]), Decimal("60"))
        self.assertEqual(Decimal(result["net_profit_gp"]), Decimal("20"))
        self.assertTrue(result["sizable"])

    def test_crafting_c_lite_selects_highest_profit_quantity_not_maximum_quantity(self) -> None:
        account = update_account(
            "main", budget_gp="100", free_slots=6, db_path=self.helm_db
        )
        opportunity = {
            "scanner": "crafting",
            "max_qty": 3,
            "sell_tax_percentage": "5",
            "recipe_id": "fixture-recipe",
            "path": "direct",
            "market_books": {},
        }

        def quote(_row: dict[str, object], quantity: int) -> tuple[Decimal, Decimal]:
            profits = {1: Decimal("15"), 2: Decimal("25"), 3: Decimal("10")}
            return Decimal(quantity) * Decimal("10"), profits[quantity]

        with (
            patch("tools.helm_dashboard._crafting_quote", side_effect=quote),
            patch(
                "tools.helm_dashboard._crafting_optimal_candidates",
                return_value={1, 2, 3},
            ),
            patch(
                "tools.helm_dashboard._crafting_catalog",
                return_value={
                    "fixture-recipe": CraftingRecipe(
                        recipe_id="fixture-recipe",
                        output_name="Fixture output",
                        craft_time_seconds=Decimal("1"),
                        inputs=(RecipeIngredient(name="Fixture input", qty=1),),
                    )
                },
            ),
        ):
            result = calculate_c_lite(opportunity, account)
        self.assertEqual(result["max_qty"], 3)
        self.assertEqual(result["optimal_qty"], 2)
        self.assertEqual(Decimal(result["optimal_invested_gp"]), Decimal("20"))
        self.assertEqual(Decimal(result["optimal_net_profit_gp"]), Decimal("25"))

    def test_crafting_c_lite_150k_uses_only_market_depth_breakpoints(self) -> None:
        account = update_account(
            "main", budget_gp="150000", free_slots=6, db_path=self.helm_db
        )
        recipe = CraftingRecipe(
            recipe_id="large-depth-fixture",
            output_name="Crafted output",
            craft_time_seconds=Decimal("1"),
            inputs=(RecipeIngredient(name="Raw input", qty=1),),
            output_qty=1,
        )
        graph = {recipe.recipe_id: recipe}
        opportunity = {
            "scanner": "crafting",
            "max_qty": 150_000,
            "sell_tax_percentage": "0",
            "recipe_id": recipe.recipe_id,
            "path": "direct",
            "market_books": {
                "Raw input": {
                    "sell_levels": [
                        {"price": "1", "quantity": "50000"},
                        {"price": "2", "quantity": "100000"},
                    ],
                    "buy_levels": [],
                },
                "Crafted output": {
                    "sell_levels": [],
                    "buy_levels": [
                        {"price": "3", "quantity": "50000"},
                        {"price": "1", "quantity": "100000"},
                    ],
                },
            },
        }

        def quote(_row: dict[str, object], quantity: int) -> tuple[Decimal, Decimal]:
            profit = (
                Decimal(quantity) * Decimal("2")
                if quantity <= 50_000
                else Decimal(100_000 - quantity)
            )
            return Decimal(quantity), profit

        with (
            patch("tools.helm_dashboard._crafting_catalog", return_value=graph),
            patch("tools.helm_dashboard._crafting_quote", side_effect=quote) as quote_mock,
        ):
            result = calculate_c_lite(opportunity, account)

        self.assertEqual(result["max_qty"], 150_000)
        self.assertEqual(result["optimal_qty"], 50_000)
        self.assertEqual(Decimal(result["optimal_net_profit_gp"]), Decimal("100000"))
        self.assertLessEqual(quote_mock.call_count, 24)

    def test_scan_telemetry_can_be_updated_without_creating_a_second_run(self) -> None:
        run_id = save_scan_run(
            "crafting",
            metrics={"wall_time_s": "1.25", "http_requests_made": 4},
            opportunities=[],
            db_path=self.helm_db,
            captured_at="2026-11-20T08:00:00+00:00",
        )
        updated = update_scan_run_metrics(
            run_id,
            {"wall_time_s": "12.5"},
            db_path=self.helm_db,
        )
        self.assertTrue(updated)
        rows = recent_scan_runs(self.helm_db, limit=10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["metrics"]["wall_time_s"], "12.50")
        self.assertEqual(rows[0]["metrics"]["http_requests_made"], 4)

    def test_recent_scan_run_wall_time_is_formatted_to_two_decimal_places(self) -> None:
        save_scan_run(
            "crafting",
            metrics={"wall_time_s": "0.6"},
            opportunities=[],
            db_path=self.helm_db,
            captured_at="2026-11-20T08:01:00+00:00",
        )
        rows = recent_scan_runs(self.helm_db, limit=10)
        self.assertEqual(rows[0]["metrics"]["wall_time_s"], "0.60")

    def test_cache_telemetry_reads_real_rolling_request_log(self) -> None:
        SQLiteMarketCache(self.cache_db)
        with sqlite3.connect(self.cache_db) as connection:
            connection.executemany(
                "INSERT INTO req_log(ts) VALUES (?)",
                [(time.time() - 10,), (time.time() - 20,), (time.time() - 90,)],
            )
        result = cache_telemetry(self.cache_db)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["requests_in_window"], 2)
        self.assertEqual(result["limit"], 45)


class HelmLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "journal.sqlite"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_additive_ledger_migration_preserves_existing_active_cycle(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """CREATE TABLE helm_cycles (
                    cycle_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    opportunity_id TEXT NOT NULL,
                    scanner TEXT NOT NULL,
                    item_id INTEGER,
                    item_name TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    predicted_cost_gp TEXT NOT NULL,
                    predicted_profit_gp TEXT NOT NULL,
                    sell_tax_percentage TEXT NOT NULL,
                    reserved_slots INTEGER NOT NULL DEFAULT 1,
                    started_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    filled_quantity INTEGER,
                    phase TEXT,
                    closed_at TEXT,
                    actual_received_net_gp TEXT,
                    realized_profit_gp TEXT,
                    realized_roi_pct TEXT,
                    slot_hours TEXT,
                    realized_gp_per_hour TEXT,
                    forecast_deviation_gp TEXT,
                    forecast_deviation_pct TEXT,
                    skip_reason TEXT
                )"""
            )
            connection.execute(
                """INSERT INTO helm_cycles (
                    cycle_id,account_id,opportunity_id,scanner,item_id,item_name,quantity,
                    predicted_cost_gp,predicted_profit_gp,sell_tax_percentage,reserved_slots,
                    started_at,status
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "legacy-cycle",
                    "main",
                    "flipper:legacy",
                    "flipper",
                    42,
                    "Legacy item",
                    5,
                    "500",
                    "50",
                    "5",
                    1,
                    "2026-11-20T10:00:00Z",
                    "ACTIVE",
                ),
            )
            connection.execute(
                """INSERT INTO helm_cycles (
                    cycle_id,account_id,opportunity_id,scanner,item_id,item_name,quantity,
                    predicted_cost_gp,predicted_profit_gp,sell_tax_percentage,reserved_slots,
                    started_at,status,closed_at,actual_received_net_gp,realized_profit_gp
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "legacy-closed-cycle",
                    "main",
                    "flipper:legacy-closed",
                    "flipper",
                    43,
                    "Legacy closed item",
                    2,
                    "100",
                    "25",
                    "5",
                    1,
                    "2026-11-19T10:00:00Z",
                    "CLOSED_FULL",
                    "2026-11-19T12:00:00Z",
                    "125",
                    "25",
                ),
            )

        init_helm_ledger(self.database)
        legacy = get_helm_cycle("legacy-cycle", db_path=self.database)
        self.assertEqual(legacy["item_name"], "Legacy item")
        self.assertIsNone(legacy["filled_quantity"])
        self.assertIsNone(legacy["phase"])
        self.assertIsNone(legacy["phase_changed_at"])
        self.assertIsNone(legacy["actual_cost_gp"])
        self.assertIsNone(legacy["sell_price_gp"])
        self.assertEqual(legacy["sell_units_per_cycle"], 1)
        self.assertIsNone(legacy["sell_quantity"])
        self.assertEqual(legacy["sold_quantity"], 0)
        with self.assertRaisesRegex(
            ValueError, "FULL close requires positive, recorded BUY and SELL quantities"
        ):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="legacy-cycle",
                actual_received_net_gp="0",
                status="FULL",
            )
        legacy_active_after_rejection = get_helm_cycle(
            "legacy-cycle", db_path=self.database
        )
        self.assertEqual(legacy_active_after_rejection["status"], "ACTIVE")
        self.assertIsNone(legacy_active_after_rejection["filled_quantity"])
        self.assertIsNone(legacy_active_after_rejection["closed_at"])
        legacy_closed = get_helm_cycle("legacy-closed-cycle", db_path=self.database)
        self.assertEqual(legacy_closed["status"], "CLOSED_FULL")
        self.assertEqual(legacy_closed["closed_at"], "2026-11-19T12:00:00Z")
        self.assertEqual(legacy_closed["actual_received_net_gp"], "125")
        self.assertEqual(legacy_closed["realized_profit_gp"], "25")
        self.assertEqual(legacy_closed["sold_quantity"], 0)

    def test_two_click_cycle_uses_decimal_and_slot_hours(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="cycle-1",
            account_id="main",
            opportunity_id="flipper:run:0",
            scanner="flipper",
            item_id=42,
            item_name="Test item",
            quantity=10,
            predicted_cost_gp="1000.00",
            predicted_profit_gp="200.00",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="cycle-1",
            quantity=10,
            total_cost_gp="1000.00",
        )
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="cycle-1",
            actual_received_net_gp="1250.00",
            status="FULL",
            closed_at="2026-11-18T12:00:00+00:00",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")
        self.assertEqual(closed["actual_cost_gp"], "1000.00")
        self.assertEqual(closed["predicted_cost_gp"], "1000.00")
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("250.00"))
        self.assertEqual(Decimal(closed["realized_roi_pct"]), Decimal("25.00"))
        self.assertEqual(Decimal(closed["slot_hours"]), Decimal("4"))
        self.assertEqual(Decimal(closed["realized_gp_per_hour"]), Decimal("62.50"))
        self.assertEqual(Decimal(closed["forecast_deviation_gp"]), Decimal("50.00"))
        self.assertEqual(Decimal(closed["forecast_deviation_pct"]), Decimal("25"))



    def test_closed_cycle_edit_recalculates_decimal_metrics_and_keeps_reserved_slots(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-closed-cycle",
            account_id="main",
            opportunity_id="flipper:edit-closed",
            scanner="flipper",
            item_id=42,
            item_name="Editable cycle",
            quantity=5,
            predicted_cost_gp="1000",
            predicted_profit_gp="200",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-closed-cycle",
            quantity=5,
            total_cost_gp="1000",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="edit-closed-cycle",
            actual_received_net_gp="1250",
            actual_cost_gp="1000",
            status="FULL",
            closed_at="2026-11-18T12:00:00+00:00",
        )
        with self.assertRaisesRegex(
            journal_module.CycleConflictError,
            "adjust_closed_helm_cycle_cost",
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="edit-closed-cycle",
                changes={"actual_cost_gp": "1100.25"},
            )
        corrected = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="edit-closed-cycle",
            changes={
                "filled_quantity": 4,
                "sold_quantity": 4,
                "sell_quantity": 4,
                "actual_received_net_gp": "1350.75",
                "sell_price_gp": "340.5",
                "closed_at": "2026-11-18T13:00:00Z",
                "status": "CLOSED_FULL",
            },
        )
        self.assertEqual(corrected["status"], "CLOSED_FULL")
        self.assertEqual(Decimal(corrected["actual_cost_gp"]), Decimal("1000"))
        self.assertEqual(corrected["actual_received_net_gp"], "1350.75")
        self.assertEqual(corrected["filled_quantity"], 4)
        self.assertEqual(corrected["sold_quantity"], 4)
        self.assertEqual(corrected["sell_quantity"], 4)
        self.assertEqual(corrected["sell_price_gp"], "340.5")
        self.assertEqual(corrected["closed_at"], "2026-11-18T13:00:00Z")
        expected_profit = Decimal("1350.75") - Decimal("1000.00")
        self.assertEqual(Decimal(corrected["realized_profit_gp"]), expected_profit)
        self.assertEqual(
            Decimal(corrected["realized_roi_pct"]),
            expected_profit / Decimal("1000.00") * Decimal("100"),
        )
        self.assertEqual(Decimal(corrected["slot_hours"]), Decimal("6"))
        self.assertEqual(
            Decimal(corrected["realized_gp_per_hour"]),
            expected_profit / Decimal("6"),
        )
        self.assertEqual(Decimal(corrected["forecast_deviation_gp"]), Decimal("150.75"))
        self.assertEqual(Decimal(corrected["forecast_deviation_pct"]), Decimal("75.375"))
        with sqlite3.connect(self.database) as connection:
            reserved_slots = connection.execute(
                "SELECT reserved_slots FROM helm_cycles WHERE cycle_id=?",
                ("edit-closed-cycle",),
            ).fetchone()[0]
        self.assertEqual(reserved_slots, 2)

    def test_closed_cycle_edit_rejects_zero_sale_and_rolls_back_legacy_financial_state(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-legacy-zero-sale",
            account_id="main",
            opportunity_id="flipper:edit-legacy-zero-sale",
            scanner="flipper",
            item_id=48,
            item_name="Legacy zero-sale item",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00Z",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-legacy-zero-sale",
            quantity=2,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="edit-legacy-zero-sale",
            actual_received_net_gp="150",
            actual_cost_gp="100",
            status="FULL",
            sold_quantity=2,
            closed_at="2026-11-18T11:00:00Z",
        )
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET filled_quantity=0,sell_quantity=NULL,"
                "sold_quantity=0,actual_cost_gp=NULL,cogs_gp=NULL,"
                "realized_profit_gp='150' WHERE cycle_id=?",
                ("edit-legacy-zero-sale",),
            )

        with self.assertRaisesRegex(
            ValueError, "positive, recorded BUY and SELL quantities"
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="edit-legacy-zero-sale",
                changes={"sold_quantity": 0},
            )

        legacy_after_rejection = get_helm_cycle(
            "edit-legacy-zero-sale", db_path=self.database
        )
        self.assertEqual(legacy_after_rejection["status"], "CLOSED_FULL")
        self.assertEqual(legacy_after_rejection["filled_quantity"], 0)
        self.assertIsNone(legacy_after_rejection["sell_quantity"])
        self.assertEqual(legacy_after_rejection["sold_quantity"], 0)
        self.assertIsNone(legacy_after_rejection["actual_cost_gp"])
        self.assertIsNone(legacy_after_rejection["cogs_gp"])
        self.assertEqual(
            Decimal(legacy_after_rejection["realized_profit_gp"]), Decimal("150")
        )

    def test_closed_cycle_edit_rejects_positive_proceeds_without_sales_for_partial(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-partial-zero-sale",
            account_id="main",
            opportunity_id="flipper:edit-partial-zero-sale",
            scanner="flipper",
            item_id=49,
            item_name="Partial zero-sale item",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00Z",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-partial-zero-sale",
            quantity=1,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="edit-partial-zero-sale",
            actual_received_net_gp="0",
            actual_cost_gp="100",
            status="PARTIAL",
            sold_quantity=0,
            closed_at="2026-11-18T11:00:00Z",
        )

        with self.assertRaisesRegex(
            ValueError, "sold_quantity must be positive when proceeds were received"
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="edit-partial-zero-sale",
                changes={"actual_received_net_gp": "25"},
            )

        unchanged = get_helm_cycle("edit-partial-zero-sale", db_path=self.database)
        self.assertEqual(unchanged["status"], "CLOSED_PARTIAL")
        self.assertEqual(unchanged["sold_quantity"], 0)
        self.assertEqual(unchanged["actual_received_net_gp"], "0")
        self.assertEqual(unchanged["actual_cost_gp"], "100")
        self.assertEqual(unchanged["cogs_gp"], "0")

    def test_closed_cycle_edit_rejects_forecast_only_cost(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-forecast-only-cycle",
            account_id="main",
            opportunity_id="flipper:edit-forecast-only",
            scanner="flipper",
            item_id=47,
            item_name="Forecast-only closed item",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-forecast-only-cycle",
            quantity=1,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="edit-forecast-only-cycle",
            actual_received_net_gp="120",
            actual_cost_gp="100",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL,cogs_gp=NULL "
                "WHERE cycle_id=?",
                ("edit-forecast-only-cycle",),
            )

        with self.assertRaisesRegex(ValueError, "actual_cost_gp is required for a realized closed cycle"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="edit-forecast-only-cycle",
                changes={"actual_received_net_gp": "125"},
            )

        unchanged = get_helm_cycle("edit-forecast-only-cycle", db_path=self.database)
        self.assertEqual(unchanged["status"], "CLOSED_FULL")
        self.assertIsNone(unchanged["actual_cost_gp"])
        self.assertIsNone(unchanged["cogs_gp"])
        self.assertEqual(Decimal(unchanged["realized_profit_gp"]), Decimal("20"))

    def test_closed_cycle_edit_rejects_active_cycles_and_invalid_values(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-active-cycle",
            account_id="main",
            opportunity_id="flipper:edit-active",
            scanner="flipper",
            item_id=42,
            item_name="Active cycle",
            quantity=5,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )
        with self.assertRaisesRegex(ValueError, "Only a closed cycle"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="edit-active-cycle",
                changes={"actual_cost_gp": "80"},
            )

        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-invalid-cycle",
            account_id="main",
            opportunity_id="flipper:edit-invalid",
            scanner="flipper",
            item_id=43,
            item_name="Closed cycle",
            quantity=5,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-invalid-cycle",
            quantity=5,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="edit-invalid-cycle",
            actual_received_net_gp="120",
            actual_cost_gp="100",
            status="FULL",
            closed_at="2026-11-18T12:00:00+00:00",
        )
        invalid_changes = (
            {"actual_cost_gp": "-1"},
            {"actual_received_net_gp": "NaN"},
            {"actual_cost_gp": 100.5},
            {"filled_quantity": True},
            {"filled_quantity": 6},
            {"closed_at": "2026-11-18T09:00:00+00:00"},
            {"status": "ACTIVE"},
        )
        for changes in invalid_changes:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                edit_closed_helm_cycle(
                    db_path=self.database,
                    cycle_id="edit-invalid-cycle",
                    changes=changes,
                )
        unchanged = get_helm_cycle("edit-invalid-cycle", db_path=self.database)
        self.assertEqual(unchanged["actual_cost_gp"], "100")
        self.assertEqual(unchanged["realized_profit_gp"], "20")

    def test_closed_crafting_cost_edit_is_rejected_without_mutating_buy_tranches(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="edit-crafting-cost",
            account_id="main",
            opportunity_id="crafting:edit-cost",
            scanner="crafting",
            item_id=None,
            item_name="Crafting output",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="30",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00+00:00",
            ingredients=[
                {
                    "item_id": 100,
                    "item_name": "Oak plank",
                    "required_qty": 2,
                    "qty_per_craft": "2",
                    "est_unit_buy_price_gp": "50",
                }
            ],
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-crafting-cost",
            quantity=1,
            total_cost_gp="40",
            ingredient_item_id=100,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="edit-crafting-cost",
            quantity=1,
            total_cost_gp="60",
            ingredient_item_id=100,
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="edit-crafting-cost",
            sell_price_gp="150",
            quantity=1,
        )
        original = close_helm_cycle(
            db_path=self.database,
            cycle_id="edit-crafting-cost",
            actual_received_net_gp="150",
            actual_cost_gp="100",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )
        with sqlite3.connect(self.database) as connection:
            original_tranches = connection.execute(
                "SELECT total_cost_gp FROM helm_buy_tranches WHERE cycle_id=? ORDER BY tranche_id",
                ("edit-crafting-cost",),
            ).fetchall()

        with self.assertRaisesRegex(
            journal_module.CycleConflictError,
            "adjust_closed_helm_cycle_cost",
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="edit-crafting-cost",
                changes={"actual_cost_gp": "120"},
            )

        unchanged = get_helm_cycle("edit-crafting-cost", db_path=self.database)
        self.assertEqual(unchanged["actual_cost_gp"], original["actual_cost_gp"])
        self.assertEqual(unchanged["cogs_gp"], original["cogs_gp"])
        self.assertEqual(unchanged["realized_profit_gp"], original["realized_profit_gp"])
        with sqlite3.connect(self.database) as connection:
            current_tranches = connection.execute(
                "SELECT total_cost_gp FROM helm_buy_tranches WHERE cycle_id=? ORDER BY tranche_id",
                ("edit-crafting-cost",),
            ).fetchall()
        self.assertEqual(current_tranches, original_tranches)
        self.assertEqual(
            [Decimal(value[0]) for value in current_tranches],
            [Decimal("40"), Decimal("60")],
        )

    def test_closed_crafting_cost_edit_rejects_before_rebuilding_metrics(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="rollback-crafting-cost",
            account_id="main",
            opportunity_id="crafting:rollback-cost",
            scanner="crafting",
            item_id=None,
            item_name="Rollback Crafting output",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00+00:00",
            ingredients=[
                {
                    "item_id": 101,
                    "item_name": "Oak plank",
                    "required_qty": 2,
                    "qty_per_craft": "2",
                    "est_unit_buy_price_gp": "50",
                }
            ],
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="rollback-crafting-cost",
            quantity=1,
            total_cost_gp="40",
            ingredient_item_id=101,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="rollback-crafting-cost",
            quantity=1,
            total_cost_gp="60",
            ingredient_item_id=101,
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="rollback-crafting-cost",
            sell_price_gp="150",
            quantity=1,
        )
        original = close_helm_cycle(
            db_path=self.database,
            cycle_id="rollback-crafting-cost",
            actual_received_net_gp="150",
            actual_cost_gp="100",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )

        with (
            patch.object(journal_module, "_closed_edit_metrics") as metrics_mock,
            self.assertRaisesRegex(
                journal_module.CycleConflictError,
                "adjust_closed_helm_cycle_cost",
            ),
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="rollback-crafting-cost",
                changes={"actual_cost_gp": "120"},
            )
        metrics_mock.assert_not_called()

        unchanged = get_helm_cycle("rollback-crafting-cost", db_path=self.database)
        self.assertEqual(unchanged["actual_cost_gp"], original["actual_cost_gp"])
        self.assertEqual(unchanged["cogs_gp"], original["cogs_gp"])
        self.assertEqual(unchanged["realized_profit_gp"], original["realized_profit_gp"])
        with sqlite3.connect(self.database) as connection:
            tranche_values = connection.execute(
                "SELECT total_cost_gp FROM helm_buy_tranches "
                "WHERE cycle_id=? ORDER BY tranche_id",
                ("rollback-crafting-cost",),
            ).fetchall()
        self.assertEqual(
            [Decimal(value[0]) for value in tranche_values],
            [Decimal("40"), Decimal("60")],
        )

    def test_closed_edit_request_decimal_and_timestamp_validation_edges(self) -> None:
        self.assertIsNone(journal_module._validate_closed_edit_request({"status": "SKIPPED"}))
        for invalid_changes in ({}, [], {"unexpected_field": "value"}):
            with self.subTest(changes=invalid_changes), self.assertRaises(ValueError):
                journal_module._validate_closed_edit_request(invalid_changes)

        self.assertEqual(
            journal_module._closed_edit_decimal("0", "actual_cost_gp"),
            Decimal("0"),
        )
        with self.assertRaisesRegex(ValueError, "exact decimal"):
            journal_module._closed_edit_decimal(1.25, "actual_cost_gp")
        with self.assertRaisesRegex(ValueError, "must be numeric"):
            journal_module._closed_edit_decimal("not-a-number", "actual_cost_gp")
        with self.assertRaisesRegex(ValueError, "must be numeric"):
            journal_module._decimal(True, field="actual_cost_gp")
        with self.assertRaisesRegex(ValueError, "Timestamp must be ISO-8601"):
            journal_module.utc_timestamp("not-a-date")

        row = {
            "started_at": "2026-11-18T10:00:00+00:00",
            "closed_at": None,
        }
        self.assertEqual(
            journal_module._closed_edit_timestamp(row, {}),
            "2026-11-18T10:00:00Z",
        )
        self.assertEqual(
            journal_module._closed_edit_timestamp(
                row,
                {"closed_at": "2026-11-18T12:00:00+00:00"},
            ),
            "2026-11-18T12:00:00Z",
        )
        for invalid_timestamp in (None, 123, "2026-11-18 12:00:00"):
            with self.subTest(timestamp=invalid_timestamp), self.assertRaises(ValueError):
                journal_module._closed_edit_timestamp(
                    row,
                    {"closed_at": invalid_timestamp},
                )
        with self.assertRaisesRegex(ValueError, "valid ISO-8601"):
            journal_module._closed_edit_timestamp(
                row,
                {"closed_at": "2026-02-30T12:00:00Z"},
            )
        with self.assertRaisesRegex(ValueError, "valid ISO-8601"):
            journal_module._closed_edit_timestamp(
                {"started_at": "invalid-start", "closed_at": None},
                {"closed_at": "2026-11-18T12:00:00Z"},
            )
        with self.assertRaisesRegex(ValueError, "timezone offset"):
            journal_module._closed_edit_timestamp(
                row,
                {"closed_at": "2026-11-18T12:00:00"},
            )
        self.assertEqual(
            journal_module._closed_edit_timestamp(
                {"started_at": "2026-11-18T10:00:00", "closed_at": None},
                {"closed_at": "2026-11-18T11:00:00Z"},
            ),
            "2026-11-18T11:00:00Z",
        )

    def test_closed_edit_quantity_and_status_validation_edges(self) -> None:
        base = {
            "quantity": 5,
            "filled_quantity": 2,
            "sell_units_per_cycle": 1,
            "sell_quantity": None,
            "sold_quantity": 0,
            "status": "CLOSED_PARTIAL",
            "phase": "BUY",
            "ingredients_json": None,
            "actual_received_net_gp": "0",
        }
        default_state = journal_module._closed_edit_quantities(base, {})
        self.assertEqual(default_state["filled_quantity"], 2)
        self.assertEqual(default_state["sell_target"], 2)
        self.assertEqual(default_state["sold_quantity"], 0)
        self.assertEqual(default_state["status"], "CLOSED_PARTIAL")
        self.assertEqual(
            journal_module._closed_edit_quantities(base, {"status": "SKIPPED"})["status"],
            "SKIPPED",
        )

        invalid_changes = (
            {"filled_quantity": -1},
            {"filled_quantity": 2.5},
            {"sell_quantity": -1},
            {"sell_quantity": 2.5},
            {"sell_quantity": 3},
            {"sold_quantity": True},
            {"sold_quantity": -1},
            {"sold_quantity": 3},
            {"status": "ACTIVE"},
        )
        for changes in invalid_changes:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                journal_module._closed_edit_quantities(base, changes)

        with self.assertRaisesRegex(ValueError, "match the SELL target"):
            journal_module._closed_edit_quantities(
                base,
                {"status": "CLOSED_FULL", "sold_quantity": 1},
            )
        sell_phase = {
            **base,
            "phase": "SELL",
            "sell_quantity": 1,
            "sold_quantity": 1,
        }
        with self.assertRaisesRegex(ValueError, "Use CLOSED_PARTIAL"):
            journal_module._closed_edit_quantities(
                sell_phase,
                {"status": "CLOSED_FULL"},
            )
        crafting_sell = {
            **base,
            "quantity": 4,
            "filled_quantity": 2,
            "sell_quantity": 2,
            "sold_quantity": 2,
            "phase": "SELL",
            "ingredients_json": "[]",
        }
        with self.assertRaisesRegex(ValueError, "Use CLOSED_PARTIAL"):
            journal_module._closed_edit_quantities(
                crafting_sell,
                {"status": "CLOSED_FULL"},
            )
        with self.assertRaisesRegex(ValueError, "sold_quantity must be positive"):
            journal_module._closed_edit_quantities(
                base,
                {
                    "status": "CLOSED_PARTIAL",
                    "sold_quantity": 0,
                    "actual_received_net_gp": "1",
                },
            )
        self.assertEqual(
            journal_module._closed_edit_quantities(
                base,
                {"status": "CLOSED_PARTIAL", "actual_received_net_gp": "0"},
            )["sold_quantity"],
            0,
        )

    def test_closed_edit_crafting_cost_state_reads_source_tranches_without_mutation(self) -> None:
        with sqlite3.connect(self.database) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute(
                """CREATE TABLE helm_buy_tranches (
                    tranche_id INTEGER PRIMARY KEY,
                    cycle_id TEXT NOT NULL,
                    ingredient_item_id INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    total_cost_gp TEXT NOT NULL,
                    bought_at TEXT
                )"""
            )
            connection.executemany(
                """INSERT INTO helm_buy_tranches
                   (cycle_id,ingredient_item_id,quantity,total_cost_gp)
                   VALUES (?,?,?,?)""",
                (
                    ("scale-cycle", 100, 1, "40"),
                    ("scale-cycle", 100, 1, "60"),
                    ("zero-cycle", 101, 1, "0"),
                ),
            )
            original = connection.execute(
                "SELECT * FROM helm_buy_tranches ORDER BY tranche_id"
            ).fetchall()
            crafting_row = {"ingredients_json": "[]"}
            source_cost = journal_module._closed_edit_cost_state(
                connection,
                crafting_row,
                "scale-cycle",
            )
            self.assertEqual(source_cost["actual_cost"], Decimal("100"))
            self.assertEqual(source_cost["stored_actual_cost"], "100")
            zero_cost = journal_module._closed_edit_cost_state(
                connection,
                crafting_row,
                "zero-cycle",
            )
            self.assertEqual(zero_cost["actual_cost"], Decimal("0"))
            self.assertEqual(zero_cost["stored_actual_cost"], "0")
            no_tranches = journal_module._closed_edit_cost_state(
                connection,
                crafting_row,
                "empty-cycle",
            )
            self.assertIsNone(no_tranches["actual_cost"])
            self.assertIsNone(no_tranches["stored_actual_cost"])

            flipper_state = journal_module._closed_edit_cost_state(
                connection,
                {
                    "ingredients_json": None,
                    "actual_cost_gp": None,
                    "predicted_cost_gp": "75",
                },
                "flipper-forecast-only",
            )
            self.assertIsNone(flipper_state["actual_cost"])
            self.assertIsNone(flipper_state["stored_actual_cost"])
            current = connection.execute(
                "SELECT * FROM helm_buy_tranches ORDER BY tranche_id"
            ).fetchall()
            self.assertEqual([tuple(row) for row in current], [tuple(row) for row in original])

    def test_closed_edit_money_metrics_and_component_cogs_edges(self) -> None:
        empty_money = {
            "actual_received_net_gp": None,
            "sell_price_gp": None,
        }
        skipped_money = journal_module._closed_edit_money_state(
            empty_money,
            {},
            status="SKIPPED",
        )
        self.assertIsNone(skipped_money["actual_received"])
        self.assertIsNone(skipped_money["sell_price"])
        with self.assertRaisesRegex(ValueError, "actual_received_net_gp is required"):
            journal_module._closed_edit_money_state(
                empty_money,
                {},
                status="CLOSED_FULL",
            )

        no_components = {"ingredients_json": None}
        self.assertEqual(
            journal_module._component_cogs_consumed(no_components, {}),
            Decimal("0"),
        )
        invalid_output = {
            "ingredients_json": '[{"item_id": 1, "required_qty": 1}]',
            "quantity": 0,
            "filled_quantity": 0,
        }
        with self.assertRaisesRegex(ValueError, "invalid planned or produced"):
            journal_module._component_cogs_consumed(invalid_output, {})
        unfilled = {
            "ingredients_json": '[{"item_id": 1, "required_qty": 1}]',
            "quantity": 1,
            "filled_quantity": 0,
        }
        self.assertEqual(
            journal_module._component_cogs_consumed(unfilled, {}),
            Decimal("0"),
        )
        zero_requirement = {
            "ingredients_json": '[{"item_id": 1, "required_qty": 0}]',
            "quantity": 1,
            "filled_quantity": 1,
        }
        self.assertEqual(
            journal_module._component_cogs_consumed(zero_requirement, {}),
            Decimal("0"),
        )
        missing_buy = {
            "ingredients_json": '[{"item_id": 1, "required_qty": 1}]',
            "quantity": 1,
            "filled_quantity": 1,
        }
        with self.assertRaisesRegex(ValueError, "do not cover produced"):
            journal_module._component_cogs_consumed(missing_buy, {})

        component_row = {
            "ingredients_json": '[{"item_id": 1, "required_qty": 1}]',
            "phase": "BUY",
            "quantity": 1,
            "filled_quantity": 0,
        }
        with self.assertRaisesRegex(ValueError, "Component BUY progress is required"):
            journal_module._allocate_helm_close_cost(
                component_row,
                Decimal("10"),
                sold_quantity=0,
                max_output_quantity=0,
            )
        self.assertEqual(
            journal_module._allocate_helm_close_cost(
                component_row,
                Decimal("10"),
                sold_quantity=0,
                max_output_quantity=0,
                component_progress={},
            ),
            Decimal("0"),
        )
        with self.assertRaisesRegex(ValueError, "zero available Crafting output"):
            journal_module._allocate_helm_close_cost(
                component_row,
                Decimal("10"),
                sold_quantity=1,
                max_output_quantity=0,
                component_progress={},
            )
        with self.assertRaisesRegex(ValueError, "actual BUY output quantity"):
            journal_module._allocate_helm_close_cost(
                component_row,
                Decimal("10"),
                sold_quantity=2,
                max_output_quantity=1,
                component_progress={},
            )

        metric_row = {
            "ingredients_json": None,
            "phase": "BUY",
            "quantity": 1,
            "reserved_slots": 1,
            "started_at": "2026-11-18T10:00:00Z",
            "predicted_profit_gp": "0",
        }
        skipped_metrics = journal_module._closed_edit_metrics(
            metric_row,
            {**metric_row, "filled_quantity": 0, "sell_quantity": None},
            status="SKIPPED",
            actual_cost=Decimal("0"),
            actual_received=None,
            sold_quantity=0,
            max_output_quantity=0,
            component_progress=None,
            closed_at="2026-11-18T10:00:00Z",
        )
        self.assertTrue(all(value is None for value in skipped_metrics.values()))
        with self.assertRaisesRegex(ValueError, "actual_received_net_gp is required"):
            journal_module._closed_edit_metrics(
                metric_row,
                {**metric_row, "filled_quantity": 1, "sell_quantity": None},
                status="CLOSED_FULL",
                actual_cost=Decimal("0"),
                actual_received=None,
                sold_quantity=1,
                max_output_quantity=1,
                component_progress=None,
                closed_at="2026-11-18T10:00:00Z",
            )
        zero_metrics = journal_module._closed_edit_metrics(
            metric_row,
            {**metric_row, "filled_quantity": 1, "sell_quantity": None},
            status="CLOSED_FULL",
            actual_cost=Decimal("0"),
            actual_received=Decimal("0"),
            sold_quantity=1,
            max_output_quantity=1,
            component_progress=None,
            closed_at="2026-11-18T10:00:00Z",
        )
        self.assertEqual(zero_metrics["cogs"], Decimal("0"))
        self.assertEqual(zero_metrics["realized_profit"], Decimal("0"))
        self.assertIsNone(zero_metrics["roi"])
        self.assertEqual(zero_metrics["slot_hours"], Decimal("0"))
        self.assertIsNone(zero_metrics["gp_per_hour"])
        self.assertEqual(zero_metrics["deviation"], Decimal("0"))
        self.assertIsNone(zero_metrics["deviation_pct"])

        connection = sqlite3.connect(":memory:")
        try:
            with self.assertRaisesRegex(ValueError, "ingredient metadata is unavailable"):
                journal_module._add_helm_cycle_component_buy(
                    connection,
                    {"ingredients_json": None},
                    cycle_id="missing-ingredients",
                    quantity=1,
                    total_cost=Decimal("1"),
                    ingredient_item_id=None,
                    occurred_at=None,
                    recorded_at="2026-11-18T10:00:00Z",
                )
            journal_module._validate_helm_cycle_sell_transition(
                connection,
                {
                    "scanner": "crafting",
                    "sell_units_per_cycle": 1,
                    "phase": "BUY",
                    "ingredients_json": None,
                },
                cycle_id="legacy-crafting",
                allow_partial=False,
            )
        finally:
            connection.close()

    def test_closed_edit_skipped_unknown_status_and_compare_and_swap_guards(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="missing-cycle",
                changes={"status": "SKIPPED"},
            )

        create_helm_cycle(
            db_path=self.database,
            cycle_id="skip-edit-cycle",
            account_id="main",
            opportunity_id="flipper:skip-edit",
            scanner="flipper",
            item_id=50,
            item_name="Skipped edit",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="skip-edit-cycle",
            quantity=1,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="skip-edit-cycle",
            actual_received_net_gp="120",
            actual_cost_gp="100",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )
        skipped = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="skip-edit-cycle",
            changes={
                "actual_received_net_gp": None,
                "sell_price_gp": None,
                "status": "SKIPPED",
            },
        )
        self.assertEqual(skipped["status"], "SKIPPED")
        self.assertEqual(skipped["skip_reason"], "operator status correction")
        self.assertEqual(Decimal(skipped["actual_cost_gp"]), Decimal("100"))
        self.assertEqual(
            skipped["predicted_cost_gp"],
            "100",
            "clearing actual_cost_gp must preserve the forecast cost reference",
        )
        self.assertIsNone(skipped["actual_received_net_gp"])
        for field in (
            "cogs_gp",
            "realized_profit_gp",
            "realized_roi_pct",
            "slot_hours",
            "realized_gp_per_hour",
            "forecast_deviation_gp",
            "forecast_deviation_pct",
        ):
            self.assertIsNone(skipped[field])
        repeated_skip = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="skip-edit-cycle",
            changes={"status": "SKIPPED"},
        )
        self.assertEqual(repeated_skip["skip_reason"], "operator status correction")
        with self.assertRaisesRegex(ValueError, "actual_received_net_gp is required"):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="skip-edit-cycle",
                changes={"status": "CLOSED_PARTIAL"},
            )

        create_helm_cycle(
            db_path=self.database,
            cycle_id="unsupported-edit-cycle",
            account_id="main",
            opportunity_id="flipper:unsupported-edit",
            scanner="flipper",
            item_id=51,
            item_name="Unsupported edit",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="unsupported-edit-cycle",
            quantity=1,
            total_cost_gp="10",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="unsupported-edit-cycle",
            actual_received_net_gp="12",
            actual_cost_gp="10",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )
        fake_row_connection = SimpleNamespace(
            execute=lambda *_args: SimpleNamespace(
                fetchone=lambda: {"status": "UNSUPPORTED"}
            )
        )

        @contextmanager
        def unsupported_status_connection(_db_path: Path):
            yield fake_row_connection

        with (
            patch.object(journal_module, "init_helm_ledger"),
            patch.object(journal_module, "_connection", unsupported_status_connection),
            self.assertRaisesRegex(ValueError, "unsupported closed status"),
        ):
            edit_closed_helm_cycle(
                db_path=self.database,
                cycle_id="unsupported-edit-cycle",
                changes={"actual_cost_gp": "10"},
            )

        create_helm_cycle(
            db_path=self.database,
            cycle_id="cas-edit-cycle",
            account_id="main",
            opportunity_id="flipper:cas-edit",
            scanner="flipper",
            item_id=52,
            item_name="CAS edit",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="cas-edit-cycle",
            quantity=1,
            total_cost_gp="10",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="cas-edit-cycle",
            actual_received_net_gp="12",
            actual_cost_gp="10",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )
        with sqlite3.connect(self.database) as connection:
            connection.row_factory = sqlite3.Row
            snapshot = connection.execute(
                "SELECT * FROM helm_cycles WHERE cycle_id=?",
                ("cas-edit-cycle",),
            ).fetchone()
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp='11' WHERE cycle_id=?",
                ("cas-edit-cycle",),
            )
            empty_metrics = {
                "cogs": None,
                "realized_profit": None,
                "roi": None,
                "slot_hours": None,
                "gp_per_hour": None,
                "deviation": None,
                "deviation_pct": None,
            }
            with self.assertRaisesRegex(ValueError, "changed during correction"):
                journal_module._persist_closed_helm_cycle_edit(
                    connection,
                    snapshot,
                    cycle_id="cas-edit-cycle",
                    closed_at=str(snapshot["closed_at"]),
                    status="CLOSED_FULL",
                    filled_quantity=int(snapshot["filled_quantity"] or 0),
                    stored_actual_cost=snapshot["actual_cost_gp"],
                    actual_received=Decimal(str(snapshot["actual_received_net_gp"])),
                    sold_quantity=int(snapshot["sold_quantity"] or 0),
                    sell_quantity=snapshot["sell_quantity"],
                    sell_price=(
                        Decimal(str(snapshot["sell_price_gp"]))
                        if snapshot["sell_price_gp"] is not None
                        else None
                    ),
                    metrics=empty_metrics,
                )

    def test_partial_sell_and_helm_transition_validation_edges(self) -> None:
        with self.assertRaisesRegex(ValueError, "only for ACTIVE cycles"):
            journal_module._partial_sell_quantities(
                {
                    "status": "CLOSED_FULL",
                    "phase": "SELL",
                    "sell_quantity": 1,
                    "sold_quantity": 0,
                },
                "closed-cycle",
            )
        with self.assertRaisesRegex(ValueError, "only during the SELL phase"):
            journal_module._partial_sell_quantities(
                {
                    "status": "ACTIVE",
                    "phase": "BUY",
                    "sell_quantity": 1,
                    "sold_quantity": 0,
                },
                "buy-phase-cycle",
            )
        with self.assertRaisesRegex(ValueError, "SELL quantity must be set"):
            journal_module._partial_sell_quantities(
                {
                    "status": "ACTIVE",
                    "phase": "SELL",
                    "sell_quantity": None,
                    "sold_quantity": 0,
                },
                "unset-target-cycle",
            )

        connection = sqlite3.connect(":memory:")
        try:
            with self.assertRaisesRegex(ValueError, "No remaining SELL quantity"):
                journal_module._record_partial_sell_tranche(
                    connection,
                    {"actual_received_net_gp": None},
                    cycle_id="sold-out-cycle",
                    quantity=1,
                    total_revenue=Decimal("1"),
                    target_quantity=1,
                    sold_quantity=1,
                )
            with self.assertRaisesRegex(ValueError, "actual BUY output quantity"):
                journal_module._auto_close_partial_sell(
                    connection,
                    {
                        "actual_cost_gp": "10",
                        "filled_quantity": 1,
                        "sell_units_per_cycle": 1,
                        "quantity": 1,
                        "ingredients_json": None,
                    },
                    new_sold_quantity=1,
                    target_quantity=2,
                    actual_received=Decimal("12"),
                    timestamp="2026-11-18T11:00:00Z",
                )
        finally:
            connection.close()

        with self.assertRaisesRegex(ValueError, "positive integer"):
            journal_module.add_helm_cycle_partial_sell(
                db_path=self.database,
                cycle_id="missing-partial-sell",
                quantity=0,
                total_revenue_gp="1",
            )
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            journal_module.add_helm_cycle_partial_sell(
                db_path=self.database,
                cycle_id="missing-partial-sell",
                quantity=1,
                total_revenue_gp="1",
            )
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="missing-sell-cycle",
                sell_price_gp="1",
            )

    def test_helm_journal_connection_keeps_wal_and_30_second_busy_timeout(self) -> None:
        connection = journal_module._connect(self.database)
        try:
            self.assertEqual(
                str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower(),
                "wal",
            )
            self.assertEqual(
                connection.execute("PRAGMA busy_timeout").fetchone()[0],
                30000,
            )
        finally:
            connection.close()

    def test_manual_full_close_tracks_actual_sold_quantity(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="manual-full-close",
            account_id="main",
            opportunity_id="flipper:manual-full-close",
            scanner="flipper",
            item_id=42,
            item_name="Manual full close item",
            quantity=3,
            predicted_cost_gp="300",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="manual-full-close",
            quantity=3,
            total_cost_gp="300",
        )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="manual-full-close",
            sell_price_gp="120",
            quantity=3,
        )
        partial = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="manual-full-close",
            quantity=1,
            total_revenue_gp="100",
        )
        self.assertEqual(partial["sold_quantity"], 1)
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="manual-full-close",
            actual_received_net_gp="350",
            status="FULL",
        )
        self.assertEqual(closed["sold_quantity"], 3)
        payload = helm_dashboard_module._cycle_payload(closed)
        self.assertEqual(
            Decimal(payload["sell_unit_price_gp"]),
            Decimal("350") / Decimal("3"),
        )

        create_helm_cycle(
            db_path=self.database,
            cycle_id="manual-buy-close",
            account_id="main",
            opportunity_id="flipper:manual-buy-close",
            scanner="flipper",
            item_id=43,
            item_name="Manual BUY close item",
            quantity=5,
            predicted_cost_gp="500",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="manual-buy-close",
            quantity=2,
            total_cost_gp="200",
        )
        buy_closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="manual-buy-close",
            actual_received_net_gp="250",
            status="FULL",
        )
        self.assertIsNone(buy_closed["sell_quantity"])
        self.assertEqual(buy_closed["filled_quantity"], 2)
        self.assertEqual(buy_closed["sold_quantity"], 2)

    def test_manual_close_rejects_missing_actual_buy_cost(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="manual-close-missing-actual-cost",
            account_id="main",
            opportunity_id="flipper:manual-close-missing-actual-cost",
            scanner="flipper",
            item_id=44,
            item_name="Missing actual cost item",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="manual-close-missing-actual-cost",
            quantity=2,
            total_cost_gp="100",
        )
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL WHERE cycle_id=?",
                ("manual-close-missing-actual-cost",),
            )

        with self.assertRaisesRegex(ValueError, "actual BUY cost is missing"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="manual-close-missing-actual-cost",
                actual_received_net_gp="150",
                status="FULL",
            )

        unchanged = get_helm_cycle(
            "manual-close-missing-actual-cost", db_path=self.database
        )
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertIsNone(unchanged["actual_cost_gp"])
        self.assertIsNone(unchanged["actual_received_net_gp"])
        self.assertIsNone(unchanged["closed_at"])
        self.assertEqual(unchanged["predicted_cost_gp"], "100")

    def test_manual_close_rejects_compare_and_swap_conflicts(self) -> None:
        for changed_field in ("filled_quantity", "sold_quantity"):
            with self.subTest(changed_field=changed_field):
                cycle_id = f"cas-close-{changed_field}"
                create_helm_cycle(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    account_id="main",
                    opportunity_id=f"flipper:{cycle_id}",
                    scanner="flipper",
                    item_id=42,
                    item_name="CAS close item",
                    quantity=3,
                    predicted_cost_gp="300",
                    predicted_profit_gp="30",
                    sell_tax_percentage="5",
                )
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    quantity=3,
                    total_cost_gp="300",
                )

                original_close = journal_module._close_helm_cycle_in_transaction

                def mutate_before_close(
                    conn: sqlite3.Connection,
                    row: sqlite3.Row,
                    *,
                    field: str = changed_field,
                    target_cycle_id: str = cycle_id,
                    original_close: Any = original_close,
                    **close_arguments: Any,
                ) -> None:
                    changed_value = 2 if field == "filled_quantity" else 1
                    conn.execute(
                        f"UPDATE helm_cycles SET {field}=? WHERE cycle_id=?",
                        (changed_value, target_cycle_id),
                    )
                    original_close(conn, row, **close_arguments)

                with (
                    patch(
                        "idleclans_market_flipper.journal._close_helm_cycle_in_transaction",
                        side_effect=mutate_before_close,
                    ),
                    self.assertRaisesRegex(ValueError, "Cycle is no longer ACTIVE"),
                ):
                    close_helm_cycle(
                        db_path=self.database,
                        cycle_id=cycle_id,
                        actual_received_net_gp="350",
                        status="FULL",
                    )
                self.assertEqual(get_helm_cycle(cycle_id, db_path=self.database)["status"], "ACTIVE")

    def test_full_close_rejects_proceeds_without_recorded_buy_or_sell(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="full-zero-buy-and-sell",
            account_id="main",
            opportunity_id="flipper:full-zero-buy-and-sell",
            scanner="flipper",
            item_id=80,
            item_name="Full close without fills",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )

        with self.assertRaisesRegex(
            ValueError, "sold_quantity must be positive when proceeds were received"
        ):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="full-zero-buy-and-sell",
                actual_received_net_gp="150",
                status="FULL",
            )

        with self.assertRaisesRegex(
            ValueError, "FULL close requires positive, recorded BUY and SELL quantities"
        ):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="full-zero-buy-and-sell",
                actual_received_net_gp="0",
                status="FULL",
            )

        unchanged = get_helm_cycle(
            "full-zero-buy-and-sell", db_path=self.database
        )
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertEqual(unchanged["filled_quantity"], 0)
        self.assertEqual(unchanged["sold_quantity"], 0)
        self.assertIsNone(unchanged["actual_received_net_gp"])
        self.assertIsNone(unchanged["actual_cost_gp"])
        self.assertIsNone(unchanged["closed_at"])

    def test_full_close_rejects_zero_sell_quantity_after_recorded_buy(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="full-buy-without-sell",
            account_id="main",
            opportunity_id="flipper:full-buy-without-sell",
            scanner="flipper",
            item_id=81,
            item_name="Full close without sale",
            quantity=2,
            predicted_cost_gp="200",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="full-buy-without-sell",
            quantity=2,
            total_cost_gp="200",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET sell_quantity=0 WHERE cycle_id=?",
                ("full-buy-without-sell",),
            )

        with self.assertRaisesRegex(
            ValueError, "sold_quantity must be positive when proceeds were received"
        ):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="full-buy-without-sell",
                actual_received_net_gp="150",
                status="FULL",
            )

        with self.assertRaisesRegex(
            ValueError, "FULL close requires positive, recorded BUY and SELL quantities"
        ):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="full-buy-without-sell",
                actual_received_net_gp="0",
                status="FULL",
            )

        unchanged = get_helm_cycle(
            "full-buy-without-sell", db_path=self.database
        )
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertEqual(unchanged["filled_quantity"], 2)
        self.assertEqual(unchanged["sell_quantity"], 0)
        self.assertEqual(unchanged["sold_quantity"], 0)
        self.assertIsNone(unchanged["actual_received_net_gp"])
        self.assertIsNone(unchanged["closed_at"])

    def test_partial_manual_close_quantity_contract(self) -> None:
        def make_cycle(cycle_id: str, sell_target: int) -> None:
            create_helm_cycle(
                db_path=self.database,
                cycle_id=cycle_id,
                account_id="main",
                opportunity_id=f"crafting:{cycle_id}",
                scanner="crafting",
                item_id=42,
                item_name="Manual partial close",
                quantity=2,
                predicted_cost_gp="200",
                predicted_profit_gp="20",
                sell_tax_percentage="5",
                sell_units_per_cycle=1,
                ingredients=[
                    {
                        "item_id": 1043,
                        "item_name": "Manual partial-close ingredient",
                        "required_qty": 2,
                        "qty_per_craft": "1",
                        "est_unit_buy_price_gp": "100",
                    }
                ],
            )
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id=cycle_id,
                quantity=2,
                total_cost_gp="200",
            )
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id=cycle_id,
                sell_price_gp="120",
                quantity=sell_target,
            )

        make_cycle("manual-partial-happy", 1)
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="manual-partial-happy",
            actual_received_net_gp="120",
            status="PARTIAL",
            sold_quantity=1,
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("200"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("100"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("20"))
        self.assertEqual(Decimal(closed["realized_roi_pct"]), Decimal("20"))

        make_cycle("manual-partial-over-target", 1)
        with self.assertRaisesRegex(ValueError, "target_quantity"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="manual-partial-over-target",
                actual_received_net_gp="120",
                status="PARTIAL",
                sold_quantity=2,
            )

        make_cycle("manual-partial-over-output", 2)
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET sell_quantity=5 WHERE cycle_id=?",
                ("manual-partial-over-output",),
            )
        with self.assertRaisesRegex(ValueError, "actual BUY output quantity"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="manual-partial-over-output",
                actual_received_net_gp="120",
                status="PARTIAL",
                sold_quantity=3,
            )

        make_cycle("manual-partial-zero", 2)
        with self.assertRaisesRegex(ValueError, "sold_quantity must be positive"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="manual-partial-zero",
                actual_received_net_gp="120",
                status="PARTIAL",
                sold_quantity=0,
            )

        make_cycle("manual-partial-bool", 2)
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="manual-partial-bool",
                actual_received_net_gp="120",
                status="PARTIAL",
                sold_quantity=True,
            )

        make_cycle("manual-full-mismatch", 2)
        with self.assertRaisesRegex(ValueError, "full-close target"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="manual-full-mismatch",
                actual_received_net_gp="0",
                status="FULL",
                sold_quantity=1,
            )

    def test_flipper_sell_units_per_cycle_must_be_one(self) -> None:
        with self.assertRaisesRegex(ValueError, "Flipper cycles must use"):
            create_helm_cycle(
                db_path=self.database,
                cycle_id="flipper-multi-output",
                account_id="main",
                opportunity_id="flipper:multi-output",
                scanner="flipper",
                item_id=42,
                item_name="Invalid Flipper output",
                quantity=1,
                predicted_cost_gp="100",
                predicted_profit_gp="10",
                sell_tax_percentage="5",
                sell_units_per_cycle=2,
            )
        create_helm_cycle(
            db_path=self.database,
            cycle_id="flipper-corrupt-output",
            account_id="main",
            opportunity_id="flipper:corrupt-output",
            scanner="flipper",
            item_id=42,
            item_name="Legacy Flipper output",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="10",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="flipper-corrupt-output",
            quantity=1,
            total_cost_gp="100",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET sell_units_per_cycle=2 WHERE cycle_id=?",
                ("flipper-corrupt-output",),
            )
        with self.assertRaisesRegex(ValueError, "Flipper cycles must use"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="flipper-corrupt-output",
                sell_price_gp="120",
            )

    def test_partial_tranche_compare_and_swap_conflicts_are_rejected(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="cas-partial-buy",
            account_id="main",
            opportunity_id="flipper:cas-partial-buy",
            scanner="flipper",
            item_id=42,
            item_name="CAS partial BUY",
            quantity=2,
            predicted_cost_gp="200",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )
        original_connection = journal_module._connection

        @contextmanager
        def conflict_connection(db_path: str | Path):
            with original_connection(db_path) as connection:
                class ConnectionProxy:
                    def execute(self, sql: str, parameters: Any = ()) -> Any:
                        if sql.lstrip().startswith("UPDATE helm_cycles"):
                            return SimpleNamespace(rowcount=0)
                        return connection.execute(sql, parameters)

                    def __getattr__(self, name: str) -> Any:
                        return getattr(connection, name)

                yield ConnectionProxy()

        with (
            patch.object(journal_module, "_connection", side_effect=conflict_connection),
            self.assertRaisesRegex(ValueError, "Cycle changed while recording the partial BUY"),
        ):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="cas-partial-buy",
                quantity=1,
                total_cost_gp="100",
            )

        fake_connection = SimpleNamespace(
            execute=lambda *_args, **_kwargs: SimpleNamespace(rowcount=0)
        )
        fake_row = {"actual_received_net_gp": None}
        with self.assertRaisesRegex(ValueError, "Cycle changed while recording the partial SELL"):
            journal_module._record_partial_sell_tranche(
                fake_connection,
                fake_row,
                cycle_id="cas-partial-sell",
                quantity=1,
                total_revenue=Decimal("100"),
                target_quantity=2,
                sold_quantity=0,
            )

    def test_buy_to_sell_transition_rejects_compare_and_swap_conflicts(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="cas-buy-to-sell",
            account_id="main",
            opportunity_id="flipper:cas-buy-to-sell",
            scanner="flipper",
            item_id=43,
            item_name="CAS phase transition",
            quantity=2,
            predicted_cost_gp="200",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="cas-buy-to-sell",
            quantity=1,
            total_cost_gp="100",
        )
        original_connection = journal_module._connection

        @contextmanager
        def conflict_connection(db_path: str | Path):
            with original_connection(db_path) as connection:
                class ConnectionProxy:
                    def execute(self, sql: str, parameters: Any = ()) -> Any:
                        if sql.lstrip().startswith("UPDATE helm_cycles"):
                            return SimpleNamespace(rowcount=0)
                        return connection.execute(sql, parameters)

                    def __getattr__(self, name: str) -> Any:
                        return getattr(connection, name)

                yield ConnectionProxy()

        with (
            patch.object(journal_module, "_connection", side_effect=conflict_connection),
            self.assertRaisesRegex(ValueError, "Cycle changed while advancing to SELL"),
        ):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="cas-buy-to-sell",
                sell_price_gp="120",
            )

        unchanged = get_helm_cycle("cas-buy-to-sell", db_path=self.database)
        self.assertEqual(unchanged["phase"], "BUY")
        self.assertEqual(unchanged["sell_quantity"], None)

    def test_partial_buy_cogs_uses_actual_filled_quantity_not_planned_quantity(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="a2-partial-buy-quantity",
            account_id="main",
            opportunity_id="flipper:a2-partial-buy-quantity",
            scanner="flipper",
            item_id=910,
            item_name="Partial BUY allocation",
            quantity=100,
            predicted_cost_gp="10000",
            predicted_profit_gp="0",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="a2-partial-buy-quantity",
            quantity=60,
            total_cost_gp="6000",
        )
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="a2-partial-buy-quantity",
            actual_received_net_gp="3300",
            status="PARTIAL",
            sold_quantity=30,
        )
        self.assertEqual(closed["filled_quantity"], 60)
        self.assertEqual(closed["sold_quantity"], 30)
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("6000"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("3000"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("300"))

    def test_flipper_manual_close_allocates_cogs_in_buy_and_sell_phases(self) -> None:
        def make_cycle(cycle_id: str, *, advance_to_sell: bool) -> dict[str, Any]:
            create_helm_cycle(
                db_path=self.database,
                cycle_id=cycle_id,
                account_id="main",
                opportunity_id=f"flipper:{cycle_id}",
                scanner="flipper",
                item_id=901,
                item_name="Phase-independent COGS",
                quantity=10,
                predicted_cost_gp="100",
                predicted_profit_gp="0",
                sell_tax_percentage="0",
            )
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id=cycle_id,
                quantity=10,
                total_cost_gp="100",
            )
            if advance_to_sell:
                advance_helm_cycle_to_sell(
                    db_path=self.database,
                    cycle_id=cycle_id,
                    sell_price_gp="10",
                    quantity=10,
                )
            return close_helm_cycle(
                db_path=self.database,
                cycle_id=cycle_id,
                actual_received_net_gp="40",
                status="PARTIAL",
                sold_quantity=4,
            )

        buy_phase = make_cycle("cogs-buy-phase", advance_to_sell=False)
        sell_phase = make_cycle("cogs-sell-phase", advance_to_sell=True)
        for closed in (buy_phase, sell_phase):
            self.assertEqual(closed["status"], "CLOSED_PARTIAL")
            self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("100"))
            self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("40"))
            self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("0"))
        self.assertEqual(buy_phase["cogs_gp"], sell_phase["cogs_gp"])

        create_helm_cycle(
            db_path=self.database,
            cycle_id="cogs-buy-phase-zero-sale",
            account_id="main",
            opportunity_id="flipper:cogs-buy-phase-zero-sale",
            scanner="flipper",
            item_id=902,
            item_name="Unsold BUY inventory",
            quantity=10,
            predicted_cost_gp="100",
            predicted_profit_gp="0",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="cogs-buy-phase-zero-sale",
            quantity=10,
            total_cost_gp="100",
        )
        unsold = close_helm_cycle(
            db_path=self.database,
            cycle_id="cogs-buy-phase-zero-sale",
            actual_received_net_gp="0",
            status="PARTIAL",
            sold_quantity=0,
        )
        self.assertEqual(Decimal(unsold["actual_cost_gp"]), Decimal("100"))
        self.assertEqual(Decimal(unsold["cogs_gp"]), Decimal("0"))
        self.assertEqual(Decimal(unsold["realized_profit_gp"]), Decimal("0"))
        self.assertIsNone(unsold["realized_roi_pct"])

    def test_closed_buy_phase_edit_recalculates_cogs_from_sold_quantity(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="closed-buy-phase-edit",
            account_id="main",
            opportunity_id="flipper:closed-buy-phase-edit",
            scanner="flipper",
            item_id=903,
            item_name="BUY phase closed edit",
            quantity=10,
            predicted_cost_gp="100",
            predicted_profit_gp="0",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="closed-buy-phase-edit",
            quantity=10,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="closed-buy-phase-edit",
            actual_received_net_gp="0",
            status="PARTIAL",
            sold_quantity=0,
        )
        edited = edit_closed_helm_cycle(
            db_path=self.database,
            cycle_id="closed-buy-phase-edit",
            changes={"sold_quantity": 4, "actual_received_net_gp": "40"},
        )
        self.assertEqual(Decimal(edited["cogs_gp"]), Decimal("40"))
        self.assertEqual(Decimal(edited["realized_profit_gp"]), Decimal("0"))


    def test_partial_sell_auto_close_allocates_cost_for_partial_output(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="partial-output-cycle",
            account_id="main",
            opportunity_id="crafting:partial-output",
            scanner="crafting",
            item_id=44,
            item_name="Partial output item",
            quantity=3,
            predicted_cost_gp="300",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
            sell_units_per_cycle=2,
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="partial-output-cycle",
            quantity=3,
            total_cost_gp="300",
        )
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="partial-output-cycle",
                sell_price_gp="120",
                quantity=7,
            )
        moved = advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="partial-output-cycle",
            sell_price_gp="120",
            quantity=2,
        )
        self.assertEqual(moved["sell_units_per_cycle"], 2)
        closed = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="partial-output-cycle",
            quantity=2,
            total_revenue_gp="350",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(closed["sold_quantity"], 2)
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("300"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("100"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("250"))
        self.assertEqual(Decimal(closed["realized_roi_pct"]), Decimal("250"))
        payload = helm_dashboard_module._cycle_payload(closed)
        self.assertEqual(Decimal(payload["buy_unit_price_gp"]), Decimal("100"))
        self.assertEqual(
            Decimal(payload["break_even_sell_unit_gp"]),
            Decimal("300") / Decimal("6") * Decimal("100") / Decimal("95"),
        )

    def test_partial_sell_auto_close_requires_actual_buy_cost(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="missing-actual-cost",
            account_id="main",
            opportunity_id="flipper:missing-cost",
            scanner="flipper",
            item_id=45,
            item_name="Missing cost item",
            quantity=2,
            predicted_cost_gp="200",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="missing-actual-cost",
            quantity=2,
            total_cost_gp="200",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL WHERE cycle_id=?",
                ("missing-actual-cost",),
            )
        advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="missing-actual-cost",
            sell_price_gp="120",
            quantity=2,
        )
        with self.assertRaisesRegex(
            ValueError,
            "Cannot auto-close: actual BUY cost is missing. Record partial BUY fills or close manually.",
        ):
            add_helm_cycle_partial_sell(
                db_path=self.database,
                cycle_id="missing-actual-cost",
                quantity=2,
                total_revenue_gp="240",
            )
        unchanged = get_helm_cycle("missing-actual-cost", db_path=self.database)
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertEqual(unchanged["sold_quantity"], 0)
        self.assertIsNone(unchanged["actual_received_net_gp"])

    def test_partial_fill_weighted_average_and_sell_phase_are_persisted(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="partial-fill-cycle",
            account_id="main",
            opportunity_id="crafting:partial-fill",
            scanner="crafting",
            item_id=42,
            item_name="Partial fill item",
            quantity=5,
            predicted_cost_gp="500",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
            started_at="2026-11-20T10:00:00+00:00",
            predicted_sell_price_gp="120",
            sell_units_per_cycle=2,
            ingredients=[
                {
                    "item_id": 1042,
                    "item_name": "Partial fill ingredient",
                    "required_qty": 5,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": "100",
                }
            ],
        )
        for amount in ("0", "-1"):
            with self.assertRaises(ValueError):
                add_helm_cycle_partial_fill(
                    db_path=self.database,
                    cycle_id="partial-fill-cycle",
                    quantity=1,
                    total_cost_gp=amount,
                )
        first = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="partial-fill-cycle",
            quantity=2,
            total_cost_gp="200.50",
        )
        self.assertEqual(first["filled_quantity"], 2)
        second = add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="partial-fill-cycle",
            quantity=1,
            total_cost_gp="100.75",
        )
        self.assertEqual(second["filled_quantity"], 3)
        self.assertEqual(second["sell_units_per_cycle"], 2)
        self.assertEqual(Decimal(second["actual_cost_gp"]), Decimal("301.25"))
        payload = helm_dashboard_module._cycle_payload(second)
        self.assertIsNone(payload["buy_unit_price_gp"])
        self.assertEqual(
            Decimal(second["ingredients"][0]["avg_unit_buy_price_gp"]),
            Decimal("301.25") / Decimal("3"),
        )
        self.assertEqual(
            Decimal(payload["break_even_sell_unit_gp"]),
            Decimal("301.25") / Decimal("6") * Decimal("100") / Decimal("95"),
        )
        self.assertEqual(
            Decimal(second["actual_cost_gp"]) / Decimal(second["filled_quantity"]),
            (Decimal("100.25") * 2 + Decimal("100.75")) / Decimal("3"),
        )
        with self.assertRaisesRegex(ValueError, "exceeds"):
            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="partial-fill-cycle",
                quantity=3,
                total_cost_gp="99",
            )

        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            advance_helm_cycle_to_sell(
                db_path=self.database,
                cycle_id="partial-fill-cycle",
                sell_price_gp="121",
                quantity=7,
                allow_partial=True,
            )
        moved = advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="partial-fill-cycle",
            sell_price_gp="120.5",
            quantity=2,
            allow_partial=True,
            phase_changed_at="2026-11-20T11:00:00+00:00",
        )
        self.assertEqual(moved["phase"], "SELL")
        self.assertEqual(moved["sell_quantity"], 2)
        self.assertEqual(moved["sell_price_gp"], "120.5")
        self.assertEqual(moved["phase_changed_at"], "2026-11-20T11:00:00Z")
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="partial-fill-cycle",
            actual_received_net_gp="400",
            status="FULL",
            closed_at="2026-11-20T12:00:00+00:00",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(closed["sold_quantity"], 2)
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("301.25"))
        allocated_cost = Decimal("301.25") * Decimal("2") / Decimal("6")
        self.assertEqual(Decimal(closed["cogs_gp"]), allocated_cost)
        self.assertEqual(
            Decimal(closed["realized_profit_gp"]),
            Decimal("400") - allocated_cost,
        )

    def test_partial_sell_accumulates_revenue_unlocks_budget_and_auto_closes(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="partial-sell-cycle",
            account_id="main",
            opportunity_id="flipper:partial-sell",
            scanner="flipper",
            item_id=42,
            item_name="Partial sell item",
            quantity=3,
            predicted_cost_gp="300",
            predicted_profit_gp="30",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at="2026-11-20T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="partial-sell-cycle",
            quantity=3,
            total_cost_gp="301.25",
        )
        with self.assertRaisesRegex(ValueError, "SELL phase"):
            add_helm_cycle_partial_sell(
                db_path=self.database,
                cycle_id="partial-sell-cycle",
                quantity=1,
                total_revenue_gp="100",
            )
        moved = advance_helm_cycle_to_sell(
            db_path=self.database,
            cycle_id="partial-sell-cycle",
            sell_price_gp="120",
            quantity=3,
            phase_changed_at="2026-11-20T11:00:00+00:00",
        )
        self.assertEqual(moved["sold_quantity"], 0)
        with self.assertRaisesRegex(ValueError, "remaining SELL quantity"):
            add_helm_cycle_partial_sell(
                db_path=self.database,
                cycle_id="partial-sell-cycle",
                quantity=4,
                total_revenue_gp="400",
            )
        for amount in ("0", "-1"):
            with self.assertRaises(ValueError):
                add_helm_cycle_partial_sell(
                    db_path=self.database,
                    cycle_id="partial-sell-cycle",
                    quantity=1,
                    total_revenue_gp=amount,
                )

        first = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="partial-sell-cycle",
            quantity=1,
            total_revenue_gp="100",
            sold_at="2026-11-20T12:00:00+00:00",
        )
        self.assertEqual(first["status"], "ACTIVE")
        self.assertEqual(first["sold_quantity"], 1)
        self.assertEqual(Decimal(first["actual_received_net_gp"]), Decimal("100"))
        with self.assertRaisesRegex(ValueError, "remaining SELL quantity"):
            add_helm_cycle_partial_sell(
                db_path=self.database,
                cycle_id="partial-sell-cycle",
                quantity=3,
                total_revenue_gp="300",
            )
        with patch.object(
            helm_dashboard_module,
            "_paths",
            return_value=(self.database, self.database, self.database, self.database),
        ):
            fleet, reserved = helm_dashboard_module._fleet_accounts(
                [{"account_id": "main", "budget_gp": "1000", "max_slots": 6}],
                [first],
            )
        self.assertEqual(Decimal(fleet[0]["free_budget_gp"]), Decimal("798.75"))
        self.assertEqual(reserved["main"], 2)

        closed = add_helm_cycle_partial_sell(
            db_path=self.database,
            cycle_id="partial-sell-cycle",
            quantity=2,
            total_revenue_gp="250",
            sold_at="2026-11-20T13:00:00+00:00",
        )
        self.assertEqual(closed["status"], "CLOSED_FULL")
        self.assertEqual(closed["sold_quantity"], 3)
        self.assertEqual(Decimal(closed["actual_received_net_gp"]), Decimal("350"))
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("301.25"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("48.75"))
        self.assertEqual(closed["closed_at"], "2026-11-20T13:00:00Z")
        with patch.object(
            helm_dashboard_module,
            "_paths",
            return_value=(self.database, self.database, self.database, self.database),
        ):
            released, released_slots = helm_dashboard_module._fleet_accounts(
                [{"account_id": "main", "budget_gp": "1000", "max_slots": 6}],
                [closed],
            )
        self.assertEqual(Decimal(released[0]["free_budget_gp"]), Decimal("1000"))
        self.assertEqual(released[0]["occupied_slots"], 0)
        self.assertEqual(released_slots, {})

    def test_actual_purchase_cost_recalculates_profit_roi_and_slot_hour(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="actual-cost-cycle",
            account_id="main",
            opportunity_id="flipper:actual-cost",
            scanner="flipper",
            item_id=42,
            item_name="Actual cost item",
            quantity=10,
            predicted_cost_gp="1000.00",
            predicted_profit_gp="200.00",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="actual-cost-cycle",
            quantity=10,
            total_cost_gp="1100",
        )
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="actual-cost-cycle",
            actual_received_net_gp="1250.00",
            actual_cost_gp="1100.00",
            status="FULL",
            closed_at="2026-11-18T12:00:00+00:00",
        )
        self.assertEqual(closed["predicted_cost_gp"], "1000.00")
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("1100.00"))
        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("150.00"))
        self.assertEqual(
            Decimal(closed["realized_roi_pct"]),
            Decimal("150") / Decimal("1100") * Decimal("100"),
        )
        self.assertEqual(Decimal(closed["realized_gp_per_hour"]), Decimal("37.50"))
        self.assertEqual(Decimal(closed["forecast_deviation_gp"]), Decimal("50.00"))

    def test_legacy_ledger_migration_preserves_existing_closed_rows(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="legacy-cycle",
            account_id="main",
            opportunity_id="flipper:legacy",
            scanner="flipper",
            item_id=9,
            item_name="Legacy item",
            quantity=1,
            predicted_cost_gp="10.00",
            predicted_profit_gp="5.00",
            sell_tax_percentage="0",
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="legacy-cycle",
            quantity=1,
            total_cost_gp="10",
        )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="legacy-cycle",
            actual_received_net_gp="15.00",
            status="FULL",
            closed_at="2026-11-18T11:00:00+00:00",
        )
        with sqlite3.connect(self.database) as connection:
            connection.execute("ALTER TABLE helm_cycles DROP COLUMN actual_cost_gp")
        init_helm_ledger(self.database)
        migrated = get_helm_cycle("legacy-cycle", db_path=self.database)
        self.assertIn("actual_cost_gp", migrated)
        self.assertIsNone(migrated["actual_cost_gp"])
        self.assertEqual(migrated["predicted_cost_gp"], "10.00")
        self.assertEqual(migrated["realized_profit_gp"], "5.00")

    def test_ledger_rejects_invalid_cycle_inputs(self) -> None:
        base = {
            "db_path": self.database,
            "cycle_id": "validation-cycle",
            "account_id": "main",
            "opportunity_id": "opportunity-1",
            "scanner": "flipper",
            "item_id": 7,
            "item_name": "Test item",
            "quantity": 1,
            "predicted_cost_gp": "10",
            "predicted_profit_gp": "2",
            "sell_tax_percentage": "5",
            "reserved_slots": 1,
        }
        invalid_cases = [
            {"scanner": "unknown"},
            {"cycle_id": " "},
            {"account_id": ""},
            {"opportunity_id": ""},
            {"item_name": " "},
            {"quantity": 0},
            {"quantity": True},
            {"quantity": 1.5},
            {"item_id": -1},
            {"item_id": True},
            {"reserved_slots": 0},
            {"reserved_slots": True},
            {"predicted_cost_gp": "0"},
            {"predicted_cost_gp": "NaN"},
            {"predicted_profit_gp": "Infinity"},
            {"sell_tax_percentage": "-0.1"},
            {"sell_tax_percentage": "100.01"},
        ]
        for index, updates in enumerate(invalid_cases):
            arguments = {**base, **updates}
            if "cycle_id" not in updates:
                arguments["cycle_id"] = f"invalid-{index}"
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                create_helm_cycle(**arguments)

    def test_ledger_partial_close_zero_elapsed_and_zero_forecast(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="partial-zero",
            account_id="alt2",
            opportunity_id="flipper:zero",
            scanner="flipper",
            item_id=3,
            item_name="Zero forecast recipe",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="0",
            sell_tax_percentage="0",
            started_at="2026-11-20T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="partial-zero",
            quantity=1,
            total_cost_gp="0",
        )
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="partial-zero",
            actual_received_net_gp="0",
            actual_cost_gp="0",
            status="PARTIAL",
            closed_at="2026-11-20T10:00:00+00:00",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(closed["actual_cost_gp"], "0")
        self.assertEqual(closed["cogs_gp"], "0")
        self.assertEqual(closed["realized_profit_gp"], "0")
        self.assertIsNone(closed["realized_roi_pct"])
        self.assertIsNone(closed["realized_gp_per_hour"])
        self.assertIsNone(closed["forecast_deviation_pct"])

    def test_ledger_rejects_invalid_or_duplicate_closures(self) -> None:
        with self.assertRaises(ValueError):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="missing",
                actual_received_net_gp="0",
                status="FULL",
            )
        with self.assertRaises(ValueError):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="missing",
                actual_received_net_gp="-1",
                status="FULL",
            )
        with self.assertRaises(ValueError):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="missing",
                actual_received_net_gp="0",
                status="UNKNOWN",
            )
        create_helm_cycle(
            db_path=self.database,
            cycle_id="close-once",
            account_id="main",
            opportunity_id="flipper:close-once",
            scanner="flipper",
            item_id=3,
            item_name="Close once",
            quantity=1,
            predicted_cost_gp="1",
            predicted_profit_gp="1",
            sell_tax_percentage="0",
            started_at="2026-11-20T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="close-once",
            quantity=1,
            total_cost_gp="1",
        )
        with self.assertRaisesRegex(ValueError, "cannot precede"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="close-once",
                actual_received_net_gp="1",
                status="FULL",
                closed_at="2026-11-20T09:00:00+00:00",
            )
        close_helm_cycle(
            db_path=self.database,
            cycle_id="close-once",
            actual_received_net_gp="2",
            status="FULL",
            closed_at="2026-11-20T11:00:00+00:00",
        )
        with self.assertRaisesRegex(ValueError, "Only an ACTIVE"):
            close_helm_cycle(
                db_path=self.database,
                cycle_id="close-once",
                actual_received_net_gp="2",
                status="FULL",
            )

    def test_manual_skip_rejects_compare_and_swap_conflicts(self) -> None:
        cycle_id = "cas-skip-race"
        create_helm_cycle(
            db_path=self.database,
            cycle_id=cycle_id,
            account_id="main",
            opportunity_id="flipper:cas-skip-race",
            scanner="flipper",
            item_id=42,
            item_name="CAS skip race item",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            started_at="2026-12-03T10:00:00+00:00",
        )
        init_helm_ledger(self.database)
        database = self.database
        original_connect = journal_module._connect
        race_triggered = False

        class BufferedCursor:
            def __init__(self, row: sqlite3.Row | None) -> None:
                self.row = row

            def fetchone(self) -> sqlite3.Row | None:
                row = self.row
                self.row = None
                return row

        class RacingConnection:
            def __init__(self, connection: sqlite3.Connection) -> None:
                self.connection = connection

            def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> Any:
                nonlocal race_triggered
                cursor = self.connection.execute(sql, parameters)
                if sql.lstrip().startswith("SELECT status FROM helm_cycles"):
                    row = cursor.fetchone()
                    with closing(sqlite3.connect(database)) as concurrent, concurrent:
                        concurrent.execute(
                            "UPDATE helm_cycles SET status=?,closed_at=?,skip_reason=? "
                            "WHERE cycle_id=?",
                            (
                                "CLOSED_PARTIAL",
                                "2026-12-03T19:00:00Z",
                                "concurrent close won",
                                cycle_id,
                            ),
                        )
                    race_triggered = True
                    return BufferedCursor(row)
                return cursor

            def __getattr__(self, name: str) -> Any:
                return getattr(self.connection, name)

        with (
            patch.object(
                journal_module,
                "_connect",
                side_effect=lambda path: RacingConnection(original_connect(path)),
            ),
            self.assertRaisesRegex(
                journal_module.CycleConflictError,
                "Cycle changed while it was being skipped",
            ),
        ):
            skip_helm_cycle(db_path=self.database, cycle_id=cycle_id)

        self.assertTrue(race_triggered)
        raced = get_helm_cycle(cycle_id, db_path=self.database)
        self.assertEqual(raced["status"], "CLOSED_PARTIAL")
        self.assertEqual(raced["closed_at"], "2026-12-03T19:00:00Z")
        self.assertEqual(raced["skip_reason"], "concurrent close won")

    def test_manual_skip_preserves_buy_progress_and_rejects_non_active_cycles(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="manual-skip-cycle",
            account_id="alt1",
            opportunity_id="flipper:manual-skip",
            scanner="flipper",
            item_id=42,
            item_name="Manual skip item",
            quantity=3,
            predicted_cost_gp="300",
            predicted_profit_gp="60",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at="2026-11-18T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.database,
            cycle_id="manual-skip-cycle",
            quantity=1,
            total_cost_gp="95",
        )

        skipped = skip_helm_cycle(
            db_path=self.database,
            cycle_id="manual-skip-cycle",
            reason="operator stopped this order",
            skipped_at="2026-12-03T10:00:00+00:00",
        )

        self.assertEqual(skipped["status"], "SKIPPED")
        self.assertEqual(skipped["skip_reason"], "operator stopped this order")
        self.assertEqual(skipped["closed_at"], "2026-12-03T10:00:00Z")
        self.assertEqual(skipped["filled_quantity"], 1)
        self.assertEqual(skipped["actual_cost_gp"], "95")
        self.assertEqual(skipped["reserved_slots"], 2)
        for field in (
            "cogs_gp",
            "realized_profit_gp",
            "realized_roi_pct",
            "slot_hours",
            "realized_gp_per_hour",
            "forecast_deviation_gp",
            "forecast_deviation_pct",
        ):
            self.assertIsNone(skipped[field])

        with self.assertRaisesRegex(journal_module.CycleConflictError, "Only an ACTIVE"):
            skip_helm_cycle(db_path=self.database, cycle_id="manual-skip-cycle")
        with self.assertRaisesRegex(ValueError, "Unknown HELM cycle"):
            skip_helm_cycle(db_path=self.database, cycle_id="missing-cycle")

    def test_old_active_cycle_is_not_skipped_without_an_operator_action(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="old-active-cycle",
            account_id="main",
            opportunity_id="crafting:old-active",
            scanner="crafting",
            item_id=None,
            item_name="Long crafting order",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="5",
            started_at="2026-11-18T10:00:00+00:00",
        )
        cycle = get_helm_cycle("old-active-cycle", db_path=self.database)
        self.assertEqual(cycle["status"], "ACTIVE")
        self.assertIsNone(cycle["closed_at"])


class HelmApiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.helm_db = self.root / "helm.sqlite"
        self.journal_db = self.root / "journal.sqlite"
        self.cache_db = self.root / "cache.sqlite"
        self.history_db = self.root / "history.sqlite"
        self.environment = patch.dict(
            os.environ,
            {
                "HELM_DB_PATH": str(self.helm_db),
                "HELM_JOURNAL_DB_PATH": str(self.journal_db),
                "IDLECLANS_CACHE_DB": str(self.cache_db),
                "MARKET_HISTORY_DB_PATH": str(self.history_db),
                "HELM_SYSTEMD_UNITS": "",
            },
        )
        self.environment.start()
        helm_dashboard_module._refresh_last_started_monotonic = None
        helm_dashboard_module._refresh_future = None
        helm_dashboard_module._refresh_state.update(
            {
                "state": "idle",
                "job_id": None,
                "started_at": None,
                "finished_at": None,
                "message": None,
                "scanners": [],
                "completed_scanners": [],
                "cooldown_until": None,
            }
        )
        init_helm_storage(self.helm_db)
        update_account("main", budget_gp="100", free_slots=6, db_path=self.helm_db)
        save_scan_run(
            "flipper",
            metrics={"wall_time_s": "1.25", "http_requests_made": 4, "cache_hits": 0},
            opportunities=[
                {
                    "item_id": 7,
                    "name": "Test commodity",
                    "scanner": "flipper",
                    "max_qty": 5,
                    "sell_tax_percentage": "5",
                    "visible_ask_levels": [{"price": "15", "quantity": "5"}],
                    "visible_bid_levels": [{"price": "10", "quantity": "5"}],
                }
            ],
            db_path=self.helm_db,
            captured_at="2026-11-20T08:00:00+00:00",
        )
        self.client = TestClient(app, client=("100.100.100.10", 12345))

    def tearDown(self) -> None:
        self.client.close()
        self.environment.stop()
        self.temporary.cleanup()

    def test_inventory_catalog_refresh_closes_http_session_on_success_and_failure(self) -> None:
        for api_error, expected in (
            (None, 7),
            (helm_dashboard_module.MarketApiError("temporary API failure"), 0),
        ):
            with self.subTest(api_error=api_error):
                session = MagicMock()
                session.__enter__.return_value = session
                with (
                    patch.object(
                        helm_dashboard_module.requests,
                        "Session",
                        return_value=session,
                    ),
                    patch.object(
                        helm_dashboard_module,
                        "get_json",
                        side_effect=api_error,
                        return_value=[],
                    ),
                    patch.object(
                        helm_dashboard_module,
                        "inventory_replace_item_catalog",
                        return_value=7,
                    ),
                ):
                    self.assertEqual(
                        helm_dashboard_module._refresh_inventory_catalog(), expected
                    )
                session.__exit__.assert_called_once()

    def test_shutdown_tracks_and_cancels_both_inventory_refresh_tasks(self) -> None:
        async def exercise_lifecycle() -> tuple[asyncio.Task[Any], asyncio.Task[Any]]:
            await helm_dashboard_module.initialize_helm_databases()
            catalog_task = app.state.inventory_catalog_refresh_task
            market_task = app.state.inventory_market_refresh_task
            await helm_dashboard_module.stop_inventory_refresh_tasks()
            return catalog_task, market_task

        catalog_task, market_task = asyncio.run(exercise_lifecycle())
        self.assertTrue(catalog_task.cancelled())
        self.assertTrue(market_task.cancelled())

    def test_dashboard_read_does_not_issue_game_http_requests(self) -> None:
        with patch("requests.Session.request", side_effect=AssertionError("unexpected game HTTP")):
            response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["opportunities"]), 1)
        self.assertEqual(payload["accounts"][0]["account_id"], "main")
        self.assertEqual(payload["accounts"][0]["max_slots"], 6)
        self.assertEqual(payload["last_scan_at"], "2026-11-20T08:00:00+00:00")
        self.assertEqual(payload["accounts"][0]["free_budget_gp"], "100")
        self.assertEqual(payload["accounts"][0]["free_budget_label"], "100")

    def test_manual_refresh_runs_both_scanners_and_updates_dashboard_opportunities(self) -> None:
        captured = {
            "crafting": "2026-11-23T23:00:00+00:00",
            "flipper": "2026-11-23T23:01:00+00:00",
        }
        commands: list[str] = []

        def fake_run(command: list[str], **_kwargs: Any) -> SimpleNamespace:
            script_name = Path(command[1]).name
            commands.append(script_name)
            if script_name == "run_crafting_alert.py":
                self.assertIn("--helm-store", command)
                self.assertIn("--skip-discord", command)
                self.assertNotIn("--skip-fetch", command)
                self.assertNotIn("--dry-run", command)
            if script_name == "fetch_crafting_snapshot.py":
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if script_name == "run_crafting_alert.py":
                run_id = save_scan_run(
                    "crafting",
                    metrics={"wall_time_s": "2"},
                    opportunities=[
                        {
                            "item_id": 101,
                            "name": "Fresh Crafting opportunity",
                            "max_qty": 0,
                        }
                    ],
                    captured_at=captured["crafting"],
                    db_path=self.helm_db,
                )
                return SimpleNamespace(
                    returncode=0,
                    stdout="",
                    stderr=f"HELM: saved crafting run {run_id}",
                )
            if script_name == "market_flipper.py":
                run_id = save_scan_run(
                    "flipper",
                    metrics={"wall_time_s": "1"},
                    opportunities=[
                        {
                            "item_id": 202,
                            "name": "Fresh Flipper opportunity",
                            "max_qty": 0,
                            "sell_tax_percentage": "0",
                            "visible_ask_levels": [{"price": "15", "quantity": "5"}],
                            "visible_bid_levels": [{"price": "10", "quantity": "5"}],
                        }
                    ],
                    captured_at=captured["flipper"],
                    db_path=self.helm_db,
                )
                return SimpleNamespace(
                    returncode=0,
                    stdout="",
                    stderr=f"HELM: saved Market Flipper run {run_id}",
                )
            raise AssertionError(f"Unexpected scanner command: {script_name}")

        with (
            patch("tools.helm_dashboard.subprocess.run", side_effect=fake_run),
            patch("tools.helm_dashboard.update_scan_run_metrics"),
            patch("tools.helm_dashboard._refresh_inventory_market_data") as refresh_inventory,
        ):
            result = helm_dashboard_module._run_scan(["crafting", "flipper"])

        refresh_inventory.assert_called_once_with(send_alerts=True)
        self.assertEqual(commands, [
            "run_crafting_alert.py",
            "market_flipper.py",
        ])
        self.assertEqual(result["scanners"], ["crafting", "flipper"])

        dashboard = self.client.get("/api/dashboard")
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        payload = dashboard.json()
        self.assertEqual(
            {row["scanner"] for row in payload["opportunities"]},
            {"crafting", "flipper"},
        )
        self.assertEqual(
            {row["name"] for row in payload["opportunities"]},
            {"Fresh Crafting opportunity", "Fresh Flipper opportunity"},
        )
        self.assertEqual(payload["last_scan_at"], captured["flipper"])

    def test_opportunity_quote_endpoint_recalculates_quantity_from_visible_depth(self) -> None:
        opportunity_id = self.client.get("/api/dashboard").json()["opportunities"][0]["opportunity_id"]
        response = self.client.post(
            "/api/opportunities/quote",
            json={"opportunity_id": opportunity_id, "account_id": "main", "quantity": 2},
        )
        self.assertEqual(response.status_code, 200, response.text)
        quote = response.json()
        self.assertEqual(Decimal(quote["required_capital_gp"]), Decimal("20"))
        self.assertEqual(Decimal(quote["net_profit_gp"]), Decimal("8.5"))
        self.assertEqual(Decimal(quote["buy_unit_cost_gp"]), Decimal("10"))
        self.assertEqual(Decimal(quote["sell_unit_price_gp"]), Decimal("15"))

    def test_accounts_api_uses_open_cycles_for_available_slots_and_edits_slot_limit(self) -> None:
        opportunity_id = self.client.get("/api/dashboard").json()["opportunities"][0]["opportunity_id"]
        created = self.client.post(
            "/api/cycles",
            json={"opportunity_id": opportunity_id, "account_id": "main", "quantity": 1, "reserved_slots": 2},
        )
        self.assertEqual(created.status_code, 200, created.text)
        current = self.client.get("/api/accounts").json()["accounts"][0]
        self.assertEqual(current["occupied_slots"], 2)
        self.assertEqual(current["available_slots"], 4)
        updated = self.client.put(
            "/api/accounts/main",
            json={"budget_gp": "100", "max_slots": 3},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["max_slots"], 3)
        self.assertEqual(updated.json()["occupied_slots"], 2)
        self.assertEqual(updated.json()["available_slots"], 1)
        legacy = self.client.put(
            "/api/accounts/main",
            json={"budget_gp": "125", "free_slots": 0},
        )
        self.assertEqual(legacy.status_code, 200, legacy.text)
        self.assertEqual(legacy.json()["max_slots"], 3)
        self.assertEqual(legacy.json()["available_slots"], 1)

    def test_partial_sell_auto_close_missing_actual_cost_returns_http_422(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-missing-actual-cost",
            account_id="main",
            opportunity_id="flipper:api-missing-cost",
            scanner="flipper",
            item_id=46,
            item_name="API missing cost item",
            quantity=2,
            predicted_cost_gp="200",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-missing-actual-cost",
            quantity=2,
            total_cost_gp="200",
        )
        with sqlite3.connect(self.journal_db) as connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL WHERE cycle_id=?",
                ("api-missing-actual-cost",),
            )
        advance_helm_cycle_to_sell(
            db_path=self.journal_db,
            cycle_id="api-missing-actual-cost",
            sell_price_gp="120",
            quantity=2,
        )
        response = self.client.post(
            "/api/cycles/api-missing-actual-cost/partial-sell",
            json={"quantity": 2, "total_revenue_gp": "240"},
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(
            response.json()["detail"],
            "Cannot auto-close: actual BUY cost is missing. Record partial BUY fills or close manually.",
        )
        unchanged = get_helm_cycle("api-missing-actual-cost", db_path=self.journal_db)
        self.assertEqual(unchanged["sold_quantity"], 0)
        self.assertIsNone(unchanged["actual_received_net_gp"])

    def test_partial_buy_and_sell_api_reject_non_decimal_gp_formats(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="invalid-decimal-buy",
            account_id="main",
            opportunity_id="flipper:invalid-decimal-buy",
            scanner="flipper",
            item_id=42,
            item_name="Invalid decimal BUY",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="10",
            sell_tax_percentage="5",
        )
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="invalid-decimal-sell",
            account_id="main",
            opportunity_id="flipper:invalid-decimal-sell",
            scanner="flipper",
            item_id=43,
            item_name="Invalid decimal SELL",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="10",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="invalid-decimal-sell",
            quantity=1,
            total_cost_gp="100",
        )
        advance_helm_cycle_to_sell(
            db_path=self.journal_db,
            cycle_id="invalid-decimal-sell",
            sell_price_gp="120",
        )
        invalid_amounts = ("1e5", "1E5", "1_0", "1 000")
        for amount in invalid_amounts:
            with self.subTest(endpoint="partial-fill", amount=amount):
                response = self.client.post(
                    "/api/cycles/invalid-decimal-buy/partial-fill",
                    json={"quantity": 1, "total_cost_gp": amount},
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(
                    response.json()["detail"][0]["type"],
                    "string_pattern_mismatch",
                )
            with self.subTest(endpoint="partial-sell", amount=amount):
                response = self.client.post(
                    "/api/cycles/invalid-decimal-sell/partial-sell",
                    json={"quantity": 1, "total_revenue_gp": amount},
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(
                    response.json()["detail"][0]["type"],
                    "string_pattern_mismatch",
                )

    def test_partial_close_rejects_zero_sold_quantity_with_positive_proceeds(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-zero-sold-proceeds",
            account_id="main",
            opportunity_id="flipper:api-zero-sold-proceeds",
            scanner="flipper",
            item_id=42,
            item_name="Zero sold proceeds",
            quantity=2,
            predicted_cost_gp="200",
            predicted_profit_gp="20",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-zero-sold-proceeds",
            quantity=2,
            total_cost_gp="200",
        )
        advance_helm_cycle_to_sell(
            db_path=self.journal_db,
            cycle_id="api-zero-sold-proceeds",
            sell_price_gp="120",
        )
        response = self.client.post(
            "/api/cycles/api-zero-sold-proceeds/close",
            json={
                "actual_received_net_gp": "50",
                "status": "PARTIAL",
                "sold_quantity": 0,
            },
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(
            response.json()["detail"],
            "sold_quantity must be positive when proceeds were received.",
        )
        unchanged = get_helm_cycle(
            "api-zero-sold-proceeds",
            db_path=self.journal_db,
        )
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertEqual(unchanged["sold_quantity"], 0)
        self.assertIsNone(unchanged["actual_received_net_gp"])
        self.assertIsNone(unchanged["cogs_gp"])
        self.assertIsNone(unchanged["realized_profit_gp"])

    def test_partial_flipper_close_exposes_remaining_inventory_through_cycles_api(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="decimal-partial-inventory",
            account_id="main",
            opportunity_id="flipper:decimal-partial-inventory",
            scanner="flipper",
            item_id=943,
            item_name="Decimal partial inventory",
            quantity=3,
            predicted_cost_gp="10",
            predicted_profit_gp="1",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="decimal-partial-inventory",
            quantity=3,
            total_cost_gp="10",
        )
        closed = close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="decimal-partial-inventory",
            actual_received_net_gp="4",
            status="PARTIAL",
            sold_quantity=1,
        )
        self.assertEqual(
            Decimal(closed["cogs_gp"]),
            Decimal("3.333333333333333333333333333"),
        )

        response = self.client.get("/api/cycles")
        self.assertEqual(response.status_code, 200, response.text)
        cycle = next(
            item
            for item in response.json()["cycles"]
            if item["cycle_id"] == "decimal-partial-inventory"
        )
        self.assertEqual(Decimal(cycle["purchases_total_gp"]), Decimal("10"))
        self.assertEqual(
            Decimal(cycle["cogs_sold_gp"]),
            Decimal("3.333333333333333333333333333"),
        )
        self.assertEqual(
            Decimal(cycle["inventory_left_gp"]),
            Decimal("6.666666666666666666666666667"),
        )
        self.assertEqual(
            Decimal(cycle["cogs_sold_gp"]) + Decimal(cycle["inventory_left_gp"]),
            Decimal(cycle["purchases_total_gp"]),
        )

    def test_partial_close_analytics_uses_allocated_actual_cogs(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="analytics-partial-cogs",
            account_id="main",
            opportunity_id="crafting:analytics-partial-cogs",
            scanner="crafting",
            item_id=44,
            item_name="Analytics partial COGS",
            quantity=2,
            predicted_cost_gp="300",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
            sell_units_per_cycle=2,
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="analytics-partial-cogs",
            quantity=2,
            total_cost_gp="300",
        )
        advance_helm_cycle_to_sell(
            db_path=self.journal_db,
            cycle_id="analytics-partial-cogs",
            sell_price_gp="130",
            quantity=2,
        )
        closed = add_helm_cycle_partial_sell(
            db_path=self.journal_db,
            cycle_id="analytics-partial-cogs",
            quantity=2,
            total_revenue_gp="250",
        )
        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("300"))
        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("150"))
        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            Decimal(response.json()["kpi"]["total_cost_gp"]),
            Decimal("150"),
        )
        self.assertEqual(
            Decimal(response.json()["kpi"]["weighted_roi_pct"]),
            Decimal("66.67"),
        )

    def test_analytics_separates_costed_uncosted_and_missing_proceeds(self) -> None:
        update_account("alt1", budget_gp="100", free_slots=6, db_path=self.helm_db)

        def make_cycle(
            *,
            cycle_id: str,
            account_id: str,
            scanner: str,
            item_id: int,
            item_name: str,
            cost: str,
            proceeds: str,
        ) -> None:
            ingredient_item_id = item_id + 10000 if scanner == "crafting" else None
            ingredients = (
                [
                    {
                        "item_id": ingredient_item_id,
                        "item_name": f"{item_name} ingredient",
                        "required_qty": 1,
                        "qty_per_craft": "1",
                        "est_unit_buy_price_gp": cost,
                    }
                ]
                if ingredient_item_id is not None
                else None
            )
            create_helm_cycle(
                db_path=self.journal_db,
                cycle_id=cycle_id,
                account_id=account_id,
                opportunity_id=f"{scanner}:{cycle_id}",
                scanner=scanner,
                item_id=item_id,
                item_name=item_name,
                quantity=1,
                predicted_cost_gp="1" if Decimal(cost) == 0 else cost,
                predicted_profit_gp="0",
                sell_tax_percentage="0",
                ingredients=ingredients,
            )
            add_helm_cycle_partial_fill(
                db_path=self.journal_db,
                cycle_id=cycle_id,
                quantity=1,
                total_cost_gp=cost,
                ingredient_item_id=ingredient_item_id,
            )
            close_helm_cycle(
                db_path=self.journal_db,
                cycle_id=cycle_id,
                actual_cost_gp=cost,
                actual_received_net_gp=proceeds,
                status="PARTIAL" if Decimal(cost) == 0 else "FULL",
            )

        make_cycle(
            cycle_id="analytics-costed",
            account_id="main",
            scanner="flipper",
            item_id=101,
            item_name="Costed proceeds item",
            cost="100",
            proceeds="150",
        )
        make_cycle(
            cycle_id="analytics-uncosted",
            account_id="alt1",
            scanner="flipper",
            item_id=102,
            item_name="Uncosted proceeds item",
            cost="120",
            proceeds="200",
        )
        make_cycle(
            cycle_id="analytics-missing-proceeds",
            account_id="main",
            scanner="crafting",
            item_id=103,
            item_name="Missing proceeds item",
            cost="50",
            proceeds="0",
        )
        make_cycle(
            cycle_id="analytics-zero-cogs",
            account_id="main",
            scanner="flipper",
            item_id=104,
            item_name="Known zero COGS item",
            cost="0",
            proceeds="0",
        )
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET cogs_gp=NULL WHERE cycle_id=?",
                ("analytics-uncosted",),
            )
            connection.execute(
                "UPDATE helm_cycles SET actual_received_net_gp=NULL WHERE cycle_id=?",
                ("analytics-missing-proceeds",),
            )

        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        kpi = data["kpi"]
        self.assertEqual(kpi["closed_count"], 2)
        self.assertEqual(kpi["costed_cycles_count"], 2)
        self.assertEqual(kpi["uncosted_cycles_count"], 1)
        self.assertEqual(kpi["missing_proceeds_count"], 1)
        self.assertEqual(kpi["total_closed_count"], 4)
        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("50"))
        self.assertEqual(Decimal(kpi["total_cost_gp"]), Decimal("100"))
        self.assertEqual(Decimal(kpi["total_revenue_gp"]), Decimal("150"))
        self.assertEqual(Decimal(kpi["total_net_proceeds_gp"]), Decimal("350"))
        self.assertEqual(Decimal(kpi["costed_net_proceeds_gp"]), Decimal("150"))
        self.assertEqual(Decimal(kpi["uncosted_net_proceeds_gp"]), Decimal("200"))
        self.assertEqual(Decimal(kpi["weighted_roi_pct"]), Decimal("50.00"))
        self.assertEqual(Decimal(kpi["cost_coverage_by_count_pct"]), Decimal("50.00"))
        self.assertEqual(Decimal(kpi["cost_coverage_by_proceeds_pct"]), Decimal("42.86"))
        self.assertEqual(data["operational_counts"]["forecast_only_count"], 1)

        flipper = data["by_source"]["FLIPPER"]
        self.assertEqual(flipper["cycles_count"], 2)
        self.assertEqual(flipper["uncosted_cycles_count"], 1)
        self.assertEqual(flipper["missing_proceeds_count"], 0)
        self.assertEqual(Decimal(flipper["total_net_proceeds_gp"]), Decimal("350"))
        self.assertEqual(Decimal(flipper["uncosted_net_proceeds_gp"]), Decimal("200"))
        crafting = data["by_source"]["CRAFTING"]
        self.assertEqual(crafting["cycles_count"], 0)
        self.assertEqual(crafting["missing_proceeds_count"], 1)
        self.assertEqual(Decimal(crafting["total_net_proceeds_gp"]), Decimal("0"))

        main = next(row for row in data["by_account"] if row["account_id"] == "main")
        alt1 = next(row for row in data["by_account"] if row["account_id"] == "alt1")
        self.assertEqual(main["costed_cycles_count"], 2)
        self.assertEqual(main["missing_proceeds_count"], 1)
        self.assertEqual(alt1["uncosted_cycles_count"], 1)
        self.assertEqual(Decimal(alt1["uncosted_net_proceeds_gp"]), Decimal("200"))
        uncosted_item = next(
            item for item in data["top_items"]
            if item["item_name"] == "Uncosted proceeds item"
        )
        self.assertEqual(uncosted_item["cycles_count"], 0)
        self.assertEqual(uncosted_item["uncosted_cycles_count"], 1)
        self.assertEqual(Decimal(uncosted_item["total_net_proceeds_gp"]), Decimal("200"))

        self.assertTrue(data["daily_series"])
        daily = data["daily_series"][-1]
        self.assertEqual(daily["total_closed_count"], 4)
        self.assertEqual(daily["costed_cycles_count"], 2)
        self.assertEqual(daily["uncosted_cycles_count"], 1)
        self.assertEqual(daily["missing_proceeds_count"], 1)
        self.assertEqual(Decimal(daily["cumulative_net_gp"]), Decimal("50"))
        self.assertEqual(Decimal(daily["cumulative_net_proceeds_gp"]), Decimal("350"))
        self.assertEqual(Decimal(daily["cumulative_costed_net_proceeds_gp"]), Decimal("150"))
        self.assertEqual(Decimal(daily["cumulative_uncosted_net_proceeds_gp"]), Decimal("200"))
        self.assertEqual(
            sum(Decimal(group["total_net_proceeds_gp"]) for group in data["by_source"].values()),
            Decimal(kpi["total_net_proceeds_gp"]),
        )
        self.assertEqual(
            sum(Decimal(group["net_profit_gp"]) for group in data["by_source"].values()),
            Decimal(kpi["total_net_profit_gp"]),
        )
        self.assertEqual(
            sum(Decimal(item["total_net_proceeds_gp"]) for item in data["top_items"]),
            Decimal(kpi["total_net_proceeds_gp"]),
        )

    def test_analytics_excludes_forecast_only_legacy_cycles(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="forecast-only-legacy",
            account_id="main",
            opportunity_id="flipper:forecast-only-legacy",
            scanner="flipper",
            item_id=46,
            item_name="Forecast-only legacy item",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="forecast-only-legacy",
            quantity=1,
            total_cost_gp="120",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="forecast-only-legacy",
            actual_received_net_gp="150",
            status="FULL",
        )
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL,cogs_gp=NULL "
                "WHERE cycle_id=?",
                ("forecast-only-legacy",),
            )

        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["kpi"]["closed_count"], 0)
        self.assertEqual(data["kpi"]["costed_cycles_count"], 0)
        self.assertEqual(data["kpi"]["uncosted_cycles_count"], 1)
        self.assertEqual(data["kpi"]["total_closed_count"], 1)
        self.assertEqual(Decimal(data["kpi"]["total_cost_gp"]), Decimal("0"))
        self.assertEqual(Decimal(data["kpi"]["total_net_profit_gp"]), Decimal("0"))
        self.assertEqual(Decimal(data["kpi"]["total_revenue_gp"]), Decimal("0"))
        self.assertEqual(Decimal(data["kpi"]["total_net_proceeds_gp"]), Decimal("150"))
        self.assertEqual(Decimal(data["kpi"]["uncosted_net_proceeds_gp"]), Decimal("150"))
        self.assertEqual(
            data["operational_counts"],
            {"open_count": 0, "skipped_count": 0, "forecast_only_count": 1},
        )
        self.assertEqual(data["by_source"]["FLIPPER"]["cycles_count"], 0)
        self.assertEqual(data["by_source"]["FLIPPER"]["uncosted_cycles_count"], 1)
        self.assertEqual(Decimal(data["by_source"]["FLIPPER"]["total_net_proceeds_gp"]), Decimal("150"))
        self.assertEqual(len(data["top_items"]), 1)
        self.assertEqual(data["top_items"][0]["uncosted_cycles_count"], 1)
        self.assertEqual(Decimal(data["daily_series"][-1]["cumulative_net_proceeds_gp"]), Decimal("150"))
        self.assertEqual(Decimal(data["daily_series"][-1]["cumulative_net_gp"]), Decimal("0"))

    def test_old_active_cycle_survives_dashboard_reads_until_manual_skip_api(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="old-active-api-cycle",
            account_id="main",
            opportunity_id="flipper:old-active-api",
            scanner="flipper",
            item_id=701,
            item_name="Long running flip",
            quantity=3,
            predicted_cost_gp="300",
            predicted_profit_gp="90",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at=(datetime.now(UTC) - timedelta(days=9)).isoformat(),
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="old-active-api-cycle",
            quantity=1,
            total_cost_gp="95",
        )

        dashboard = self.client.get("/api/dashboard")
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        cycle = next(
            row for row in dashboard.json()["cycles"]
            if row["cycle_id"] == "old-active-api-cycle"
        )
        self.assertEqual(cycle["status"], "ACTIVE")
        main_account = next(
            row for row in dashboard.json()["accounts"]
            if row["account_id"] == "main"
        )
        self.assertEqual(main_account["occupied_slots"], 2)

        skipped = self.client.post("/api/cycles/old-active-api-cycle/skip")
        self.assertEqual(skipped.status_code, 200, skipped.text)
        self.assertEqual(skipped.json()["status"], "SKIPPED")
        self.assertEqual(skipped.json()["filled_quantity"], 1)
        self.assertEqual(skipped.json()["actual_cost_gp"], "95")
        self.assertEqual(skipped.json()["skip_reason"], "manually skipped by operator")

        after_skip = self.client.get("/api/dashboard")
        self.assertEqual(after_skip.status_code, 200, after_skip.text)
        account_after_skip = next(
            row for row in after_skip.json()["accounts"]
            if row["account_id"] == "main"
        )
        self.assertEqual(account_after_skip["occupied_slots"], 0)
        self.assertEqual(account_after_skip["available_slots"], 6)
        repeated = self.client.post("/api/cycles/old-active-api-cycle/skip")
        self.assertEqual(repeated.status_code, 409, repeated.text)
        missing = self.client.post("/api/cycles/missing-api-cycle/skip")
        self.assertEqual(missing.status_code, 404, missing.text)

    def test_cycle_create_and_close_api_round_trip(self) -> None:
        dashboard = self.client.get("/api/dashboard").json()
        opportunity_id = dashboard["opportunities"][0]["opportunity_id"]
        created = self.client.post(
            "/api/cycles",
            json={
                "opportunity_id": opportunity_id,
                "account_id": "main",
                "quantity": 5,
                "reserved_slots": 2,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        cycle_id = created.json()["cycle_id"]
        filled = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 5, "total_cost_gp": "60.00"},
        )
        self.assertEqual(filled.status_code, 200, filled.text)
        closed = self.client.post(
            f"/api/cycles/{cycle_id}/close",
            json={"actual_received_net_gp": "80.00", "actual_cost_gp": "60.00", "status": "FULL"},
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(closed.json()["status"], "CLOSED_FULL")
        self.assertEqual(closed.json()["predicted_cost_gp"], "50")
        self.assertEqual(closed.json()["actual_cost_gp"], "60.00")
        self.assertEqual(Decimal(closed.json()["realized_profit_gp"]), Decimal("20.00"))




    def test_flipper_close_rejects_request_cost_different_from_recorded_buy_fills(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-cost-override",
            account_id="main",
            opportunity_id="flipper:a2-cost-override",
            scanner="flipper",
            item_id=911,
            item_name="BUY cost override guard",
            quantity=10,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="a2-cost-override",
            quantity=10,
            total_cost_gp="100",
        )
        rejected = self.client.post(
            "/api/cycles/a2-cost-override/close",
            json={
                "actual_received_net_gp": "150",
                "actual_cost_gp": "120",
                "status": "FULL",
            },
        )
        self.assertEqual(rejected.status_code, 422, rejected.text)
        self.assertIn("must match the cost recorded in the Flipper BUY ledger", rejected.json()["detail"])
        unchanged = get_helm_cycle("a2-cost-override", db_path=self.journal_db)
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertEqual(Decimal(unchanged["actual_cost_gp"]), Decimal("100"))
        self.assertIsNone(unchanged["actual_received_net_gp"])
        accepted = self.client.post(
            "/api/cycles/a2-cost-override/close",
            json={
                "actual_received_net_gp": "150",
                "actual_cost_gp": "100",
                "status": "FULL",
            },
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(Decimal(accepted.json()["actual_cost_gp"]), Decimal("100"))
        self.assertEqual(Decimal(accepted.json()["cogs_gp"]), Decimal("100"))

    def test_analytics_legacy_actual_cost_without_cogs_remains_uncosted(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-legacy-actual-cost-no-cogs",
            account_id="main",
            opportunity_id="flipper:a2-legacy-actual-cost-no-cogs",
            scanner="flipper",
            item_id=912,
            item_name="Legacy actual cost without COGS",
            quantity=1,
            predicted_cost_gp="1000",
            predicted_profit_gp="500",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="a2-legacy-actual-cost-no-cogs",
            quantity=1,
            total_cost_gp="1000",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-legacy-actual-cost-no-cogs",
            actual_received_net_gp="1500",
            status="FULL",
        )
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET cogs_gp=NULL WHERE cycle_id=?",
                ("a2-legacy-actual-cost-no-cogs",),
            )
        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        kpi = response.json()["kpi"]
        self.assertEqual(kpi["total_closed_count"], 1)
        self.assertEqual(kpi["costed_cycles_count"], 0)
        self.assertEqual(kpi["uncosted_cycles_count"], 1)
        self.assertEqual(Decimal(kpi["total_net_proceeds_gp"]), Decimal("1500"))
        self.assertEqual(Decimal(kpi["uncosted_net_proceeds_gp"]), Decimal("1500"))
        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("0"))
        self.assertEqual(response.json()["operational_counts"]["forecast_only_count"], 1)

    def test_analytics_weighted_roi_excludes_zero_cogs_profit_but_keeps_realized_pnl(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-positive-cogs",
            account_id="main",
            opportunity_id="flipper:a2-positive-cogs",
            scanner="flipper",
            item_id=913,
            item_name="Positive COGS ROI cycle",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="a2-positive-cogs",
            quantity=1,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-positive-cogs",
            actual_received_net_gp="150",
            status="FULL",
        )
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-zero-cogs",
            account_id="main",
            opportunity_id="flipper:a2-zero-cogs",
            scanner="flipper",
            item_id=914,
            item_name="Zero COGS ROI exclusion",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="0",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="a2-zero-cogs",
            quantity=1,
            total_cost_gp="0",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-zero-cogs",
            actual_cost_gp="0",
            actual_received_net_gp="1000",
            status="FULL",
        )
        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        kpi = data["kpi"]
        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("1050"))
        self.assertEqual(Decimal(kpi["total_cost_gp"]), Decimal("100"))
        self.assertEqual(Decimal(kpi["weighted_roi_pct"]), Decimal("50.00"))
        self.assertEqual(kpi["costed_cycles_count"], 2)
        self.assertEqual(kpi["roi_eligible_cycles_count"], 1)
        self.assertEqual(kpi["zero_cogs_cycles_count"], 1)
        flipper = data["by_source"]["FLIPPER"]
        self.assertEqual(Decimal(flipper["weighted_roi_pct"]), Decimal("50.00"))
        self.assertEqual(flipper["roi_eligible_cycles_count"], 1)
        self.assertEqual(flipper["zero_cogs_cycles_count"], 1)


    def test_analytics_rejects_negative_persisted_cogs(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-negative-persisted-cogs",
            account_id="main",
            opportunity_id="flipper:a2-negative-persisted-cogs",
            scanner="flipper",
            item_id=915,
            item_name="Negative persisted COGS",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="a2-negative-persisted-cogs",
            quantity=1,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="a2-negative-persisted-cogs",
            actual_received_net_gp="150",
            status="FULL",
        )
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET cogs_gp=? WHERE cycle_id=?",
                ("-1", "a2-negative-persisted-cogs"),
            )

        with self.assertRaisesRegex(
            ValueError, "ledger actual COGS cannot be negative"
        ):
            self.client.get("/api/analytics?period=all")

    def test_close_api_rejects_missing_actual_buy_cost(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-close-missing-actual-cost",
            account_id="main",
            opportunity_id="flipper:api-close-missing-actual-cost",
            scanner="flipper",
            item_id=45,
            item_name="API missing actual cost item",
            quantity=1,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="5",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-close-missing-actual-cost",
            quantity=1,
            total_cost_gp="100",
        )
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp=NULL WHERE cycle_id=?",
                ("api-close-missing-actual-cost",),
            )

        response = self.client.post(
            "/api/cycles/api-close-missing-actual-cost/close",
            json={"actual_received_net_gp": "150", "status": "FULL"},
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("actual BUY cost is missing", response.json()["detail"])
        unchanged = get_helm_cycle(
            "api-close-missing-actual-cost", db_path=self.journal_db
        )
        self.assertEqual(unchanged["status"], "ACTIVE")
        self.assertIsNone(unchanged["actual_cost_gp"])
        self.assertIsNone(unchanged["actual_received_net_gp"])

    def test_cycle_cost_adjustment_endpoint_and_post_adjustment_edit(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-cost-adjustment",
            account_id="main",
            opportunity_id="flipper:api-cost-adjustment",
            scanner="flipper",
            item_id=47,
            item_name="API adjustment item",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-cost-adjustment",
            quantity=2,
            total_cost_gp="100",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-cost-adjustment",
            actual_received_net_gp="80",
            actual_cost_gp="100",
            status="PARTIAL",
            sold_quantity=1,
        )
        adjusted = self.client.post(
            "/api/cycles/api-cost-adjustment/adjust-cost",
            json={
                "expected_actual_cost_gp": "100",
                "new_actual_cost_gp": "120",
                "reason": "Corrected purchase receipt.",
                "idempotency_key": "api-adjustment-1",
            },
        )
        self.assertEqual(adjusted.status_code, 200, adjusted.text)
        self.assertEqual(adjusted.json()["actual_cost_gp"], "120")
        edited = self.client.post(
            "/api/cycles/api-cost-adjustment/edit-closed",
            json={"sold_quantity": 2, "actual_received_net_gp": "180", "status": "CLOSED_FULL"},
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["actual_cost_gp"], "120")
        self.assertEqual(edited.json()["cogs_gp"], "120")
        self.assertEqual(edited.json()["realized_profit_gp"], "60")
        rejected_cost = self.client.post(
            "/api/cycles/api-cost-adjustment/edit-closed",
            json={"actual_cost_gp": "130"},
        )
        self.assertEqual(rejected_cost.status_code, 409, rejected_cost.text)

    def test_closed_cycle_edit_endpoint_recalculates_and_rejects_active_cycles(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-closed",
            account_id="main",
            opportunity_id="flipper:api-edit-closed",
            scanner="flipper",
            item_id=7,
            item_name="API editable item",
            quantity=3,
            predicted_cost_gp="300",
            predicted_profit_gp="60",
            sell_tax_percentage="5",
            reserved_slots=2,
            started_at="2026-11-20T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-edit-closed",
            quantity=3,
            total_cost_gp="300",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-closed",
            actual_received_net_gp="390",
            actual_cost_gp="300",
            status="FULL",
            closed_at="2026-11-20T11:00:00+00:00",
        )
        rejected_cost_edit = self.client.post(
            "/api/cycles/api-edit-closed/edit-closed",
            json={"actual_cost_gp": "330"},
        )
        self.assertEqual(rejected_cost_edit.status_code, 409, rejected_cost_edit.text)
        self.assertIn("adjust_closed_helm_cycle_cost", rejected_cost_edit.json()["detail"])

        response = self.client.post(
            "/api/cycles/api-edit-closed/edit-closed",
            json={
                "filled_quantity": 3,
                "sold_quantity": 3,
                "sell_quantity": 3,
                "actual_received_net_gp": "420",
                "sell_price_gp": "140",
                "closed_at": "2026-11-20T12:00:00+00:00",
                "status": "CLOSED_FULL",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["actual_cost_gp"], "300")
        self.assertEqual(Decimal(response.json()["realized_profit_gp"]), Decimal("120"))

        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-active",
            account_id="main",
            opportunity_id="flipper:api-edit-active",
            scanner="flipper",
            item_id=8,
            item_name="API active item",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="5",
        )
        rejected = self.client.post(
            "/api/cycles/api-edit-active/edit-closed",
            json={"actual_cost_gp": "9"},
        )
        self.assertEqual(rejected.status_code, 409, rejected.text)

    def test_closed_cycle_edit_rejects_invalid_iso_and_maps_cas_conflict(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-invalid-date",
            account_id="main",
            opportunity_id="flipper:api-edit-invalid-date",
            scanner="flipper",
            item_id=71,
            item_name="Invalid date cycle",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="5",
            started_at="2026-11-20T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-edit-invalid-date",
            quantity=1,
            total_cost_gp="10",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-invalid-date",
            actual_received_net_gp="12",
            actual_cost_gp="10",
            status="FULL",
            closed_at="2026-11-20T11:00:00+00:00",
        )
        invalid_date = self.client.post(
            "/api/cycles/api-edit-invalid-date/edit-closed",
            json={"closed_at": "20-11-2026 12:00"},
        )
        self.assertEqual(invalid_date.status_code, 422, invalid_date.text)
        self.assertEqual(invalid_date.json()["detail"][0]["type"], "value_error")

        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-cas-conflict",
            account_id="main",
            opportunity_id="flipper:api-edit-cas-conflict",
            scanner="flipper",
            item_id=72,
            item_name="CAS conflict cycle",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="5",
            started_at="2026-11-20T10:00:00+00:00",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-edit-cas-conflict",
            quantity=1,
            total_cost_gp="10",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-edit-cas-conflict",
            actual_received_net_gp="12",
            actual_cost_gp="10",
            status="FULL",
            closed_at="2026-11-20T11:00:00+00:00",
        )
        persist = journal_module._persist_closed_helm_cycle_edit

        def force_cas_conflict(connection: sqlite3.Connection, row: sqlite3.Row, **kwargs: Any) -> None:
            connection.execute(
                "UPDATE helm_cycles SET actual_cost_gp='11' WHERE cycle_id=?",
                ("api-edit-cas-conflict",),
            )
            persist(connection, row, **kwargs)

        with patch.object(
            journal_module,
            "_persist_closed_helm_cycle_edit",
            side_effect=force_cas_conflict,
        ):
            conflict = self.client.post(
                "/api/cycles/api-edit-cas-conflict/edit-closed",
                json={"actual_received_net_gp": "13"},
            )
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(
            conflict.json()["detail"],
            "Closed cycle changed during correction; reload and retry.",
        )
        cycle = get_helm_cycle("api-edit-cas-conflict", db_path=self.journal_db)
        self.assertEqual(cycle["actual_cost_gp"], "10")

    def test_real_market_flipper_snapshot_sizes_positive_one_percent_after_tax(self) -> None:
        depth = parse_depth_payload(
            {
                "itemId": 42,
                "lowestSellPricesWithVolume": [{"key": 102, "value": 50}],
                "highestBuyPricesWithVolume": [{"key": 100, "value": 50}],
            },
            expected_item_id=42,
        )
        candidate = analyze_order_book(
            item_id=42,
            name="Tomato",
            depth=depth,
            sell_tax_percentage=1.0,
            activity={"trade_volume_1d_raw": 6000, "trade_volume_unit": "items"},
            quantities=(1,),
            undercut_ticks=0,
        )
        persist_helm_flipper_run(
            {"candidates": [candidate]},
            wall_time_s=0.25,
            cache_hits=0,
        )
        stored = latest_opportunities(self.helm_db)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["sell_tax_percentage"], "1.0")
        self.assertEqual(stored[0]["trade_volume_1d_raw"], 6000)
        self.assertEqual(stored[0]["trade_volume_unit"], "items")
        self.assertEqual(
            stored[0]["visible_bid_levels"],
            [{"price": "100.0", "quantity": "50.0"}],
        )
        self.assertEqual(
            stored[0]["visible_ask_levels"],
            [{"price": "102.0", "quantity": "50.0"}],
        )

        account = update_account(
            "main", budget_gp="10000", free_slots=6, db_path=self.helm_db
        )
        result = calculate_c_lite(stored[0], account)
        self.assertEqual(result["max_qty"], 50)
        self.assertEqual(result["optimal_qty"], 50)
        self.assertEqual(Decimal(result["optimal_invested_gp"]), Decimal("5000"))
        self.assertEqual(Decimal(result["optimal_net_revenue_gp"]), Decimal("5049"))
        self.assertEqual(Decimal(result["optimal_net_profit_gp"]), Decimal("49"))

    def test_flipper_dashboard_sizing_defaults_to_optimum_and_keeps_close_validation(self) -> None:
        save_scan_run(
            "flipper",
            metrics={"wall_time_s": "1.0", "http_requests_made": 1},
            opportunities=[
                {
                    "item_id": 8,
                    "name": "Redwood plank",
                    "scanner": "flipper",
                    "sell_tax_percentage": "5",
                    "visible_ask_levels": [
                        {"price": "10.5", "quantity": "1"},
                        {"price": "12", "quantity": "4"},
                    ],
                    "visible_bid_levels": [
                        {"price": "10", "quantity": "1"},
                        {"price": "8", "quantity": "4"},
                    ],
                }
            ],
            db_path=self.helm_db,
            captured_at="2026-11-20T08:01:00+00:00",
        )
        dashboard = self.client.get("/api/dashboard").json()
        sizing = dashboard["opportunities"][0]["sizing"]["main"]
        self.assertEqual(sizing["max_qty"], 5)
        self.assertEqual(sizing["optimal_qty"], 5)
        self.assertEqual(Decimal(sizing["optimal_invested_gp"]), Decimal("42"))
        self.assertEqual(Decimal(sizing["optimal_net_profit_gp"]), Decimal("13.575"))
        self.assertEqual(Decimal(sizing["buy_unit_price_gp"]), Decimal("8.4"))
        self.assertEqual(Decimal(sizing["sell_unit_price_gp"]), Decimal("11.7"))

        opportunity_id = dashboard["opportunities"][0]["opportunity_id"]
        unprofitable = self.client.post(
            "/api/cycles",
            json={
                "opportunity_id": opportunity_id,
                "account_id": "main",
                "quantity": 1,
                "reserved_slots": 1,
            },
        )
        self.assertEqual(unprofitable.status_code, 422)
        self.assertEqual(
            unprofitable.json()["detail"],
            "Selected quantity is not profitable after tax",
        )

        profitable = self.client.post(
            "/api/cycles",
            json={
                "opportunity_id": opportunity_id,
                "account_id": "main",
                "quantity": sizing["optimal_qty"],
                "reserved_slots": 1,
            },
        )
        self.assertEqual(profitable.status_code, 200, profitable.text)
        self.assertEqual(profitable.json()["quantity"], sizing["optimal_qty"])

    def test_flipper_partial_buy_accepts_zero_cost_as_known_provenance(self) -> None:
        dashboard = self.client.get("/api/dashboard").json()
        opportunity_id = dashboard["opportunities"][0]["opportunity_id"]
        created = self.client.post(
            "/api/cycles",
            json={
                "opportunity_id": opportunity_id,
                "account_id": "main",
                "quantity": 5,
                "reserved_slots": 1,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        cycle_id = created.json()["cycle_id"]

        zero_cost = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 1, "total_cost_gp": "0"},
        )
        self.assertEqual(zero_cost.status_code, 200, zero_cost.text)
        self.assertEqual(zero_cost.json()["filled_quantity"], 1)
        self.assertEqual(Decimal(zero_cost.json()["actual_cost_gp"]), Decimal("0"))
        self.assertEqual(zero_cost.json()["cost_source"], "FLIPPER_BUY_FILLS")

        zero_decimal_cost = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 1, "total_cost_gp": "0.0"},
        )
        self.assertEqual(zero_decimal_cost.status_code, 200, zero_decimal_cost.text)
        self.assertEqual(zero_decimal_cost.json()["filled_quantity"], 2)
        self.assertEqual(
            Decimal(zero_decimal_cost.json()["actual_cost_gp"]),
            Decimal("0"),
        )
        self.assertEqual(
            zero_decimal_cost.json()["cost_source"], "FLIPPER_BUY_FILLS"
        )

        negative_cost = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 1, "total_cost_gp": "-1"},
        )
        self.assertEqual(negative_cost.status_code, 422)

    def test_partial_fill_weighted_average_break_even_and_sell_phase(self) -> None:
        dashboard = self.client.get("/api/dashboard").json()
        opportunity_id = dashboard["opportunities"][0]["opportunity_id"]
        created = self.client.post(
            "/api/cycles",
            json={
                "opportunity_id": opportunity_id,
                "account_id": "main",
                "quantity": 5,
                "reserved_slots": 1,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        cycle_id = created.json()["cycle_id"]
        self.assertIsNone(created.json()["break_even_sell_unit_gp"])
        self.assertEqual(created.json()["predicted_sell_price_gp"], "15")

        first = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 2, "total_cost_gp": "20.20"},
        )
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["filled_quantity"], 2)
        self.assertEqual(Decimal(first.json()["actual_cost_gp"]), Decimal("20.20"))

        second = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 1, "total_cost_gp": "11.30"},
        )
        self.assertEqual(second.status_code, 200, second.text)
        data = second.json()
        self.assertEqual(data["filled_quantity"], 3)
        self.assertEqual(Decimal(data["actual_cost_gp"]), Decimal("31.50"))
        self.assertEqual(Decimal(data["buy_unit_price_gp"]), Decimal("10.5"))
        expected_break_even = (
            Decimal("31.50") / Decimal("3") * Decimal("100") / Decimal("95")
        )
        self.assertEqual(
            Decimal(data["break_even_sell_unit_gp"]),
            expected_break_even,
        )
        self.assertEqual(data["phase"], "BUY")
        partial_sell_in_buy = self.client.post(
            f"/api/cycles/{cycle_id}/partial-sell",
            json={"quantity": 1, "total_revenue_gp": "12"},
        )
        self.assertEqual(partial_sell_in_buy.status_code, 422)
        updated_dashboard = self.client.get("/api/dashboard").json()
        main_account = next(
            account for account in updated_dashboard["accounts"]
            if account["account_id"] == "main"
        )
        self.assertEqual(Decimal(main_account["free_budget_gp"]), Decimal("68.50"))
        self.assertEqual(main_account["occupied_slots"], 1)

        negative_cost = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 1, "total_cost_gp": "-1"},
        )
        self.assertEqual(negative_cost.status_code, 422)
        overfill = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 3, "total_cost_gp": "12"},
        )
        self.assertEqual(overfill.status_code, 422)

        previous_phase_time = data["phase_changed_at"]
        moved = self.client.post(
            f"/api/cycles/{cycle_id}/sell",
            json={"sell_price_gp": "12.75", "quantity": 3},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["phase"], "SELL")
        self.assertEqual(moved.json()["sell_price_gp"], "12.75")
        self.assertEqual(moved.json()["sell_quantity"], 3)
        too_many_sells = self.client.post(
            f"/api/cycles/{cycle_id}/sell",
            json={"sell_price_gp": "12.75", "quantity": 4},
        )
        self.assertEqual(too_many_sells.status_code, 422)
        self.assertIsNotNone(moved.json()["phase_changed_at"])
        self.assertGreaterEqual(
            datetime.fromisoformat(moved.json()["phase_changed_at"].replace("Z", "+00:00")),
            datetime.fromisoformat(previous_phase_time.replace("Z", "+00:00")),
        )
        after_sell_fill = self.client.post(
            f"/api/cycles/{cycle_id}/partial-fill",
            json={"quantity": 1, "total_cost_gp": "12"},
        )
        self.assertEqual(after_sell_fill.status_code, 422)

        zero_revenue = self.client.post(
            f"/api/cycles/{cycle_id}/partial-sell",
            json={"quantity": 1, "total_revenue_gp": "0"},
        )
        self.assertEqual(zero_revenue.status_code, 422)
        zero_decimal_revenue = self.client.post(
            f"/api/cycles/{cycle_id}/partial-sell",
            json={"quantity": 1, "total_revenue_gp": "0.0"},
        )
        self.assertEqual(zero_decimal_revenue.status_code, 422)
        negative_revenue = self.client.post(
            f"/api/cycles/{cycle_id}/partial-sell",
            json={"quantity": 1, "total_revenue_gp": "-1"},
        )
        self.assertEqual(negative_revenue.status_code, 422)
        first_sale = self.client.post(
            f"/api/cycles/{cycle_id}/partial-sell",
            json={"quantity": 1, "total_revenue_gp": "12.50"},
        )
        self.assertEqual(first_sale.status_code, 200, first_sale.text)
        first_sale_data = first_sale.json()
        self.assertEqual(first_sale_data["status"], "ACTIVE")
        self.assertEqual(first_sale_data["sold_quantity"], 1)
        self.assertEqual(Decimal(first_sale_data["actual_received_net_gp"]), Decimal("12.50"))
        self.assertEqual(Decimal(first_sale_data["sell_unit_price_gp"]), Decimal("12.50"))
        partially_sold_dashboard = self.client.get("/api/dashboard").json()
        partially_sold_account = next(
            account for account in partially_sold_dashboard["accounts"]
            if account["account_id"] == "main"
        )
        self.assertEqual(Decimal(partially_sold_account["free_budget_gp"]), Decimal("81.00"))

        last_sale = self.client.post(
            f"/api/cycles/{cycle_id}/partial-sell",
            json={"quantity": 2, "total_revenue_gp": "25.00"},
        )
        self.assertEqual(last_sale.status_code, 200, last_sale.text)
        last_sale_data = last_sale.json()
        self.assertEqual(last_sale_data["status"], "CLOSED_FULL")
        self.assertEqual(last_sale_data["sold_quantity"], 3)
        self.assertEqual(Decimal(last_sale_data["actual_received_net_gp"]), Decimal("37.50"))
        self.assertEqual(Decimal(last_sale_data["realized_profit_gp"]), Decimal("6.00"))
        self.assertIsNotNone(last_sale_data["closed_at"])
        closed_dashboard = self.client.get("/api/dashboard").json()
        closed_account = next(
            account for account in closed_dashboard["accounts"]
            if account["account_id"] == "main"
        )
        self.assertEqual(Decimal(closed_account["free_budget_gp"]), Decimal("100.00"))
        self.assertEqual(closed_account["occupied_slots"], 0)

    def test_refresh_enforces_cooldown_with_http_429(self) -> None:
        finished = Event()

        observed_scanners: list[list[str]] = []

        def completed_scan(scanners: list[str]) -> dict[str, str]:
            observed_scanners.append(scanners)
            finished.set()
            return {"status": "completed"}

        with (
            patch("tools.helm_dashboard._run_scan", side_effect=completed_scan),
            patch(
                "tools.helm_dashboard._refresh_monotonic_now",
                side_effect=[100.0, 159.0, 160.0],
            ),
        ):
            first = self.client.post(
                "/api/refresh",
                json={},
            )
            self.assertEqual(first.status_code, 202, first.text)
            self.assertTrue(finished.wait(timeout=2))
            future = helm_dashboard_module._refresh_future
            self.assertIsNotNone(future)
            for _ in range(200):
                if future.done():
                    break
                time.sleep(0.01)
            self.assertTrue(future.done())
            self.assertEqual(observed_scanners[0], ["crafting", "flipper"])
            refresh_status = self.client.get("/api/refresh").json()
            self.assertEqual(refresh_status["scanners"], ["crafting", "flipper"])
            self.assertEqual(refresh_status["completed_scanners"], ["crafting", "flipper"])

            cooldown = self.client.post(
                "/api/refresh",
                json={"scanners": ["flipper"]},
            )
            self.assertEqual(cooldown.status_code, 429, cooldown.text)
            self.assertEqual(cooldown.headers.get("Retry-After"), "1")

            after_cooldown = self.client.post(
                "/api/refresh",
                json={"scanners": ["flipper"]},
            )
            self.assertEqual(after_cooldown.status_code, 202, after_cooldown.text)
            after_future = helm_dashboard_module._refresh_future
            self.assertIsNotNone(after_future)
            for _ in range(200):
                if after_future.done():
                    break
                time.sleep(0.01)
            self.assertTrue(after_future.done())

    def test_helm_ui_exposes_fleet_freshness_and_manual_quick_actions(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        for fragment in (
            'id="fleetBar"',
            'id="dataFreshness"',
            "renderFleetHeader",
            "renderFreshness",
            "renderRefreshButton",
            "+ Zarejestruj BUY",
            "+ Zarejestruj SELL",
            "Ilość sprzedana",
            "Łączny wpływ netto GP otrzymany w grze",
            "cycle-close-help-note",
            "tap-to-copy",
            "Kopiuj plan",
            "MAX",
            "pointerdown",
            "cycleAccordionState",
            "cycleAge",
            'partial-sell-qty-',
        ):
            self.assertIn(fragment, response.text)

    def test_refresh_rejects_parallel_jobs(self) -> None:
        started = Event()
        release = Event()

        def blocked_scan(scanners: list[str]) -> dict[str, str]:
            started.set()
            release.wait(timeout=5)
            return {"status": "completed"}

        with patch("tools.helm_dashboard._run_scan", side_effect=blocked_scan):
            first = self.client.post(
                "/api/refresh",
                json={"scanners": ["crafting", "flipper"]},
            )
            self.assertEqual(first.status_code, 202)
            self.assertTrue(started.wait(timeout=2))
            second = self.client.post(
                "/api/refresh",
                json={"scanners": ["crafting"]},
            )
            release.set()
        self.assertEqual(second.status_code, 409)

    def test_dashboard_reads_market_history_database_read_only(self) -> None:
        with sqlite3.connect(self.history_db) as connection:
            connection.execute("CREATE TABLE price_history(timestamp TEXT NOT NULL)")
            connection.execute(
                "INSERT INTO price_history(timestamp) VALUES (?)",
                ("2026-11-20T08:00:00+00:00",),
            )
        response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200)
        history = response.json()["market_history"]
        self.assertEqual(history["status"], "ok")
        self.assertEqual(history["price_history_rows"], 1)
        self.assertEqual(history["last_price_at"], "2026-11-20T08:00:00+00:00")

    def test_dashboard_exposes_safe_market_history_sqlite_error(self) -> None:
        self.history_db.write_text("not a sqlite database", encoding="utf-8")
        response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200)
        history = response.json()["market_history"]
        self.assertEqual(history["status"], "unavailable")
        self.assertEqual(history["error_type"], "DatabaseError")
        self.assertEqual(history["sqlite_errorname"], "SQLITE_NOTADB")
        self.assertNotIn(str(self.history_db), response.text)

    def test_non_tailnet_client_is_rejected(self) -> None:
        outside = TestClient(app, client=("127.0.0.1", 12345))
        try:
            response = outside.get("/api/dashboard")
            partial_sell = outside.post(
                "/api/cycles/not-authorized/partial-sell",
                json={"quantity": 1, "total_revenue_gp": "100"},
            )
        finally:
            outside.close()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(partial_sell.status_code, 403)


    def test_manual_buy_api_validates_records_and_retries_idempotently(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-manual-buy",
            account_id="main",
            opportunity_id="flipper:api-manual-buy",
            scanner="flipper",
            item_id=911,
            item_name="Manual BUY API",
            quantity=2,
            predicted_cost_gp="20",
            predicted_profit_gp="10",
            sell_tax_percentage="0",
            started_at="2026-11-30T10:00:00Z",
        )
        payload = {
            "quantity": 1,
            "total_cost_gp": "0",
            "occurred_at": "2026-12-01T11:00:00+01:00",
            "reason": "Recovered receipt confirms a manual purchase.",
            "idempotency_key": "api-manual-buy-001",
        }
        created = self.client.post(
            "/api/cycles/api-manual-buy/manual-buy",
            json=payload,
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["filled_quantity"], 1)
        self.assertEqual(created.json()["actual_cost_gp"], "0")
        self.assertEqual(created.json()["cost_source"], "MANUAL_BUY")

        retried = self.client.post(
            "/api/cycles/api-manual-buy/manual-buy",
            json=payload,
        )
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["filled_quantity"], 1)
        with closing(sqlite3.connect(self.journal_db)) as connection:
            rows = connection.execute(
                """SELECT event_source,occurred_at,recorded_at,reason
                   FROM helm_flipper_buy_fills WHERE cycle_id='api-manual-buy'"""
            ).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "MANUAL_ENTRY")
        self.assertEqual(rows[0][1], "2026-12-01T10:00:00Z")
        self.assertTrue(rows[0][2].endswith("Z"))
        self.assertEqual(rows[0][3], payload["reason"])

        conflict = self.client.post(
            "/api/cycles/api-manual-buy/manual-buy",
            json={**payload, "reason": "Different receipt"},
        )
        self.assertEqual(conflict.status_code, 409, conflict.text)
        invalid = self.client.post(
            "/api/cycles/api-manual-buy/manual-buy",
            json={**payload, "occurred_at": "2026-12-01T11:00:00", "idempotency_key": "bad-time"},
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)

    def test_reconcile_buy_api_partial_unknown_complete_and_close_assertion(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-reconcile-buy",
            account_id="main",
            opportunity_id="flipper:api-reconcile-buy",
            scanner="flipper",
            item_id=912,
            item_name="Reconciliation API",
            quantity=3,
            predicted_cost_gp="30",
            predicted_profit_gp="15",
            sell_tax_percentage="0",
        )
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                """UPDATE helm_cycles SET filled_quantity=2,actual_cost_gp='10',
                   cost_source='UNKNOWN' WHERE cycle_id='api-reconcile-buy'"""
            )
        partial = {
            "quantity": 1,
            "total_cost_gp": "4",
            "reason": "Reconstructed from the archived purchase note.",
            "evidence": "ledger export 2026-12-01, record 42",
            "idempotency_key": "api-reconcile-1",
            "complete": False,
        }
        response = self.client.post(
            "/api/cycles/api-reconcile-buy/reconcile-buy",
            json=partial,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["cost_source"], "UNKNOWN")
        with closing(sqlite3.connect(self.journal_db)) as connection:
            row = connection.execute(
                """SELECT occurred_at,recorded_at,event_source,evidence
                   FROM helm_flipper_buy_fills WHERE cycle_id='api-reconcile-buy'"""
            ).fetchone()
        self.assertIsNone(row[0])
        self.assertTrue(row[1].endswith("Z"))
        self.assertEqual(row[2], "LEGACY_RECONCILIATION")
        self.assertEqual(row[3], partial["evidence"])

        blocked = self.client.post(
            "/api/cycles/api-reconcile-buy/close",
            json={
                "actual_received_net_gp": "20",
                "actual_cost_gp": "10",
                "status": "FULL",
            },
        )
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertEqual(
            get_helm_cycle("api-reconcile-buy", db_path=self.journal_db)["status"],
            "ACTIVE",
        )

        final = self.client.post(
            "/api/cycles/api-reconcile-buy/reconcile-buy",
            json={
                **partial,
                "quantity": 1,
                "total_cost_gp": "6",
                "idempotency_key": "api-reconcile-2",
                "complete": True,
            },
        )
        self.assertEqual(final.status_code, 200, final.text)
        self.assertEqual(final.json()["cost_source"], "FLIPPER_BUY_FILLS")
        self.assertEqual(final.json()["actual_cost_gp"], "10")

        mismatch = self.client.post(
            "/api/cycles/api-reconcile-buy/close",
            json={
                "actual_received_net_gp": "20",
                "actual_cost_gp": "11",
                "status": "FULL",
            },
        )
        self.assertEqual(mismatch.status_code, 422, mismatch.text)
        self.assertEqual(
            get_helm_cycle("api-reconcile-buy", db_path=self.journal_db)["status"],
            "ACTIVE",
        )
        closed = self.client.post(
            "/api/cycles/api-reconcile-buy/close",
            json={
                "actual_received_net_gp": "20",
                "actual_cost_gp": "10",
                "status": "FULL",
            },
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(closed.json()["status"], "CLOSED_FULL")


    def test_one_step_record_sale_endpoint_is_idempotent_and_auto_closes(self) -> None:
        journal_module.create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-sale-cycle",
            account_id="main",
            opportunity_id="flipper:api-sale",
            scanner="flipper",
            item_id=77,
            item_name="API sale item",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="30",
            sell_tax_percentage="5",
        )
        journal_module.add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-sale-cycle",
            quantity=2,
            total_cost_gp="100",
            idempotency_key="api-sale-buy",
        )
        payload = {
            "quantity": 2,
            "total_revenue_gp": "130",
            "idempotency_key": "api-sale-once",
        }

        response = self.client.post(
            "/api/cycles/api-sale-cycle/record-sale",
            json=payload,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "CLOSED_FULL")
        self.assertEqual(response.json()["actual_received_net_gp"], "130")
        self.assertEqual(response.json()["cogs_gp"], "100")
        self.assertEqual(response.json()["realized_profit_gp"], "30")

        retry = self.client.post(
            "/api/cycles/api-sale-cycle/record-sale",
            json=payload,
        )
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["sold_quantity"], 2)

        conflict = self.client.post(
            "/api/cycles/api-sale-cycle/record-sale",
            json={**payload, "total_revenue_gp": "131"},
        )
        self.assertEqual(conflict.status_code, 409)

        missing = self.client.post(
            "/api/cycles/missing-api-sale/record-sale",
            json=payload,
        )
        self.assertEqual(missing.status_code, 404)

        invalid_amount = self.client.post(
            "/api/cycles/api-sale-cycle/record-sale",
            json={**payload, "total_revenue_gp": "0", "idempotency_key": "api-sale-zero"},
        )
        self.assertEqual(invalid_amount.status_code, 422)

    def test_reopen_endpoint_restores_active_buy_phase_and_preserves_history(self) -> None:
        journal_module.create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="api-reopen-cycle",
            account_id="main",
            opportunity_id="flipper:api-reopen",
            scanner="flipper",
            item_id=78,
            item_name="API reopen item",
            quantity=2,
            predicted_cost_gp="100",
            predicted_profit_gp="30",
            sell_tax_percentage="5",
        )
        journal_module.add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="api-reopen-cycle",
            quantity=2,
            total_cost_gp="100",
            idempotency_key="api-reopen-buy",
        )
        journal_module.record_helm_cycle_sale(
            db_path=self.journal_db,
            cycle_id="api-reopen-cycle",
            quantity=2,
            total_revenue_gp="130",
            idempotency_key="api-reopen-sale",
        )

        response = self.client.post("/api/cycles/api-reopen-cycle/reopen")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "ACTIVE")
        self.assertEqual(response.json()["phase"], "BUY")
        self.assertIsNone(response.json()["closed_at"])
        self.assertEqual(response.json()["sold_quantity"], 2)
        self.assertEqual(response.json()["actual_received_net_gp"], "130")

        retry = self.client.post("/api/cycles/api-reopen-cycle/reopen")
        self.assertEqual(retry.status_code, 409)
        missing = self.client.post("/api/cycles/missing-api-reopen/reopen")
        self.assertEqual(missing.status_code, 404)



class HelmBindHostTests(unittest.TestCase):
    def test_prefers_tailscale_interface_address(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            interface = Path(temporary) / "tailscale0"
            interface.mkdir()
            def runner(*args: object, **kwargs: object) -> SimpleNamespace:
                return SimpleNamespace(stdout="100.101.12.34\n")

            host = resolve_bind_host(
                {"HELM_BIND_HOST": "100.110.1.2"},
                interface_path=interface,
                runner=runner,
            )
        self.assertEqual(host, "100.101.12.34")

    def test_validated_environment_fallback_is_used_without_interface(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            host = resolve_bind_host(
                {"HELM_BIND_HOST": "100.110.1.2"},
                interface_path=Path(temporary) / "missing",
            )
        self.assertEqual(host, "100.110.1.2")

    def test_wildcard_and_public_override_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing"
            for address in ("0.0.0.0", "192.0.2.10", "127.0.0.1"):
                with self.subTest(address=address), self.assertRaises(RuntimeError):
                    resolve_bind_host(
                        {"HELM_BIND_HOST": address},
                        interface_path=missing,
                    )

    def test_missing_interface_without_override_fails_closed(self) -> None:
        with (
            tempfile.TemporaryDirectory() as temporary,
            self.assertRaisesRegex(RuntimeError, "tailscale0"),
        ):
            resolve_bind_host({}, interface_path=Path(temporary) / "missing")



class HelmAnalyticsApiTests(unittest.TestCase):
    _NETWORK_FREE_LIFESPAN_TESTS = {
        "test_api_integer_payload_fields_reject_numeric_strings",
        "test_helm_ui_separates_predicted_and_actual_close_cost",
    }

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.helm_db = self.root / "helm.sqlite"
        self.journal_db = self.root / "journal.sqlite"
        self.environment = patch.dict(
            os.environ,
            {
                "HELM_DB_PATH": str(self.helm_db),
                "HELM_JOURNAL_DB_PATH": str(self.journal_db),
                "IDLECLANS_CACHE_DB": str(self.root / "cache.sqlite"),
                "MARKET_HISTORY_DB_PATH": str(self.root / "market_history.db"),
                "HELM_SYSTEMD_UNITS": "",
            },
        )
        self.environment.start()
        if self._testMethodName in self._NETWORK_FREE_LIFESPAN_TESTS:
            # These tests cover request validation and static HTML, not catalog synchronization.
            catalog_refresh_patch = patch.object(
                helm_dashboard_module,
                "_refresh_inventory_catalog",
                return_value=0,
            )
            catalog_refresh_patch.start()
            self.addCleanup(catalog_refresh_patch.stop)
        init_helm_storage(self.helm_db)
        init_helm_ledger(self.journal_db)
        self.client = TestClient(app, client=("100.100.0.1", 12345))
        self.client.__enter__()
        self.now = datetime.now(UTC).replace(microsecond=0)

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.environment.stop()
        self.temporary.cleanup()

    def _create_cycle(
        self,
        *,
        cycle_id: str,
        account_id: str,
        scanner: str,
        item_id: int,
        item_name: str,
        quantity: int,
        predicted_cost: str,
        predicted_profit: str,
        actual_cost: str,
        actual_received: str,
        age_days: int = 0,
        elapsed_hours: int = 1,
        reserved_slots: int = 1,
    ) -> None:
        closed_at = self.now - timedelta(days=age_days)
        started_at = closed_at - timedelta(hours=elapsed_hours)
        ingredient_item_id = item_id + 10000 if scanner == "crafting" else None
        ingredients = (
            [
                {
                    "item_id": ingredient_item_id,
                    "item_name": f"{item_name} ingredient",
                    "required_qty": quantity,
                    "qty_per_craft": "1",
                    "est_unit_buy_price_gp": str(Decimal(actual_cost) / Decimal(quantity)),
                }
            ]
            if ingredient_item_id is not None
            else None
        )
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id=cycle_id,
            account_id=account_id,
            opportunity_id=f"{scanner}:{cycle_id}",
            scanner=scanner,
            item_id=item_id,
            item_name=item_name,
            quantity=quantity,
            predicted_cost_gp=predicted_cost,
            predicted_profit_gp=predicted_profit,
            sell_tax_percentage="5",
            reserved_slots=reserved_slots,
            started_at=started_at.isoformat(),
            ingredients=ingredients,
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id=cycle_id,
            quantity=quantity,
            total_cost_gp=actual_cost,
            ingredient_item_id=ingredient_item_id,
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id=cycle_id,
            actual_received_net_gp=actual_received,
            actual_cost_gp=actual_cost,
            status="FULL",
            closed_at=closed_at.isoformat(),
        )

    def _seed_analytics(self) -> None:
        self._create_cycle(
            cycle_id="crafting-main",
            account_id="main",
            scanner="crafting",
            item_id=10,
            item_name="Iron bar",
            quantity=2,
            predicted_cost="100",
            predicted_profit="30",
            actual_cost="105",
            actual_received="140",
            elapsed_hours=2,
            reserved_slots=2,
        )
        self._create_cycle(
            cycle_id="flipper-alt1",
            account_id="alt1",
            scanner="flipper",
            item_id=20,
            item_name="Bronze sword",
            quantity=3,
            predicted_cost="200",
            predicted_profit="20",
            actual_cost="210",
            actual_received="250",
            elapsed_hours=1,
        )
        self._create_cycle(
            cycle_id="old-main",
            account_id="main",
            scanner="flipper",
            item_id=30,
            item_name="Old relic",
            quantity=1,
            predicted_cost="50",
            predicted_profit="10",
            actual_cost="50",
            actual_received="150",
            age_days=10,
        )
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="active-cycle",
            account_id="main",
            opportunity_id="flipper:active",
            scanner="flipper",
            item_id=40,
            item_name="Active item",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="5",
            sell_tax_percentage="5",
            started_at=self.now.isoformat(),
        )
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="skipped-cycle",
            account_id="alt2",
            opportunity_id="crafting:skipped",
            scanner="crafting",
            item_id=50,
            item_name="Skipped item",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="5",
            sell_tax_percentage="5",
            started_at=(self.now - timedelta(hours=50)).isoformat(),
        )
        skip_helm_cycle(
            db_path=self.journal_db,
            cycle_id="skipped-cycle",
            skipped_at=self.now.isoformat(),
        )

    def test_opportunity_cards_use_compact_shared_controls_and_account_actions(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.text

        self.assertIn('id="hideZeroVolume" type="checkbox" checked', html)
        self.assertIn("Ukryj 0 wolumenu", html)
        self.assertIn('let hideZeroVolume=true;', html)
        self.assertIn('!hideZeroVolume||item.scanner==="crafting"||hasPositiveVolume(item)', html)
        self.assertIn("compactTimestamp(item.captured_at)", html)
        self.assertIn('grid-template-columns:repeat(3,minmax(0,1fr))', html)
        self.assertIn('const accountLabels=accounts.map((account,index)=>accountDisplayName(account.account_id,account.label||("Konto "+(index+1))))', html)
        self.assertIn('const summary=add(card,"div","opportunity-summary")', html)
        self.assertIn('const controls=add(card,"div","opportunity-controls")', html)
        self.assertIn('const actions=add(card,"div","opportunity-actions")', html)
        self.assertIn('if(profitableEntries.length===0){', html)
        self.assertIn('button.setAttribute("aria-disabled",String(Boolean(reason)))', html)
        self.assertIn('"note opportunity-status"', html)
        self.assertIn('quantity.value=remembered?.quantity??String(Math.min(Math.max(1,defaultQuantity),Math.max(1,maxQuantity)))', html)
        self.assertIn('slots.value=remembered?.slots??"1";', html)
        self.assertNotIn("account-box", html)

    def test_vault_tab_uses_inline_svg_and_same_origin_api_only(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.text
        self.assertIn('data-tab="vault"', html)
        self.assertIn("Skarbiec Skippy'ego", html)
        self.assertIn("createElementNS(svgNamespace", html)
        self.assertIn('api("/api/analytics?', html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("https://", html)

    def test_helm_ui_separates_predicted_and_actual_close_cost(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.text
        self.assertIn("actualCost.readOnly=true;", html)
        self.assertIn(
            'actualCost.value=hasConfirmedActualCost?String(confirmedCostValue):"";',
            html,
        )
        self.assertIn("Potwierdzony koszt BUY z ledgeru GP", html)
        self.assertIn("Brak potwierdzonego kosztu w ledgerze", html)
        self.assertIn(
            "Zamknięcie zablokowane: wymagany jest kompletny i potwierdzony ledger BUY.",
            html,
        )
        self.assertIn("UNKNOWN lub niekompletny ledger blokuje zamknięcie", html)
        self.assertNotIn(
            'cycle.actual_cost_gp??cycle.predicted_cost_gp',
            html,
        )
        self.assertNotIn(
            'cycle.status==="SKIPPED"?"":cycle.predicted_cost_gp',
            html,
        )
        self.assertIn("brak potwierdzonego kosztu BUY", html)
        self.assertIn("Historyczny wynik (poza rzeczywistym PnL)", html)
        self.assertNotIn("podpowiedź, nie koszt rzeczywisty", html)
        self.assertIn("Wpływy bez COGS", html)
        self.assertIn("Bez COGS (poza PnL)", html)

    def test_analytics_aggregates_realized_values_and_operational_counts(self) -> None:
        self._seed_analytics()
        response = self.client.get("/api/analytics?period=7d")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        kpi = data["kpi"]
        self.assertEqual(kpi["closed_count"], 2)
        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("75"))
        self.assertEqual(Decimal(kpi["total_cost_gp"]), Decimal("315"))
        self.assertEqual(Decimal(kpi["total_revenue_gp"]), Decimal("390"))
        self.assertEqual(Decimal(kpi["total_net_proceeds_gp"]), Decimal("390"))
        self.assertEqual(Decimal(kpi["costed_net_proceeds_gp"]), Decimal("390"))
        self.assertEqual(Decimal(kpi["uncosted_net_proceeds_gp"]), Decimal("0"))
        self.assertEqual(kpi["costed_cycles_count"], 2)
        self.assertEqual(kpi["uncosted_cycles_count"], 0)
        self.assertEqual(kpi["missing_proceeds_count"], 0)
        self.assertEqual(kpi["total_closed_count"], 2)
        self.assertEqual(Decimal(kpi["cost_coverage_by_count_pct"]), Decimal("100.00"))
        self.assertEqual(Decimal(kpi["cost_coverage_by_proceeds_pct"]), Decimal("100.00"))
        self.assertEqual(Decimal(kpi["weighted_roi_pct"]), Decimal("23.81"))
        self.assertEqual(Decimal(kpi["avg_gp_per_slot_hour"]), Decimal("15.00"))
        self.assertEqual(Decimal(kpi["avg_cycle_hours"]), Decimal("1.50"))
        self.assertEqual(Decimal(kpi["win_rate_pct"]), Decimal("100.00"))
        self.assertEqual(Decimal(kpi["forecast_accuracy_pct"]), Decimal("150.00"))
        self.assertEqual(
            data["operational_counts"],
            {"open_count": 1, "skipped_count": 1, "forecast_only_count": 0},
        )
        self.assertEqual(data["by_source"]["CRAFTING"]["cycles_count"], 1)
        self.assertEqual(data["by_source"]["FLIPPER"]["cycles_count"], 1)
        self.assertEqual(
            Decimal(data["by_source"]["CRAFTING"]["net_profit_gp"]),
            Decimal("35"),
        )
        self.assertEqual(data["by_account"][0]["account_id"], "main")
        self.assertEqual(data["by_account"][1]["account_id"], "alt1")
        self.assertEqual(data["by_account"][2]["account_id"], "alt2")
        self.assertEqual(
            [item["item_name"] for item in data["top_items"]],
            ["Bronze sword", "Iron bar"],
        )
        self.assertEqual(data["top_items"][0]["total_qty"], 3)
        self.assertEqual(len(data["daily_series"]), 7)
        self.assertEqual(
            Decimal(data["daily_series"][-1]["cumulative_net_gp"]),
            Decimal("75"),
        )

    def test_analytics_period_and_account_filters_are_applied(self) -> None:
        self._seed_analytics()
        seven_days = self.client.get("/api/analytics?period=7d").json()
        all_time = self.client.get("/api/analytics?period=all").json()
        self.assertEqual(seven_days["kpi"]["closed_count"], 2)
        self.assertEqual(all_time["kpi"]["closed_count"], 3)
        self.assertEqual(all_time["kpi"]["total_closed_count"], 3)
        self.assertEqual(Decimal(all_time["kpi"]["total_net_proceeds_gp"]), Decimal("540"))
        self.assertEqual(Decimal(all_time["kpi"]["total_net_profit_gp"]), Decimal("175"))
        account = self.client.get(
            "/api/analytics?period=30d&account_id=alt1"
        )
        self.assertEqual(account.status_code, 200, account.text)
        account_data = account.json()
        self.assertEqual(account_data["kpi"]["closed_count"], 1)
        self.assertEqual(
            Decimal(account_data["kpi"]["total_net_profit_gp"]),
            Decimal("40"),
        )
        self.assertEqual(account_data["by_account"][0]["cycles_count"], 0)
        self.assertEqual(account_data["by_account"][1]["cycles_count"], 1)
        self.assertEqual(account_data["by_account"][2]["cycles_count"], 0)

    def test_analytics_daily_buckets_use_warsaw_calendar_dates(self) -> None:
        create_helm_cycle(
            db_path=self.journal_db,
            cycle_id="warsaw-midnight",
            account_id="main",
            opportunity_id="flipper:warsaw-midnight",
            scanner="flipper",
            item_id=88,
            item_name="Warsaw midnight item",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="0",
            started_at="2026-11-27T22:30:00Z",
        )
        add_helm_cycle_partial_fill(
            db_path=self.journal_db,
            cycle_id="warsaw-midnight",
            quantity=1,
            total_cost_gp="10",
        )
        close_helm_cycle(
            db_path=self.journal_db,
            cycle_id="warsaw-midnight",
            actual_received_net_gp="12",
            actual_cost_gp="10",
            status="FULL",
            closed_at="2026-11-27T23:30:00Z",
        )
        fixed_now_utc = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return fixed_now_utc.astimezone(tz) if tz is not None else fixed_now_utc.replace(tzinfo=None)

        with patch.object(helm_dashboard_module, "datetime", FrozenDateTime):
            response = self.client.get("/api/analytics?period=7d")

        self.assertEqual(response.status_code, 200, response.text)
        daily = {row["date"]: row for row in response.json()["daily_series"]}
        self.assertEqual(daily["2026-11-27"]["daily_net_gp"], "0")
        self.assertEqual(daily["2026-11-27"]["daily_net_proceeds_gp"], "0")
        self.assertEqual(daily["2026-11-28"]["daily_net_gp"], "2")
        self.assertEqual(daily["2026-11-28"]["daily_net_proceeds_gp"], "12")
        self.assertEqual(response.json()["daily_series"][-1]["date"], "2026-11-28")

    def test_api_integer_payload_fields_reject_numeric_strings(self) -> None:
        cases = (
            (
                "/api/opportunities/quote",
                {"opportunity_id": "flipper:test", "account_id": "main", "quantity": "1"},
            ),
            (
                "/api/cycles",
                {"opportunity_id": "flipper:test", "account_id": "main", "quantity": "1"},
            ),
            (
                "/api/cycles",
                {"opportunity_id": "flipper:test", "account_id": "main", "quantity": 1, "reserved_slots": "1"},
            ),
            ("/api/cycles/missing/sell", {"quantity": "1", "sell_price_gp": "10"}),
            ("/api/accounts/main", {"budget_gp": "100", "max_slots": "6"}),
            ("/api/accounts/main", {"budget_gp": "100", "free_slots": "6"}),
        )
        for path, payload in cases:
            with self.subTest(path=path, payload=payload):
                response = self.client.request(
                    "PUT" if path.startswith("/api/accounts/") else "POST",
                    path,
                    json=payload,
                )
                self.assertEqual(response.status_code, 422, response.text)

    def test_analytics_rejects_invalid_filters(self) -> None:
        invalid_period = self.client.get("/api/analytics?period=14d")
        invalid_account = self.client.get("/api/analytics?account_id=unknown")
        self.assertEqual(invalid_period.status_code, 422)
        self.assertEqual(invalid_account.status_code, 422)

    def test_analytics_empty_state_has_zero_realized_metrics(self) -> None:
        response = self.client.get("/api/analytics?period=30d")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["kpi"]["closed_count"], 0)
        self.assertEqual(data["kpi"]["total_closed_count"], 0)
        self.assertEqual(data["kpi"]["costed_cycles_count"], 0)
        self.assertEqual(data["kpi"]["uncosted_cycles_count"], 0)
        self.assertEqual(data["kpi"]["missing_proceeds_count"], 0)
        self.assertEqual(Decimal(data["kpi"]["total_net_proceeds_gp"]), Decimal("0"))
        self.assertEqual(Decimal(data["kpi"]["total_net_profit_gp"]), Decimal("0"))
        self.assertIsNone(data["kpi"]["cost_coverage_by_count_pct"])
        self.assertIsNone(data["kpi"]["cost_coverage_by_proceeds_pct"])
        self.assertIsNone(data["kpi"]["weighted_roi_pct"])
        self.assertEqual(
            data["operational_counts"],
            {"open_count": 0, "skipped_count": 0, "forecast_only_count": 0},
        )
        self.assertEqual(len(data["daily_series"]), 30)



    def test_analytics_gp_per_slot_hour_excludes_cycles_with_missing_slot_hours(self) -> None:
        self._seed_analytics()
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET slot_hours=NULL WHERE cycle_id=?",
                ("crafting-main",),
            )

        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        kpi = data["kpi"]

        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("175"))
        self.assertEqual(Decimal(kpi["avg_gp_per_slot_hour"]), Decimal("70.00"))
        self.assertEqual(kpi["slot_hours_eligible_cycles_count"], 2)
        self.assertEqual(kpi["slot_hours_missing_cycles_count"], 1)
        self.assertFalse(kpi["gp_per_slot_hour_sample_complete"])

        crafting = data["by_source"]["CRAFTING"]
        flipper = data["by_source"]["FLIPPER"]
        self.assertIsNone(crafting["avg_gp_per_slot_hour"])
        self.assertEqual(crafting["slot_hours_missing_cycles_count"], 1)
        self.assertEqual(Decimal(flipper["avg_gp_per_slot_hour"]), Decimal("70.00"))
        self.assertTrue(flipper["gp_per_slot_hour_sample_complete"])

        main = next(row for row in data["by_account"] if row["account_id"] == "main")
        iron_bar = next(item for item in data["top_items"] if item["item_name"] == "Iron bar")
        self.assertEqual(main["slot_hours_missing_cycles_count"], 1)
        self.assertEqual(main["avg_gp_per_slot_hour"], "100.00")
        self.assertEqual(iron_bar["slot_hours_missing_cycles_count"], 1)
        self.assertIsNone(iron_bar["avg_gp_per_slot_hour"])

    def test_analytics_gp_per_slot_hour_all_complete_sample(self) -> None:
        self._seed_analytics()
        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        kpi = response.json()["kpi"]

        self.assertEqual(kpi["slot_hours_eligible_cycles_count"], 3)
        self.assertEqual(kpi["slot_hours_missing_cycles_count"], 0)
        self.assertTrue(kpi["gp_per_slot_hour_sample_complete"])
        self.assertEqual(Decimal(kpi["avg_gp_per_slot_hour"]), Decimal("29.17"))

    def test_analytics_gp_per_slot_hour_known_zero_is_complete_and_adds_profit(self) -> None:
        self._seed_analytics()
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                "UPDATE helm_cycles SET slot_hours='0' WHERE cycle_id=?",
                ("crafting-main",),
            )

        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        kpi = data["kpi"]

        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("175"))
        self.assertEqual(Decimal(kpi["avg_gp_per_slot_hour"]), Decimal("87.50"))
        self.assertEqual(kpi["slot_hours_eligible_cycles_count"], 3)
        self.assertEqual(kpi["slot_hours_missing_cycles_count"], 0)
        self.assertTrue(kpi["gp_per_slot_hour_sample_complete"])

        crafting = data["by_source"]["CRAFTING"]
        self.assertEqual(crafting["slot_hours_eligible_cycles_count"], 1)
        self.assertEqual(crafting["slot_hours_missing_cycles_count"], 0)
        self.assertTrue(crafting["gp_per_slot_hour_sample_complete"])
        self.assertIsNone(crafting["avg_gp_per_slot_hour"])

    def test_analytics_gp_per_slot_hour_all_missing_sample(self) -> None:
        self._seed_analytics()
        with closing(sqlite3.connect(self.journal_db)) as connection, connection:
            connection.execute(
                """
                UPDATE helm_cycles
                SET slot_hours=NULL
                WHERE status IN ('CLOSED_FULL', 'CLOSED_PARTIAL')
                  AND cogs_gp IS NOT NULL
                  AND actual_received_net_gp IS NOT NULL
                """
            )

        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        kpi = response.json()["kpi"]

        self.assertEqual(Decimal(kpi["total_net_profit_gp"]), Decimal("175"))
        self.assertIsNone(kpi["avg_gp_per_slot_hour"])
        self.assertEqual(kpi["slot_hours_eligible_cycles_count"], 0)
        self.assertEqual(kpi["slot_hours_missing_cycles_count"], 3)
        self.assertFalse(kpi["gp_per_slot_hour_sample_complete"])

    def test_analytics_gp_per_slot_hour_empty_sample_is_not_complete(self) -> None:
        response = self.client.get("/api/analytics?period=all")
        self.assertEqual(response.status_code, 200, response.text)
        kpi = response.json()["kpi"]

        self.assertEqual(kpi["slot_hours_eligible_cycles_count"], 0)
        self.assertEqual(kpi["slot_hours_missing_cycles_count"], 0)
        self.assertIsNone(kpi["avg_gp_per_slot_hour"])
        self.assertFalse(kpi["gp_per_slot_hour_sample_complete"])

def test_analytics_normalizes_legacy_account_aliases_without_duplicate_buckets(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    helm_db = tmp_path / "helm.sqlite"
    journal_db = tmp_path / "journal.sqlite"
    monkeypatch.setenv("HELM_DB_PATH", str(helm_db))
    monkeypatch.setenv("HELM_JOURNAL_DB_PATH", str(journal_db))
    monkeypatch.setenv("IDLECLANS_CACHE_DB", str(tmp_path / "cache.sqlite"))
    monkeypatch.setenv("MARKET_HISTORY_DB_PATH", str(tmp_path / "market_history.db"))
    monkeypatch.setenv("HELM_SYSTEMD_UNITS", "")
    init_helm_storage(helm_db)
    init_helm_ledger(journal_db)

    with sqlite3.connect(helm_db) as connection:
        connection.executemany(
            "INSERT INTO helm_accounts "
            "(account_id,label,max_slots,free_slots,budget_gp) VALUES (?,?,?,?,?)",
            [
                ("account_1", "Konto 1 — Główne / Premium", 6, 6, "0"),
                ("account_2", "Konto 2 — Alt 1 / Free", 3, 3, "0"),
                ("account_3", "Konto 3 — Alt 2 / Free", 3, 3, "0"),
            ],
        )

    now = datetime.now(UTC).replace(microsecond=0)
    cycles = (
        ("legacy-account-1", "account_1", "10", "20"),
        ("legacy-account-2", "account_2", "100", "130"),
        ("legacy-account-3", "account_3", "200", "250"),
    )
    for cycle_id, account_id, cost, received in cycles:
        create_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            account_id=account_id,
            opportunity_id=f"flipper:{cycle_id}",
            scanner="flipper",
            item_id=100,
            item_name="Legacy alias test item",
            quantity=1,
            predicted_cost_gp=cost,
            predicted_profit_gp="20",
            sell_tax_percentage="5",
            started_at=(now - timedelta(hours=1)).isoformat(),
        )
        add_helm_cycle_partial_fill(
            db_path=journal_db,
            cycle_id=cycle_id,
            quantity=1,
            total_cost_gp=cost,
        )
        close_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            actual_received_net_gp=received,
            actual_cost_gp=cost,
            status="FULL",
            closed_at=now.isoformat(),
        )

    with TestClient(app, client=("100.100.0.1", 12345)) as client:
        response = client.get("/api/analytics?period=all")
        assert response.status_code == 200, response.text
        data = response.json()
        assert [row["account_id"] for row in data["by_account"]] == [
            "main",
            "alt1",
            "alt2",
        ]
        assert len(data["by_account"]) == 3
        assert [row["cycles_count"] for row in data["by_account"]] == [1, 1, 1]
        assert [Decimal(row["net_profit_gp"]) for row in data["by_account"]] == [
            Decimal("10"),
            Decimal("30"),
            Decimal("50"),
        ]

        filtered = client.get("/api/analytics?period=all&account_id=alt2")
        assert filtered.status_code == 200, filtered.text
        filtered_data = filtered.json()
        assert filtered_data["kpi"]["closed_count"] == 1
        assert [row["cycles_count"] for row in filtered_data["by_account"]] == [0, 0, 1]

        label_filter = client.get("/api/analytics?period=all&account_id=Konto%203")
        assert label_filter.status_code == 200, label_filter.text
        assert label_filter.json()["kpi"]["closed_count"] == 1


class HelmInventoryAggregateApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.helm_db = self.root / "helm.sqlite"
        self.journal_db = self.root / "journal.sqlite"
        self.cache_db = self.root / "cache.sqlite"
        self.history_db = self.root / "market_history.db"
        self.environment = patch.dict(
            os.environ,
            {
                "HELM_DB_PATH": str(self.helm_db),
                "HELM_JOURNAL_DB_PATH": str(self.journal_db),
                "IDLECLANS_CACHE_DB": str(self.cache_db),
                "MARKET_HISTORY_DB_PATH": str(self.history_db),
                "HELM_SYSTEMD_UNITS": "",
            },
        )
        self.environment.start()
        self.now = datetime.now(UTC).replace(microsecond=0)
        init_helm_storage(self.helm_db)
        init_inventory(self.helm_db)
        init_helm_ledger(self.journal_db)
        init_market_cache(self.cache_db)
        save_tax(self.cache_db, "0")
        self.catalog_refresh_patch = patch.object(
            helm_dashboard_module, "_refresh_inventory_catalog", return_value=0
        )
        self.market_refresh_patch = patch.object(
            helm_dashboard_module, "_refresh_inventory_market_data", return_value=0
        )
        self.catalog_refresh_patch.start()
        self.market_refresh_patch.start()
        self.client = TestClient(app, client=("100.100.0.1", 12345))
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.market_refresh_patch.stop()
        self.catalog_refresh_patch.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def _add_item(
        self,
        *,
        item_id: int,
        name: str,
        quantity: int,
        bid_price: int,
        history_base: int | None,
    ) -> None:
        upsert_inventory(self.helm_db, item_id, name, quantity)
        captured_at = self.now.isoformat()
        bids_json = f'[{{"price":"{bid_price}","quantity":"{quantity}"}}]'
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "INSERT INTO helm_item_catalog "
                "(item_id,item_name,tradeable,discontinued,updated_at) VALUES(?,?,1,0,?) "
                "ON CONFLICT(item_id) DO UPDATE SET item_name=excluded.item_name,"
                "tradeable=excluded.tradeable,discontinued=excluded.discontinued,"
                "updated_at=excluded.updated_at",
                (item_id, name, captured_at),
            )
            connection.execute(
                "INSERT INTO helm_inventory_books(item_id,bids_json,asks_json,captured_at) "
                "VALUES(?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET "
                "bids_json=excluded.bids_json,asks_json=excluded.asks_json,"
                "captured_at=excluded.captured_at",
                (item_id, bids_json, "[]", captured_at),
            )
        if history_base is None:
            return
        history = parse_trade_history(
            [{"itemId": item_id, "timestamp": (self.now - timedelta(minutes=30)).isoformat(),
              "averagePrice": history_base, "tradeVolume": 100,
              "lowesSellPrice": history_base + 1, "highestSellPrice": history_base + 10}],
            item_id, period="1d", available_at=self.now,
        )
        save_trade_history(self.cache_db, history)

    def _inventory_payload(self) -> dict[str, Any]:
        response = self.client.get("/api/inventory")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_inventory_upsert_recomputes_values_without_changing_sales_or_realized_gp(self) -> None:
        item_id = 900010
        self._add_item(
            item_id=item_id,
            name="Correctable ore",
            quantity=2,
            bid_price=10,
            history_base=100,
        )
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "UPDATE helm_inventory_books SET bids_json=? WHERE item_id=?",
                ('[{"price":"10","quantity":"100"}]', item_id),
            )

        sale = self.client.post(
            "/api/inventory/sell",
            json={"item_id": item_id, "quantity_sold": 1, "net_total_gp": "25"},
        )
        self.assertEqual(sale.status_code, 200, sale.text)
        after_sale = self._inventory_payload()
        self.assertEqual(after_sale["realized_gp"], "25")
        unit_reference = Decimal(after_sale["items"][0]["historical_bucket_mean_net_gp"])

        correction = self.client.post(
            "/api/inventory/upsert",
            json={"item_id": item_id, "item_name": "Correctable ore", "quantity": 4},
        )
        self.assertEqual(correction.status_code, 200, correction.text)
        corrected = self._inventory_payload()
        self.assertEqual(corrected["items"][0]["quantity"], 4)
        self.assertEqual(corrected["net_now_gp"], "40")
        self.assertEqual(
            Decimal(corrected["estimated_patient_net_gp"]),
            unit_reference * 4,
        )
        self.assertNotIn("patience_gp", corrected)
        self.assertEqual(corrected["realized_gp"], "25")

        zero = self.client.post(
            "/api/inventory/upsert",
            json={"item_id": item_id, "item_name": "Correctable ore", "quantity": 0},
        )
        self.assertEqual(zero.status_code, 200, zero.text)
        emptied = self._inventory_payload()
        self.assertEqual(emptied["items"], [])
        self.assertEqual(emptied["net_now_gp"], "0")
        self.assertEqual(emptied["estimated_patient_net_gp"], "0")
        self.assertEqual(emptied["estimated_patient_net_gp"], "0")
        self.assertEqual(emptied["realized_gp"], "25")
        with sqlite3.connect(self.helm_db) as connection:
            inventory_row = connection.execute(
                "SELECT 1 FROM player_inventory WHERE item_id=?", (item_id,)
            ).fetchone()
            sales = connection.execute(
                "SELECT quantity_sold,net_total_gp,undone_at "
                "FROM player_inventory_sales WHERE item_id=?",
                (item_id,),
            ).fetchall()
        self.assertIsNone(inventory_row)
        self.assertEqual(len(sales), 1)
        self.assertEqual(tuple(sales[0]), (1, "25", None))

    def test_inventory_upsert_rejects_negative_and_non_integer_quantities(self) -> None:
        for quantity in (-1, 1.5):
            with self.subTest(quantity=quantity):
                response = self.client.post(
                    "/api/inventory/upsert",
                    json={"item_id": 900011, "item_name": "Invalid quantity", "quantity": quantity},
                )
                self.assertEqual(response.status_code, 422, response.text)
        with sqlite3.connect(self.helm_db) as connection:
            row = connection.execute(
                "SELECT 1 FROM player_inventory WHERE item_id=?", (900011,)
            ).fetchone()
        self.assertIsNone(row)

    def test_inventory_quantity_correction_preserves_fail_closed_p75_until_incomplete_item_is_zeroed(self) -> None:
        self._add_item(
            item_id=900012,
            name="Known history",
            quantity=2,
            bid_price=10,
            history_base=100,
        )
        self._add_item(
            item_id=900013,
            name="Missing history",
            quantity=3,
            bid_price=20,
            history_base=None,
        )
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "UPDATE helm_inventory_books SET bids_json=? WHERE item_id=?",
                ('[{"price":"10","quantity":"100"}]', 900012),
            )
            connection.execute(
                "UPDATE helm_inventory_books SET bids_json=? WHERE item_id=?",
                ('[{"price":"20","quantity":"100"}]', 900013),
            )

        initial = self._inventory_payload()
        self.assertIsNone(initial["estimated_patient_net_gp"])
        self.assertNotIn("patience_gp", initial)
        self.assertEqual(initial["net_now_gp"], "80")

        correction = self.client.post(
            "/api/inventory/upsert",
            json={"item_id": 900012, "item_name": "Known history", "quantity": 4},
        )
        self.assertEqual(correction.status_code, 200, correction.text)
        still_incomplete = self._inventory_payload()
        self.assertIsNone(still_incomplete["estimated_patient_net_gp"])
        self.assertNotIn("patience_gp", still_incomplete)
        self.assertEqual(still_incomplete["net_now_gp"], "100")

        remove_unknown = self.client.post(
            "/api/inventory/upsert",
            json={"item_id": 900013, "item_name": "Missing history", "quantity": 0},
        )
        self.assertEqual(remove_unknown.status_code, 200, remove_unknown.text)
        complete = self._inventory_payload()
        self.assertEqual(len(complete["items"]), 1)
        self.assertEqual(complete["items"][0]["item_id"], 900012)
        self.assertEqual(complete["net_now_gp"], "40")
        self.assertIsNotNone(complete["estimated_patient_net_gp"])
        self.assertIsNotNone(complete["estimated_patient_net_gp"])

    def test_inventory_aggregates_are_zero_for_empty_inventory(self) -> None:
        payload = self._inventory_payload()
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["estimated_patient_net_gp"], "0")
        self.assertNotIn("patience_gp", payload)
        self.assertEqual(payload["net_now_gp"], "0")

    def test_inventory_aggregates_sum_complete_p75_values_with_decimal(self) -> None:
        self._add_item(
            item_id=900001,
            name="P75 complete one",
            quantity=2,
            bid_price=10,
            history_base=100,
        )
        self._add_item(
            item_id=900002,
            name="P75 complete two",
            quantity=3,
            bid_price=20,
            history_base=200,
        )
        payload = self._inventory_payload()
        self.assertEqual(payload["estimated_patient_net_gp"], "800")
        self.assertNotIn("patience_gp", payload)
        self.assertEqual(payload["net_now_gp"], "80")

    def test_inventory_missing_one_p75_invalidates_aggregates_not_current_value(self) -> None:
        self._add_item(
            item_id=900001,
            name="P75 present",
            quantity=2,
            bid_price=10,
            history_base=100,
        )
        self._add_item(
            item_id=900002,
            name="P75 missing",
            quantity=3,
            bid_price=20,
            history_base=None,
        )
        payload = self._inventory_payload()
        self.assertIsNone(payload["estimated_patient_net_gp"])
        self.assertNotIn("patience_gp", payload)
        self.assertEqual(payload["net_now_gp"], "80")

    def test_inventory_unavailable_history_invalidates_all_p75_aggregates(self) -> None:
        self._add_item(
            item_id=900001,
            name="History unavailable one",
            quantity=2,
            bid_price=10,
            history_base=None,
        )
        self._add_item(
            item_id=900002,
            name="History unavailable two",
            quantity=3,
            bid_price=20,
            history_base=None,
        )
        payload = self._inventory_payload()
        self.assertFalse(self.history_db.exists())
        self.assertIsNone(payload["estimated_patient_net_gp"])
        self.assertNotIn("patience_gp", payload)
        self.assertEqual(payload["net_now_gp"], "80")


    def test_refresh_state_schema_migration_preserves_existing_rows(self) -> None:
        legacy_db = self.root / "legacy-cache.sqlite"
        with sqlite3.connect(legacy_db) as connection:
            connection.execute(
                "CREATE TABLE helm_inventory_refresh_state ("
                "item_id INTEGER NOT NULL,"
                "resource TEXT NOT NULL CHECK(resource IN ('book','history')),"
                "status TEXT NOT NULL CHECK(status IN ('OK','RETRY_WAIT')),"
                "consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK(consecutive_failures >= 0),"
                "last_attempt_at TEXT NOT NULL,next_retry_at TEXT NULL,error_type TEXT NULL,"
                "PRIMARY KEY(item_id,resource))"
            )
            connection.execute(
                "INSERT INTO helm_inventory_refresh_state VALUES(?,?,?,?,?,?,?)",
                (901001, "book", "RETRY_WAIT", 3, self.now.isoformat(),
                 (self.now + timedelta(minutes=5)).isoformat(), "RateLimited"),
            )

        init_market_cache(legacy_db)

        with sqlite3.connect(legacy_db) as connection:
            row = connection.execute(
                "SELECT status,consecutive_failures,last_attempt_at,next_retry_at,error_type "
                "FROM helm_inventory_refresh_state WHERE item_id=901001 AND resource='book'"
            ).fetchone()
            self.assertIn(
                "'IN_PROGRESS'",
                connection.execute(
                    "SELECT sql FROM sqlite_master WHERE name='helm_inventory_refresh_state'"
                ).fetchone()[0],
            )
            connection.execute(
                "UPDATE helm_inventory_refresh_state SET status='IN_PROGRESS' "
                "WHERE item_id=901001 AND resource='book'"
            )
        self.assertEqual(row[0], "RETRY_WAIT")
        self.assertEqual(row[1], 3)
        self.assertEqual(row[2], self.now.isoformat())
        self.assertEqual(row[3], (self.now + timedelta(minutes=5)).isoformat())
        self.assertEqual(row[4], "RateLimited")

    def test_invalid_cached_book_side_is_invalid_and_fail_closed(self) -> None:
        item_id = 901002
        self._add_item(
            item_id=item_id, name="Malformed book", quantity=3,
            bid_price=10, history_base=100,
        )
        with sqlite3.connect(self.cache_db) as connection:
            connection.execute(
                "UPDATE helm_inventory_books SET bids_json=?,asks_json=? WHERE item_id=?",
                ('[null]', '[{"price":"20","quantity":"100"}]', item_id),
            )

        item = next(
            row for row in self._inventory_payload()["items"]
            if row["item_id"] == item_id
        )
        self.assertEqual(item["book_status"], "invalid")
        self.assertNotIn(item["recommended_action"], {"SELL_NOW", "LIST_AND_WAIT"})
        self.assertIsNone(item["covered_quantity"])

    def test_invalid_book_refresh_preserves_last_good_snapshot(self) -> None:
        item_id = 901003
        self._add_item(
            item_id=item_id, name="Refresh malformed book", quantity=3,
            bid_price=10, history_base=100,
        )
        with sqlite3.connect(self.cache_db) as connection:
            before = connection.execute(
                "SELECT bids_json,asks_json,captured_at FROM helm_inventory_books "
                "WHERE item_id=?", (item_id,)
            ).fetchone()
        invalid_payload = {
            "itemId": item_id,
            "highestBuyPricesWithVolume": [None],
            "lowestSellPricesWithVolume": [{"key": "20", "value": "100"}],
        }

        with patch.object(
            helm_dashboard_module, "get_json", return_value=invalid_payload
        ):
            refreshed = helm_dashboard_module._refresh_inventory_book(
                item_id, current=self.now + timedelta(seconds=1),
                session=MagicMock(), limiter=MagicMock(),
                helm_db=str(self.helm_db), cache_db=str(self.cache_db),
                send_alerts=False,
            )

        self.assertFalse(refreshed)
        with sqlite3.connect(self.cache_db) as connection:
            after = connection.execute(
                "SELECT bids_json,asks_json,captured_at FROM helm_inventory_books "
                "WHERE item_id=?", (item_id,)
            ).fetchone()
            state = connection.execute(
                "SELECT status,error_type FROM helm_inventory_refresh_state "
                "WHERE item_id=? AND resource='book'", (item_id,)
            ).fetchone()
        self.assertEqual(tuple(after), tuple(before))
        self.assertEqual(tuple(state), ("RETRY_WAIT", "InvalidResponse"))
        item = next(
            row for row in self._inventory_payload()["items"]
            if row["item_id"] == item_id
        )
        self.assertEqual(item["book_status"], "stale")
        self.assertNotIn(item["recommended_action"], {"SELL_NOW", "LIST_AND_WAIT"})

    def test_invalid_only_history_payload_preserves_last_good_history_and_retries(self) -> None:
        item_id = 901004
        self._add_item(
            item_id=item_id, name="Malformed history", quantity=2,
            bid_price=10, history_base=100,
        )
        with sqlite3.connect(self.cache_db) as connection:
            before = connection.execute(
                "SELECT status,fetched_at,row_count FROM helm_inventory_history_state "
                "WHERE item_id=?", (item_id,)
            ).fetchone()
            bucket_count = connection.execute(
                "SELECT COUNT(*) FROM helm_inventory_trade_buckets WHERE item_id=?",
                (item_id,),
            ).fetchone()[0]

        observed_status: list[str] = []
        def inspect_progress(
            session: object,
            *,
            base_url: str,
            path: str,
            request_limiter: object,
            retry_on_rate_limit: bool,
        ) -> list[object]:
            self.assertFalse(retry_on_rate_limit)
            with sqlite3.connect(self.cache_db) as connection:
                row = connection.execute(
                    "SELECT status FROM helm_inventory_refresh_state "
                    "WHERE item_id=? AND resource='history'", (item_id,)
                ).fetchone()
            observed_status.append(str(row[0]))
            return [{}]

        with patch.object(
            helm_dashboard_module, "get_json", side_effect=inspect_progress
        ):
            refreshed = helm_dashboard_module._refresh_inventory_history(
                item_id, current=self.now + timedelta(seconds=30),
                session=MagicMock(), limiter=MagicMock(),
                cache_db=str(self.cache_db),
            )

        self.assertFalse(refreshed)
        self.assertEqual(observed_status, ["IN_PROGRESS"])
        with sqlite3.connect(self.cache_db) as connection:
            after = connection.execute(
                "SELECT status,fetched_at,row_count FROM helm_inventory_history_state "
                "WHERE item_id=?", (item_id,)
            ).fetchone()
            after_bucket_count = connection.execute(
                "SELECT COUNT(*) FROM helm_inventory_trade_buckets WHERE item_id=?",
                (item_id,),
            ).fetchone()[0]
            retry_state = connection.execute(
                "SELECT status,error_type,consecutive_failures "
                "FROM helm_inventory_refresh_state WHERE item_id=? AND resource='history'",
                (item_id,),
            ).fetchone()
        self.assertEqual(after[0], "ERROR")
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertEqual(after_bucket_count, bucket_count)
        self.assertEqual(tuple(retry_state), ("RETRY_WAIT", "InvalidResponse", 1))

    def test_empty_history_payload_remains_valid_missing_data(self) -> None:
        item_id = 901005
        self._add_item(
            item_id=item_id, name="Empty history", quantity=1,
            bid_price=10, history_base=100,
        )
        with patch.object(helm_dashboard_module, "get_json", return_value=[]):
            refreshed = helm_dashboard_module._refresh_inventory_history(
                item_id, current=self.now + timedelta(seconds=10),
                session=MagicMock(), limiter=MagicMock(),
                cache_db=str(self.cache_db),
            )
        self.assertTrue(refreshed)
        parsed = parse_trade_history([], item_id, available_at=self.now)
        self.assertEqual(parsed["status"], "MISSING")
        self.assertEqual(parsed["invalid_row_count"], 0)
        with sqlite3.connect(self.cache_db) as connection:
            state = connection.execute(
                "SELECT status,consecutive_failures FROM helm_inventory_refresh_state "
                "WHERE item_id=? AND resource='history'", (item_id,)
            ).fetchone()
            history = connection.execute(
                "SELECT status FROM helm_inventory_history_state WHERE item_id=?",
                (item_id,),
            ).fetchone()
        self.assertEqual(tuple(state), ("OK", 0))
        self.assertEqual(history[0], "MISSING")

    def test_refresh_candidate_backoff_counts_positions_not_resources(self) -> None:
        item_id = 901006
        future = (self.now + timedelta(minutes=2)).isoformat()
        state = {
            "status": "RETRY_WAIT",
            "next_retry_at": future,
            "error_type": "RateLimited",
        }
        candidates, skipped = helm_dashboard_module._inventory_refresh_candidates(
            [(item_id, 1)],
            {item_id: (self.now - timedelta(minutes=10)).isoformat()},
            {item_id: ("ERROR", (self.now - timedelta(hours=7)).isoformat())},
            {(item_id, "book"): state, (item_id, "history"): state},
            now=self.now,
            force=False,
        )
        self.assertEqual(candidates, [])
        self.assertEqual(skipped, 1)

    def test_refresh_telemetry_counts_positions_consistently(self) -> None:
        refresh_worker = self.market_refresh_patch.temp_original
        self.market_refresh_patch.stop()
        try:
            for index in range(5):
                upsert_inventory(
                    self.helm_db, 901100 + index,
                    f"Pending item {index}", 1,
                )
            with (
                patch.object(helm_dashboard_module, "get_json", return_value=[]),
                patch.object(helm_dashboard_module, "inventory_replace_item_catalog"),
                patch.object(helm_dashboard_module, "_refresh_inventory_book", return_value=True),
                patch.object(helm_dashboard_module, "_refresh_inventory_history", return_value=True),
            ):
                updated = refresh_worker(now=self.now)
        finally:
            self.market_refresh_patch.start()

        metrics = helm_dashboard_module.INVENTORY_REFRESH_LAST_METRICS
        self.assertEqual(updated, 4)
        self.assertEqual(metrics["batch_size"], 4)
        self.assertEqual(metrics["pending"], 1)
        self.assertEqual(metrics["refreshed"], 4)
        self.assertEqual(metrics["failed"], 0)


if __name__ == "__main__":
    unittest.main()
