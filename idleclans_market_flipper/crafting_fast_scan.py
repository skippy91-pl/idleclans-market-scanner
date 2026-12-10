"""Shared WAL cache, global request limiter and optimistic Crafting DAG funnel."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from idleclans_market_flipper.crafting_depth import (
    MAX_UNBOUNDED_CRAFTS,
    DepthPathEvaluation,
    PathMode,
    evaluate_depth_path,
)
from idleclans_market_flipper.crafting_recipes import (
    CraftingRecipe,
    _expanded_recipe_plan,
    expand_recipe_inputs,
)

DEFAULT_CACHE_PATH = Path(os.environ.get("IDLECLANS_CACHE_DB", "/var/lib/idleclans/cache.sqlite"))
CACHE_SCHEMA_VERSION = 1
CACHE_PARAMS_HASH = hashlib.sha256(b"comprehensive-depth-v1").hexdigest()
GLOBAL_WINDOW_SECONDS = 60.0
GLOBAL_REQUEST_LIMIT = 45
INFLIGHT_LEASE_SECONDS = 12.0
# Cache TTL must not exceed the selector's book-freshness contract.
MAX_BOOK_AGE_SECONDS = 180.0
PRODUCT_TTL_SECONDS = 75.0
INGREDIENT_TTL_SECONDS = MAX_BOOK_AGE_SECONDS
NEGATIVE_TTL_SECONDS = 60.0


def as_decimal(value: object) -> Decimal | None:
    """Convert a market price at the API boundary without binary-float math."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def decimalize_book(book: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize valid levels and retain counters for every discarded input row."""
    normalized: dict[str, Any] = {}
    level_quality: dict[str, dict[str, Any]] = {}
    for side in ("sell_levels", "buy_levels"):
        rows = book.get(side, [])
        if not isinstance(rows, list):
            normalized[side] = []
            level_quality[side] = {
                "input_count": None,
                "accepted_count": 0,
                "rejected_count": None,
                "invalid_shape": True,
            }
            continue
        quality = {
            "input_count": len(rows),
            "accepted_count": 0,
            "rejected_count": 0,
            "invalid_shape": False,
        }
        levels: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, Mapping):
                quality["rejected_count"] += 1
                continue
            price = as_decimal(row.get("price"))
            units = _positive_int(row.get("quantity"))
            if price is None or units is None:
                quality["rejected_count"] += 1
                continue
            levels.append({"price": price, "quantity": units})
            quality["accepted_count"] += 1
        normalized[side] = levels
        previous_quality = book.get("level_quality")
        previous_side = (
            previous_quality.get(side)
            if isinstance(previous_quality, Mapping)
            else None
        )
        if isinstance(previous_side, Mapping):
            quality = {
                key: previous_side.get(key, value)
                for key, value in quality.items()
            }
        level_quality[side] = quality
    normalized["level_quality"] = level_quality
    for key, value in book.items():
        if key not in normalized and key != "fetched_at":
            normalized[key] = value
    if "fetched_at" in book:
        normalized["fetched_at"] = book["fetched_at"]
    return normalized


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number <= 0 or number != number.to_integral_value():
        return None
    return int(number)


@dataclass(frozen=True)
class LatestPrice:
    item_id: int
    ask: Decimal | None
    ask_volume: int | None
    bid: Decimal | None
    bid_volume: int | None

    @property
    def complete(self) -> bool:
        return (
            self.ask is not None
            and self.ask > 0
            and self.ask_volume is not None
            and self.ask_volume > 0
            and self.bid is not None
            and self.bid > 0
            and self.bid_volume is not None
            and self.bid_volume > 0
        )


@dataclass(frozen=True)
class FunnelSelection:
    kept_recipe_ids: tuple[str, ...]
    rejected_recipe_ids: tuple[str, ...]
    audit_recipe_ids: tuple[str, ...]
    item_ids: tuple[int, ...]
    margin_by_recipe: Mapping[str, Decimal]


@dataclass(frozen=True)
class ActionableOpportunity:
    recipe: CraftingRecipe
    path: str
    crafts: int
    q_opt: int
    requirements: Mapping[str, int]
    intermediate_steps: tuple[tuple[str, int], ...]
    quote: DepthPathEvaluation

    @property
    def invested_gp(self) -> Decimal:
        return (self.quote.cost_depth or Decimal("0")) + self.quote.fee

    @property
    def net_profit(self) -> Decimal:
        return self.quote.net_profit or Decimal("0")


