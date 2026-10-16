import unittest
from pathlib import Path

import market_scanner as scanner



class ProjectPathTests(unittest.TestCase):
    def test_database_and_state_paths_are_anchored_to_script_directory(self):
        project_dir = Path(scanner.__file__).resolve().parent
        self.assertEqual(scanner.PROJECT_DIR, project_dir)
        self.assertEqual(Path(scanner.DB_FILE), project_dir / "market_history.db")
        self.assertEqual(Path(scanner.STATE_FILE), project_dir / "scanner_state.json")
        self.assertTrue(Path(scanner.DB_FILE).is_absolute())
        self.assertTrue(Path(scanner.STATE_FILE).is_absolute())


class NumberValidationTests(unittest.TestCase):
    def test_positive_number_accepts_positive_finite_values(self):
        self.assertTrue(scanner.is_positive_number(1))
        self.assertTrue(scanner.is_positive_number("2.5"))

    def test_positive_number_rejects_zero_negative_and_non_finite(self):
        for value in (0, -1, "nan", "inf", None, "not-a-number"):
            with self.subTest(value=value):
                self.assertFalse(scanner.is_positive_number(value))

    def test_nonnegative_number_accepts_zero(self):
        self.assertTrue(scanner.is_nonnegative_number(0))
        self.assertTrue(scanner.is_nonnegative_number("3"))

    def test_nonnegative_number_rejects_negative_and_non_finite(self):
        for value in (-1, "-0.1", "nan", "inf", None, "invalid"):
            with self.subTest(value=value):
                self.assertFalse(scanner.is_nonnegative_number(value))


class OpportunityCalculationTests(unittest.TestCase):
    def setUp(self):
        self.item_price = {
            "itemId": 42,
            "lowestSellPrice": 100,
            "dailyAveragePrice": 150,
        }
        self.catalog = {42: {"name": "Test Item"}}
        self.volumes = {42: 20}
        self.averages_7d = {42: 120}

    def calculate(self, **overrides):
        args = {
            "item_price": self.item_price,
            "item_id": 42,
            "catalog": self.catalog,
            "volumes": self.volumes,
            "averages_7d": self.averages_7d,
            "tax_pct": 10,
        }
        args.update(overrides)
        return scanner.calculate_opportunity(**args)

    def test_calculates_profit_after_tax(self):
        result = self.calculate()
        self.assertIsNotNone(result)
        self.assertEqual(result["name"], "Test Item")
        self.assertEqual(result["buy_price"], 100)
        self.assertEqual(result["profit"], 35.0)
        self.assertEqual(result["margin_pct"], 35.0)
        self.assertTrue(result["is_mega_flip"])

    def test_rejects_missing_or_invalid_price(self):
        for value in (None, 0, -1, "invalid"):
            with self.subTest(value=value):
                item = dict(self.item_price, lowestSellPrice=value)
                self.assertIsNone(self.calculate(item_price=item))

    def test_rejects_minimum_buy_price_below_threshold(self):
        item = dict(self.item_price, lowestSellPrice=49)
        self.assertIsNone(self.calculate(item_price=item))

    def test_rejects_insufficient_volume(self):
        self.assertIsNone(self.calculate(volumes={42: 9}))

    def test_rejects_margin_below_threshold(self):
        item = dict(self.item_price, dailyAveragePrice=117)
        self.assertIsNone(self.calculate(item_price=item))

    def test_accepts_numeric_string_volume(self):
        result = self.calculate(volumes={42: "20"})
        self.assertIsNotNone(result)
        self.assertEqual(result["volume_24h"], 20)

    def test_rejects_invalid_tax_rate(self):
        for tax in (-1, 100.1, "nan", "invalid", None):
            with self.subTest(tax=tax):
                self.assertIsNone(self.calculate(tax_pct=tax))

    def test_accepts_zero_tax_rate(self):
        result = self.calculate(tax_pct=0)
        self.assertIsNotNone(result)
        self.assertEqual(result["profit"], 50.0)

    def test_rejects_missing_seven_day_average(self):
        self.assertIsNone(self.calculate(averages_7d={}))

    def test_rejects_price_spike(self):
        item = dict(self.item_price, dailyAveragePrice=200)
        self.assertIsNone(self.calculate(item_price=item))


if __name__ == "__main__":
    unittest.main()
