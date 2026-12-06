"""Regression tests for the HELM Decimal and financial aggregation contract."""

from __future__ import annotations

import decimal
import json
import unittest

from idleclans_market_flipper import journal as journal_module
from tools import helm_dashboard as helm_dashboard_module


class HelmDecimalContractTests(unittest.TestCase):
    def test_decimal_inputs_preserve_all_supplied_digits_and_json_strings(self) -> None:
        raw = "123456789012345678901234567890.123456789012345678901234567890"
        expected = decimal.Decimal(raw)
        self.assertEqual(journal_module._decimal(raw, field="cost"), expected)
        self.assertEqual(helm_dashboard_module._decimal(raw, "cost"), expected)
        self.assertEqual(helm_dashboard_module._safe_json({"cost": expected}), {"cost": raw})

    def test_runtime_decimal_context_is_explicitly_documented_default(self) -> None:
        self.assertEqual(decimal.getcontext().prec, 28)
        self.assertEqual(decimal.getcontext().rounding, decimal.ROUND_HALF_EVEN)

    def test_flipper_sold_and_remaining_cost_reconcile_for_periodic_ratio(self) -> None:
        source_cost = decimal.Decimal("10.12345678901234567890123456789")
        row = {"ingredients_json": None}
        sold_cost = journal_module._allocate_helm_close_cost(
            row, source_cost, sold_quantity=1, max_output_quantity=3
        )
        remaining_cost = source_cost - sold_cost
        self.assertEqual(sold_cost + remaining_cost, source_cost)
        self.assertEqual(
            journal_module._allocate_helm_close_cost(
                row, source_cost, sold_quantity=3, max_output_quantity=3
            ),
            source_cost,
        )

    def test_crafting_component_and_finished_inventory_reconcile_after_partial_sale(self) -> None:
        row = {
            "ingredients_json": json.dumps(
                [{"item_id": 7, "required_qty": 3, "qty_per_craft": "1"}]
            ),
            "quantity": 3,
            "filled_quantity": 2,
        }
        progress = {7: (3, decimal.Decimal("10"))}
        source_cost = decimal.Decimal("10")
        consumed_cost = journal_module._component_cogs_consumed(row, progress)
        sold_cost = journal_module._allocate_helm_close_cost(
            row,
            consumed_cost,
            sold_quantity=1,
            max_output_quantity=2,
            component_progress=progress,
        )
        component_inventory = source_cost - consumed_cost
        finished_goods_inventory = consumed_cost - sold_cost
        self.assertEqual(
            sold_cost + component_inventory + finished_goods_inventory,
            source_cost,
        )
        self.assertEqual(
            journal_module._allocate_helm_close_cost(
                row,
                consumed_cost,
                sold_quantity=2,
                max_output_quantity=2,
                component_progress=progress,
            ),
            consumed_cost,
        )


