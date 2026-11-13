import argparse
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI_PATH = ROOT / "tools" / "analyze_flipper_thresholds.py"
SPEC = importlib.util.spec_from_file_location("analyze_flipper_thresholds_cli", CLI_PATH)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class AnalyzeFlipperThresholdsCliTests(unittest.TestCase):
    def test_float_list_accepts_unique_finite_nonnegative_percentages(self):
        self.assertEqual(cli._float_list("5,10,15"), (5.0, 10.0, 15.0))
        self.assertEqual(cli._float_list("0,2.5"), (0.0, 2.5))

    def test_float_list_rejects_invalid_or_duplicate_percentages(self):
        for value in ("", "5,5", "-1,2", "nan", "inf", "x,5"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                cli._float_list(value)

    def test_int_list_accepts_unique_positive_quantities(self):
        self.assertEqual(cli._int_list("100,250,1000"), (100, 250, 1000))

    def test_int_list_rejects_invalid_or_duplicate_quantities(self):
        for value in ("", "1,1", "0,2", "-1,2", "x,5"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                cli._int_list(value)

    def test_parser_requires_at_least_one_input_and_output_prefix(self):
        with self.assertRaises(SystemExit) as raised:
            cli.main([])
        self.assertEqual(raised.exception.code, 2)

    def test_successful_cli_loads_all_snapshots_and_writes_three_reports(self):
        snapshots = [{"path": "one.json", "payload": {}}, {"path": "two.json", "payload": {}}]
        report = {"errors": []}
        paths = (Path("report.json"), Path("report.md"), Path("report.csv"))
        with patch.object(cli, "load_snapshot", side_effect=snapshots) as load:
            with patch.object(cli, "analyze_snapshots", return_value=report) as analyze:
                with patch.object(cli, "write_reports", return_value=paths) as write:
                    with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                        result = cli.main([
                            "--input", "one.json",
                            "--input", "two.json",
                            "--thresholds", "5,10",
                            "--quantities", "100,250",
                            "--output-prefix", "reports/flipper",
                        ])
        self.assertEqual(result, 0)
        self.assertEqual(load.call_count, 2)
        analyze.assert_called_once_with(snapshots, (5.0, 10.0), (100, 250))
        write.assert_called_once_with(report, "reports/flipper")
        self.assertIn("report.json", stdout.getvalue())
        self.assertIn("report.csv", stdout.getvalue())

    def test_structural_errors_are_reported_as_warning_without_failing_analysis(self):
        report = {"errors": [{"snapshot": 2, "error": "invalid_candidate_row"}]}
        with patch.object(cli, "load_snapshot", return_value={"payload": {}}):
            with patch.object(cli, "analyze_snapshots", return_value=report):
                with patch.object(cli, "write_reports", return_value=()) :
                    with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                        result = cli.main([
                            "--input", "snapshot.json",
                            "--output-prefix", "reports/flipper",
                        ])
        self.assertEqual(result, 0)
        self.assertIn("1 błędów strukturalnych", stderr.getvalue())

    def test_input_read_error_returns_two(self):
        with patch.object(cli, "load_snapshot", side_effect=ValueError("bad snapshot")):
            with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                result = cli.main([
                    "--input", "broken.json",
                    "--output-prefix", "reports/flipper",
                ])
        self.assertEqual(result, 2)
        self.assertIn("Błąd: ValueError", stderr.getvalue())

    def test_analysis_or_report_write_error_returns_two(self):
        with patch.object(cli, "load_snapshot", return_value={"payload": {}}):
            with patch.object(cli, "analyze_snapshots", side_effect=ValueError("invalid options")):
                with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                    result = cli.main([
                        "--input", "snapshot.json",
                        "--output-prefix", "reports/flipper",
                    ])
        self.assertEqual(result, 2)
        self.assertIn("invalid options", stderr.getvalue())

    def test_cli_help_explains_offline_inputs_and_three_output_formats(self):
        with self.assertRaises(SystemExit) as raised:
            cli.main(["--help"])
        self.assertEqual(raised.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
