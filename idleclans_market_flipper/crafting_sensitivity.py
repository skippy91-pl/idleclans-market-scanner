"""Deterministic price sensitivity analysis for crafting arbitrage snapshots."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from idleclans_market_flipper.crafting_arbitrage import (
    CraftingArbitrageResult,
    OrderBooks,
    evaluate_recipe,
)
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    expand_recipe_inputs,
)


@dataclass(frozen=True)
class SensitivityScenario:
    """Price and tax assumptions applied to one immutable market snapshot."""

    name: str
    input_price_multiplier: Decimal
    output_price_multiplier: Decimal
    tax_rate_override: Decimal | None = None


ScenarioResult = tuple[SensitivityScenario, CraftingArbitrageResult]


@dataclass(frozen=True)
class RecipeSensitivityReport:
    """Worst-case profitability and scenario valuations for one recipe."""

    recipe_id: str
    output_name: str
    scenario_results: tuple[ScenarioResult, ...]
    resilient: bool
    worst_case_net_profit: float | None
    worst_case_gp_per_hour: float | None


def default_sensitivity_scenarios() -> tuple[SensitivityScenario, ...]:
    """Return the five stable baseline and stress scenarios."""
    return (
        SensitivityScenario("base", Decimal("1.0"), Decimal("1.0")),
        SensitivityScenario("inputs_plus_5pct", Decimal("1.05"), Decimal("1.0")),
        SensitivityScenario("inputs_plus_10pct", Decimal("1.10"), Decimal("1.0")),
        SensitivityScenario("output_minus_10pct", Decimal("1.0"), Decimal("0.90")),
        SensitivityScenario("combined_stress", Decimal("1.10"), Decimal("0.90")),
    )


def _multiplier(value: Decimal, field: str) -> Decimal:
    """Validate a finite positive multiplier without float conversion."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite positive Decimal") from exc
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{field} must be a finite positive Decimal")
    return number


def _positive_price(value: object) -> bool:
    """Match V3 by discarding malformed or non-positive price levels."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return False
    return number.is_finite() and number > 0


def _scaled_levels(
    levels: Sequence[Mapping[str, float]], multiplier: Decimal
) -> list[dict[str, float]]:
    """Copy one order-book side and scale valid price fields only."""
    return [
        {**level, "price": float(Decimal(str(level["price"])) * multiplier)}
        for level in levels if _positive_price(level.get("price"))
    ]


def _scaled_snapshot(
    books: OrderBooks, inputs: set[str], output_name: str,
    scenario: SensitivityScenario,
) -> OrderBooks:
    """Copy a snapshot while scaling ingredient asks and both output sides."""
    scaled: dict[str, dict[str, Sequence[Mapping[str, float]]]] = {}
    for item, depth in books.items():
        copied = dict(depth)
        if item in inputs:
            copied["sell_levels"] = _scaled_levels(
                depth.get("sell_levels", ()), scenario.input_price_multiplier
            )
        if item == output_name:
            for side in ("sell_levels", "buy_levels"):
                copied[side] = _scaled_levels(
                    depth.get(side, ()), scenario.output_price_multiplier
                )
        scaled[item] = copied
    return scaled


def _scenario_tax(
    scenario: SensitivityScenario, tax_rate: Decimal | float
) -> Decimal:
    """Select the scenario tax override or preserve the caller's Decimal rate."""
    return (
        scenario.tax_rate_override
        if scenario.tax_rate_override is not None
        else Decimal(str(tax_rate))
    )


def _scenario_result(
    recipe_id: str, recipes: Mapping[str, CraftingRecipe], books: OrderBooks,
    target_crafts: int, tax_rate: Decimal | float, undercut_ticks: int,
    expand_intermediates: bool, inputs: set[str], scenario: SensitivityScenario,
) -> ScenarioResult:
    """Evaluate one scenario on its own copied order-book snapshot."""
    snapshot = _scaled_snapshot(books, inputs, recipes[recipe_id].output_name, scenario)
    result = evaluate_recipe(
        recipe_id, recipes, snapshot, target_crafts,
        tax_rate=_scenario_tax(scenario, tax_rate), undercut_ticks=undercut_ticks,
        expand_intermediates=expand_intermediates,
    )
    return scenario, result


def _worst_metric(results: tuple[ScenarioResult, ...], field: str) -> float | None:
    """Return a worst-case metric only when every scenario is fully valued."""
    values = [getattr(result.instant, field) for _, result in results]
    return min(values) if values and all(value is not None for value in values) else None


def _validate_scenarios(scenarios: Sequence[SensitivityScenario]) -> None:
    """Reject empty scenario sets and invalid price multipliers."""
    if not scenarios:
        raise ValueError("at least one sensitivity scenario is required")
    for scenario in scenarios:
        _multiplier(scenario.input_price_multiplier, "input_price_multiplier")
        _multiplier(scenario.output_price_multiplier, "output_price_multiplier")


def _evaluate_scenarios(
    recipe_id: str, recipes: Mapping[str, CraftingRecipe], books: OrderBooks,
    target: int, tax_rate: Decimal | float, ticks: int, expand: bool,
    inputs: set[str], scenarios: Sequence[SensitivityScenario],
) -> tuple[ScenarioResult, ...]:
    """Evaluate every scenario against an independent derived snapshot."""
    return tuple(
        _scenario_result(recipe_id, recipes, books, target, tax_rate, ticks,
                         expand, inputs, scenario)
        for scenario in scenarios
    )


def _is_resilient(results: tuple[ScenarioResult, ...]) -> bool:
    """Require every scenario to be feasible and net profitable."""
    return all(
        result.instant.feasible and result.instant.net_profit is not None
        and result.instant.net_profit > 0 for _, result in results
    )


def evaluate_recipe_sensitivity(
    recipe_id: str, recipes: Mapping[str, CraftingRecipe], books: OrderBooks,
    target_crafts: int = 1, *, tax_rate: Decimal | float = 0.01, undercut_ticks: int = 1,
    expand_intermediates: bool = True, scenarios: Sequence[SensitivityScenario] | None = None,
) -> RecipeSensitivityReport:
    """Evaluate price shocks through V3 without mutating the frozen snapshot."""
    selected = tuple(scenarios) if scenarios is not None else default_sensitivity_scenarios()
    _validate_scenarios(selected)
    if recipe_id not in recipes:
        raise ValueError(f"unknown recipe_id: {recipe_id}")
    inputs = set(expand_recipe_inputs(recipe_id, recipes, target_crafts, expand_intermediates))
    results = _evaluate_scenarios(
        recipe_id, recipes, books, target_crafts, tax_rate, undercut_ticks,
        expand_intermediates, inputs, selected,
    )
    return RecipeSensitivityReport(
        recipe_id, recipes[recipe_id].output_name, results, _is_resilient(results),
        _worst_metric(results, "net_profit"), _worst_metric(results, "gp_per_hour"),
    )
