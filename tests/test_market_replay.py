import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REPLAY_PATH = ROOT / "tools" / "replay_market_ranking.py"
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "replay" / "synthetic_market_snapshot.json"

_spec = importlib.util.spec_from_file_location("replay_market_ranking", REPLAY_PATH)
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)


class OfflineMarketReplayTests(unittest.TestCase):
    def setUp(self):
        self.raw = FIXTURE_PATH.read_bytes()
        self.fixture = json.loads(self.raw.decode("utf-8"))
        self.digest = hashlib.sha256(self.raw).hexdigest()

    def test_fixture_provenance_is_explicitly_synthetic(self):
        self.assertEqual(self.fixture["metadata"]["source_type"], "synthetic")
        self.assertIn("Nie są zrzutem API", self.fixture["metadata"]["description"])

    def test_synthetic_source_has_synthetic_specific_limitation(self):
        report = replay.replay_snapshot(self.fixture, self.digest)
        self.assertTrue(any("synthetic" in entry.lower() for entry in report["limitations"]))
        self.assertTrue(any("no successful market-depth" in entry.lower() for entry in report["limitations"]))

    def test_captured_api_source_does_not_claim_synthetic_fixture(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["metadata"]["source_type"] = "captured_api"
        payload["metadata"]["endpoint_response_received_utc"] = {
            "responses/market_settings.json": "2026-10-25T00:00:01Z",
            "responses/items_metadata.json": "2026-10-25T00:00:01Z",
            "responses/prices_latest.json": "2026-10-25T00:00:02Z",
            "responses/prices_summary_1d.json": "2026-10-25T00:00:02Z",
            "responses/prices_history_7d.json": "2026-10-25T00:00:02Z",
        }
        payload["items"][0]["market_depth"] = {
            "status": "ok",
            "best_ask_price": 100,
            "best_ask_quantity": 2,
            "best_bid_price": 95,
            "best_bid_quantity": 3,
            "sell_levels": [{"price": 100, "quantity": 2}],
            "buy_levels": [{"price": 95, "quantity": 3}],
            "request_started_utc": "2026-10-25T00:00:03Z",
            "response_received_utc": "2026-10-25T00:00:03.1Z",
        }
        report = replay.replay_snapshot(payload, self.digest)
        limitations = report["limitations"]
        self.assertTrue(any("captured API snapshot" in entry for entry in limitations))
        self.assertFalse(any("synthetic" in entry.lower() for entry in limitations))
        self.assertTrue(any("Market-depth rows" in entry for entry in limitations))
        self.assertTrue(any("does not use market_depth" in entry for entry in limitations))

    def test_depth_aware_candidate_uses_book_ask_and_conservative_average(self):
        payload = json.loads(json.dumps(self.fixture))
        rows_by_id = {item["itemId"]: item for item in payload["items"]}
        rows_by_id[101]["market_depth"] = {
            "status": "ok",
            "best_ask_price": 109.9,
            "best_ask_quantity": 2,
            "best_bid_price": 100,
            "best_bid_quantity": 5,
            "sell_levels": [{"price": 109.9, "quantity": 2}],
            "buy_levels": [{"price": 100, "quantity": 5}],
        }
        rows_by_id[108]["market_depth"] = {
            "status": "ok",
            "best_ask_price": 150,
            "best_ask_quantity": 1,
            "best_bid_price": 140,
            "best_bid_quantity": 3,
            "sell_levels": [{"price": 150, "quantity": 1}],
            "buy_levels": [{"price": 140, "quantity": 3}],
        }
        report = replay.replay_snapshot(payload, self.digest)
        candidate = report["depth_aware_candidate"]
        self.assertEqual(candidate["status"], "exploratory_candidate_available")
        self.assertEqual(
            [item["item_id"] for item in candidate["ranked_items"]],
            [108, 101],
        )
        by_id = {item["item_id"]: item for item in candidate["ranked_items"]}
        self.assertAlmostEqual(by_id[101]["conservative_exit_reference"], 120)
        self.assertAlmostEqual(by_id[101]["conservative_profit_per_item"], 8.9)
        self.assertGreaterEqual(by_id[101]["conservative_margin_pct"], 8.0)
        self.assertAlmostEqual(by_id[108]["conservative_exit_reference"], 175)
        self.assertAlmostEqual(by_id[108]["conservative_profit_per_item"], 23.25)
        self.assertLess(by_id[108]["immediate_exit_profit_per_item"], 0)
        self.assertEqual(report["comparison"]["candidate_eligible_count"], 2)
        self.assertEqual(report["comparison"]["candidate_ranked_item_ids"], [108, 101])
        self.assertEqual(
            [entry["requested_quantity"] for entry in by_id[101]["execution_simulations"]],
            [1, 5, 10],
        )
        q5 = by_id[101]["execution_simulations"][1]
        self.assertFalse(q5["round_trip_fully_filled_in_captured_depth"])
        self.assertIsNone(q5["profit_after_tax"])
        self.assertEqual(q5["entry"]["remaining_quantity"], 3)
        self.assertEqual(candidate["execution_screen"]["eligible_count"], 0)
        self.assertEqual(
            candidate["execution_screen"]["status"],
            "no_candidate_passed_immediate_execution_margin",
        )

    def test_depth_aware_candidate_rejects_missing_depth_and_keeps_baseline(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["items"][0]["market_depth"] = {
            "status": "request_error",
            "best_ask_price": None,
            "best_bid_price": None,
        }
        report = replay.replay_snapshot(payload, self.digest)
        self.assertEqual(report["baseline"]["eligible_count"], 6)
        self.assertEqual(report["depth_aware_candidate"]["eligible_count"], 0)
        self.assertEqual(
            report["depth_aware_candidate"]["rejection_reason_counts"],
            {"invalid_or_incomplete_market_depth": 1},
        )
        self.assertEqual(report["comparison"]["status"], "no_candidate_passed_filters")

    def test_book_fill_sweeps_multiple_levels_and_applies_tax(self):
        entry = replay.simulate_book_fill(
            [
                {"price": 11, "quantity": 4},
                {"price": 10, "quantity": 2},
            ],
            5,
            side="buy",
        )
        exit_ = replay.simulate_book_fill(
            [
                {"price": 8, "quantity": 10},
                {"price": 9, "quantity": 1},
            ],
            5,
            side="sell",
        )
        self.assertTrue(entry["fully_filled_in_captured_depth"])
        self.assertAlmostEqual(entry["gross_value"], 53)
        self.assertAlmostEqual(entry["average_fill_price"], 10.6)
        self.assertEqual(entry["levels_used"], 2)
        self.assertTrue(exit_["fully_filled_in_captured_depth"])
        self.assertAlmostEqual(exit_["gross_value"], 41)
        trip = replay.simulate_round_trip(
            {
                "sell_levels": [{"price": 10, "quantity": 2}, {"price": 11, "quantity": 3}],
                "buy_levels": [{"price": 9, "quantity": 2}, {"price": 8, "quantity": 3}],
            },
            5,
            1.0,
        )
        self.assertTrue(trip["round_trip_fully_filled_in_captured_depth"])
        self.assertAlmostEqual(trip["exit_net_after_tax"], 2 * 9 * 0.99 + 3 * 8 * 0.99)
        self.assertAlmostEqual(trip["profit_after_tax"], (2 * 9 + 3 * 8) * 0.99 - (2 * 10 + 3 * 11))

    def test_mismatch_between_top_of_book_and_levels_rejects_item(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["items"][0]["market_depth"] = {
            "status": "ok",
            "item_id": 101,
            "best_ask_price": 100,
            "best_ask_quantity": 2,
            "best_bid_price": 95,
            "best_bid_quantity": 3,
            "sell_levels": [{"price": 101, "quantity": 2}],
            "buy_levels": [{"price": 95, "quantity": 3}],
        }
        report = replay.replay_snapshot(payload, self.digest)
        item = report["depth_aware_candidate"]["rejected_items"][0]
        self.assertEqual(item["item_id"], 101)
        self.assertEqual(item["rejection_reason"], "invalid_order_book_levels")
        self.assertEqual(item["data_validation_error"], "top_of_book_mismatch")

    def test_mismatched_item_id_in_depth_is_rejected(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["items"][0]["market_depth"] = {
            "status": "ok",
            "item_id": 999,
            "best_ask_price": 100,
            "best_ask_quantity": 2,
            "best_bid_price": 95,
            "best_bid_quantity": 3,
            "sell_levels": [{"price": 100, "quantity": 2}],
            "buy_levels": [{"price": 95, "quantity": 3}],
        }
        report = replay.replay_snapshot(payload, self.digest)
        item = report["depth_aware_candidate"]["rejected_items"][0]
        self.assertEqual(item["rejection_reason"], "market_depth_item_id_mismatch")

    def test_insufficient_captured_depth_does_not_fabricate_round_trip_profit(self):
        trip = replay.simulate_round_trip(
            {
                "sell_levels": [{"price": 10, "quantity": 2}],
                "buy_levels": [{"price": 9, "quantity": 20}],
            },
            5,
            1.0,
        )
        self.assertFalse(trip["round_trip_fully_filled_in_captured_depth"])
        self.assertEqual(trip["entry"]["filled_quantity"], 2)
        self.assertEqual(trip["entry"]["remaining_quantity"], 3)
        self.assertIsNone(trip["profit_after_tax"])
        self.assertIsNone(trip["margin_pct_after_tax"])

    def test_invalid_boolean_or_nonfinite_order_level_is_rejected(self):
        for level in (
            {"price": True, "quantity": 2},
            {"price": 10, "quantity": float("nan")},
            {"price": 10, "quantity": 0},
        ):
            with (
                self.subTest(level=level),
                self.assertRaises(ValueError),
            ):
                replay.simulate_book_fill([level], 1, side="buy")

    def test_captured_api_timestamp_skew_rejects_depth_candidates(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["metadata"]["source_type"] = "captured_api"
        payload["metadata"]["endpoint_response_received_utc"] = {
            "responses/market_settings.json": "2026-10-25T00:00:00Z",
            "responses/items_metadata.json": "2026-10-25T00:00:00Z",
            "responses/prices_latest.json": "2026-10-25T00:00:00Z",
            "responses/prices_summary_1d.json": "2026-10-25T00:00:00Z",
            "responses/prices_history_7d.json": "2026-10-25T00:00:00Z",
        }
        payload["items"][0]["market_depth"] = {
            "status": "ok",
            "best_ask_price": 100,
            "best_ask_quantity": 2,
            "best_bid_price": 95,
            "best_bid_quantity": 3,
            "sell_levels": [{"price": 100, "quantity": 2}],
            "buy_levels": [{"price": 95, "quantity": 3}],
            "request_started_utc": "2026-10-25T00:02:00Z",
            "response_received_utc": "2026-10-25T00:02:01Z",
        }
        report = replay.replay_snapshot(payload, self.digest, max_snapshot_skew_seconds=30)
        self.assertFalse(report["snapshot_timing_validation"]["passed"])
        self.assertIn("snapshot_temporal_skew_exceeded", report["snapshot_timing_validation"]["errors"])
        self.assertEqual(report["depth_aware_candidate"]["eligible_count"], 0)
        self.assertEqual(
            report["depth_aware_candidate"]["rejection_reason_counts"],
            {"snapshot_temporal_validation_failed": 1},
        )

    def test_absolute_data_age_is_optional_for_archival_replay(self):
        metadata = {
            "source_type": "captured_api",
            "reference_time_utc": "2020-01-01T00:00:00Z",
            "endpoint_response_received_utc": {
                "responses/market_settings.json": "2020-01-01T00:00:01Z",
                "responses/items_metadata.json": "2020-01-01T00:00:01Z",
                "responses/prices_latest.json": "2020-01-01T00:00:02Z",
                "responses/prices_summary_1d.json": "2020-01-01T00:00:02Z",
                "responses/prices_history_7d.json": "2020-01-01T00:00:02Z",
            },
        }
        rows = [{
            "itemId": 1,
            "market_depth": {
                "status": "ok",
                "request_started_utc": "2020-01-01T00:00:03Z",
                "response_received_utc": "2020-01-01T00:00:04Z",
            },
        }]
        archival = replay.validate_snapshot_timing(metadata, rows, max_skew_seconds=30)
        self.assertTrue(archival["passed"])
        self.assertEqual(archival["wall_clock_age_status"], "not_enforced")
        self.assertGreater(archival["wall_clock_age_seconds"], 1)

        live_only = replay.validate_snapshot_timing(
            metadata, rows, max_skew_seconds=30, max_data_age_seconds=60
        )
        self.assertFalse(live_only["passed"])
        self.assertEqual(live_only["wall_clock_age_status"], "exceeded")
        self.assertIn("snapshot_absolute_age_exceeded", live_only["errors"])

    def test_fresh_depth_cannot_mask_stale_core_price_observations(self):
        now = datetime.now(UTC)
        oldest = (now - timedelta(seconds=120)).isoformat()
        core = {
            "responses/market_settings.json": (now - timedelta(seconds=115)).isoformat(),
            "responses/items_metadata.json": (now - timedelta(seconds=114)).isoformat(),
            "responses/prices_latest.json": (now - timedelta(seconds=113)).isoformat(),
            "responses/prices_summary_1d.json": (now - timedelta(seconds=112)).isoformat(),
            "responses/prices_history_7d.json": (now - timedelta(seconds=111)).isoformat(),
        }
        metadata = {
            "source_type": "captured_api",
            "reference_time_utc": oldest,
            "endpoint_response_received_utc": core,
        }
        rows = [{
            "itemId": 1,
            "market_depth": {
                "status": "ok",
                "request_started_utc": (now - timedelta(seconds=2)).isoformat(),
                "response_received_utc": (now - timedelta(seconds=1)).isoformat(),
            },
        }]
        result = replay.validate_snapshot_timing(
            metadata, rows, max_skew_seconds=180, max_data_age_seconds=60
        )
        self.assertFalse(result["passed"])
        self.assertGreaterEqual(result["wall_clock_age_seconds"], 119)
        self.assertEqual(result["wall_clock_age_status"], "exceeded")
        self.assertIn("snapshot_absolute_age_exceeded", result["errors"])

    def test_invalid_timestamp_without_timezone_is_rejected(self):
        metadata = {
            "source_type": "captured_api",
            "endpoint_response_received_utc": {"latest": "2026-10-25T00:00:00"},
        }
        rows = [{
            "itemId": 1,
            "market_depth": {
                "status": "ok",
                "request_started_utc": "2026-10-25T00:00:01",
                "response_received_utc": "2026-10-25T00:00:02",
            },
        }]
        result = replay.validate_snapshot_timing(metadata, rows)
        self.assertFalse(result["passed"])
        self.assertTrue(any("invalid_core_timestamp" in error for error in result["errors"]))
        self.assertTrue(any("invalid_depth_timestamp" in error for error in result["errors"]))

    def test_baseline_replay_is_deterministic_and_hashes_input(self):
        first = replay.replay_snapshot(self.fixture, self.digest)
        second = replay.replay_snapshot(self.fixture, self.digest)
        self.assertEqual(first, second)
        self.assertEqual(first["fixture"]["sha256"], self.digest)
        self.assertEqual(len(first["fixture"]["sha256"]), 64)
        self.assertEqual(first["baseline"]["eligible_count"], 6)
        self.assertEqual(first["baseline"]["rejected_count"], 6)
        self.assertEqual(
            [item["item_id"] for item in first["baseline"]["ranked_items"]],
            [101, 108, 110, 109, 102, 111],
        )
        self.assertEqual(
            [item["item_id"] for item in first["baseline"]["alert_top_n"]],
            [101, 108, 110, 109, 102],
        )
        self.assertEqual(
            first["baseline"]["rejection_reason_counts"],
            {
                "anti_pump_filter": 1,
                "buy_price_below_minimum": 1,
                "margin_below_minimum": 1,
                "missing_or_invalid_7d_average": 1,
                "missing_or_invalid_daily_average_price": 1,
                "volume_below_minimum": 1,
            },
        )
        self.assertEqual(first["comparison"]["status"], "blocked_no_candidate")

    def test_cli_runs_and_emits_machine_readable_report(self):
        result = subprocess.run(
            [sys.executable, str(REPLAY_PATH)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["report_type"], "offline-market-ranking-replay")
        self.assertEqual(report["fixture"]["sha256"], self.digest)
        self.assertEqual(report["baseline"]["eligible_count"], 6)
        self.assertEqual(report["comparison"]["status"], "blocked_no_candidate")

    def test_cli_resolves_default_fixture_from_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory() as unrelated_cwd:
            result = subprocess.run(
                [sys.executable, str(REPLAY_PATH)],
                cwd=unrelated_cwd,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["report_type"], "offline-market-ranking-replay")
        self.assertEqual(report["fixture"]["sha256"], self.digest)
        self.assertEqual(report["comparison"]["status"], "blocked_no_candidate")

    def test_replay_does_not_access_network_database_or_notification_services(self):
        with patch.object(replay.scanner.requests, "get", side_effect=AssertionError("network forbidden")), \
             patch.object(replay.scanner.requests, "post", side_effect=AssertionError("webhook forbidden")), \
             patch.object(replay.scanner.sqlite3, "connect", side_effect=AssertionError("database forbidden")), \
             patch.object(replay.scanner.urllib.request, "urlopen", side_effect=AssertionError("push forbidden")):
            result = replay.replay_snapshot(self.fixture, self.digest)
        self.assertEqual(result["fixture"]["source_type"], "synthetic")

    def test_duplicate_item_ids_are_rejected(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["items"].append(dict(payload["items"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate itemId"):
            replay.replay_snapshot(payload, self.digest)

    def test_invalid_policy_is_rejected(self):
        payload = json.loads(json.dumps(self.fixture))
        payload["policy"]["top_n"] = 0
        with self.assertRaisesRegex(ValueError, "top_n"):
            replay.replay_snapshot(payload, self.digest)


if __name__ == "__main__":
    unittest.main()