class SQLiteMarketCache:
    """WAL cache whose failure never blocks a direct GET, with global 45/min pacing."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.path = Path(path) if path is not None else DEFAULT_CACHE_PATH
        self.clock = clock
        self.sleeper = sleeper
        self.cache_hits = 0
        self.cache_diagnostics: dict[str, int] = {}
        self.cache_status_by_item: dict[int, str] = {}
        self._available = True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._connect()) as connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS book_cache (
                        item_id INT NOT NULL,
                        params_hash TEXT NOT NULL,
                        fetched_at REAL NOT NULL,
                        payload TEXT NOT NULL,
                        schema_version INT NOT NULL,
                        source TEXT NOT NULL,
                        PRIMARY KEY(item_id, params_hash)
                    );
                    CREATE TABLE IF NOT EXISTS inflight (
                        item_id INT NOT NULL,
                        params_hash TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        lease_until REAL NOT NULL,
                        PRIMARY KEY(item_id, params_hash)
                    );
                    CREATE TABLE IF NOT EXISTS req_log (ts REAL NOT NULL);
                    """
                )
        except (OSError, sqlite3.Error):
            self._available = False

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    def _immediate(self, operation: Callable[[sqlite3.Connection], Any]) -> Any:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                result = operation(connection)
                connection.commit()
                return result
            except Exception:
                connection.rollback()
                raise

    def acquire_request_slot(self) -> bool:
        """Reserve one shared API request in the rolling 60-second window."""
        if not self._available:
            return False
        while True:
            def reserve(connection: sqlite3.Connection) -> tuple[bool, float]:
                # Timestamp only after BEGIN IMMEDIATE acquires the global write lock.
                timestamp = self.clock()
                connection.execute(
                    "DELETE FROM req_log WHERE ts <= ?",
                    (timestamp - GLOBAL_WINDOW_SECONDS,),
                )
                count, oldest = connection.execute(
                    "SELECT COUNT(*), MIN(ts) FROM req_log"
                ).fetchone()
                if int(count) < GLOBAL_REQUEST_LIMIT:
                    connection.execute(
                        "INSERT INTO req_log(ts) VALUES (?)", (timestamp,)
                    )
                    return True, 0.0
                return False, max(
                    0.01, float(oldest) + GLOBAL_WINDOW_SECONDS - timestamp
                )

            try:
                reserved, delay = self._immediate(reserve)
            except (OSError, sqlite3.Error):
                self._available = False
                return False
            if reserved:
                return True
            self.sleeper(delay)

    @staticmethod
    def _is_empty(payload: Mapping[str, Any]) -> bool:
        ask_key = "lowestSellPricesWithVolume" if "lowestSellPricesWithVolume" in payload else "sell_levels"
        bid_key = "highestBuyPricesWithVolume" if "highestBuyPricesWithVolume" in payload else "buy_levels"
        return not payload.get(ask_key, []) and not payload.get(bid_key, [])

    def _read_with_reason(
        self, item_id: int, ttl_seconds: float
    ) -> tuple[tuple[dict[str, Any], float] | None, str]:
        """Read a valid cache row and retain the precise reason for every miss."""
        if not self._available:
            return None, "miss_unavailable"
        try:
            with closing(self._connect()) as connection:
                row = connection.execute(
                    "SELECT fetched_at,payload,schema_version FROM book_cache "
                    "WHERE item_id=? AND params_hash=?",
                    (item_id, CACHE_PARAMS_HASH),
                ).fetchone()
            if row is None:
                return None, "miss_not_found"
            if int(row[2]) != CACHE_SCHEMA_VERSION:
                return None, "miss_invalid_payload"
            fetched_at = float(row[0])
            payload = json.loads(str(row[1]))
            if not isinstance(payload, dict):
                return None, "miss_invalid_payload"
            negative = self._is_empty(payload)
            ttl = NEGATIVE_TTL_SECONDS if negative else ttl_seconds
            age = self.clock() - fetched_at
            if not math.isfinite(fetched_at) or not math.isfinite(age) or age < -5:
                return None, "miss_invalid_payload"
            if age > ttl:
                return None, "miss_negative_ttl" if negative else "miss_expired"
            return (payload, fetched_at), "hit_valid"
        except (OSError, sqlite3.Error):
            self._available = False
            return None, "miss_read_error"
        except (TypeError, ValueError, json.JSONDecodeError, OverflowError):
            return None, "miss_invalid_payload"

    def _read(self, item_id: int, ttl_seconds: float) -> tuple[dict[str, Any], float] | None:
        """Backward-compatible cache read API."""
        return self._read_with_reason(item_id, ttl_seconds)[0]

    def _record_cache_status(self, item_id: int, status: str) -> None:
        self.cache_status_by_item[item_id] = status
        self.cache_diagnostics[status] = self.cache_diagnostics.get(status, 0) + 1

    def _claim(self, item_id: int, owner: str) -> tuple[bool, float]:
        def claim(connection: sqlite3.Connection) -> tuple[bool, float]:
            now = self.clock()
            row = connection.execute(
                "SELECT owner,lease_until FROM inflight WHERE item_id=? AND params_hash=?",
                (item_id, CACHE_PARAMS_HASH),
            ).fetchone()
            if row is not None and float(row[1]) > now:
                return False, float(row[1])
            lease_until = now + INFLIGHT_LEASE_SECONDS
            connection.execute(
                """INSERT INTO inflight(item_id,params_hash,owner,lease_until)
                   VALUES(?,?,?,?) ON CONFLICT(item_id,params_hash) DO UPDATE SET
                   owner=excluded.owner,lease_until=excluded.lease_until""",
                (item_id, CACHE_PARAMS_HASH, owner, lease_until),
            )
            return True, lease_until

        return self._immediate(claim)

    def _write(self, item_id: int, fetched_at: float, payload: Mapping[str, Any], source: str) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)

        def write(connection: sqlite3.Connection) -> None:
            connection.execute(
                """INSERT INTO book_cache(item_id,params_hash,fetched_at,payload,schema_version,source)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(item_id,params_hash) DO UPDATE SET
                   fetched_at=excluded.fetched_at,payload=excluded.payload,
                   schema_version=excluded.schema_version,source=excluded.source
                   WHERE excluded.fetched_at > book_cache.fetched_at""",
                (item_id, CACHE_PARAMS_HASH, fetched_at, encoded, CACHE_SCHEMA_VERSION, source),
            )

        self._immediate(write)

    def _release(self, item_id: int, owner: str) -> None:
        self._immediate(
            lambda connection: connection.execute(
                "DELETE FROM inflight WHERE item_id=? AND params_hash=? AND owner=?",
                (item_id, CACHE_PARAMS_HASH, owner),
            )
        )

    def get_or_fetch(
        self,
        item_id: int,
        fetcher: Callable[[], dict[str, Any]],
        *,
        ttl_seconds: float,
        source: str = "idleclans_public_api_get_only",
    ) -> tuple[dict[str, Any], bool, float]:
        cached, cache_status = self._read_with_reason(item_id, ttl_seconds)
        if cached is not None:
            self.cache_hits += 1
            self._record_cache_status(item_id, "hit_valid")
            return cached[0], True, cached[1]
        self._record_cache_status(item_id, cache_status)
        if not self._available:
            payload = fetcher()
            if cache_status == "miss_unavailable":
                self.cache_status_by_item[item_id] = "miss_unavailable"
            return payload, False, self.clock()

        owner = uuid4().hex
        acquired = False
        for _ in range(64):
            try:
                acquired, lease_until = self._claim(item_id, owner)
            except (OSError, sqlite3.Error):
                self._available = False
                return fetcher(), False, self.clock()
            if acquired:
                break
            cached, cache_status = self._read_with_reason(item_id, ttl_seconds)
            if cached is not None:
                self.cache_hits += 1
                self._record_cache_status(item_id, "hit_valid")
                return cached[0], True, cached[1]
            self._record_cache_status(item_id, cache_status)
            self.sleeper(min(0.25, max(0.02, lease_until - self.clock())))
        if not acquired:
            return fetcher(), False, self.clock()

        try:
            payload = fetcher()
            fetched_at = self.clock()
            if self._available:
                try:
                    self._write(item_id, fetched_at, payload, source)
                except (OSError, sqlite3.Error):
                    self._available = False
            return payload, False, fetched_at
        finally:
            if self._available:
                try:
                    self._release(item_id, owner)
                except (OSError, sqlite3.Error):
                    self._available = False


