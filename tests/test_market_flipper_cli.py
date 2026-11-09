import argparse
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI_PATH = ROOT / "tools" / "market_flipper.py"
SPEC = importlib.util.spec_from_file_location("market_flipper_cli", CLI_PATH)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class MarketFlipperCliTests(unittest.TestCase):
    def test_quantities_parser_accepts_unique_positive_integers(self):
        self.assertEqual(cli.parse_quantities("1,5,10"), (1, 5, 10))

    def test_quantities_parser_rejects_duplicates_and_nonpositive_values(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.parse_quantities("1,1")
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.parse_quantities("0,5")

    def test_cli_runs_as_a_script_without_package_name_collision(self):
        result = subprocess.run(
            [sys.executable, str(CLI_PATH), "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("GET-only scanner", result.stdout)

    def test_parser_exposes_only_scan_and_manual_journal_commands(self):
        parser = cli.build_parser()
        args = parser.parse_args(["scan", "--limit", "5", "--quantities", "1,3"])
        self.assertEqual(args.command, "scan")
        self.assertEqual(args.quantities, (1, 3))
        journal_args = parser.parse_args(["journal", "--db", "test.db", "report"])
        self.assertEqual(journal_args.command, "journal")
        self.assertEqual(journal_args.journal_command, "report")


if __name__ == "__main__":
    unittest.main()
