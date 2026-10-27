import hashlib
import importlib.util
import json
import subprocess
import sys
import unittest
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
        payload["items"][0]["market_depth"] = {
            "status": "ok",
            "best_ask_price": 100,
            "best_bid_price": 95,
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
        }
        rows_by_id[108]["market_depth"] = {
            "status": "ok",
            "best_ask_price": 150,
            "best_ask_quantity": 1,
            "best_bid_price": 140,
            "best_bid_quantity": 3,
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