def parse_latest_prices(payload: object) -> dict[int, LatestPrice]:
    """Parse list/dict forms of the bulk endpoint and preserve missing values."""
    rows: object = payload
    if isinstance(payload, Mapping):
        rows = payload.get("items", payload.get("data", payload.get("prices")))
    if not isinstance(rows, list):
        return {}
    latest: dict[int, LatestPrice] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        item_id = _positive_int(row.get("itemId"))
        if item_id is None:
            continue
        latest[item_id] = LatestPrice(
            item_id,
            as_decimal(row.get("lowestSellPrice")),
            _positive_int(row.get("lowestPriceVolume")),
            as_decimal(row.get("highestBuyPrice")),
            _positive_int(row.get("highestPriceVolume")),
        )
    return latest


def filter_nontradeable_recipes(
    recipes: Sequence[CraftingRecipe],
    name_to_item_id: Mapping[str, int],
    catalog: Mapping[int, Mapping[str, Any]],
) -> tuple[list[CraftingRecipe], list[str]]:
    """Reject recipes with a known nontradeable/discontinued input or output."""
    eligible: list[CraftingRecipe] = []
    rejected: list[str] = []
    for recipe in recipes:
        names = (recipe.output_name, *(ingredient.name for ingredient in recipe.inputs))
        known_ids = [
            recipe.output_item_id if name == recipe.output_name and recipe.output_item_id is not None
            else name_to_item_id.get(name)
            for name in names
        ]
        blocked = any(
            item_id is not None
            and (
                catalog.get(item_id, {}).get("tradeable") is False
                or catalog.get(item_id, {}).get("discontinued") is True
            )
            for item_id in known_ids
        )
        if blocked:
            rejected.append(recipe.recipe_id)
        else:
            eligible.append(recipe)
    return eligible, rejected


