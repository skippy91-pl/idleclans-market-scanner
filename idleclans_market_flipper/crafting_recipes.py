"""Immutable crafting recipe data and dependency-graph utilities."""

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RecipeIngredient:
    """One named input and the quantity consumed by a single craft."""

    name: str
    qty: int
    item_id: int | None = None


@dataclass(frozen=True)
class CraftingRecipe:
    """One crafting operation and the items it consumes and produces."""

    recipe_id: str
    output_name: str
    craft_time_seconds: Decimal
    inputs: tuple[RecipeIngredient, ...]
    output_qty: int = 1
    crafting_fee: Decimal = Decimal("0")
    save_rate: float = 0.0
    output_item_id: int | None = None
    skill: str | None = None
    level_requirement: int | None = None


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def _optional_item_id(value: Any, field: str) -> int | None:
    return None if value is None else _nonnegative_int(value, field)


def _optional_nonnegative_int(value: Any, field: str) -> int | None:
    return None if value is None else _nonnegative_int(value, field)


def _optional_text(value: Any, field: str) -> str | None:
    return None if value is None else _text(value, field)


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


def _finite_float(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _nonnegative_float(value: Any, field: str) -> float:
    number = _finite_float(value, field)
    if number < 0:
        raise ValueError(f"{field} must be non-negative")
    return number


def _nonnegative_decimal(value: Any, field: str) -> Decimal:
    """Parse a finite non-negative JSON number without binary-float arithmetic."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{field} must be a finite non-negative number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite non-negative number") from exc
    if not number.is_finite() or number < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return number


def _save_rate(value: Any) -> float:
    rate = _finite_float(value, "save_rate")
    if not 0.0 <= rate < 1.0:
        raise ValueError("save_rate must be in the range [0.0, 1.0)")
    return rate


def _parse_ingredient(raw: Any) -> RecipeIngredient:
    if not isinstance(raw, dict):
        raise ValueError("each ingredient must be an object")
    return RecipeIngredient(
        name=_text(raw.get("name"), "ingredient name"),
        qty=_positive_int(raw.get("qty"), "ingredient qty"),
        item_id=_optional_item_id(raw.get("item_id"), "ingredient item_id"),
    )


def _parse_recipe(raw: Any) -> CraftingRecipe:
    if not isinstance(raw, dict) or not isinstance(raw.get("inputs"), list):
        raise ValueError("each recipe must be an object with an inputs list")
    return CraftingRecipe(
        recipe_id=_text(raw.get("recipe_id"), "recipe_id"),
        output_name=_text(raw.get("output_name"), "output_name"),
        craft_time_seconds=_nonnegative_decimal(raw.get("craft_time_seconds"), "craft_time_seconds"),
        inputs=tuple(_parse_ingredient(item) for item in raw["inputs"]),
        output_qty=_positive_int(raw.get("output_qty", 1), "output_qty"),
        crafting_fee=_nonnegative_decimal(raw.get("crafting_fee", 0), "crafting_fee"),
        save_rate=_save_rate(raw.get("save_rate", 0.0)),
        output_item_id=_optional_item_id(raw.get("output_item_id"), "output_item_id"),
        skill=_optional_text(raw.get("skill"), "skill"),
        level_requirement=_optional_nonnegative_int(raw.get("level_requirement"), "level_requirement"),
    )


def load_recipes(path: Path) -> list[CraftingRecipe]:
    """Load, parse, and validate a version-one recipe catalogue."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load recipe catalogue: {path}") from exc
    if not isinstance(document, dict):
        raise ValueError("recipe catalogue must be an object")
    version = document.get("schema_version")
    if isinstance(version, bool) or version != 1:
        raise ValueError("recipe catalogue must use schema_version 1")
    if not isinstance(document.get("source"), str) or not document["source"].strip():
        raise ValueError("recipe catalogue source must be a non-empty string")
    if not isinstance(document.get("recipes"), list):
        raise ValueError("recipe catalogue recipes must be a list")
    recipes = [_parse_recipe(item) for item in document["recipes"]]
    validate_recipe_graph(recipes)
    return recipes


def _validate_recipe(recipe: CraftingRecipe) -> None:
    _text(recipe.recipe_id, "recipe_id")
    _text(recipe.output_name, "output_name")
    _positive_int(recipe.output_qty, "output_qty")
    _nonnegative_decimal(recipe.craft_time_seconds, "craft_time_seconds")
    _nonnegative_decimal(recipe.crafting_fee, "crafting_fee")
    _save_rate(recipe.save_rate)
    if recipe.output_item_id is not None:
        _nonnegative_int(recipe.output_item_id, "output_item_id")
    if recipe.skill is not None:
        _text(recipe.skill, "skill")
    if recipe.level_requirement is not None:
        _nonnegative_int(recipe.level_requirement, "level_requirement")
    for ingredient in recipe.inputs:
        _text(ingredient.name, "ingredient name")
        _positive_int(ingredient.qty, "ingredient qty")
        if ingredient.item_id is not None:
            _nonnegative_int(ingredient.item_id, "ingredient item_id")


