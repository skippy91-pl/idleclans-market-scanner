"""Offline coverage for the VPS crafting alert command-line tool."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import tools.run_crafting_alert as alert
from idleclans_market_flipper.crafting_arbitrage import evaluate_recipes
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, RecipeIngredient

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "run_crafting_alert.py"


def make_recipe(
    recipe_id: str = "sample",
    output_name: str = "Sample product",
    input_name: str = "Sample raw",
    craft_time_seconds: float = 1.0,
) -> CraftingRecipe:
    """Build a single-input recipe for local fixture books."""
    return CraftingRecipe(
        recipe_id,
        output_name,
        craft_time_seconds,
        (RecipeIngredient(input_name, 1),),
    )


def make_book(ask: float, bid: float, ask_qty: float = 100, bid_qty: float = 100):
    """Build one normalized order book with a spread for passive quotes."""
    return {
        "sell_levels": [{"price": ask, "quantity": ask_qty}],
        "buy_levels": [{"price": bid, "quantity": bid_qty}],
        "fetched_at": time.time(),
    }


def market_fixture():
    """Return two resilient recipes and one recipe that fails combined stress."""
    recipes = [
        make_recipe("fast", "Fast product", "Fast raw", 1.0),
        make_recipe("slow", "Slow product", "Slow raw", 10.0),
        make_recipe("fragile", "Fragile product", "Fragile raw", 1.0),
    ]
    books = {
        "Fast raw": make_book(5, 3),
        "Fast product": make_book(35, 30),
        "Slow raw": make_book(5, 3),
        "Slow product": make_book(35, 30),
        "Fragile raw": make_book(15, 13),
        "Fragile product": make_book(20, 16),
    }
    return recipes, books


def write_cli_inputs(directory: Path) -> tuple[Path, Path]:
    """Write minimal recipe and snapshot JSON files for CLI tests."""
    recipe_path = directory / "recipes.json"
    snapshot_path = directory / "snapshot.json"
    recipe_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source": "offline unit-test fixture",
                "recipes": [
                    {
                        "recipe_id": "sample",
                        "output_name": "Sample product",
                        "craft_time_seconds": 1.0,
                        "inputs": [{"name": "Sample raw", "qty": 1}],
                    },
                    {
                        "recipe_id": "second",
                        "output_name": "Second product",
                        "craft_time_seconds": 1.0,
                        "inputs": [{"name": "Second raw", "qty": 1}],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    snapshot_path.write_text(
        json.dumps(
            {
                "market_settings": {
                    "sellTaxPercentage": 1.0,
                    "maxOfferSlotsFree": 3,
                    "maxOfferSlotsPremium": 6,
                    "fetched_at": "2026-11-18T00:00:00+00:00",
                },
                "books": {
                    "Sample raw": make_book(5, 3),
                    "Sample product": make_book(35, 30),
                    "Second raw": make_book(5, 3),
                    "Second product": make_book(35, 30),
                }
            }
        ),
        encoding="utf-8",
    )
    return recipe_path, snapshot_path


def fake_session():
    """Return a context-manager-compatible requests session mock."""
    session = MagicMock()
    session.__enter__.return_value = session
    session.__exit__.return_value = False
    response = MagicMock()
    response.raise_for_status.return_value = None
    session.post.return_value = response
    return session


class CraftingAlertEnvironmentTests(unittest.TestCase):
    def test_loads_repository_env_without_overriding_existing_variables(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text(
                "DISCORD_WEBHOOK_URL=https://dotenv.example/general\n"
                "DISCORD_CRAFTING_WEBHOOK_URL=https://dotenv.example/crafting\n"
                "ALERT_TEST_VALUE=loaded\n",
                encoding="utf-8",
            )
            with (
                patch.object(alert, "ROOT", root),
                patch.dict(
                    os.environ,
                    {"DISCORD_WEBHOOK_URL": "https://process.example/general"},
                    clear=True,
                ),
            ):
                alert.load_environment()
                self.assertEqual(
                    os.environ["DISCORD_WEBHOOK_URL"],
                    "https://process.example/general",
                )
                self.assertEqual(
                    os.environ["DISCORD_CRAFTING_WEBHOOK_URL"],
                    "https://dotenv.example/crafting",
                )
                self.assertEqual(os.environ["ALERT_TEST_VALUE"], "loaded")

    def test_crafting_webhook_precedes_general_and_general_is_fallback(self):
        with patch.dict(
            os.environ,
            {
                "DISCORD_CRAFTING_WEBHOOK_URL": "https://discord.example/crafting",
                "DISCORD_WEBHOOK_URL": "https://discord.example/general",
            },
            clear=True,
        ):
            self.assertEqual(
                alert.get_webhook_url(),
                "https://discord.example/crafting",
            )
            del os.environ["DISCORD_CRAFTING_WEBHOOK_URL"]
            self.assertEqual(
                alert.get_webhook_url(),
                "https://discord.example/general",
            )


class CraftingAlertRankingTests(unittest.TestCase):
    def test_only_v31_resilient_profitable_rows_are_kept_and_sorted_by_gph(self):
        recipes, books = market_fixture()
        results = evaluate_recipes(recipes, books, 1, tax_rate=0.01)
        ranked = alert.rank_opportunities(
            results,
            recipes,
            books,
            crafts=1,
            tax_rate=0.01,
            mode="both",
            min_gph=0.0,
        )

        self.assertTrue(ranked)
        self.assertNotIn("fragile", {result.recipe_id for result, _ in ranked})
        hourly = [variant.gp_per_hour for _, variant in ranked]
        self.assertEqual(hourly, sorted(hourly, reverse=True))
        self.assertTrue(
            all(
                variant.net_profit is not None and variant.net_profit > 0
                for _, variant in ranked
            )
        )

    def test_mode_min_gph_and_top_limit_control_the_ranked_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            session = fake_session()
            stdout = io.StringIO()
            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.dict(os.environ, {}, clear=True),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--skip-fetch",
                        "--legacy-report",
                        "--dry-run",
                        "--mode",
                        "both",
                        "--min-gph",
                        "100000",
                        "--top",
                        "1",
                    ]
                )

            self.assertEqual(status, 0)
            self.assertIn("1. **Sample product**", stdout.getvalue())
            self.assertIn("passive", stdout.getvalue())
            self.assertNotIn("instant", stdout.getvalue())
            self.assertNotIn("\n2.", stdout.getvalue())
            self.assertNotIn("Second product", stdout.getvalue())
            self.assertIn("Max batch:", stdout.getvalue())
            session.post.assert_not_called()
            session.get.assert_not_called()



    def test_live_snapshot_tax_and_cli_override_are_exact_decimals(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "snapshot.json"
            snapshot_path.write_text(
                json.dumps({"market_settings": {"sellTaxPercentage": 1.25}}),
                encoding="utf-8",
            )
            self.assertEqual(
                alert.resolve_tax_rate(snapshot_path, None),
                Decimal("0.0125"),
            )
            self.assertEqual(
                alert.resolve_tax_rate(snapshot_path, Decimal("0.02")),
                __import__("decimal").Decimal("0.02"),
            )

    def test_missing_snapshot_tax_requires_refresh_or_explicit_override(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = Path(directory) / "snapshot.json"
            snapshot_path.write_text(json.dumps({"books": {}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "sellTaxPercentage"):
                alert.resolve_tax_rate(snapshot_path, None)

class CraftingAlertCliTests(unittest.TestCase):
    def test_top_n_cli_rejects_values_above_five(self):
        with self.assertRaises(SystemExit):
            alert.build_parser().parse_args(["--top-n", "6"])

    def test_zero_actionable_opportunities_skip_discord_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            recipes_path, snapshot_path = write_cli_inputs(Path(directory))
            snapshot_document = json.loads(snapshot_path.read_text(encoding="utf-8"))
            snapshot_document["books"]["Sample raw"]["sell_levels"][0]["price"] = 50
            snapshot_document["books"]["Second raw"]["sell_levels"][0]["price"] = 50
            snapshot_path.write_text(
                json.dumps(snapshot_document),
                encoding="utf-8",
            )
            session = fake_session()
            stdout = io.StringIO()
            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.dict(os.environ, {}, clear=True),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--skip-fetch",
                    ]
                )

            self.assertEqual(status, 0)
            self.assertIn(
                "INFO: 0 actionable opportunities, skipping Discord notification",
                stdout.getvalue(),
            )
            session.post.assert_not_called()
            session.get.assert_not_called()
    def test_skip_fetch_reads_existing_snapshot_and_does_not_call_fetcher(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            session = fake_session()
            stdout = io.StringIO()
            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.object(alert, "capture_snapshot") as fetch,
                patch.dict(os.environ, {}, clear=True),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--skip-fetch",
                        "--legacy-report",
                        "--dry-run",
                    ]
                )

            self.assertEqual(status, 0)
            self.assertIn("Sample product", stdout.getvalue())
            fetch.assert_not_called()
            session.get.assert_not_called()
            session.post.assert_not_called()

    def test_skip_empty_suppresses_post_without_requiring_a_webhook(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            session = fake_session()
            stdout = io.StringIO()
            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.object(alert, "rank_opportunities", return_value=[]),
                patch.dict(os.environ, {}, clear=True),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--skip-fetch",
                        "--legacy-report",
                        "--skip-empty",
                    ]
                )

            self.assertEqual(status, 0)
            self.assertIn("notification skipped", stdout.getvalue())
            session.post.assert_not_called()
            session.get.assert_not_called()

    def test_dry_run_prints_report_without_webhook_or_http_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            session = fake_session()
            stdout = io.StringIO()
            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.dict(os.environ, {}, clear=True),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--legacy-report",
                        "--dry-run",
                    ]
                )

            self.assertEqual(status, 0)
            self.assertIn("Crafting Arbitrage", stdout.getvalue())
            self.assertIn("V3.1", stdout.getvalue())
            session.get.assert_not_called()
            session.post.assert_not_called()

    def test_discord_message_contains_required_metrics_and_never_exceeds_2000(self):
        recipes, books = market_fixture()
        results = evaluate_recipes(recipes, books, 1, tax_rate=0.01)
        ranked = alert.rank_opportunities(
            results,
            recipes,
            books,
            crafts=1,
            tax_rate=0.01,
            mode="both",
            min_gph=0.0,
        )
        expanded = ranked * 100
        message = alert.format_discord_message(
            expanded,
            crafts=1,
            mode="both",
            tax_rate=0.01,
            top=len(expanded),
        )

        self.assertLessEqual(len(message), 2000)
        self.assertIn("zysk netto/partię:", message)
        self.assertIn("ROI:", message)
        self.assertIn("GP/h", message)
        self.assertIn("Max batch:", message)
        self.assertIn("V3.1: yes", message)
        self.assertIn("pominięto", message)

    def test_mocked_post_uses_https_user_agent_content_type_and_json_payload(self):
        session = fake_session()
        content = "**Crafting Arbitrage | V3.1**"
        webhook = "https://discord.com/api/webhooks/test/token"

        alert.send_discord_message(session, webhook, content)

        session.post.assert_called_once()
        args, kwargs = session.post.call_args
        self.assertEqual(args[0], webhook)
        self.assertEqual(kwargs["json"], {"content": content})
        self.assertEqual(
            kwargs["headers"]["User-Agent"],
            "IdleClansMarketScanner-CraftingAlert/1.0",
        )
        self.assertEqual(
            kwargs["headers"]["Content-Type"],
            "application/json",
        )
        self.assertIn("timeout", kwargs)

    def test_non_https_webhook_is_rejected_before_post(self):
        session = fake_session()
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            alert.send_discord_message(session, "http://discord.example/webhook", "x")
        session.post.assert_not_called()

    def test_cli_bootstraps_import_path_from_an_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--recipes",
                    str(recipes_path),
                    "--snapshot",
                    str(snapshot_path),
                    "--legacy-report",
                    "--dry-run",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("Sample product", completed.stdout)


    def test_depth_embeds_dry_run_renders_all_three_batches_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            session = fake_session()
            stdout = io.StringIO()
            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.dict(os.environ, {}, clear=True),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--depth-embeds",
                        "--dry-run",
                    ]
                )

            self.assertEqual(status, 0)
            payloads = json.loads(stdout.getvalue())
            self.assertTrue(payloads)
            titles = [
                embed["title"]
                for payload in payloads
                for embed in payload["embeds"]
            ]
            for batch_size in (50, 100, 500):
                self.assertTrue(
                    any(f"batch {batch_size}" in title for title in titles)
                )
            session.get.assert_not_called()
            session.post.assert_not_called()



    def test_depth_embeds_skips_post_when_every_full_batch_result_normalizes_to_red(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipes_path, snapshot_path = write_cli_inputs(root)
            recipes = alert.load_recipes(recipes_path)
            books = alert.load_snapshot(snapshot_path)
            seed = evaluate_recipes(
                recipes,
                books,
                50,
                tax_rate=Decimal("0.01"),
            )[0]
            raw_yellow = replace(
                seed,
                flag="YELLOW",
                q_max_buy=100,
                q_max_sell=0,
                q_max_instant=0,
                bottleneck_side="sell",
                reason="insufficient_bid:Sample product",
            )
            batch_results = {
                50: [replace(raw_yellow, target_crafts=50)],
                100: [replace(raw_yellow, target_crafts=100)],
                500: [replace(raw_yellow, target_crafts=500)],
            }
            session = fake_session()
            stdout = io.StringIO()

            with (
                patch.object(alert.requests, "Session", return_value=session),
                patch.object(
                    alert,
                    "evaluate_recipes_multi_batch",
                    return_value=batch_results,
                ),
                patch.dict(
                    os.environ,
                    {
                        "DISCORD_CRAFTING_WEBHOOK_URL": (
                            "https://discord.com/api/webhooks/test/token"
                        )
                    },
                    clear=True,
                ),
                contextlib.redirect_stdout(stdout),
            ):
                status = alert.main(
                    [
                        "--recipes",
                        str(recipes_path),
                        "--snapshot",
                        str(snapshot_path),
                        "--skip-fetch",
                        "--depth-embeds",
                    ]
                )

            self.assertEqual(status, 0)
            self.assertIn(
                "INFO: 0 qualifying recipes, skipping Discord notification",
                stdout.getvalue(),
            )
            session.post.assert_not_called()
            self.assertEqual(
                [len(batch_results[size]) for size in (50, 100, 500)],
                [1, 1, 1],
            )

if __name__ == "__main__":
    unittest.main()