def _recipe_names(recipe: CraftingRecipe, graph: Mapping[str, CraftingRecipe]) -> set[str]:
    by_output = {entry.output_name: entry for entry in graph.values()}
    names: set[str] = set()
    visited: set[str] = set()
    pending = [recipe]
    while pending:
        current = pending.pop()
        if current.recipe_id in visited:
            continue
        visited.add(current.recipe_id)
        names.add(current.output_name)
        for ingredient in current.inputs:
            names.add(ingredient.name)
            child = by_output.get(ingredient.name)
            if child is not None:
                pending.append(child)
    return names


def _cost_opt_factory(
    recipes: Sequence[CraftingRecipe],
    name_to_item_id: Mapping[str, int],
    latest: Mapping[int, LatestPrice],
    max_passes: int,
) -> Callable[[int], Decimal | None]:
    by_output: dict[int, list[CraftingRecipe]] = {}
    for recipe in recipes:
        output_id = recipe.output_item_id or name_to_item_id.get(recipe.output_name)
        if output_id is not None:
            by_output.setdefault(output_id, []).append(recipe)
    memo: dict[int, Decimal | None] = {}

    def cost(item_id: int, depth: int = 0, active: frozenset[int] = frozenset()) -> Decimal | None:
        if item_id in memo:
            return memo[item_id]
        if depth >= max_passes or item_id in active:
            return None
        market = latest.get(item_id)
        if market is None or market.ask is None:
            return None
        choices = [market.ask]
        next_active = active | {item_id}
        for recipe in by_output.get(item_id, []):
            total = Decimal("0")
            complete = True
            for ingredient in recipe.inputs:
                child_id = ingredient.item_id or name_to_item_id.get(ingredient.name)
                child_cost = cost(child_id, depth + 1, next_active) if child_id is not None else None
                if child_cost is None:
                    complete = False
                    break
                total += Decimal(ingredient.qty) * child_cost
            if complete:
                choices.append(total / Decimal(recipe.output_qty))
        answer = min(choices)
        memo[item_id] = answer
        return answer

    return cost


