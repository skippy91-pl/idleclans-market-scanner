"""Unit tests for safe multi-batch Crafting Discord embeds."""

import unittest
from decimal import Decimal
from unittest.mock import MagicMock

from idleclans_market_flipper.crafting_arbitrage import (
    CraftingArbitrageResult,
    CraftingVariantResult,
)
from idleclans_market_flipper.crafting_discord import (
    BATCH_SIZES,
    MAX_EMBED_CHARACTERS,
    MAX_EMBEDS_PER_MESSAGE,
    _chunk_embeds,
    _discord_ranking_key,
    _format_gp,
    _format_pct,
    _format_qty,
    build_crafting_depth_payloads,
    send_crafting_depth_payloads,
)
from idleclans_market_flipper.discord import DiscordDeliveryError


def make_result(
    recipe_id: str,
    flag: str,
    *,
    gp_per_hour: float | None = 100.0,
    net_profit: float | None = 500.0,
    net_profit_instant: float | None = 450.0,
    q_max_buy: int = 100,
    q_max_sell: int = 80,
    q_max_instant: int = 80,
    gp_per_hour_status: str | None = "ok",
    reason: str | None = None,
) -> CraftingArbitrageResult:
    variant = CraftingVariantResult(
        mode="instant",
        ingredient_cost=100.0,
        crafting_fee=0.0,
        gross_revenue=700.0,
        tax_cost=7.0,
        net_revenue=693.0,
        net_profit=500.0,
        roi_pct=500.0,
        gp_per_hour=100.0,
        average_buy_price=100.0,
        sale_price=700.0,
        feasible=flag == "GREEN",
        reason=reason,
    )
    return CraftingArbitrageResult(
        recipe_id=recipe_id,
        output_name=f"{recipe_id.replace('_', ' ').title()} output",
        target_crafts=50,
        max_producible_crafts=q_max_instant,
        bottleneck_item="Iron bar",
        instant=variant,
        passive=variant,
        net_profit=net_profit if flag == "GREEN" else None,
        roi_pct=500.0 if flag == "GREEN" else None,
        gp_per_hour=gp_per_hour if flag == "GREEN" else None,
        feasible=flag == "GREEN",
        reason=reason,
        best_path="expanded" if flag != "RED" else None,
        total_craft_time_seconds=18.0 if flag == "GREEN" else None,
        flag=flag,  # type: ignore[arg-type]
        gp_per_hour_status=gp_per_hour_status,  # type: ignore[arg-type]
        bottleneck_side="sell" if flag == "YELLOW" else "buy",
        q_max_buy=q_max_buy,
        q_max_sell=q_max_sell,
        q_max_instant=q_max_instant,
        gross_instant=700.0,
        net_profit_instant=net_profit_instant,
    )


class CraftingDiscordFormattingTests(unittest.TestCase):
    def test_formatters_handle_values_and_missing_or_invalid_inputs(self):
        self.assertEqual(_format_gp(12345), "12\u00a0345 GP")
        self.assertEqual(_format_gp(12345.5), "12\u00a0345,5 GP")
        self.assertEqual(_format_gp(None), "n/d")
        self.assertEqual(_format_gp(True), "n/d")
        self.assertEqual(_format_gp(float("inf")), "n/d")
        self.assertEqual(_format_pct(12.345), "12,35%")
        self.assertEqual(_format_pct(None), "n/d")
        self.assertEqual(_format_qty(10000), "10\u00a0000")
        self.assertEqual(_format_qty(0), "0")
        self.assertEqual(_format_qty(-1), "n/d")
        self.assertEqual(_format_qty(True), "n/d")
        self.assertEqual(_format_qty(1.5), "n/d")

    def test_discord_ranking_is_status_aware_and_deterministic(self):
        rows = [
            make_result("yellow", "YELLOW", q_max_instant=40),
            make_result("red", "RED", q_max_instant=20),
            make_result("green_slow", "GREEN", gp_per_hour=10),
            make_result("green_fast", "GREEN", gp_per_hour=1000),
        ]
        ordered = sorted(rows, key=_discord_ranking_key)
        self.assertEqual(
            [row.recipe_id for row in ordered],
            ["green_fast", "green_slow", "yellow", "red"],
        )


