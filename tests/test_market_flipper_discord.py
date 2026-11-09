import unittest
from unittest.mock import Mock

import requests

from idleclans_market_flipper.discord import (
    DISCORD_WEBHOOK_ENV,
    DiscordDeliveryError,
    build_discord_payload,
    send_discord_report,
    validate_webhook_url,
)


def sample_report():
    return {
        "captured_at_utc": "2026-11-09T18:00:00+00:00",
        "settings": {"sell_tax_percentage": 7.5},
        "candidates": [
            {
                "item_id": 42,
                "name": "Synthetic Item",
                "opportunity_status": "positive_after_tax",
                "best_bid_price": 95,
                "best_bid_quantity": 4000,
                "best_ask_price": 110,
                "best_ask_quantity": 3000,
                "spread_pct": 15.789,
                "net_profit_per_unit": 6.75,
                "net_margin_pct": 7.105,
                "top_level_visible_quantity_both_sides": 3000,
                "quantity_scenarios": {
                    "1": {
                        "immediate_book_sweep": {
                            "potential_net_pnl_after_tax": -15.0
                        }
                    }
                },
            },
            {
                "item_id": 43,
                "name": "Loss Item",
                "opportunity_status": "non_positive_after_tax",
                "net_profit_per_unit": -2,
            },
        ],
    }


class DiscordPayloadTests(unittest.TestCase):
    def test_payload_contains_only_positive_candidates_and_disables_mentions(self):
        payload = build_discord_payload(sample_report())
        embed = payload["embeds"][0]
        self.assertEqual(len(embed["fields"]), 1)
        self.assertIn("Synthetic Item", embed["fields"][0]["name"])
        self.assertIn("**KUP:** 1 000 szt. po **95**", embed["fields"][0]["value"])
        self.assertIn("Kapitał: **95 000**", embed["fields"][0]["value"])
        self.assertIn("**SPRZEDAJ:** 1 000 szt. po **110**", embed["fields"][0]["value"])
        self.assertIn("**SZACOWANY ZYSK NETTO:** **+6 750**", embed["fields"][0]["value"])
        self.assertNotIn("Spread", str(payload))
        self.assertNotIn("Sweep", str(payload))
        self.assertNotIn("Net/szt.", str(payload))
        self.assertNotIn("Loss Item", str(payload))
        self.assertEqual(payload["allowed_mentions"], {"parse": []})
        self.assertIn("nie gwarancja realizacji", embed["footer"]["text"])
        self.assertEqual(embed["timestamp"], "2026-11-09T18:00:00+00:00")

    def test_payload_excludes_positive_candidates_without_1000_units_at_both_top_prices(self):
        report = sample_report()
        report["candidates"].append({
            "item_id": 44,
            "name": "Too Thin",
            "opportunity_status": "positive_after_tax",
            "best_bid_price": 100,
            "best_bid_quantity": 5000,
            "best_ask_price": 150,
            "best_ask_quantity": 999,
            "net_profit_per_unit": 30,
        })
        payload = build_discord_payload(report)
        rendered = str(payload)
        self.assertIn("Synthetic Item", rendered)
        self.assertNotIn("Too Thin", rendered)

    def test_payload_handles_no_positive_candidates(self):
        report = sample_report()
        report["candidates"] = [report["candidates"][1]]
        payload = build_discord_payload(report)
        self.assertEqual(payload["embeds"][0]["fields"][0]["name"], "Brak rekomendacji dla tej ilości")

    def test_payload_rejects_more_than_discord_field_budget(self):
        with self.assertRaises(ValueError):
            build_discord_payload(sample_report(), max_items=11)

    def test_webhook_url_must_be_canonical_discord_https_url(self):
        valid = "https://discord.com/api/webhooks/123456/secret-token"
        self.assertEqual(validate_webhook_url(valid), valid)
        with self.assertRaises(DiscordDeliveryError):
            validate_webhook_url("https://example.com/api/webhooks/123456/token")
        with self.assertRaises(DiscordDeliveryError):
            validate_webhook_url("http://discord.com/api/webhooks/123456/token")
        with self.assertRaises(DiscordDeliveryError):
            validate_webhook_url("")

    def test_delivery_posts_once_with_timeout_and_safe_payload(self):
        session = Mock()
        response = Mock()
        response.raise_for_status.return_value = None
        session.post.return_value = response
        result = send_discord_report(
            session,
            webhook_url="https://discord.com/api/webhooks/123456/secret-token",
            report=sample_report(),
            timeout=7,
        )
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["eligible_candidate_count"], 1)
        session.post.assert_called_once()
        args, kwargs = session.post.call_args
        self.assertTrue(args[0].startswith("https://discord.com/api/webhooks/"))
        self.assertEqual(kwargs["timeout"], 7)
        self.assertEqual(kwargs["json"]["allowed_mentions"], {"parse": []})

    def test_delivery_failure_does_not_expose_webhook_url(self):
        session = Mock()
        response = Mock()
        response.status_code = 500
        error = requests.HTTPError("server error", response=response)
        session.post.return_value = Mock(raise_for_status=Mock(side_effect=error))
        with self.assertRaises(DiscordDeliveryError) as ctx:
            send_discord_report(
                session,
                webhook_url="https://discord.com/api/webhooks/123456/secret-token",
                report=sample_report(),
            )
        self.assertNotIn("secret-token", str(ctx.exception))
        self.assertIn("HTTP 500", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