def _optimistic_recipe_estimate(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    name_to_item_id: Mapping[str, int],
    latest: Mapping[int, LatestPrice],
    cost_opt: Callable[[int], Decimal | None],
    tax_rate: Decimal,
) -> tuple[Decimal, Decimal] | None:
    """Return (optimistic margin, optimistic revenue), or None when incomplete."""
    names = _recipe_names(recipe, graph)
    item_ids = {
        name_to_item_id[name] for name in names if name in name_to_item_id
    }
    if len(item_ids) != len(names):
        return None
    if any(
        item_id not in latest or not latest[item_id].complete
        for item_id in item_ids
    ):
        return None

    product_id = recipe.output_item_id or name_to_item_id.get(recipe.output_name)
    product = latest.get(product_id) if product_id is not None else None
    if product is None or product.bid is None:
        return None

    input_cost = Decimal("0")
    for ingredient in recipe.inputs:
        child_id = ingredient.item_id or name_to_item_id.get(ingredient.name)
        child_cost = cost_opt(child_id) if child_id is not None else None
        if child_cost is None:
            return None
        input_cost += Decimal(ingredient.qty) * child_cost

    rev_opt = Decimal(recipe.output_qty) * product.bid * (
        Decimal("1") - tax_rate
    )
    return rev_opt - input_cost, rev_opt


def _sample_audit_recipe_ids(
    rejected: Sequence[str],
    audit_fraction: float,
    rng: random.Random | None,
) -> list[str]:
    """Take a rounded-up random audit sample of the rejected recipe IDs."""
    if not rejected or audit_fraction == 0:
        return []
    sample_size = min(
        len(rejected),
        int(len(rejected) * audit_fraction + 0.999999),
    )
    sampler = rng or random.SystemRandom()
    return sampler.sample(rejected, sample_size) if sample_size else []


def _collect_funnel_item_ids(
    recipe_ids: Sequence[str],
    graph: Mapping[str, CraftingRecipe],
    name_to_item_id: Mapping[str, int],
) -> tuple[int, ...]:
    """Collect unique market IDs for every direct and expanded DAG node."""
    item_ids: set[int] = set()
    for recipe_id in recipe_ids:
        for name in _recipe_names(graph[recipe_id], graph):
            item_id = name_to_item_id.get(name)
            if item_id is not None:
                item_ids.add(item_id)
    return tuple(sorted(item_ids))


def prioritize_funnel_item_names(
    recipe_ids: Sequence[str],
    graph: Mapping[str, CraftingRecipe],
    name_to_item_id: Mapping[str, int],
    margin_by_recipe: Mapping[str, Decimal],
) -> tuple[str, ...]:
    """Order required books by the best optimistic recipe margin they support."""
    ranked_recipe_ids = sorted(
        (recipe_id for recipe_id in recipe_ids if recipe_id in graph),
        key=lambda recipe_id: (
            recipe_id not in margin_by_recipe,
            -margin_by_recipe.get(recipe_id, Decimal("0")),
            recipe_id,
        ),
    )
    ordered_names: list[str] = []
    seen_names: set[str] = set()
    for recipe_id in ranked_recipe_ids:
        names = _recipe_names(graph[recipe_id], graph)
        resolved_names = sorted(
            (name for name in names if name in name_to_item_id),
            key=lambda name: (name_to_item_id[name], name),
        )
        for name in resolved_names:
            if name not in seen_names:
                seen_names.add(name)
                ordered_names.append(name)
    return tuple(ordered_names)


