"""FastAPI app for the private, passive HELM dashboard."""

from __future__ import annotations

import ipaddress
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from idleclans_market_flipper.crafting_depth import PathMode, evaluate_depth_path
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, load_recipes
from idleclans_market_flipper.journal import (
    close_helm_cycle,
    create_helm_cycle,
    init_helm_ledger,
    list_helm_cycles,
    mark_stale_helm_cycles,
)
from tools.helm_dashboard_storage import (
    DEFAULT_CACHE_DB_PATH,
    DEFAULT_HELM_DB_PATH,
    DEFAULT_JOURNAL_DB_PATH,
    DEFAULT_MARKET_HISTORY_DB_PATH,
    active_cycle_counts,
    cache_telemetry,
    init_helm_storage,
    latest_opportunities,
    list_accounts,
    market_history_status,
    recent_scan_runs,
    systemd_unit_status,
    update_account,
    update_scan_run_metrics,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE_PATH = str(DEFAULT_CACHE_DB_PATH)
DEFAULT_HELM_PATH = str(DEFAULT_HELM_DB_PATH)
DEFAULT_JOURNAL_PATH = str(DEFAULT_JOURNAL_DB_PATH)
DEFAULT_HISTORY_PATH = str(DEFAULT_MARKET_HISTORY_DB_PATH)
TAILSCALE_IPV4 = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_IPV6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")



@lru_cache(maxsize=1)
def _crafting_catalog() -> dict[str, CraftingRecipe]:
    recipes = load_recipes(ROOT / "data" / "crafting_recipes.json")
    return {recipe.recipe_id: recipe for recipe in recipes}


def _crafting_quote(
    opportunity: dict[str, Any],
    quantity: int,
) -> tuple[Decimal, Decimal] | None:
    recipe_id = str(opportunity.get("recipe_id", ""))
    path = opportunity.get("path")
    books = opportunity.get("market_books")
    if not isinstance(books, dict) or path not in {"direct", "expanded"}:
        return None
    graph = _crafting_catalog()
    recipe = graph.get(recipe_id)
    if recipe is None:
        return None
    rate = _decimal(opportunity.get("sell_tax_percentage"), "sell tax") / Decimal("100")
    quote = evaluate_depth_path(recipe, graph, books, quantity, cast(PathMode, path), rate)
    if quote.flag != "GREEN" or quote.cost_depth is None or quote.net_profit is None:
        return None
    return quote.cost_depth + quote.fee, quote.net_profit


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite decimal value")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal value") from exc
    if not number.is_finite():
        raise ValueError(f"{field} must be finite")
    return number


def _positive_decimal(value: object, field: str) -> Decimal:
    number = _decimal(value, field)
    if number <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return number


def _in_tailnet(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return parsed in (TAILSCALE_IPV4 if parsed.version == 4 else TAILSCALE_IPV6)


def _safe_json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _safe_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(item) for item in value]
    return value


def _depth_units(levels: list[dict[str, Any]]) -> int:
    total = 0
    for level in levels:
        amount = _decimal(level.get("quantity"), "book quantity")
        units = int(amount)
        if amount != Decimal(units) or units < 0:
            raise ValueError("order-book quantities must be non-negative integers")
        total += units
    return total


def _sweep_cost(levels: list[dict[str, Any]], quantity: int) -> Decimal | None:
    remaining = quantity
    total = Decimal("0")
    for level in sorted(
        levels,
        key=lambda row: _decimal(row.get("price"), "price"),
    ):
        price = _positive_decimal(level.get("price"), "price")
        units_value = _decimal(level.get("quantity"), "quantity")
        units = int(units_value)
        if units_value != Decimal(units) or units < 0:
            raise ValueError("order-book quantities must be non-negative integers")
        taken = min(remaining, units)
        total += price * taken
        remaining -= taken
        if remaining == 0:
            return total
    return total if remaining == 0 else None


def _sweep_revenue(levels: list[dict[str, Any]], quantity: int) -> Decimal | None:
    remaining = quantity
    total = Decimal("0")
    for level in sorted(
        levels,
        key=lambda row: _decimal(row.get("price"), "price"),
        reverse=True,
    ):
        price = _positive_decimal(level.get("price"), "price")
        units_value = _decimal(level.get("quantity"), "quantity")
        units = int(units_value)
        if units_value != Decimal(units) or units < 0:
            raise ValueError("order-book quantities must be non-negative integers")
        taken = min(remaining, units)
        total += price * taken
        remaining -= taken
        if remaining == 0:
            return total
    return total if remaining == 0 else None


