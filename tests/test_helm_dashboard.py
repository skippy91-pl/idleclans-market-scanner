"""HELM API, C-lite, ledger, SQLite telemetry and Tailscale boundary tests."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from idleclans_market_flipper.crafting_fast_scan import SQLiteMarketCache
from idleclans_market_flipper.journal import (
    close_helm_cycle,
    create_helm_cycle,
    get_helm_cycle,
    init_helm_ledger,
    list_helm_cycles,
    mark_stale_helm_cycles,
)
from tools.helm_dashboard import app, calculate_c_lite
from tools.helm_dashboard_server import resolve_bind_host
from tools.helm_dashboard_storage import (
    cache_telemetry,
    init_helm_storage,
    list_accounts,
    recent_scan_runs,
    save_scan_run,
    update_account,
    update_scan_run_metrics,
)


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
            "visible_ask_levels": [{"price": "10", "quantity": "10"}],
            "visible_bid_levels": [{"price": "15", "quantity": "10"}],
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

    def test_flipper_c_lite_selects_profit_peak_before_loss_making_book_depth(self) -> None:
        account = update_account(
            "main", budget_gp="100000", free_slots=6, db_path=self.helm_db
        )
        opportunity = {
            "scanner": "flipper",
            "sell_tax_percentage": "5",
            "visible_ask_levels": [
                {"price": "10", "quantity": "200"},
                {"price": "15", "quantity": "800"},
            ],
            "visible_bid_levels": [
                {"price": "20", "quantity": "200"},
                {"price": "10", "quantity": "800"},
            ],
        }
        result = calculate_c_lite(opportunity, account)
        self.assertEqual(result["max_qty"], 1000)
        self.assertEqual(result["optimal_qty"], 200)
        self.assertEqual(Decimal(result["optimal_invested_gp"]), Decimal("2000"))
        self.assertEqual(Decimal(result["optimal_net_profit_gp"]), Decimal("1800"))
        self.assertEqual(Decimal(result["max_net_profit_gp"]), Decimal("-2600"))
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
            "visible_bid_levels": [{"price": "9", "quantity": "5"}],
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
        with patch(
            "tools.helm_dashboard._crafting_quote",
            side_effect=lambda row, quantity: (
                Decimal(quantity) * Decimal("30"),
                Decimal(quantity) * Decimal("10"),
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

        with patch("tools.helm_dashboard._crafting_quote", side_effect=quote):
            result = calculate_c_lite(opportunity, account)
        self.assertEqual(result["max_qty"], 3)
        self.assertEqual(result["optimal_qty"], 2)
        self.assertEqual(Decimal(result["optimal_invested_gp"]), Decimal("20"))
        self.assertEqual(Decimal(result["optimal_net_profit_gp"]), Decimal("25"))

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
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="actual-cost-cycle",
            actual_received_net_gp="1250.00",
            actual_cost_gp="1100.00",
            status="FULL",
            closed_at="2026-11-18T12:00:00+00:00",
        )
        self.assertEqual(closed["predicted_cost_gp"], "1000.00")
        self.assertEqual(closed["actual_cost_gp"], "1100.00")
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
            opportunity_id="crafting:zero",
            scanner="crafting",
            item_id=None,
            item_name="Zero forecast recipe",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="0",
            sell_tax_percentage="0",
            started_at="2026-11-20T10:00:00+00:00",
        )
        closed = close_helm_cycle(
            db_path=self.database,
            cycle_id="partial-zero",
            actual_received_net_gp="10",
            actual_cost_gp="0",
            status="PARTIAL",
            closed_at="2026-11-20T10:00:00+00:00",
        )
        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
        self.assertEqual(closed["actual_cost_gp"], "0")
        self.assertEqual(closed["realized_profit_gp"], "10")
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

    def test_stale_ledger_validation_and_non_stale_cycle(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="fresh",
            account_id="main",
            opportunity_id="fresh",
            scanner="flipper",
            item_id=1,
            item_name="Fresh",
            quantity=1,
            predicted_cost_gp="1",
            predicted_profit_gp="1",
            sell_tax_percentage="0",
            started_at="2026-11-20T10:00:00+00:00",
        )
        with self.assertRaises(ValueError):
            mark_stale_helm_cycles(
                db_path=self.database,
                older_than_hours=0,
                now="2026-11-20T10:00:00+00:00",
            )
        self.assertEqual(
            mark_stale_helm_cycles(
                db_path=self.database,
                older_than_hours=48,
                now="2026-11-20T11:00:00+00:00",
            ),
            0,
        )
        self.assertEqual(list_helm_cycles(self.database, limit=0)[0]["status"], "ACTIVE")
        with self.assertRaises(ValueError):
            get_helm_cycle("unknown", db_path=self.database)

    def test_unattended_cycle_becomes_skipped_not_realized(self) -> None:
        create_helm_cycle(
            db_path=self.database,
            cycle_id="cycle-stale",
            account_id="alt1",
            opportunity_id="crafting:run:0",
            scanner="crafting",
            item_id=None,
            item_name="Test recipe",
            quantity=1,
            predicted_cost_gp="10",
            predicted_profit_gp="2",
            sell_tax_percentage="5",
            started_at="2026-11-18T10:00:00+00:00",
        )
        changed = mark_stale_helm_cycles(
            db_path=self.database,
            older_than_hours=48,
            now="2026-11-20T10:00:01+00:00",
        )
        self.assertEqual(changed, 1)
        self.assertEqual(get_helm_cycle("cycle-stale", db_path=self.database)["status"], "SKIPPED")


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
                    "visible_ask_levels": [{"price": "10", "quantity": "5"}],
                    "visible_bid_levels": [{"price": "15", "quantity": "5"}],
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

    def test_dashboard_read_does_not_issue_game_http_requests(self) -> None:
        with patch("requests.Session.request", side_effect=AssertionError("unexpected game HTTP")):
            response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["opportunities"]), 1)
        self.assertEqual(payload["accounts"][0]["account_id"], "main")
        self.assertEqual(payload["accounts"][0]["max_slots"], 6)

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
        closed = self.client.post(
            f"/api/cycles/{cycle_id}/close",
            json={"actual_received_net_gp": "80.00", "actual_cost_gp": "60.00", "status": "FULL"},
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(closed.json()["status"], "CLOSED_FULL")
        self.assertEqual(closed.json()["predicted_cost_gp"], "50")
        self.assertEqual(closed.json()["actual_cost_gp"], "60.00")
        self.assertEqual(Decimal(closed.json()["realized_profit_gp"]), Decimal("20.00"))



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
                        {"price": "10", "quantity": "1"},
                        {"price": "15", "quantity": "4"},
                    ],
                    "visible_bid_levels": [
                        {"price": "20", "quantity": "1"},
                        {"price": "10", "quantity": "4"},
                    ],
                }
            ],
            db_path=self.helm_db,
            captured_at="2026-11-20T08:01:00+00:00",
        )
        dashboard = self.client.get("/api/dashboard").json()
        sizing = dashboard["opportunities"][0]["sizing"]["main"]
        self.assertEqual(sizing["max_qty"], 5)
        self.assertEqual(sizing["optimal_qty"], 1)
        self.assertEqual(Decimal(sizing["optimal_net_profit_gp"]), Decimal("9"))

        opportunity_id = dashboard["opportunities"][0]["opportunity_id"]
        unprofitable = self.client.post(
            "/api/cycles",
            json={
                "opportunity_id": opportunity_id,
                "account_id": "main",
                "quantity": sizing["max_qty"],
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

    def test_non_tailnet_client_is_rejected(self) -> None:
        outside = TestClient(app, client=("127.0.0.1", 12345))
        try:
            response = outside.get("/api/dashboard")
        finally:
            outside.close()
        self.assertEqual(response.status_code, 403)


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


if __name__ == "__main__":
    unittest.main()
