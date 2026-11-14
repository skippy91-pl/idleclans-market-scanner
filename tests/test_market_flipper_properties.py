"""Property-based invariants for the Market Flipper analysis engine."""

import decimal
import unittest

from hypothesis import given, settings
from hypothesis import strategies as st

from idleclans_market_flipper.core import analyze_order_book

POSITIVE_PRICE = st.integers(min_value=1, max_value=1_000_000)
POSITIVE_QUANTITY = st.integers(min_value=1, max_value=10_000)
TAX_RATE = st.decimals(
    min_value=decimal.Decimal("0"),
    max_value=decimal.Decimal("0.5"),
    places=3,
    allow_nan=False,
    allow_infinity=False,
)


def analyze_case(
    best_bid: int,
    best_ask: int,
    quantity: int,
    tax_rate: decimal.Decimal,
    undercut_ticks: int = 1,
) -> dict:
    """Run the public engine with a complete one-level order book."""
    depth = {
        "depth_status": "ok",
        "sell_levels": [{"price": float(best_ask), "quantity": float(quantity)}],
        "buy_levels": [{"price": float(best_bid), "quantity": float(quantity)}],
    }
    return analyze_order_book(
        item_id=1,
        name="Hypothesis item",
        depth=depth,
        sell_tax_percentage=tax_rate * decimal.Decimal("100"),
        quantities=(quantity,),
        undercut_ticks=undercut_ticks,
    )


class MarketFlipperPropertyTests(unittest.TestCase):
    @settings(max_examples=100, deadline=None)
    @given(
        best_bid=POSITIVE_PRICE,
        best_ask=POSITIVE_PRICE,
        quantity=POSITIVE_QUANTITY,
        tax_rate=TAX_RATE,
    )
    def test_net_profit_never_exceeds_raw_spread_before_tax(
        self,
        best_bid: int,
        best_ask: int,
        quantity: int,
        tax_rate: decimal.Decimal,
    ):
        report = analyze_case(best_bid, best_ask, quantity, tax_rate)
        raw_spread = best_ask - best_bid
        reference_profit = report["reference_prices"][
            "passive_net_profit_per_unit_after_tax"
        ]
        self.assertLessEqual(reference_profit, raw_spread + 1e-9)

        priority = report["quantity_scenarios"][str(quantity)]["priority_passive"]
        if priority["viable"]:
            self.assertLessEqual(
                priority["net_profit"],
                raw_spread * quantity + 1e-9,
            )

    @settings(max_examples=100, deadline=None)
    @given(
        best_bid=POSITIVE_PRICE,
        best_ask=POSITIVE_PRICE,
        quantity=POSITIVE_QUANTITY,
        tax_rate=TAX_RATE,
        undercut_ticks=st.integers(min_value=1, max_value=100),
    )
    def test_viable_priority_passive_quotes_never_cross_the_spread(
        self,
        best_bid: int,
        best_ask: int,
        quantity: int,
        tax_rate: decimal.Decimal,
        undercut_ticks: int,
    ):
        report = analyze_case(
            best_bid,
            best_ask,
            quantity,
            tax_rate,
            undercut_ticks,
        )
        priority = report["quantity_scenarios"][str(quantity)]["priority_passive"]
        if priority["viable"]:
            self.assertLess(
                priority["priority_buy_price"],
                priority["priority_sell_price"],
            )

    @settings(max_examples=100, deadline=None)
    @given(
        best_bid=POSITIVE_PRICE,
        quantity=POSITIVE_QUANTITY,
        tax_rate=TAX_RATE,
        undercut_ticks=st.integers(min_value=1, max_value=100),
        spread_reduction=st.integers(min_value=0, max_value=100),
    )
    def test_disabled_or_too_narrow_priority_passive_quotes_are_rejected(
        self,
        best_bid: int,
        quantity: int,
        tax_rate: decimal.Decimal,
        undercut_ticks: int,
        spread_reduction: int,
    ):
        best_ask = max(1, best_bid + 2 * undercut_ticks - spread_reduction)
        disabled = analyze_case(best_bid, best_ask, quantity, tax_rate, 0)
        narrow = analyze_case(
            best_bid,
            best_ask,
            quantity,
            tax_rate,
            undercut_ticks,
        )
        disabled_priority = disabled["quantity_scenarios"][str(quantity)][
            "priority_passive"
        ]
        narrow_priority = narrow["quantity_scenarios"][str(quantity)][
            "priority_passive"
        ]
        self.assertFalse(disabled_priority["viable"])
        self.assertFalse(narrow_priority["viable"])

    @settings(max_examples=100, deadline=None)
    @given(
        best_bid=POSITIVE_PRICE,
        best_ask=POSITIVE_PRICE,
        quantity=POSITIVE_QUANTITY,
        tax_rate=TAX_RATE,
    )
    def test_sufficient_visible_liquidity_has_complete_fill_estimates(
        self,
        best_bid: int,
        best_ask: int,
        quantity: int,
        tax_rate: decimal.Decimal,
    ):
        report = analyze_case(best_bid, best_ask, quantity, tax_rate)
        feasibility = report["quantity_scenarios"][str(quantity)][
            "execution_feasibility"
        ]
        self.assertEqual(
            feasibility["liquidity_status"],
            "sufficient_visible_liquidity",
        )
        for side in ("entry_fill_estimate", "exit_fill_estimate"):
            estimate = feasibility[side]
            self.assertEqual(estimate["visible_fill_ratio"], 1.0)
            self.assertEqual(estimate["unfilled_quantity"], 0.0)

    @settings(max_examples=100, deadline=None)
    @given(
        best_bid=POSITIVE_PRICE,
        best_ask=POSITIVE_PRICE,
        quantity=POSITIVE_QUANTITY,
        tax_rate=TAX_RATE,
        undercut_ticks=st.integers(min_value=0, max_value=100),
    )
    def test_analysis_is_deterministic_for_identical_inputs(
        self,
        best_bid: int,
        best_ask: int,
        quantity: int,
        tax_rate: decimal.Decimal,
        undercut_ticks: int,
    ):
        first = analyze_case(
            best_bid,
            best_ask,
            quantity,
            tax_rate,
            undercut_ticks,
        )
        second = analyze_case(
            best_bid,
            best_ask,
            quantity,
            tax_rate,
            undercut_ticks,
        )
        self.assertEqual(first, second)