def _max_sweep_qty(
    asks: list[dict[str, Any]],
    bids: list[dict[str, Any]],
    budget: Decimal,
    tax_percentage: Decimal,
) -> dict[str, Any]:
    ask_depth = _depth_units(asks)
    bid_depth = _depth_units(bids)
    high = min(ask_depth, bid_depth)
    low = 0
    best: tuple[int, Decimal, Decimal, Decimal] | None = None
    while low <= high:
        middle = (low + high) // 2
        if middle == 0:
            low = 1
            continue
        cost = _sweep_cost(asks, middle)
        revenue = _sweep_revenue(bids, middle)
        if cost is None or revenue is None:
            high = middle - 1
            continue
        if cost <= budget:
            best = (middle, cost, revenue, revenue * (Decimal("1") - tax_percentage / Decimal("100")) - cost)
            low = middle + 1
        else:
            high = middle - 1
    if best is None:
        return {
            "max_qty": 0,
            "invested_gp": "0",
            "net_profit_gp": "0",
            "net_revenue_gp": "0",
        }
    qty, cost, gross, profit = best
    return {
        "max_qty": qty,
        "invested_gp": str(cost),
        "net_profit_gp": str(profit),
        "net_revenue_gp": str(gross * (Decimal("1") - tax_percentage / Decimal("100"))),
    }


def _optimal_sweep_quote(
    asks: list[dict[str, Any]],
    bids: list[dict[str, Any]],
    max_qty: int,
    tax_percentage: Decimal,
) -> tuple[int, Decimal, Decimal, Decimal] | None:
    """Return the largest strictly profitable volume with maximum total net profit.

    Ask prices are consumed from low to high and bid prices from high to low.
    Therefore marginal after-tax profit per unit is non-increasing by quantity.
    Total profit is piecewise linear, so its maximum is attained at a book-depth
    boundary (or the first unit after one); checking those exact breakpoints is
    sufficient and avoids iterating through every unit in a deep book.
    """
    if max_qty < 1:
        return None

    candidates = {1, max_qty}
    for levels, reverse in ((asks, False), (bids, True)):
        cumulative = 0
        ordered = sorted(
            levels,
            key=lambda row: _positive_decimal(row.get("price"), "price"),
            reverse=reverse,
        )
        for level in ordered:
            amount = _decimal(level.get("quantity"), "quantity")
            units = int(amount)
            if amount != Decimal(units) or units < 0:
                raise ValueError("order-book quantities must be non-negative integers")
            cumulative += units
            for candidate in (cumulative, cumulative + 1):
                if 1 <= candidate <= max_qty:
                    candidates.add(candidate)

    best: tuple[int, Decimal, Decimal, Decimal] | None = None
    tax_multiplier = Decimal("1") - tax_percentage / Decimal("100")
    for quantity in sorted(candidates):
        cost = _sweep_cost(asks, quantity)
        gross_revenue = _sweep_revenue(bids, quantity)
        if cost is None or gross_revenue is None:
            continue
        net_revenue = gross_revenue * tax_multiplier
        profit = net_revenue - cost
        if profit <= 0:
            continue
        if (
            best is None
            or profit > best[3]
            or (profit == best[3] and quantity > best[0])
        ):
            best = (quantity, cost, net_revenue, profit)
    return best