class HelmAnalyticsContractTests(unittest.TestCase):
    accounts = [
        {"account_id": "main", "label": "Main"},
        {"account_id": "alt1", "label": "Alt 1"},
        {"account_id": "alt2", "label": "Alt 2"},
    ]

    @staticmethod
    def cycle(
        *,
        cycle_id: str,
        account_id: str,
        scanner: str,
        item_id: int,
        item_name: str,
        cogs: str | None,
        proceeds: str | None,
        forecast: str = "5",
        slot_hours: str | None = "1",
    ) -> dict[str, object]:
        return {
            "cycle_id": cycle_id,
            "account_id": account_id,
            "scanner": scanner,
            "item_id": item_id,
            "item_name": item_name,
            "status": "CLOSED_FULL",
            "started_at": "2026-12-05T10:00:00Z",
            "closed_at": "2026-12-05T12:00:00Z",
            "actual_cost_gp": "999",
            "cogs_gp": cogs,
            "actual_received_net_gp": proceeds,
            "predicted_profit_gp": forecast,
            "slot_hours": slot_hours,
            "quantity": 1,
        }

    def build(self, rows: list[dict[str, object]]) -> dict[str, object]:
        return helm_dashboard_module._build_analytics(
            rows=rows,  # type: ignore[arg-type]
            accounts=self.accounts,
            period="all",
            account_id="all",
        )

    def test_legacy_crafting_proceeds_without_cogs_remain_uncosted(self) -> None:
        data = self.build(
            [
                self.cycle(
                    cycle_id="legacy-crafting",
                    account_id="main",
                    scanner="crafting",
                    item_id=701,
                    item_name="Legacy Crafting",
                    cogs=None,
                    proceeds="120",
                    forecast="80",
                )
            ]
        )
        kpi = data["kpi"]
        self.assertEqual(kpi["total_closed_count"], 1)
        self.assertEqual(kpi["costed_cycles_count"], 0)
        self.assertEqual(kpi["uncosted_cycles_count"], 1)
        self.assertEqual(decimal.Decimal(kpi["total_net_proceeds_gp"]), decimal.Decimal("120"))
        self.assertEqual(decimal.Decimal(kpi["total_net_profit_gp"]), decimal.Decimal("0"))
        self.assertEqual(decimal.Decimal(kpi["total_cost_gp"]), decimal.Decimal("0"))

    def test_analytics_aggregates_are_additive_across_sources_accounts_items_and_days(self) -> None:
        data = self.build(
            [
                self.cycle(
                    cycle_id="flipper",
                    account_id="main",
                    scanner="flipper",
                    item_id=711,
                    item_name="Flipper item",
                    cogs="10",
                    proceeds="20",
                    forecast="5",
                    slot_hours="2",
                ),
                self.cycle(
                    cycle_id="crafting",
                    account_id="alt1",
                    scanner="crafting",
                    item_id=712,
                    item_name="Crafting item",
                    cogs="30",
                    proceeds="50",
                    forecast="15",
                    slot_hours="3",
                ),
            ]
        )
        kpi = data["kpi"]
        total_proceeds = decimal.Decimal(kpi["total_net_proceeds_gp"])
        total_profit = decimal.Decimal(kpi["total_net_profit_gp"])
        self.assertEqual(
            sum((decimal.Decimal(g["total_net_proceeds_gp"]) for g in data["by_source"].values()), decimal.Decimal("0")),
            total_proceeds,
        )
        self.assertEqual(
            sum((decimal.Decimal(g["total_net_proceeds_gp"]) for g in data["by_account"]), decimal.Decimal("0")),
            total_proceeds,
        )
        self.assertEqual(
            sum((decimal.Decimal(i["total_net_proceeds_gp"]) for i in data["top_items"]), decimal.Decimal("0")),
            total_proceeds,
        )
        self.assertEqual(
            sum((decimal.Decimal(g["net_profit_gp"]) for g in data["by_source"].values()), decimal.Decimal("0")),
            total_profit,
        )
        self.assertEqual(
            decimal.Decimal(data["daily_series"][-1]["cumulative_net_proceeds_gp"]),
            total_proceeds,
        )

    def test_uncosted_proceeds_do_not_enter_profit_roi_or_productivity_kpis(self) -> None:
        data = self.build(
            [
                self.cycle(
                    cycle_id="costed",
                    account_id="main",
                    scanner="flipper",
                    item_id=721,
                    item_name="Costed",
                    cogs="10",
                    proceeds="20",
                    forecast="5",
                    slot_hours="2",
                ),
                self.cycle(
                    cycle_id="uncosted",
                    account_id="alt1",
                    scanner="crafting",
                    item_id=722,
                    item_name="Uncosted",
                    cogs=None,
                    proceeds="1000",
                    forecast="999",
                    slot_hours="1",
                ),
            ]
        )
        kpi = data["kpi"]
        self.assertEqual(decimal.Decimal(kpi["total_net_proceeds_gp"]), decimal.Decimal("1020"))
        self.assertEqual(decimal.Decimal(kpi["total_net_profit_gp"]), decimal.Decimal("10"))
        self.assertEqual(decimal.Decimal(kpi["total_cost_gp"]), decimal.Decimal("10"))
        self.assertEqual(decimal.Decimal(kpi["weighted_roi_pct"]), decimal.Decimal("100.00"))
        self.assertEqual(decimal.Decimal(kpi["avg_gp_per_slot_hour"]), decimal.Decimal("5.00"))
        self.assertEqual(decimal.Decimal(kpi["win_rate_pct"]), decimal.Decimal("100.00"))
        self.assertEqual(decimal.Decimal(kpi["forecast_accuracy_pct"]), decimal.Decimal("200.00"))
        self.assertEqual(kpi["uncosted_cycles_count"], 1)

    def test_existing_analytics_response_keys_remain_available(self) -> None:
        data = self.build(
            [
                self.cycle(
                    cycle_id="compat",
                    account_id="main",
                    scanner="flipper",
                    item_id=731,
                    item_name="Compatibility",
                    cogs="10",
                    proceeds="20",
                )
            ]
        )
        kpi = data["kpi"]
        for key in (
            "total_net_profit_gp",
            "total_cost_gp",
            "total_revenue_gp",
            "weighted_roi_pct",
            "closed_count",
            "avg_gp_per_slot_hour",
            "win_rate_pct",
            "forecast_accuracy_pct",
        ):
            self.assertIn(key, kpi)
        self.assertIn("total_net_proceeds_gp", kpi)
        self.assertIn("uncosted_net_proceeds_gp", kpi)


if __name__ == "__main__":
    unittest.main()
