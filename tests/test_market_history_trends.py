import csv
import gzip
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "tools" / "analyze_market_history_trends.py"
SPEC = importlib.util.spec_from_file_location("market_history_trends", MODULE_PATH)
ANALYZER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ANALYZER)


class MarketHistoryTrendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "history.csv"
        self.rows = []
        start = datetime(2026, 1, 1, tzinfo=UTC)
        for index in range(14):
            ts = start + timedelta(weeks=index)
            self.rows.append({
                "item_id": "1", "item_name": "Test sword",
                "timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "lowes_sell_price": str(8 + index),
                "highest_sell_price": str(20 + index),
                "average_price": str(10 + index),
                "trade_volume": str(100 + index),
            })
        self.write_csv(self.source, self.rows)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def write_csv(path, rows, encoding="utf-8"):
        with path.open("w", encoding=encoding, newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    def test_calculates_exact_13_week_change(self):
        rows = ANALYZER.load_history(self.source)
        meta, summary = ANALYZER.summarize(rows)
        item = summary[0]
        self.assertEqual(meta["input_rows"], 14)
        self.assertEqual(meta["distinct_timestamps"], 14)
        self.assertTrue(item["has_exact_13w_endpoints"])
        self.assertEqual(item["change_13w_pct"], 130.0)
        self.assertEqual(item["average_price_13w_start"], 10)
        self.assertEqual(item["average_price_13w_end"], 23)
        self.assertEqual(item["positive_observed_steps"], 13)
        self.assertEqual(item["negative_observed_steps"], 0)
        self.assertEqual(meta["timestamp_gap_days_counts"], {"7": 13})

    def test_single_observation_has_no_price_steps(self):
        self.write_csv(self.source, [self.rows[0]])
        rows = ANALYZER.load_history(self.source)

        meta, summary = ANALYZER.summarize(rows)

        self.assertEqual(meta["input_rows"], 1)
        self.assertEqual(len(summary), 1)
        item = summary[0]
        self.assertEqual(item["positive_observed_steps"], 0)
        self.assertEqual(item["negative_observed_steps"], 0)
        self.assertEqual(item["unchanged_observed_steps"], 0)
        self.assertIsNone(item["median_abs_observed_step_change_pct"])

    def test_single_global_timestamp_has_no_timestamp_gaps(self):
        first = dict(self.rows[0])
        second = dict(self.rows[1])
        second["item_id"] = "2"
        second["timestamp_utc"] = first["timestamp_utc"]
        self.write_csv(self.source, [first, second])

        meta, summary = ANALYZER.summarize(ANALYZER.load_history(self.source))

        self.assertEqual(meta["input_rows"], 2)
        self.assertEqual(meta["distinct_timestamps"], 1)
        self.assertEqual(meta["timestamp_gap_days_counts"], {})
        self.assertEqual(len(summary), 2)

    def test_does_not_interpolate_missing_trade_bucket(self):
        self.write_csv(self.source, [self.rows[0], self.rows[-1]])
        meta, summary = ANALYZER.summarize(ANALYZER.load_history(self.source))
        self.assertEqual(meta["input_rows"], 2)
        self.assertTrue(summary[0]["has_exact_13w_endpoints"])
        self.assertEqual(summary[0]["change_13w_pct"], 130.0)

    def test_reads_gzip(self):
        path = self.root / "history.csv.gz"
        with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.rows[0].keys()))
            writer.writeheader()
            writer.writerows(self.rows)
        self.assertEqual(len(ANALYZER.load_history(path)), 14)


    def test_reads_utf8_bom_and_compact_timezone_offset(self):
        row = dict(self.rows[0])
        row["timestamp_utc"] = "2026-01-01T00:00:00+0000"
        self.write_csv(self.source, [row], encoding="utf-8-sig")

        rows = ANALYZER.load_history(self.source)

        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["timestamp"],
            ANALYZER.parse_timestamp("2026-01-01T00:00:00+0000"),
        )

    def test_duplicate_item_timestamp_keeps_last_observation(self):
        first = dict(self.rows[0])
        last = dict(self.rows[0])
        last["item_name"] = "Updated sword"
        last["average_price"] = "99"
        self.write_csv(self.source, [first, last])

        rows = ANALYZER.load_history(self.source)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["item_name"], "Updated sword")
        self.assertEqual(rows[0]["average_price"], 99.0)

    def test_lazy_loader_matches_legacy_reference_for_unique_rows(self):
        import csv as csv_module

        expected = []
        with self.source.open("r", encoding="utf-8", newline="") as stream:
            for source in csv_module.DictReader(stream):
                item_id = int(source["item_id"].strip())
                expected.append({
                    "item_id": item_id,
                    "item_name": source.get("item_name", "").strip() or f"Item #{item_id}",
                    "timestamp": ANALYZER.parse_timestamp(source["timestamp_utc"]),
                    "average_price": ANALYZER.number(source["average_price"], "average_price"),
                    "trade_volume": ANALYZER.number(source["trade_volume"], "trade_volume"),
                })

        self.assertEqual(ANALYZER.load_history(self.source), expected)

    def test_rejects_timezone_naive_timestamp(self):
        bad = dict(self.rows[0])
        bad["timestamp_utc"] = "2026-01-01T00:00:00"
        self.write_csv(self.source, [bad])
        with self.assertRaisesRegex(ValueError, "strefę czasową"):
            ANALYZER.load_history(self.source)

    def test_rejects_nonfinite_numbers(self):
        bad = dict(self.rows[0])
        bad["average_price"] = "nan"
        self.write_csv(self.source, [bad])
        with self.assertRaisesRegex(ValueError, "skończona i nieujemna"):
            ANALYZER.load_history(self.source)

    def test_requires_history_schema(self):
        self.source.write_text("item_id,average_price\n1,10\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Brak wymaganych kolumn"):
            ANALYZER.load_history(self.source)

    def test_cli_writes_csv_json_and_markdown(self):
        output_dir = self.root / "out"
        result = subprocess.run([
            sys.executable, str(MODULE_PATH), "--input", str(self.source),
            "--output-dir", str(output_dir),
        ], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("market_history_trends_by_item.csv",
                     "market_history_trends_summary.json",
                     "market_history_trends_report.md"):
            self.assertTrue((output_dir / name).is_file(), name)
        data = json.loads((output_dir / "market_history_trends_summary.json").read_text(encoding="utf-8"))
        self.assertEqual(data["item_count"], 1)
        self.assertIn("buckets without trades", data["missing_buckets_note"])


if __name__ == "__main__":
    unittest.main()