def build_price_funnel(
    recipes: Sequence[CraftingRecipe],
    name_to_item_id: Mapping[str, int],
    latest: Mapping[int, LatestPrice],
    *,
    tax_rate: Decimal,
    min_profit_threshold: Decimal = Decimal("0"),
    margin_abs: Decimal = Decimal("1"),
    audit_fraction: float = 0.10,
    rng: random.Random | None = None,
    max_passes: int = 5,
) -> FunnelSelection:
    """Fail-open prefilter: reject only complete, fresh latest-price loss estimates."""
    if not Decimal("0") <= tax_rate <= Decimal("1"):
        raise ValueError("tax_rate must be between zero and one")
    if not Decimal("0") <= audit_fraction <= Decimal("1"):
        raise ValueError("audit_fraction must be between zero and one")
    if (
        isinstance(max_passes, bool)
        or not isinstance(max_passes, int)
        or not 1 <= max_passes <= 5
    ):
        raise ValueError("max_passes must be an integer between 1 and 5")

    graph = {recipe.recipe_id: recipe for recipe in recipes}
    cost_opt = _cost_opt_factory(recipes, name_to_item_id, latest, max_passes)
    kept: list[str] = []
    rejected: list[str] = []
    margins: dict[str, Decimal] = {}

    for recipe in recipes:
        estimate = _optimistic_recipe_estimate(
            recipe, graph, name_to_item_id, latest, cost_opt, tax_rate
        )
        if estimate is None:
            kept.append(recipe.recipe_id)
            continue
        margin_value, rev_opt = estimate
        margins[recipe.recipe_id] = margin_value
        safety_margin = max(margin_abs, Decimal("0.03") * rev_opt)
        destination = (
            rejected
            if margin_value < min_profit_threshold - safety_margin
            else kept
        )
        destination.append(recipe.recipe_id)

    audited = _sample_audit_recipe_ids(rejected, audit_fraction, rng)
    item_ids = _collect_funnel_item_ids(
        (*kept, *audited), graph, name_to_item_id
    )
    return FunnelSelection(
        tuple(kept),
        tuple(rejected),
        tuple(sorted(audited)),
        item_ids,
        margins,
    )

def select_actionable_opportunities(
    recipes: Sequence[CraftingRecipe],
    graph: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
    *,
    tax_rate: Decimal,
    top_n: int = 5,
    max_batch: int = 500,
    now: float | None = None,
    max_book_age_seconds: float = MAX_BOOK_AGE_SECONDS,
    diagnostics: dict[str, int] | None = None,
) -> list[ActionableOpportunity]:
    """Choose the largest fresh GREEN positive batch once per recipe."""
    if top_n < 1 or max_batch < 1:
        raise ValueError("top_n and max_batch must be positive")
    counters = {
        "recipes_considered": 0,
        "recipes_skipped_batch_limit": 0,
        "recipes_without_fresh_path": 0,
        "recipes_without_profitable_batch": 0,
        "opportunities_found": 0,
        "opportunities_returned": 0,
    }
    current_time = time.time() if now is None else now
    opportunities: list[ActionableOpportunity] = []
    for recipe in recipes:
        counters["recipes_considered"] += 1
        output_limit = max_batch // recipe.output_qty
        if output_limit < 1:
            counters["recipes_skipped_batch_limit"] += 1
            continue
        limits = _fresh_path_limits(
            recipe,
            graph,
            books,
            tax_rate=tax_rate,
            output_limit=output_limit,
            now=current_time,
            max_age_seconds=max_book_age_seconds,
        )
        if not limits:
            counters["recipes_without_fresh_path"] += 1
            continue
        found = False
        for crafts in range(max(limits.values(), default=0), 0, -1):
            quotes = _quotes_for_crafts(
                recipe, graph, books, limits, crafts, tax_rate
            )
            if not quotes:
                continue
            path, quote, requirements = max(
                quotes, key=lambda row: _quote_score(row[1])
            )
            opportunities.append(
                _make_actionable_opportunity(
                    recipe, graph, crafts, path, quote, requirements
                )
            )
            counters["opportunities_found"] += 1
            found = True
            break
        if not found:
            counters["recipes_without_profitable_batch"] += 1
    opportunities.sort(key=_opportunity_sort_key)
    selected = opportunities[:top_n]
    counters["opportunities_returned"] = len(selected)
    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update(counters)
    return selected


def _fresh_path_limits(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
    *,
    tax_rate: Decimal,
    output_limit: int,
    now: float,
    max_age_seconds: float,
) -> dict[str, int]:
    limits: dict[str, int] = {}
    for path in ("direct", "expanded"):
        required_once = expand_recipe_inputs(
            recipe.recipe_id, graph, 1, expand_intermediates=path == "expanded"
        )
        if not _books_fresh(
            (*required_once.keys(), recipe.output_name),
            books,
            now=now,
            max_age_seconds=max_age_seconds,
        ):
            continue
        first = evaluate_depth_path(recipe, graph, books, 1, path, tax_rate)
        path_limit = first.q_max_instant
        limits[path] = min(
            output_limit,
            path_limit if path_limit != MAX_UNBOUNDED_CRAFTS else output_limit,
        )
    return limits


