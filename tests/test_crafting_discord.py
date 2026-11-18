"""Unit tests for safe multi-batch Crafting Discord embeds."""

import unittest
from dataclasses import replace
from decimal import Decimal
from unittest.mock import MagicMock, patch

import requests

from idleclans_market_flipper.crafting_arbitrage import (
    CraftingArbitrageResult,
    CraftingVariantResult,
    evaluate_recipes_multi_batch,
)
from idleclans_market_flipper.crafting_discord import (
    BATCH_SIZES,
    MAX_EMBED_CHARACTERS,
    MAX_EMBEDS_PER_MESSAGE,
    _as_decimal,
    _chunk_embeds,
    _discord_ranking_key,
    _embed_character_count,
    _format_gp,
    _format_pct,
    _format_qty,
    _render_result_field,
    _safe_int,
    _status,
    _validate_discord_payload,
    _validate_embed,
    build_crafting_depth_payloads,
    send_crafting_depth_payloads,
)
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    RecipeIngredient,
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
    def test_decimal_parser_covers_supported_and_rejected_value_types(self):
        self.assertEqual(_as_decimal(Decimal("1.25")), Decimal("1.25"))
        self.assertEqual(_as_decimal(1.25), Decimal("1.25"))
        self.assertEqual(_as_decimal(125), Decimal("125"))
        self.assertEqual(_as_decimal("12.5"), Decimal("12.5"))
        self.assertIsNone(_as_decimal("not-a-number"))
        self.assertIsNone(_as_decimal(object()))
        self.assertIsNone(_as_decimal(True))
        self.assertIsNone(_as_decimal(Decimal("NaN")))
        self.assertIsNone(_as_decimal(float("nan")))

    def test_safe_int_and_ranking_handle_missing_metrics_and_bad_limits(self):
        green = replace(
            make_result("missing_green", "GREEN"),
            gp_per_hour=None,
            net_profit=None,
        )
        yellow = replace(
            make_result("missing_yellow", "YELLOW"),
            q_max_instant=True,
            net_profit_instant=None,
        )
        red = replace(
            make_result("missing_red", "RED"),
            q_max_buy=None,
            q_max_sell=False,
        )

        self.assertEqual(_safe_int(None), 0)
        self.assertEqual(_safe_int(True), 0)
        self.assertEqual(_safe_int(12), 12)
        self.assertEqual(_status(green), "GREEN")
        self.assertEqual(_status(yellow), "YELLOW")
        self.assertEqual(_status(red), "RED")
        self.assertEqual(len(sorted([yellow, red, green], key=_discord_ranking_key)), 3)

    def test_decimal_parser_and_numeric_formatters_do_not_confuse_missing_with_zero(self):
        self.assertEqual(_format_gp("0"), "0 GP")
        self.assertEqual(_format_pct(Decimal("0")), "0%")
        self.assertEqual(_format_gp("bad"), "n/d")
        self.assertEqual(_format_pct(float("nan")), "n/d")

    def test_formatters_handle_values_and_missing_or_invalid_inputs(self):
        self.assertEqual(_format_gp(12345), "12\u00a0345 GP")
        self.assertEqual(_format_gp(12345.5), "12\u00a0345,5 GP")
        self.assertEqual(_format_gp(None), "n/d")
        self.assertEqual(_format_gp(True), "n/d")
        self.assertEqual(_format_gp(float("inf")), "n/d")
        self.assertEqual(_format_pct(12.346), "12,35%")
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
        self.assertIn(
            "sprzedaż BID limit: 80 (wąskie gardło: Iron bar)",
            field_value,
        )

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
        self.assertIn("GP/h: n/a (instant craft)", field_value)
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
        batch_results = dict.fromkeys(BATCH_SIZES, rows)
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

    def test_rendering_truncates_long_untrusted_names_bottlenecks_and_reasons(self):
        result = replace(
            make_result("long_recipe", "RED", reason="r" * 500),
            output_name="",
            bottleneck_item="B" * 300,
            bottleneck_side=None,
        )
        rendered = _render_result_field(result, 1, "RED")

        self.assertLessEqual(len(rendered["name"]), 256)
        self.assertLessEqual(len(rendered["value"]), 1024)
        self.assertTrue(rendered["name"].startswith("1. long_recipe"))
        self.assertIn("n/d", rendered["value"])
        self.assertIn("…", rendered["value"])

    def test_chunking_splits_long_rows_to_respect_embed_character_budget(self):
        rows = [
            replace(
                make_result(f"recipe_{index}", "RED", reason="R" * 240),
                output_name="Long output name " * 12,
                bottleneck_item="B" * 180,
            )
            for index in range(12)
        ]
        embeds = _chunk_embeds(rows, batch_size=50, tax_rate=0.01)

        self.assertGreater(len(embeds), 1)
        for embed in embeds:
            self.assertLessEqual(len(embed["fields"]), 12)
            self.assertLessEqual(_embed_character_count(embed), MAX_EMBED_CHARACTERS)

    def test_embed_validation_rejects_every_discord_text_and_field_limit(self):
        valid_field = {"name": "n", "value": "v"}
        invalid_embeds = [
            ({"title": "t" * 257}, "title"),
            ({"description": "d" * 4097}, "description"),
            ({"fields": "not-a-list"}, "fields"),
            ({"fields": [valid_field] * 26}, "25 fields"),
            ({"fields": ["not-an-object"]}, "objects"),
            ({"fields": [{"name": "", "value": "v"}]}, "cannot be empty"),
            ({"fields": [{"name": "n", "value": ""}]}, "cannot be empty"),
            ({"fields": [{"name": "n" * 257, "value": "v"}]}, "field name"),
            ({"fields": [{"name": "n", "value": "v" * 1025}]}, "field value"),
            ({"footer": {"text": "f" * 2049}}, "footer"),
            (
                {
                    "title": "t" * 256,
                    "description": "d" * 4096,
                    "footer": {"text": "f" * 2048},
                },
                "6000-character",
            ),
        ]
        for embed, message in invalid_embeds:
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                _validate_embed(embed)

    def test_embed_character_counter_handles_optional_author_footer_and_fields(self):
        embed = {
            "title": "title",
            "description": "desc",
            "footer": {"text": "footer"},
            "author": {"name": "author"},
            "fields": [{"name": "field", "value": "value"}, "skip"],
        }
        self.assertEqual(_embed_character_count(embed), 5 + 4 + 6 + 6 + 5 + 5)
        self.assertEqual(
            _embed_character_count({"title": "x", "description": "y", "fields": "skip"}),
            2,
        )

    def test_payload_validation_rejects_empty_oversized_and_malformed_messages(self):
        invalid_payloads = [
            ({"embeds": []}, "1 and 10"),
            ({"embeds": "not-a-list"}, "1 and 10"),
            ({"embeds": [{}] * 11}, "1 and 10"),
            ({"embeds": ["not-an-object"]}, "objects"),
            (
                {"embeds": [{"description": "x" * 4000}, {"description": "y" * 4000}]},
                "6000-character",
            ),
        ]
        for payload, message in invalid_payloads:
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                _validate_discord_payload(payload)

    def test_builder_chunks_by_ten_embed_message_limit(self):
        tiny_embed = {
            "title": "t",
            "description": "d",
            "fields": [],
            "footer": {"text": "f"},
        }
        with patch(
            "idleclans_market_flipper.crafting_discord._chunk_embeds",
            return_value=[tiny_embed] * 11,
        ):
            payloads = build_crafting_depth_payloads(
                {size: [] for size in BATCH_SIZES},
                tax_rate=Decimal("0.01"),
            )

        self.assertEqual([len(payload["embeds"]) for payload in payloads], [10, 10, 10, 3])

    def test_sender_validates_all_payloads_before_first_post(self):
        session = MagicMock()
        payloads = [
            {"embeds": [{"title": "valid"}]},
            {"embeds": []},
        ]
        with self.assertRaisesRegex(ValueError, "1 and 10"):
            send_crafting_depth_payloads(
                session,
                "https://discord.com/api/webhooks/test/token",
                payloads,
            )
        session.post.assert_not_called()

    def test_sender_stops_after_first_http_failure(self):
        session = MagicMock()
        first_response = MagicMock()
        first_response.raise_for_status.side_effect = requests.HTTPError("rate limited")
        session.post.return_value = first_response
        payloads = [
            {"embeds": [{"title": "one"}]},
            {"embeds": [{"title": "two"}]},
        ]

        with self.assertRaises(requests.HTTPError):
            send_crafting_depth_payloads(
                session,
                "https://discord.com/api/webhooks/test/token",
                payloads,
            )
        session.post.assert_called_once()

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



    def test_e1_zero_buyable_yellow_is_rendered_red_without_instant_profit(self):
        result = make_result(
            "zero_sell",
            "YELLOW",
            q_max_buy=100,
            q_max_sell=0,
            q_max_instant=0,
        )

        self.assertEqual(_status(result), "RED")
        payloads = build_crafting_depth_payloads(
            {50: [result], 100: [], 500: []},
            tax_rate=Decimal("0.01"),
        )
        embeds = [
            embed
            for payload in payloads
            for embed in payload["embeds"]
            if "· batch 50 ·" in embed["title"]
        ]
        self.assertEqual(len(embeds), 1)
        self.assertIn("RED", embeds[0]["title"])
        rendered = "\n".join(
            field["value"] for field in embeds[0].get("fields", [])
        )
        self.assertIn("zero_buyable_qty", rendered)
        self.assertNotIn("gross_instant", rendered)
        self.assertNotIn("net_profit_instant", rendered)

    def test_e2_zero_top1_cost_renders_delta_not_applicable(self):
        result = replace(
            make_result("zero_top1", "YELLOW"),
            top1_cost=0.0,
            delta_pct=None,
        )

        rendered = _render_result_field(result, 1, "YELLOW")

        self.assertIn("delta: n/a", rendered["value"])

    def test_e3_real_output_depth_boundary_normalizes_to_red(self):
        recipe = CraftingRecipe(
            "large_output",
            "Large output",
            1.0,
            (RecipeIngredient("Iron bar", 1),),
            output_qty=1000,
        )
        books = {
            "Iron bar": {
                "sell_levels": [{"price": 10, "quantity": 5000}],
                "buy_levels": [{"price": 9, "quantity": 5000}],
            },
            "Large output": {
                "sell_levels": [{"price": 30, "quantity": 5000}],
                "buy_levels": [{"price": 25, "quantity": 500}],
            },
        }
        result = evaluate_recipes_multi_batch(
            [recipe],
            books,
            batch_sizes=(50,),
            tax_rate=Decimal("0.01"),
        )[50][0]

        self.assertEqual(result.q_max_sell, 0)
        self.assertEqual(result.q_max_instant, 0)
        self.assertEqual(result.flag, "YELLOW")

        payloads = build_crafting_depth_payloads(
            {50: [result], 100: [], 500: []},
            tax_rate=Decimal("0.01"),
        )
        batch_embed = next(
            embed
            for payload in payloads
            for embed in payload["embeds"]
            if "batch 50" in embed["title"]
        )
        self.assertIn("RED", batch_embed["title"])
        rendered = "\n".join(
            field["value"] for field in batch_embed.get("fields", [])
        )
        self.assertIn("zero_buyable_qty", rendered)
        self.assertNotIn("gross_instant", rendered)

    def test_e4_missing_gph_green_is_last_green_then_sorted_by_profit(self):
        finite_gph = make_result(
            "finite_gph",
            "GREEN",
            gp_per_hour=10.0,
            net_profit=10.0,
        )
        instant_high = make_result(
            "instant_high",
            "GREEN",
            gp_per_hour=None,
            net_profit=300.0,
            gp_per_hour_status="instant_craft",
        )
        instant_low = make_result(
            "instant_low",
            "GREEN",
            gp_per_hour=None,
            net_profit=100.0,
            gp_per_hour_status="instant_craft",
        )
        yellow = make_result("yellow_after_green", "YELLOW", q_max_instant=20)

        ordered = sorted(
            [instant_low, yellow, instant_high, finite_gph],
            key=_discord_ranking_key,
        )

        self.assertEqual(
            [row.recipe_id for row in ordered],
            ["finite_gph", "instant_high", "instant_low", "yellow_after_green"],
        )
        rendered = _render_result_field(instant_high, 1, "GREEN")
        self.assertIn("GP/h: n/a (instant craft)", rendered["value"])

    def test_e5_sell_bottleneck_uses_exact_bid_limit_wording(self):
        result = make_result(
            "sell_limited",
            "YELLOW",
            q_max_buy=100,
            q_max_sell=20,
            q_max_instant=20,
        )

        rendered = _render_result_field(result, 1, "YELLOW")

        self.assertIn(
            "sprzedaż BID limit: 20 (wąskie gardło: Iron bar)",
            rendered["value"],
        )

if __name__ == "__main__":
    unittest.main()