class CraftingDiscordEmbedTests(unittest.TestCase):
    def test_yellow_reports_gross_and_instant_net_without_full_profit_or_hourly(self):
        result = make_result("partial", "YELLOW")
        embeds = _chunk_embeds(
            [result], batch_size=50, tax_rate=Decimal("0.01")
        )
        field_value = embeds[0]["fields"][0]["value"]

        self.assertIn("gross_instant:", field_value)
        self.assertIn("net_profit_instant:", field_value)
        self.assertNotIn("net_profit:", field_value)
        self.assertNotIn("GP/h", field_value)
        self.assertIn("Limit SELL: 80", field_value)

    def test_red_reports_limits_and_bottleneck_without_profit_metrics(self):
        result = make_result(
            "blocked",
            "RED",
            q_max_buy=12,
            q_max_sell=90,
            q_max_instant=12,
            reason="insufficient_ask:Iron bar",
        )
        embeds = _chunk_embeds([result], batch_size=100, tax_rate=0.01)
        field_value = embeds[0]["fields"][0]["value"]

        self.assertIn("Limit BUY: 12", field_value)
        self.assertIn("Limit SELL: 90", field_value)
        self.assertIn("Wąskie gardło: Iron bar (buy)", field_value)
        self.assertIn("insufficient_ask", field_value)
        self.assertNotIn("gross_instant", field_value)
        self.assertNotIn("net_profit", field_value)
        self.assertNotIn("GP/h", field_value)

    def test_green_reports_profit_and_handles_zero_time_as_instant_craft(self):
        result = make_result(
            "instant",
            "GREEN",
            gp_per_hour=None,
            gp_per_hour_status="instant_craft",
        )
        embeds = _chunk_embeds([result], batch_size=500, tax_rate=0.01)
        field_value = embeds[0]["fields"][0]["value"]

        self.assertIn("net_profit: 500 GP", field_value)
        self.assertIn("GP/h: n/d (instant_craft)", field_value)
        self.assertIn("ROI: 500%", field_value)

    def test_default_chunk_size_is_12_fields_and_discord_field_limits_hold(self):
        rows = [make_result(f"green_{index}", "GREEN") for index in range(13)]
        embeds = _chunk_embeds(rows, batch_size=50, tax_rate=0.01)

        self.assertEqual(len(embeds), 2)
        self.assertEqual([len(embed["fields"]) for embed in embeds], [12, 1])
        for embed in embeds:
            self.assertLessEqual(len(embed["fields"]), 12)
            self.assertLessEqual(
                sum(
                    len(field["name"]) + len(field["value"])
                    for field in embed["fields"]
                )
                + len(embed["title"])
                + len(embed["description"])
                + len(embed["footer"]["text"]),
                MAX_EMBED_CHARACTERS,
            )

    def test_empty_batch_and_unknown_flag_fail_closed_to_red(self):
        empty = _chunk_embeds([], batch_size=50, tax_rate=0.01)
        self.assertIn("brak danych", empty[0]["title"])

        unknown = make_result("unknown", "RED")
        unknown = unknown.__class__(
            **{
                **unknown.__dict__,
                "flag": None,
                "net_profit": 999999.0,
                "gp_per_hour": 999999.0,
            }
        )
        rendered = _chunk_embeds([unknown], batch_size=50, tax_rate=0.01)
        text = rendered[0]["fields"][0]["value"]
        self.assertNotIn("net_profit", text)
        self.assertNotIn("GP/h", text)

    def test_invalid_chunk_and_tax_options_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "max_per_embed"):
            _chunk_embeds([], batch_size=50, tax_rate=0.01, max_per_embed=0)
        with self.assertRaisesRegex(ValueError, "tax_rate"):
            _chunk_embeds([], batch_size=50, tax_rate=2.0)
        with self.assertRaisesRegex(ValueError, "batch_size"):
            _chunk_embeds([], batch_size=0, tax_rate=0.01)

    def test_all_batches_are_split_by_discord_embed_and_aggregate_character_limits(self):
        rows = [make_result(f"recipe_{index}", "GREEN") for index in range(168)]
        batch_results = {size: rows for size in BATCH_SIZES}
        payloads = build_crafting_depth_payloads(
            batch_results, tax_rate=Decimal("0.01")
        )

        self.assertGreater(len(payloads), 1)
        seen_titles: set[str] = set()
        for payload in payloads:
            self.assertLessEqual(len(payload["embeds"]), MAX_EMBEDS_PER_MESSAGE)
            self.assertEqual(payload["allowed_mentions"], {"parse": []})
            total = 0
            for embed in payload["embeds"]:
                seen_titles.add(embed["title"])
                total += len(embed["title"]) + len(embed["description"])
                total += len(embed["footer"]["text"])
                total += sum(
                    len(field["name"]) + len(field["value"])
                    for field in embed.get("fields", [])
                )
            self.assertLessEqual(total, MAX_EMBED_CHARACTERS)
        self.assertTrue(any("batch 50" in title for title in seen_titles))
        self.assertTrue(any("batch 100" in title for title in seen_titles))
        self.assertTrue(any("batch 500" in title for title in seen_titles))

    def test_batch_contract_requires_exact_50_100_500_grid(self):
        with self.assertRaisesRegex(ValueError, "exactly"):
            build_crafting_depth_payloads(
                {50: [], 100: []}, tax_rate=Decimal("0.01")
            )

    def test_sender_validates_all_payloads_before_posting(self):
        session = MagicMock()
        response = MagicMock()
        response.raise_for_status.return_value = None
        session.post.return_value = response
        payloads = build_crafting_depth_payloads(
            {size: [make_result("sample", "GREEN")] for size in BATCH_SIZES},
            tax_rate=Decimal("0.01"),
        )
        send_crafting_depth_payloads(
            session,
            "https://discord.com/api/webhooks/test/token",
            payloads,
        )
        self.assertEqual(session.post.call_count, len(payloads))

    def test_sender_rejects_noncanonical_webhook_before_post(self):
        session = MagicMock()
        payloads = build_crafting_depth_payloads(
            {size: [] for size in BATCH_SIZES}, tax_rate=Decimal("0.01")
        )
        with self.assertRaises(DiscordDeliveryError):
            send_crafting_depth_payloads(
                session, "http://example.com/webhook", payloads
            )
        session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