def _quotes_for_crafts(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    books: Mapping[str, Mapping[str, Any]],
    limits: Mapping[str, int],
    crafts: int,
    tax_rate: Decimal,
) -> list[tuple[PathMode, DepthPathEvaluation, dict[str, int]]]:
    quotes: list[tuple[PathMode, DepthPathEvaluation, dict[str, int]]] = []
    for path in ("direct", "expanded"):
        if path not in limits or crafts > limits[path]:
            continue
        requirements = expand_recipe_inputs(
            recipe.recipe_id, graph, crafts, expand_intermediates=path == "expanded"
        )
        quote = evaluate_depth_path(recipe, graph, books, crafts, path, tax_rate)
        if quote.flag == "GREEN" and quote.net_profit is not None and quote.net_profit > 0:
            quotes.append((path, quote, requirements))
    return quotes


def _make_actionable_opportunity(
    recipe: CraftingRecipe,
    graph: Mapping[str, CraftingRecipe],
    crafts: int,
    path: PathMode,
    quote: DepthPathEvaluation,
    requirements: dict[str, int],
) -> ActionableOpportunity:
    intermediate_steps: tuple[tuple[str, int], ...] = ()
    if path == "expanded":
        craft_counts, _ = _expanded_recipe_plan(recipe.recipe_id, graph, crafts)
        intermediate_steps = tuple(
            (graph[recipe_id].output_name, count)
            for recipe_id, count in reversed(list(craft_counts.items()))
            if recipe_id != recipe.recipe_id
        )
    return ActionableOpportunity(
        recipe=recipe,
        path=path,
        crafts=crafts,
        q_opt=crafts * recipe.output_qty,
        requirements=requirements,
        intermediate_steps=intermediate_steps,
        quote=quote,
    )

def _books_fresh(
    names: Sequence[str],
    books: Mapping[str, Mapping[str, Any]],
    *,
    now: float,
    max_age_seconds: float,
) -> bool:
    for name in names:
        book = books.get(name)
        if book is None or book.get("fetched_at") is None:
            return False
        try:
            age = now - float(book["fetched_at"])
        except (TypeError, ValueError, OverflowError):
            return False
        if age > max_age_seconds or age < -5:
            return False
    return True


def book_freshness_metrics(
    books: Mapping[str, Mapping[str, Any]],
    *,
    now: float,
    max_age_seconds: float = MAX_BOOK_AGE_SECONDS,
) -> dict[str, int | float | None]:
    """Summarize snapshot book ages without treating missing timestamps as zero."""
    ages: list[float] = []
    missing_timestamp_count = 0
    invalid_timestamp_count = 0
    stale_count = 0
    future_timestamp_count = 0
    for book in books.values():
        if not isinstance(book, Mapping) or book.get("fetched_at") is None:
            missing_timestamp_count += 1
            continue
        try:
            age = now - float(book["fetched_at"])
        except (TypeError, ValueError, OverflowError):
            invalid_timestamp_count += 1
            continue
        if not math.isfinite(age):
            invalid_timestamp_count += 1
            continue
        ages.append(age)
        if age > max_age_seconds:
            stale_count += 1
        if age < -5:
            future_timestamp_count += 1
    return {
        "book_count": len(books),
        "missing_timestamp_count": missing_timestamp_count,
        "invalid_timestamp_count": invalid_timestamp_count,
        "stale_count": stale_count,
        "future_timestamp_count": future_timestamp_count,
        "min_age_seconds": min(ages) if ages else None,
        "max_age_seconds": max(ages) if ages else None,
        "max_allowed_age_seconds": max_age_seconds,
    }


def _quote_score(quote: DepthPathEvaluation) -> tuple[Decimal, Decimal]:
    hourly = Decimal(str(quote.gp_per_hour)) if quote.gp_per_hour is not None else Decimal("-Infinity")
    return hourly, quote.net_profit or Decimal("-Infinity")


def _opportunity_sort_key(
    opportunity: ActionableOpportunity,
) -> tuple[int, Decimal, Decimal, str]:
    quote = opportunity.quote
    if quote.gp_per_hour is None:
        return (1, Decimal(0), -opportunity.net_profit, opportunity.recipe.output_name.casefold())
    return (0, -Decimal(str(quote.gp_per_hour)), -opportunity.net_profit, opportunity.recipe.output_name.casefold())
