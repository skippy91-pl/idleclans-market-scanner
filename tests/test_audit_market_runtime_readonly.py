import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import audit_market_runtime_readonly as audit


class LogTriageTests(unittest.TestCase):
    def test_recognizes_iso_and_european_timestamps(self):
        self.assertEqual(audit.find_timestamp("2026-10-27 12:30:03,120 ERROR failed"), "2026-10-27T12:30:03.120000")
        self.assertEqual(audit.find_timestamp("27.10.2026 12:30:03 WARN"), "2026-10-27T12:30:03")

    def test_classifies_and_redacts_sample(self):
        line = "2026-10-27T12:30:03Z ERROR Discord webhook failed https://discord.com/api/webhooks/123/secret token=supersecret url: /api/push/PushToken123456789?status=up&msg=ok"
        report = audit.analyze_log_from_lines("sample.log", [line])
        self.assertEqual(report["timestamps_detected"], 1)
        self.assertEqual(report["categories"]["error_webhook"], 1)
        excerpt = report["samples"][0]["excerpt"]
        self.assertNotIn("123/secret", excerpt)
        self.assertNotIn("supersecret", excerpt)
        self.assertNotIn("https://discord.com", excerpt)
        self.assertNotIn("PushToken123456789", excerpt)
        self.assertNotIn("msg=ok", excerpt)


    def test_mixed_timestamp_awareness_does_not_raise(self):
        values = [
            audit.parse_timestamp("2026-10-25T10:00:00+00:00"),
            audit.parse_timestamp("2026-10-26T10:00:00"),
        ]
        report = audit.timestamp_range_report([value for value in values if value])
        self.assertEqual(report["timestamp_awareness"], "mixed")
        self.assertIsNone(report["timestamp_min"])
        self.assertIn("timestamp_min_aware", report)
        self.assertIn("timestamp_min_naive", report)

class ArchiveInspectionTests(unittest.TestCase):
    def test_csv_archive_schema_and_date_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / audit.ARCHIVE_NAME
            with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "export/market_history.csv",
                    "item_id,timestamp_utc,lowest_sell_price,avg_24h_price,avg_7d_price,trade_volume,tax_pct\n"
                    "42,2026-10-25T10:00:00+00:00,100,120,115,15,2\n"
                    "43,2026-10-26T10:00:00+00:00,200,220,215,18,2\n",
                )
            report = audit.inspect_archive(root, root)
            self.assertTrue(report["exists"])
            self.assertEqual(report["zip_integrity"], "ok")
            member = report["data_members"][0]
            self.assertEqual(member["data_rows_scanned"], 2)
            self.assertEqual(member["distinct_item_ids_seen"], 2)
            self.assertTrue(member["full_replay_schema_present"])
            self.assertEqual(member["rows_with_all_replay_fields"], 2)
            self.assertEqual(member["timestamp_min"], "2026-10-25T10:00:00+00:00")

    def test_missing_archive_is_reported_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = audit.inspect_archive(Path(tmp), Path(tmp))
            self.assertFalse(report["exists"])


if __name__ == "__main__":
    unittest.main()