def _visit_recipe(
    recipe: CraftingRecipe,
    by_output: Mapping[str, CraftingRecipe],
    active: set[str],
    complete: set[str],
) -> None:
    if recipe.recipe_id in active:
        raise ValueError(f"recipe dependency cycle at {recipe.recipe_id}")
    if recipe.recipe_id in complete:
        return
    active.add(recipe.recipe_id)
    for ingredient in recipe.inputs:
        child = by_output.get(ingredient.name)
        if child is not None:
            _visit_recipe(child, by_output, active, complete)
    active.remove(recipe.recipe_id)
    complete.add(recipe.recipe_id)


def validate_recipe_graph(recipes: Sequence[CraftingRecipe]) -> dict[str, CraftingRecipe]:
    """Validate recipes and reject ambiguous outputs, invalid values, and cycles."""
    by_id: dict[str, CraftingRecipe] = {}
    by_output: dict[str, CraftingRecipe] = {}
    for recipe in recipes:
        _validate_recipe(recipe)
        if recipe.recipe_id in by_id or recipe.output_name in by_output:
            raise ValueError("recipe_id and output_name values must be unique")
        by_id[recipe.recipe_id] = recipe
        by_output[recipe.output_name] = recipe
    active: set[str] = set()
    complete: set[str] = set()
    for recipe in by_id.values():
        _visit_recipe(recipe, by_output, active, complete)
    return by_id


def _expanded_recipe_plan(
    recipe_id: str,
    recipes_by_id: Mapping[str, CraftingRecipe],
    target_crafts: int,
) -> tuple[dict[str, int], dict[str, int]]:
    """Aggregate each intermediate's total demand before rounding its craft count.

    The reachable recipe DAG is processed in topological order. A node is processed
    only after every parent has contributed its required output quantity, so shared
    dependencies and repeated ingredient rows incur one ceil operation per recipe.
    """
    by_output = {recipe.output_name: recipe for recipe in recipes_by_id.values()}
    reachable: set[str] = set()
    pending = [recipes_by_id[recipe_id]]
    while pending:
        recipe = pending.pop()
        if recipe.recipe_id in reachable:
            continue
        reachable.add(recipe.recipe_id)
        pending.extend(
            intermediate
            for ingredient in recipe.inputs
            if (intermediate := by_output.get(ingredient.name)) is not None
        )

    incoming_edges = dict.fromkeys(reachable, 0)
    for parent_id in reachable:
        for ingredient in recipes_by_id[parent_id].inputs:
            intermediate = by_output.get(ingredient.name)
            if intermediate is not None and intermediate.recipe_id in reachable:
                incoming_edges[intermediate.recipe_id] += 1

    craft_counts = {recipe_id: target_crafts}
    required_outputs = dict.fromkeys(reachable, 0)
    raw_inputs: dict[str, int] = {}
    queue = [recipe_id]
    cursor = 0
    while cursor < len(queue):
        current_id = queue[cursor]
        cursor += 1
        recipe = recipes_by_id[current_id]
        crafts = craft_counts[current_id]
        for ingredient in recipe.inputs:
            quantity = ingredient.qty * crafts
            intermediate = by_output.get(ingredient.name)
            if intermediate is None or intermediate.recipe_id not in reachable:
                raw_inputs[ingredient.name] = raw_inputs.get(ingredient.name, 0) + quantity
                continue
            child_id = intermediate.recipe_id
            required_outputs[child_id] += quantity
            incoming_edges[child_id] -= 1
            if incoming_edges[child_id] == 0:
                child_crafts = (
                    required_outputs[child_id] + intermediate.output_qty - 1
                ) // intermediate.output_qty
                craft_counts[child_id] = child_crafts
                queue.append(child_id)

    if len(craft_counts) != len(reachable):
        raise ValueError("recipe dependency graph contains a cycle")
    return craft_counts, raw_inputs


def expand_recipe_inputs(
    recipe_id: str,
    recipes_by_id: Mapping[str, CraftingRecipe],
    target_crafts: int = 1,
    expand_intermediates: bool = True,
) -> dict[str, int]:
    """Return ingredient requirements after aggregating shared intermediate demand."""
    if isinstance(target_crafts, bool) or not isinstance(target_crafts, int) or target_crafts <= 0:
        raise ValueError("target_crafts must be a positive integer")
    validated = validate_recipe_graph(tuple(recipes_by_id.values()))
    if recipe_id not in validated:
        raise ValueError(f"unknown recipe_id: {recipe_id}")
    if expand_intermediates:
        _, expanded_totals = _expanded_recipe_plan(
            recipe_id, validated, target_crafts
        )
        return expanded_totals

    direct_totals: dict[str, int] = {}
    for ingredient in validated[recipe_id].inputs:
        direct_totals[ingredient.name] = (
            direct_totals.get(ingredient.name, 0) + ingredient.qty * target_crafts
        )
    return direct_totals