def calculate_c_lite(
    opportunity: dict[str, Any],
    account: dict[str, Any],
    *,
    occupied_slots: int = 0,
) -> dict[str, Any]:
    """Calculate an advisory budget/depth sizing from the saved scanner snapshot."""
    budget = _decimal(account["budget_gp"], "account budget")
    free_slots = max(0, int(account["free_slots"]) - occupied_slots)
    base: dict[str, Any] = {
        "account_id": account["account_id"],
        "budget_gp": str(budget),
        "free_slots": free_slots,
        "max_qty": 0,
        "optimal_qty": 0,
        "max_invested_gp": "0",
        "max_net_profit_gp": "0",
        "max_net_revenue_gp": "0",
        "optimal_invested_gp": "0",
        "optimal_net_profit_gp": "0",
        "optimal_net_revenue_gp": "0",
        "invested_gp": "0",
        "net_profit_gp": "0",
        "net_revenue_gp": "0",
        "sizable": False,
        "profitable": False,
    }
    if free_slots < 1 or budget <= 0:
        return base

    scanner = opportunity.get("scanner")
    tax_percentage = _decimal(
        opportunity.get("sell_tax_percentage", opportunity.get("tax_percentage", "0")),
        "sell tax percentage",
    )
    if not Decimal("0") <= tax_percentage <= Decimal("100"):
        return base

    if scanner == "crafting":
        scanner_max = max(0, int(opportunity.get("max_qty", 0)))
        low = 0
        high = scanner_max
        best: tuple[int, Decimal, Decimal] | None = None
        while low <= high:
            middle = (low + high) // 2
            if middle < 1:
                low = 1
                continue
            quote = _crafting_quote(opportunity, middle)
            if quote is None:
                high = middle - 1
                continue
            invested, profit = quote
            if invested <= budget:
                best = (middle, invested, profit)
                low = middle + 1
            else:
                high = middle - 1
        if best is None:
            return base
        quantity, max_invested, max_profit = best
        optimal: tuple[int, Decimal, Decimal] | None = None
        for candidate_quantity in range(1, quantity + 1):
            quote = _crafting_quote(opportunity, candidate_quantity)
            if quote is None:
                continue
            candidate_invested, candidate_profit = quote
            if candidate_invested > budget or candidate_profit <= 0:
                continue
            if (
                optimal is None
                or candidate_profit > optimal[2]
                or (
                    candidate_profit == optimal[2]
                    and candidate_quantity > optimal[0]
                )
            ):
                optimal = (candidate_quantity, candidate_invested, candidate_profit)

        optimal_qty = optimal[0] if optimal is not None else 0
        optimal_invested = optimal[1] if optimal is not None else Decimal("0")
        optimal_profit = optimal[2] if optimal is not None else Decimal("0")
        optimal_revenue = optimal_invested + optimal_profit
        max_revenue = max_invested + max_profit
        return {
            **base,
            "max_qty": quantity,
            "optimal_qty": optimal_qty,
            "quantity_kind": "crafts",
            "output_qty": int(opportunity.get("output_qty_each", 1)),
            "max_invested_gp": str(max_invested),
            "max_net_profit_gp": str(max_profit),
            "max_net_revenue_gp": str(max_revenue),
            "optimal_invested_gp": str(optimal_invested),
            "optimal_net_profit_gp": str(optimal_profit),
            "optimal_net_revenue_gp": str(optimal_revenue),
            "invested_gp": str(optimal_invested),
            "net_profit_gp": str(optimal_profit),
            "net_revenue_gp": str(optimal_revenue),
            "sizable": quantity > 0,
            "profitable": optimal is not None,
        }

    asks = opportunity.get("visible_ask_levels")
    bids = opportunity.get("visible_bid_levels")
    if isinstance(asks, list) and isinstance(bids, list):
        sized = _max_sweep_qty(asks, bids, budget, tax_percentage)
        max_quantity = int(sized["max_qty"])
        optimal_sweep = _optimal_sweep_quote(asks, bids, max_quantity, tax_percentage)
        optimal_quantity = optimal_sweep[0] if optimal_sweep is not None else 0
        optimal_cost = optimal_sweep[1] if optimal_sweep is not None else Decimal("0")
        optimal_revenue = optimal_sweep[2] if optimal_sweep is not None else Decimal("0")
        optimal_profit = optimal_sweep[3] if optimal_sweep is not None else Decimal("0")
        return {
            **base,
            "max_qty": max_quantity,
            "optimal_qty": optimal_quantity,
            "quantity_kind": "units",
            "max_invested_gp": sized["invested_gp"],
            "max_net_profit_gp": sized["net_profit_gp"],
            "max_net_revenue_gp": sized["net_revenue_gp"],
            "optimal_invested_gp": str(optimal_cost),
            "optimal_net_profit_gp": str(optimal_profit),
            "optimal_net_revenue_gp": str(optimal_revenue),
            "invested_gp": str(optimal_cost),
            "net_profit_gp": str(optimal_profit),
            "net_revenue_gp": str(optimal_revenue),
            "sizable": max_quantity > 0,
            "profitable": optimal_sweep is not None,
        }

    unit_cost = _positive_decimal(opportunity.get("unit_cost_gp"), "unit market cost")
    unit_profit = _decimal(opportunity.get("unit_net_profit_gp"), "unit market profit")
    scanner_max = max(0, int(opportunity.get("max_qty", 0)))
    quantity = min(scanner_max, int(budget // unit_cost))
    if quantity < 1:
        return base
    invested = unit_cost * quantity
    profit = unit_profit * quantity
    optimal_quantity = quantity if profit > 0 else 0
    optimal_invested = invested if optimal_quantity else Decimal("0")
    optimal_profit = profit if optimal_quantity else Decimal("0")
    optimal_revenue = optimal_invested + optimal_profit
    return {
        **base,
        "max_qty": quantity,
        "optimal_qty": optimal_quantity,
        "quantity_kind": "units",
        "max_invested_gp": str(invested),
        "max_net_profit_gp": str(profit),
        "max_net_revenue_gp": str(invested + profit),
        "optimal_invested_gp": str(optimal_invested),
        "optimal_net_profit_gp": str(optimal_profit),
        "optimal_net_revenue_gp": str(optimal_revenue),
        "invested_gp": str(optimal_invested),
        "net_profit_gp": str(optimal_profit),
        "net_revenue_gp": str(optimal_revenue),
        "sizable": quantity > 0,
        "profitable": optimal_quantity > 0,
    }


class AccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    free_slots: int = Field(ge=0)


class CycleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: str = Field(min_length=1, max_length=200)
    account_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(gt=0)
    reserved_slots: int = Field(default=1, gt=0)


class CycleClose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actual_received_net_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
    actual_cost_gp: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    status: str


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scanners: list[str] = Field(default_factory=lambda: ["crafting", "flipper"])


app = FastAPI(
    title="HELM",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="helm-scan")
_refresh_lock = threading.Lock()
_refresh_state: dict[str, Any] = {
    "state": "idle",
    "job_id": None,
    "started_at": None,
    "finished_at": None,
    "message": None,
}
_refresh_future: Future[dict[str, Any]] | None = None


@app.middleware("http")
async def tailnet_only(request: Request, call_next: Any) -> Any:
    client_host = request.client.host if request.client is not None else ""
    if not _in_tailnet(client_host):
        return JSONResponse(status_code=403, content={"detail": "Tailscale network required"})
    return await call_next(request)



def process_rss_mb() -> str | None:
    """Return the current Linux process RSS in MiB without adding a dependency."""
    try:
        resident_pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        rss_mib = Decimal(resident_pages * page_size) / Decimal(1024 * 1024)
        return str(rss_mib.quantize(Decimal("0.1")))
    except (OSError, IndexError, ValueError, TypeError):
        return None


def _paths() -> tuple[str, str, str, str]:
    return (
        os.getenv("HELM_DB_PATH", DEFAULT_HELM_PATH),
        os.getenv("HELM_JOURNAL_DB_PATH", DEFAULT_JOURNAL_PATH),
        os.getenv("IDLECLANS_CACHE_DB", DEFAULT_CACHE_PATH),
        os.getenv("MARKET_HISTORY_DB_PATH", DEFAULT_HISTORY_PATH),
    )


@app.on_event("startup")
async def initialize_helm_databases() -> None:
    """Create dashboard storage and apply additive ledger migrations before serving."""
    helm_db, journal_db, _, _ = _paths()
    init_helm_storage(helm_db)
    init_helm_ledger(journal_db)


def _opportunities_with_sizing() -> list[dict[str, Any]]:
    helm_db, _, _, _ = _paths()
    accounts = list_accounts(helm_db)
    counts = active_cycle_counts(os.getenv("HELM_JOURNAL_DB_PATH", DEFAULT_JOURNAL_PATH))
    opportunities = latest_opportunities(helm_db)
    sized: list[dict[str, Any]] = []
    for row in opportunities:
        row_sizing = {
            account["account_id"]: calculate_c_lite(
                row,
                account,
                occupied_slots=counts.get(account["account_id"], 0),
            )
            for account in accounts
        }
        sized.append({**row, "sizing": row_sizing})
    return sized


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    page = ROOT / "tools" / "helm.html"
    if not page.is_file():
        raise HTTPException(status_code=503, detail="HELM interface is not installed")
    return HTMLResponse(page.read_text(encoding="utf-8"))


@app.get("/api/dashboard")
async def dashboard() -> dict[str, Any]:
    helm_db, journal_db, cache_db, history_db = _paths()
    mark_stale_helm_cycles(
        db_path=journal_db,
        older_than_hours=int(os.getenv("HELM_SKIP_AFTER_HOURS", "48")),
    )
    return _safe_json(
        {
            "accounts": list_accounts(helm_db),
            "opportunities": _opportunities_with_sizing(),
            "cycles": list_helm_cycles(journal_db, limit=50),
            "scan_runs": recent_scan_runs(helm_db, limit=10),
            "cache": cache_telemetry(cache_db),
            "market_history": market_history_status(history_db),
            "services": systemd_unit_status(),
            "refresh": _refresh_state.copy(),
            "process_rss_mb": process_rss_mb(),
            "process_rss_target_mb": 60,
        }
    )


@app.get("/api/accounts")
async def accounts() -> dict[str, Any]:
    helm_db, _, _, _ = _paths()
    return {"accounts": list_accounts(helm_db)}


@app.put("/api/accounts/{account_id}")
async def set_account(account_id: str, payload: AccountUpdate) -> dict[str, Any]:
    helm_db, _, _, _ = _paths()
    try:
        result = update_account(
            account_id,
            budget_gp=payload.budget_gp,
            free_slots=payload.free_slots,
            db_path=helm_db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(result)


@app.get("/api/cycles")
async def cycles() -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    return {"cycles": _safe_json(list_helm_cycles(journal_db, limit=200))}


@app.post("/api/cycles")
async def create_cycle(payload: CycleCreate) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    helm_db, _, _, _ = _paths()
    opportunities = {
        row["opportunity_id"]: row for row in latest_opportunities(helm_db)
    }
    opportunity = opportunities.get(payload.opportunity_id)
    if opportunity is None:
        raise HTTPException(status_code=404, detail="Opportunity is no longer in the latest scan")
    accounts_list = {row["account_id"]: row for row in list_accounts(helm_db)}
    account = accounts_list.get(payload.account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    occupied = active_cycle_counts(journal_db).get(payload.account_id, 0)
    sized = calculate_c_lite(opportunity, account, occupied_slots=occupied)
    if int(sized["max_qty"]) < 1:
        raise HTTPException(status_code=422, detail="No budget, free slot or visible depth for this opportunity")
    if payload.quantity > sized["max_qty"]:
        raise HTTPException(status_code=422, detail="Quantity exceeds current C-lite sizing")
    if payload.reserved_slots > sized["free_slots"]:
        raise HTTPException(status_code=422, detail="Not enough free offer slots")
    quantity = payload.quantity
    if opportunity.get("scanner") == "crafting":
        quote = _crafting_quote(opportunity, quantity)
        if quote is None:
            raise HTTPException(status_code=422, detail="Crafting depth no longer covers this quantity")
        total_cost, total_profit = quote
    else:
        asks = opportunity.get("visible_ask_levels")
        bids = opportunity.get("visible_bid_levels")
        if not isinstance(asks, list) or not isinstance(bids, list):
            raise HTTPException(status_code=422, detail="Order-book depth is unavailable")
        swept_cost = _sweep_cost(asks, quantity)
        gross_revenue = _sweep_revenue(bids, quantity)
        if swept_cost is None or gross_revenue is None:
            raise HTTPException(status_code=422, detail="Visible book depth does not cover this quantity")
        total_cost = swept_cost
        tax_pct = _decimal(opportunity["sell_tax_percentage"], "sell tax")
        total_profit = gross_revenue * (Decimal("1") - tax_pct / Decimal("100")) - total_cost
    if total_profit <= 0:
        raise HTTPException(status_code=422, detail="Selected quantity is not profitable after tax")
    tax = _decimal(
        opportunity.get("sell_tax_percentage", opportunity.get("tax_percentage", "0")),
        "sell tax percentage",
    )
    item_id_value = opportunity.get("item_id")
    item_id = item_id_value if isinstance(item_id_value, int) else None
    cycle_id = uuid4().hex
    try:
        result = create_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            account_id=payload.account_id,
            opportunity_id=payload.opportunity_id,
            scanner=str(opportunity.get("scanner", "flipper")),
            item_id=item_id,
            item_name=str(opportunity.get("name", "Crafting opportunity")),
            quantity=quantity,
            predicted_cost_gp=total_cost,
            predicted_profit_gp=total_profit,
            sell_tax_percentage=tax,
            reserved_slots=payload.reserved_slots,
        )
    except (ValueError, sqlite3.Error) as exc:
        raise HTTPException(status_code=422, detail="Could not create the cycle") from exc
    return _safe_json(result)


@app.post("/api/cycles/{cycle_id}/close")
async def close_cycle(cycle_id: str, payload: CycleClose) -> dict[str, Any]:
    _, journal_db, _, _ = _paths()
    try:
        result = close_helm_cycle(
            db_path=journal_db,
            cycle_id=cycle_id,
            actual_received_net_gp=payload.actual_received_net_gp,
            actual_cost_gp=payload.actual_cost_gp,
            status=payload.status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _safe_json(result)


def _run_scan(scanners: list[str]) -> dict[str, Any]:
    helm_db, journal_db, cache_db, _ = _paths()
    env = os.environ.copy()
    env.update(
        {
            "HELM_DB_PATH": helm_db,
            "HELM_JOURNAL_DB_PATH": journal_db,
            "IDLECLANS_CACHE_DB": cache_db,
        }
    )
    outputs: list[str] = []
    crafting_started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="helm-") as temporary:
        snapshot = str(Path(temporary) / "crafting-snapshot.json")
        if "crafting" in scanners:
            fetched = subprocess.run(  # noqa: S603,S607
                [
                    sys.executable,
                    str(ROOT / "tools" / "fetch_crafting_snapshot.py"),
                    "--cache-db",
                    cache_db,
                    "--output",
                    snapshot,
                ],
                cwd=ROOT,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=900,
            )
            if fetched.returncode != 0:
                raise RuntimeError("Crafting data capture failed; inspect scanner logs")
            evaluated = subprocess.run(  # noqa: S603,S607
                [
                    sys.executable,
                    str(ROOT / "tools" / "run_crafting_alert.py"),
                    "--skip-fetch",
                    "--dry-run",
                    "--snapshot",
                    snapshot,
                    "--cache-db",
                    cache_db,
                    "--helm-store",
                ],
                cwd=ROOT,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=900,
            )
            if evaluated.returncode != 0:
                raise RuntimeError("Crafting evaluation failed; inspect scanner logs")
            marker = "HELM: saved crafting run "
            for line in evaluated.stderr.splitlines():
                if marker in line:
                    run_id = line.split(marker, 1)[1].strip().split()[0]
                    update_scan_run_metrics(
                        run_id,
                        {"wall_time_s": str(Decimal(str(time.perf_counter() - crafting_started)))},
                        db_path=helm_db,
                    )
                    break
            outputs.extend((fetched.stdout, evaluated.stderr))
        if "flipper" in scanners:
            scanned = subprocess.run(  # noqa: S603,S607
                [
                    sys.executable,
                    str(ROOT / "tools" / "market_flipper.py"),
                    "scan",
                    "--cache-db",
                    cache_db,
                    "--helm-store",
                ],
                cwd=ROOT,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=900,
            )
            if scanned.returncode != 0:
                raise RuntimeError("Market Flipper scan failed; inspect scanner logs")
            outputs.append(scanned.stderr)
    return {"status": "completed", "details": outputs[-3:]}


def _refresh_worker(job_id: str, scanners: list[str]) -> dict[str, Any]:
    global _refresh_state
    try:
        result = _run_scan(scanners)
        _refresh_state.update(
            {
                "state": "completed",
                "job_id": job_id,
                "finished_at": time.time(),
                "message": result["status"],
            }
        )
        return result
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        _refresh_state.update(
            {
                "state": "failed",
                "job_id": job_id,
                "finished_at": time.time(),
                "message": type(exc).__name__,
            }
        )
        return {"status": "failed", "message": type(exc).__name__}


@app.post("/api/refresh", status_code=202)
async def refresh(payload: RefreshRequest) -> dict[str, Any]:
    global _refresh_future
    scanners = sorted(set(payload.scanners))
    if not scanners or any(scanner not in {"crafting", "flipper"} for scanner in scanners):
        raise HTTPException(status_code=422, detail="scanners must be crafting and/or flipper")
    with _refresh_lock:
        if _refresh_future is not None and not _refresh_future.done():
            raise HTTPException(status_code=409, detail="A scan is already running")
        job_id = uuid4().hex
        _refresh_state.update(
            {
                "state": "running",
                "job_id": job_id,
                "started_at": time.time(),
                "finished_at": None,
                "message": None,
            }
        )
        _refresh_future = _executor.submit(_refresh_worker, job_id, scanners)
    return {"job_id": job_id, "state": "running"}


@app.get("/api/refresh")
async def refresh_state() -> dict[str, Any]:
    return _refresh_state.copy()


@app.get("/api/status")
async def status() -> dict[str, Any]:
    helm_db, _, cache_db, history_db = _paths()
    return {
        "cache": cache_telemetry(cache_db),
        "market_history": market_history_status(history_db),
        "services": systemd_unit_status(),
        "scan_runs": recent_scan_runs(helm_db, limit=10),
        "refresh": _refresh_state.copy(),
        "process_rss_mb": process_rss_mb(),
        "process_rss_target_mb": 60,
    }
