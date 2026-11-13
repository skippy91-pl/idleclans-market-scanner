import csv
import gzip
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "tools" / "enrich_market_history_names.py"
SPEC = importlib.util.spec_from_file_location("market_history_enrichment", MODULE_PATH)
ENRICHER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ENRICHER)


class MarketHistoryNameEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.metadata = self.root / "metadata.json"
        self.metadata.write_text(json.dumps([
            {"id": 1, "name": "Spruce log"},
            {"id": 2, "name": "Normal spear"},
            {"id": 3, "name": "  "},
        ]), encoding="utf-8")
        self.catalog, self.metadata_hash, self.metadata_count = ENRICHER.load_catalog(self.metadata)

    def tearDown(self):
        self.temp.cleanup()

    def test_enriches_names_preserves_rows_and_column_order(self):
        source = self.root / "history.csv"
        source.write_text(
            "item_id,timestamp_utc,average_price\n1,2026-10-01T00:00:00Z,42\n99,2026-10-08T00:00:00Z,43\n,2026-10-15T00:00:00Z,44\n",
            encoding="utf-8",
        )
        output = self.root / "out.csv"
        report = ENRICHER.enrich_csv(source, output, self.catalog)
        with output.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(report["rows"], 3)
        self.assertEqual(report["unmatched_item_ids"], ["99"])
        self.assertEqual(rows[0], {
            "item_id": "1", "item_name": "Spruce log",
            "timestamp_utc": "2026-10-01T00:00:00Z", "average_price": "42"
        })
        self.assertEqual(rows[1]["item_name"], "Item #99")
        self.assertEqual(rows[2]["item_name"], "Unknown item")
        self.assertEqual(report["output_columns"], ["item_id", "item_name", "timestamp_utc", "average_price"])

    def test_replaces_existing_item_name_without_duplicate_column(self):
        source = self.root / "coverage.csv"
        source.write_text("item_id,item_name,point_count\n2,Old name,53\n", encoding="utf-8")
        output = self.root / "named.csv"
        ENRICHER.enrich_csv(source, output, self.catalog)
        with output.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(reader.fieldnames, ["item_id", "item_name", "point_count"])
            self.assertEqual(next(reader)["item_name"], "Normal spear")

    def test_reads_gzip_csv(self):
        source = self.root / "history.csv.gz"
        with gzip.open(source, "wt", encoding="utf-8", newline="") as stream:
            stream.write("item_id,average_price\n1,10\n")
        output = self.root / "history_named.csv"
        report = ENRICHER.enrich_csv(source, output, self.catalog)
        self.assertEqual(report["rows"], 1)
        self.assertIn("Spruce log", output.read_text(encoding="utf-8-sig"))

    def test_rejects_duplicate_metadata_ids(self):
        self.metadata.write_text(json.dumps([
            {"id": 1, "name": "Spruce log"},
            {"id": "1.0", "name": "Duplicate"},
        ]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "zduplikowane ID"):
            ENRICHER.load_catalog(self.metadata)

    def test_rejects_duplicate_id_even_when_first_name_is_empty(self):
        self.metadata.write_text(json.dumps([
            {"id": 1, "name": "  "},
            {"id": 1, "name": "Spruce log"},
        ]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "zduplikowane ID"):
            ENRICHER.load_catalog(self.metadata)

    def test_rejects_missing_item_id_column(self):
        source = self.root / "bad.csv"
        source.write_text("id,price\n1,3\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "item_id"):
            ENRICHER.enrich_csv(source, self.root / "out.csv", self.catalog)

    def test_cli_maps_multiple_inputs_to_outputs_in_argument_order(self):
        first_input = self.root / "first.csv"
        second_input = self.root / "second.csv"
        first_input.write_text("item_id,average_price\\n1,10\\n", encoding="utf-8")
        second_input.write_text("item_id,average_price\\n2,20\\n", encoding="utf-8")
        output_dir = self.root / "multiple-output"

        result = subprocess.run([
            sys.executable, str(MODULE_PATH),
            "--metadata", str(self.metadata),
            "--input", str(first_input),
            "--input", str(second_input),
            "--output-dir", str(output_dir),
        ], capture_output=True, text=True, check=False)

        self.assertEqual(result.returncode, 0, result.stderr)
        first_output = output_dir / "first_named.csv"
        second_output = output_dir / "second_named.csv"
        self.assertTrue(first_output.is_file())
        self.assertTrue(second_output.is_file())

        with first_output.open(encoding="utf-8-sig", newline="") as stream:
            first_rows = list(csv.DictReader(stream))
        with second_output.open(encoding="utf-8-sig", newline="") as stream:
            second_rows = list(csv.DictReader(stream))
        self.assertEqual([row["item_name"] for row in first_rows], ["Spruce log"])
        self.assertEqual([row["item_name"] for row in second_rows], ["Normal spear"])

        report = json.loads(
            (output_dir / "item_metadata_enrichment_report.json").read_text(encoding="utf-8")
        )
        generated = report["generated_files"]
        self.assertEqual(len(generated), 2)
        self.assertEqual(
            [Path(entry["input_file"]).name for entry in generated],
            ["first.csv", "second.csv"],
        )
        self.assertEqual(
            [Path(entry["output_file"]).name for entry in generated],
            ["first_named.csv", "second_named.csv"],
        )

    def test_cli_generates_reports_and_hash_manifest(self):
        source = self.root / "change.csv"
        source.write_text("item_id,percent_change\n1,12\n", encoding="utf-8")
        output_dir = self.root / "output"
        result = subprocess.run([
            sys.executable, str(MODULE_PATH), "--metadata", str(self.metadata),
            "--input", str(source), "--output-dir", str(output_dir),
        ], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((output_dir / "item_metadata_enrichment_report.json").read_text(encoding="utf-8"))
        self.assertFalse(report["network_access"])
        self.assertEqual(report["generated_files"][0]["rows"], 1)
        self.assertTrue((output_dir / "change_named.csv").is_file())


if __name__ == "__main__":
    unittest.main()
