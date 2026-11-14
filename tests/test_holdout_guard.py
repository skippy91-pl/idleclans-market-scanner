"""Prevent active modules from reading any holdout data or filesystem path."""

import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "idleclans_market_flipper"


class HoldoutGuardTests(unittest.TestCase):
    def test_active_package_has_no_holdout_references(self):
        offenders = [
            str(path.relative_to(PACKAGE.parent))
            for path in sorted(PACKAGE.rglob("*.py"))
            if "holdout" in path.read_text(encoding="utf-8").lower()
        ]
        self.assertEqual(offenders, [], f"holdout reference found in active code: {offenders}")


if __name__ == "__main__":
    unittest.main()
