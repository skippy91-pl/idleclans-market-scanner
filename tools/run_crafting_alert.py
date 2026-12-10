#!/usr/bin/env python3
"""Value the crafting catalogue and send resilient opportunities to Discord."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)
TOOLS_DIR = ROOT / "tools"
for import_path in (ROOT, TOOLS_DIR):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

from fetch_crafting_snapshot import capture_snapshot, write_snapshot

from idleclans_market_flipper.api import MarketApiError
from idleclans_market_flipper.crafting_arbitrage import (
    CraftingArbitrageResult,
    CraftingVariantResult,
    OrderBooks,
    evaluate_recipes,
    evaluate_recipes_multi_batch,
)
from idleclans_market_flipper.crafting_discord import (
    build_actionable_profit_payloads,
    build_crafting_depth_payloads,
    is_qualifying_crafting_result,
    send_crafting_depth_payloads,
)
from idleclans_market_flipper.crafting_fast_scan import (
    DEFAULT_CACHE_PATH,
    MAX_BOOK_AGE_SECONDS,
    SQLiteMarketCache,
    _books_fresh,
    _opportunity_sort_key,
    book_freshness_metrics,
    select_actionable_opportunities,
)
from idleclans_market_flipper.crafting_recipes import CraftingRecipe, load_recipes
from idleclans_market_flipper.crafting_sensitivity import evaluate_recipe_sensitivity
from idleclans_market_flipper.discord import DiscordDeliveryError

DEFAULT_SNAPSHOT_PATH = Path("/tmp/ic_crafting_snapshot.json")  # noqa: S108
DISCORD_TIMEOUT_SECONDS = 10
MAX_DISCORD_CONTENT_LENGTH = 2000
USER_AGENT = "IdleClansMarketScanner-CraftingAlert/1.0"


def _positive_int(value: str) -> int:
    """Parse a strictly positive integer CLI value."""
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _top_n(value: str) -> int:
    """Restrict the actionable Discord alert to at most five recipes."""
    number = _positive_int(value)
    if number > 5:
        raise argparse.ArgumentTypeError("must be between 1 and 5")
    return number


def _tax_rate(value: str) -> Decimal:
    """Parse a fractional tax rate without introducing binary-float arithmetic."""
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("must be a finite number from 0 to 1") from exc
    if not number.is_finite() or not Decimal("0") <= number <= Decimal("1"):
        raise argparse.ArgumentTypeError("must be a finite number from 0 to 1")
    return number


def _minimum_gph(value: str) -> float:
    """Parse a finite, non-negative GP/hour threshold."""
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a finite non-negative number") from exc
    if not math.isfinite(number) or number < 0.0:
        raise argparse.ArgumentTypeError("must be a finite non-negative number")
    return number


def build_parser() -> argparse.ArgumentParser:
    """Build the VPS crafting-alert command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--recipes",
        type=Path,
        default=ROOT / "data" / "crafting_recipes.json",
        help="recipe catalogue (default: repository data/crafting_recipes.json)",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help="market snapshot path (default: /tmp/ic_crafting_snapshot.json)",
    )
    parser.add_argument(
        "--skip-fetch",
        action="store_true",
        help="read the existing snapshot without making market API requests",
    )
    parser.add_argument("--crafts", type=_positive_int, default=10)
    parser.add_argument(
        "--mode",
        choices=("both", "instant", "passive"),
        default="both",
    )
    parser.add_argument(
        "--tax-rate",
        type=_tax_rate,
        default=None,
        help="optional fractional override (for example 0.01); otherwise use snapshot market-settings",
    )
    parser.add_argument("--top", type=_positive_int, default=8)
    parser.add_argument("--min-gph", type=_minimum_gph, default=0.0)
    parser.add_argument(
        "--skip-empty",
        action="store_true",
        help="do not post to Discord when no report rows are available",
    )
    parser.add_argument("--top-n", type=_top_n, default=5, help="maximum actionable opportunities in the Discord alert (default: 5)")
    parser.add_argument("--max-batch", type=_positive_int, default=500, help="maximum output units per actionable recipe batch (default: 500)")
    parser.add_argument("--batch-size", type=_positive_int, default=24, help="maximum unique market books per capture batch (default: 24)")
    parser.add_argument("--cache-db", type=Path, default=Path(os.getenv("IDLECLANS_CACHE_DB", str(DEFAULT_CACHE_PATH))), help="shared SQLite WAL cache path (default: /var/lib/idleclans/cache.sqlite)")
    parser.add_argument("--helm-store", action="store_true", help="persist this scan result to the local HELM dashboard database")
    parser.add_argument("--legacy-report", action="store_true", help="use the previous V3.1 text report instead of the default actionable TOP-N embed")
    parser.add_argument(
        "--depth-embeds",
        action="store_true",
        help=(
            "send GREEN/YELLOW/RED Discord embeds for batches 50/100/500 "
            "instead of the legacy V3.1 text report"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read the existing snapshot and print without HTTP or a webhook",
    )
    parser.add_argument("--skip-discord", action="store_true", help="capture and evaluate normally but never send a Discord webhook")
    return parser


def load_environment() -> None:
    """Load the repository .env without replacing existing process variables."""
    env_path = ROOT / ".env"
    if env_path.is_file():
        load_dotenv(env_path, override=False)


def get_webhook_url() -> str | None:
    """Prefer the crafting-specific webhook and fall back to the general one."""
    return os.getenv("DISCORD_CRAFTING_WEBHOOK_URL") or os.getenv("DISCORD_WEBHOOK_URL")


def _load_snapshot_books(document: Any) -> OrderBooks:
    """Validate and load books from a snapshot document or one batch."""
    raw = document.get("books", document) if isinstance(document, dict) else None
    if not isinstance(raw, dict):
        raise ValueError("snapshot must be an object or an object with a books map")
    for item, depth in raw.items():
        if not isinstance(item, str) or not isinstance(depth, dict):
            raise ValueError("each snapshot item must map to an order-book object")
        if any(
            not isinstance(depth.get(side, []), list)
            for side in ("sell_levels", "buy_levels")
        ):
            raise ValueError(f"invalid order-book levels for {item}")
    return cast(OrderBooks, raw)


def load_snapshot(path: Path) -> OrderBooks:
    """Load a raw order-book map or a snapshot document containing books."""
    document: Any = json.loads(path.read_text(encoding="utf-8"))
    return _load_snapshot_books(document)


def _evaluation_batches(
    snapshot: dict[str, Any],
    fallback_books: OrderBooks,
    fallback_now: float,
) -> list[dict[str, Any]]:
    """Return validated per-batch books and their exact selection timestamps."""
    raw_batches = snapshot.get("batches")
    if not isinstance(raw_batches, list):
        funnel = snapshot.get("funnel", {})
        funnel = funnel if isinstance(funnel, dict) else {}
        kept = funnel.get("kept_recipe_ids")
        audit = funnel.get("audit_recipe_ids", [])
        return [
            {
                "batch_index": 1,
                "recipe_ids": list(kept) if isinstance(kept, list) else [],
                "kept_recipe_ids": list(kept) if isinstance(kept, list) else [],
                "audit_recipe_ids": list(audit) if isinstance(audit, list) else [],
                "books": fallback_books,
                "selection_at_epoch": fallback_now,
                "completed_at_utc": snapshot.get("captured_at_utc"),
            }
        ]

    result: list[dict[str, Any]] = []
    for index, batch in enumerate(raw_batches, start=1):
        if not isinstance(batch, dict):
            raise ValueError("each snapshot batch must be an object")
        recipe_ids = batch.get("recipe_ids", [])
        kept_ids = batch.get("kept_recipe_ids", [])
        audit_ids = batch.get("audit_recipe_ids", [])
        if not all(isinstance(value, list) for value in (recipe_ids, kept_ids, audit_ids)):
            raise ValueError("snapshot batch recipe identifiers must be arrays")
        selection_time = batch.get("selection_at_epoch")
        try:
            selection_epoch = (
                float(selection_time)
                if selection_time is not None
                else fallback_now
            )
        except (TypeError, ValueError, OverflowError):
            selection_epoch = fallback_now
        if not math.isfinite(selection_epoch):
            selection_epoch = fallback_now
        result.append(
            {
                **batch,
                "batch_index": batch.get("batch_index", index),
                "recipe_ids": recipe_ids,
                "kept_recipe_ids": kept_ids,
                "audit_recipe_ids": audit_ids,
                "books": _load_snapshot_books(batch),
                "selection_at_epoch": selection_epoch,
            }
        )
    return result


def _fresh_books_for_batch(books: OrderBooks, selection_epoch: float) -> OrderBooks:
    """Exclude every book that is missing or stale at this batch's selection time."""
    return cast(
        OrderBooks,
        {
            name: book
            for name, book in books.items()
            if _books_fresh(
                (name,),
                books,
                now=selection_epoch,
                max_age_seconds=MAX_BOOK_AGE_SECONDS,
            )
        },
    )


def _merge_selection_diagnostics(
    target: dict[str, int],
    update: dict[str, int],
) -> None:
    """Accumulate independent batch counters without losing earlier batches."""
    for name, value in update.items():
        target[name] = target.get(name, 0) + value


def _select_batched_opportunities(
    batches: list[dict[str, Any]],
    recipe_by_id: dict[str, CraftingRecipe],
    *,
    tax_rate: Decimal,
    top_n: int,
    max_batch: int,
) -> tuple[list[Any], list[Any], dict[str, OrderBooks], dict[str, int], dict[str, int]]:
    """Evaluate every recipe batch against its own books and selection clock."""
    graph = recipe_by_id
    all_opportunities: list[Any] = []
    audit_opportunities: list[Any] = []
    books_by_recipe: dict[str, OrderBooks] = {}
    selection_metrics: dict[str, int] = {}
    audit_metrics: dict[str, int] = {}

    for batch in batches:
        batch_books = cast(OrderBooks, batch["books"])
        selection_epoch = float(batch["selection_at_epoch"])
        candidate_ids = batch.get("kept_recipe_ids", [])
        audit_ids = batch.get("audit_recipe_ids", [])
        candidates = [
            recipe_by_id[recipe_id]
            for recipe_id in candidate_ids
            if recipe_id in recipe_by_id
        ]
        audited = [
            recipe_by_id[recipe_id]
            for recipe_id in audit_ids
            if recipe_id in recipe_by_id
        ]
        batch_selection_metrics: dict[str, int] = {}
        selected = select_actionable_opportunities(
            candidates,
            graph,
            batch_books,
            tax_rate=tax_rate,
            top_n=max(1, len(candidates)),
            max_batch=max_batch,
            now=selection_epoch,
            diagnostics=batch_selection_metrics,
        )
        _merge_selection_diagnostics(selection_metrics, batch_selection_metrics)
        all_opportunities.extend(selected)
        for opportunity in selected:
            books_by_recipe[opportunity.recipe.recipe_id] = batch_books

        if audited:
            batch_audit_metrics: dict[str, int] = {}
            audited_selected = select_actionable_opportunities(
                audited,
                graph,
                batch_books,
                tax_rate=tax_rate,
                top_n=len(audited),
                max_batch=max_batch,
                now=selection_epoch,
                diagnostics=batch_audit_metrics,
            )
            _merge_selection_diagnostics(audit_metrics, batch_audit_metrics)
            audit_opportunities.extend(audited_selected)

    all_opportunities.sort(key=_opportunity_sort_key)
    all_opportunities = all_opportunities[:top_n]
    selection_metrics["opportunities_returned"] = len(all_opportunities)
    return (
        all_opportunities,
        audit_opportunities,
        books_by_recipe,
        selection_metrics,
        audit_metrics,
    )


def resolve_tax_rate(snapshot_path: Path, override: Decimal | None) -> Decimal:
    """Use an explicit CLI override or the live percentage stored in the snapshot."""
    if override is not None:
        return override
    document: Any = json.loads(snapshot_path.read_text(encoding="utf-8"))
    settings = document.get("market_settings") if isinstance(document, dict) else None
    if not isinstance(settings, dict) or settings.get("sellTaxPercentage") is None:
        raise ValueError(
            "snapshot has no market_settings.sellTaxPercentage; refresh the snapshot or pass --tax-rate"
        )
    try:
        percentage = Decimal(str(settings["sellTaxPercentage"]))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("snapshot market tax is not a valid number") from exc
    if not percentage.is_finite() or not Decimal("0") <= percentage <= Decimal("100"):
        raise ValueError("snapshot market tax must be in the range 0..100")
    return percentage / Decimal("100")


def _variants(
    result: CraftingArbitrageResult, mode: str
) -> tuple[CraftingVariantResult, ...]:
    """Return the requested execution variants in a stable order."""
    if mode == "instant":
        return (result.instant,)
    if mode == "passive":
        return (result.passive,)
    return (result.instant, result.passive)


def rank_opportunities(
    results: list[CraftingArbitrageResult],
    recipes: list[CraftingRecipe],
    books: OrderBooks,
    *,
    crafts: int,
    tax_rate: Decimal | float,
    mode: str,
    min_gph: float,
) -> list[tuple[CraftingArbitrageResult, CraftingVariantResult]]:
    """Keep profitable variants only when their recipe passes every V3.1 scenario."""
    recipe_graph = {recipe.recipe_id: recipe for recipe in recipes}
    opportunities: list[
        tuple[CraftingArbitrageResult, CraftingVariantResult]
    ] = []

    for result in results:
        sensitivity = evaluate_recipe_sensitivity(
            result.recipe_id,
            recipe_graph,
            books,
            crafts,
            tax_rate=tax_rate,
        )
        if not sensitivity.resilient:
            continue

        for variant in _variants(result, mode):
            if (
                variant.net_profit is None
                or variant.net_profit <= 0.0
                or variant.gp_per_hour is None
                or variant.gp_per_hour < min_gph
            ):
                continue
            opportunities.append((result, variant))

    return sorted(
        opportunities,
        key=lambda row: (
            -(row[1].gp_per_hour if row[1].gp_per_hour is not None else 0.0),
            -(row[1].net_profit if row[1].net_profit is not None else 0.0),
            row[0].output_name.casefold(),
            row[0].recipe_id,
            row[1].mode,
        ),
    )


def _format_metric(value: float | None, suffix: str = "") -> str:
    """Format an optional metric without inventing a value for missing data."""
    return f"{value:,.2f}{suffix}" if value is not None else "n/d"


def _opportunity_line(
    rank: int,
    row: tuple[CraftingArbitrageResult, CraftingVariantResult],
) -> str:
    """Render every required metric for one recipe variant."""
    result, variant = row
    name = " ".join(result.output_name.split())
    if len(name) > 90:
        name = name[:87] + "..."
    profit = _format_metric(variant.net_profit, " GP")
    roi = _format_metric(variant.roi_pct, "%")
    hourly = _format_metric(variant.gp_per_hour, " GP/h")
    return (
        f"{rank}. **{name}** | {variant.mode} | V3.1: yes | "
        f"zysk netto/partię: {profit} | ROI: {roi} | "
        f"{hourly} | Max batch: {result.max_producible_crafts}"
    )


def format_discord_message(
    opportunities: list[tuple[CraftingArbitrageResult, CraftingVariantResult]],
    *,
    crafts: int,
    mode: str,
    tax_rate: Decimal | float,
    top: int,
) -> str:
    """Build a readable Discord message and keep it within 2,000 characters."""
    lines = [
        "**Crafting Arbitrage | analiza wrażliwości V3.1**",
        (
            f"Tryb: {mode} | Partia: {crafts} craftów | "
            f"Podatek: {tax_rate * 100:.2f}% | "
            f"Okazje V3.1: {len(opportunities)}"
        ),
    ]
    selected = opportunities[:top]
    omitted = len(opportunities) - len(selected)

    if not selected:
        lines.append("Brak okazji spełniających kryteria V3.1 i GP/h.")
    else:
        for index, opportunity in enumerate(selected, start=1):
            candidate = _opportunity_line(index, opportunity)
            remaining_after = omitted + len(selected) - index
            suffix = (
                f"\n… pominięto {remaining_after} kolejnych pozycji."
                if remaining_after
                else ""
            )
            if len("\n".join([*lines, candidate]) + suffix) > MAX_DISCORD_CONTENT_LENGTH:
                omitted += len(selected) - index + 1
                break
            lines.append(candidate)

    if omitted:
        note = f"… pominięto {omitted} kolejnych pozycji (limit Top {top}/2000 znaków)."
        while len("\n".join([*lines, note])) > MAX_DISCORD_CONTENT_LENGTH and len(lines) > 2:
            lines.pop()
            omitted += 1
            note = (
                f"… pominięto {omitted} kolejnych pozycji "
                f"(limit Top {top}/2000 znaków)."
            )
        lines.append(note)

    message = "\n".join(lines)
    if len(message) > MAX_DISCORD_CONTENT_LENGTH:
        return message[: MAX_DISCORD_CONTENT_LENGTH - 1] + "…"
    return message


def send_discord_message(
    session: requests.Session,
    webhook_url: str,
    content: str,
) -> None:
    """Post the report to an HTTPS Discord webhook with explicit request headers."""
    if not webhook_url.startswith("https://"):
        raise ValueError("Discord webhook URL must use HTTPS")
    response = session.post(
        webhook_url,
        json={"content": content},
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        },
        timeout=DISCORD_TIMEOUT_SECONDS,
    )
    response.raise_for_status()


def _persist_helm_crafting_run(
    opportunities: list[Any],
    snapshot: dict[str, Any],
    books: OrderBooks,
    tax_rate: Decimal,
    wall_time_s: float,
    selection_metrics: dict[str, int] | None = None,
    books_by_recipe: dict[str, OrderBooks] | None = None,
) -> None:
    """Persist actionable scanner output without making a second game API request."""
    try:
        from tools.helm_dashboard_storage import save_scan_run

        telemetry = snapshot.get("telemetry", {})
        funnel = snapshot.get("funnel", {})
        if not isinstance(telemetry, dict):
            telemetry = {}
        if not isinstance(funnel, dict):
            funnel = {}
        rows: list[dict[str, Any]] = []
        for opportunity in opportunities[:5]:
            quote = opportunity.quote
            opportunity_books = (books_by_recipe or {}).get(
                opportunity.recipe.recipe_id, books
            )
            crafts = max(1, int(opportunity.crafts))
            invested = (quote.cost_depth or Decimal("0")) + quote.fee
            rows.append({
                "item_id": opportunity.recipe.output_item_id,
                "name": opportunity.recipe.output_name,
                "recipe_id": opportunity.recipe.recipe_id,
                "path": opportunity.path,
                "quantity_kind": "crafts",
                "max_qty": int(quote.q_max_instant),
                "scan_crafts": crafts,
                "output_qty_each": int(opportunity.recipe.output_qty),
                "unit_cost_gp": str(invested / Decimal(crafts)),
                "unit_net_profit_gp": str(opportunity.net_profit / Decimal(crafts)),
                "sell_tax_percentage": str(tax_rate * Decimal("100")),
                "visible_depth_basis": "current_snapshot_full_batch",
                "market_books": {
                    name: opportunity_books[name]
                    for name in (*opportunity.requirements.keys(), opportunity.recipe.output_name)
                    if name in opportunity_books
                },
            })
        metrics = {
            "wall_time_s": str(Decimal(str(wall_time_s))),
            "http_requests_made": int(telemetry.get("http_requests_made", 0) or 0),
            "cache_hits": int(telemetry.get("cache_hits", 0) or 0),
            "funnel_kept": int(funnel.get("funnel_kept_recipes", 0) or 0),
            "funnel_rejected": int(funnel.get("funnel_rejected_recipes", 0) or 0),
            "http_429_count": int(telemetry.get("http_429_count", 0) or 0),
            "book_freshness": telemetry.get("book_freshness", {}),
            "selection": selection_metrics or {},
            "batch_count": int(telemetry.get("batch_count", 0) or 0),
            "batch_diagnostics": telemetry.get("batch_diagnostics", []),
        }
        run_id = save_scan_run("crafting", metrics=metrics, opportunities=rows, db_path=os.getenv("HELM_DB_PATH", "/var/lib/idleclans/helm.sqlite"))
        print(f"HELM: saved crafting run {run_id}", file=sys.stderr)
    except Exception as exc:  # Dashboard storage must not stop the scanner.
        print(f"HELM: scan result was not stored ({type(exc).__name__})", file=sys.stderr)


def _validated_helm_base_url() -> str | None:
    """Allow a Discord link only when it points to a literal Tailscale IP."""
    value = os.getenv("HELM_BASE_URL", "").strip()
    if not value:
        return None
    try:
        parsed = urlsplit(value)
        address = ipaddress.ip_address(parsed.hostname or "")
        _ = parsed.port
        network = ipaddress.ip_network("100.64.0.0/10") if address.version == 4 else ipaddress.ip_network("fd7a:115c:a1e0::/48")
        if (
            parsed.scheme not in {"http", "https"}
            or address not in network
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            return None
        return value.rstrip("/")
    except ValueError:
        return None


def _add_helm_link(payloads: list[dict[str, Any]]) -> None:
    """Attach an optional HELM title URL and footer to each actionable embed."""
    base_url = _validated_helm_base_url()
    if not base_url:
        return
    for payload in payloads:
        embeds = payload.get("embeds")
        if isinstance(embeds, list):
            for embed in embeds:
                if isinstance(embed, dict):
                    embed["url"] = base_url
                    description = str(embed.get("description", ""))
                    embed["description"] = f"{description}\n[Otwórz prywatny HELM]({base_url})"
                    embed["footer"] = {"text": f"HELM dashboard: {base_url}"}


def main(argv: list[str] | None = None) -> int:
    """Run one snapshot valuation and optionally send its Discord report."""
    load_environment()
    args = build_parser().parse_args(argv)
    run_started = time.perf_counter()
    snapshot_document: dict[str, Any] = {}
    book_freshness: dict[str, int | float | None] = {}
    selection_diagnostics: dict[str, int] = {}
    audit_diagnostics: dict[str, int] = {}
    books_by_recipe: dict[str, OrderBooks] = {}
    streamed_opportunities: list[Any] = []
    streamed_audit_opportunities: list[Any] = []
    streamed_batch_books: dict[str, OrderBooks] = {}
    streamed_selection_metrics: dict[str, int] = {}
    streamed_audit_metrics: dict[str, int] = {}
    streamed_batches_evaluated = False

    def emit_telemetry(audit_false_negatives: int = 0) -> None:
        telemetry = snapshot_document.get("telemetry", {})
        funnel = snapshot_document.get("funnel", {})
        if not isinstance(telemetry, dict):
            telemetry = {}
        if not isinstance(funnel, dict):
            funnel = {}
        cache_diagnostics = telemetry.get("cache_diagnostics", {})
        if not isinstance(cache_diagnostics, dict):
            cache_diagnostics = {}
        print(
            "TELEMETRY: "
            f"wall_time_s={time.perf_counter() - run_started:.2f} "
            f"http_requests_made={int(telemetry.get('http_requests_made', 0) or 0)} "
            f"cache_hits={int(telemetry.get('cache_hits', 0) or 0)} "
            f"cache_miss_not_found={int(cache_diagnostics.get('miss_not_found', 0) or 0)} "
            f"cache_miss_expired={int(cache_diagnostics.get('miss_expired', 0) or 0)} "
            f"cache_miss_negative_ttl={int(cache_diagnostics.get('miss_negative_ttl', 0) or 0)} "
            f"cache_miss_unavailable={int(cache_diagnostics.get('miss_unavailable', 0) or 0)} "
            f"cache_miss_read_error={int(cache_diagnostics.get('miss_read_error', 0) or 0)} "
            f"cache_miss_invalid_payload={int(cache_diagnostics.get('miss_invalid_payload', 0) or 0)} "
            f"funnel_kept_recipes={int(funnel.get('funnel_kept_recipes', len(funnel.get('kept_recipe_ids', []))) or 0)} "
            f"funnel_rejected_recipes={int(funnel.get('funnel_rejected_recipes', len(funnel.get('rejected_recipe_ids', []))) or 0)} "
            f"audit_false_negatives={audit_false_negatives} "
            f"http_429_count={int(telemetry.get('http_429_count', 0) or 0)} "
            f"book_count={int(book_freshness.get('book_count', 0) or 0)} "
            f"stale_books={int(book_freshness.get('stale_count', 0) or 0)} "
            f"missing_book_timestamps={int(book_freshness.get('missing_timestamp_count', 0) or 0)} "
            f"invalid_book_timestamps={int(book_freshness.get('invalid_timestamp_count', 0) or 0)} "
            f"max_book_age_s={book_freshness.get('max_age_seconds')} "
            f"selection_without_fresh_path={selection_diagnostics.get('recipes_without_fresh_path', 0)} "
            f"selection_without_profitable_batch={selection_diagnostics.get('recipes_without_profitable_batch', 0)} "
            f"selection_opportunities={selection_diagnostics.get('opportunities_found', 0)} "
            f"audit_without_fresh_path={audit_diagnostics.get('recipes_without_fresh_path', 0)} "
            f"batch_count={int(telemetry.get('batch_count', 0) or 0)} "
            f"batch_durations_s={','.join(str(row.get('duration_seconds', 'n/d')) for row in telemetry.get('batch_diagnostics', []) if isinstance(row, dict))}",
            file=sys.stderr,
        )

    try:
        recipes = load_recipes(args.recipes)
        recipe_by_id = {recipe.recipe_id: recipe for recipe in recipes}

        def evaluate_captured_batch(batch: dict[str, Any]) -> None:
            """Evaluate one batch immediately, while its order books are fresh."""
            nonlocal streamed_batches_evaluated
            batch_books = cast(OrderBooks, batch["books"])
            evaluated_at = time.time()
            fresh_books = _fresh_books_for_batch(batch_books, evaluated_at)
            candidates = [
                recipe_by_id[recipe_id]
                for recipe_id in batch.get("kept_recipe_ids", [])
                if recipe_id in recipe_by_id
            ]
            audited = [
                recipe_by_id[recipe_id]
                for recipe_id in batch.get("audit_recipe_ids", [])
                if recipe_id in recipe_by_id
            ]
            batch_tax = Decimal(str(batch["tax_rate"]))
            batch_selection_metrics: dict[str, int] = {}
            selected = select_actionable_opportunities(
                candidates,
                recipe_by_id,
                fresh_books,
                tax_rate=batch_tax,
                top_n=max(1, len(candidates)),
                max_batch=args.max_batch,
                now=evaluated_at,
                diagnostics=batch_selection_metrics,
            )
            _merge_selection_diagnostics(
                streamed_selection_metrics,
                batch_selection_metrics,
            )
            streamed_opportunities.extend(selected)
            for opportunity in selected:
                streamed_batch_books[opportunity.recipe.recipe_id] = fresh_books

            if audited:
                batch_audit_metrics: dict[str, int] = {}
                audited_selected = select_actionable_opportunities(
                    audited,
                    recipe_by_id,
                    fresh_books,
                    tax_rate=batch_tax,
                    top_n=len(audited),
                    max_batch=args.max_batch,
                    now=evaluated_at,
                    diagnostics=batch_audit_metrics,
                )
                _merge_selection_diagnostics(
                    streamed_audit_metrics,
                    batch_audit_metrics,
                )
                streamed_audit_opportunities.extend(audited_selected)
            streamed_batches_evaluated = True

        with requests.Session() as session:
            session.headers["User-Agent"] = USER_AGENT
            if not args.skip_fetch and not args.dry_run:
                cache = SQLiteMarketCache(args.cache_db)
                snapshot_document = capture_snapshot(
                    recipes,
                    session,
                    cache=cache,
                    batch_size=args.batch_size,
                    batch_callback=(
                        evaluate_captured_batch
                        if not args.legacy_report and not args.depth_embeds
                        else None
                    ),
                )
                write_snapshot(args.snapshot, snapshot_document)
            else:
                snapshot_document = json.loads(args.snapshot.read_text(encoding="utf-8"))
                if not isinstance(snapshot_document, dict):
                    raise ValueError("snapshot must be a JSON object")

            books = load_snapshot(args.snapshot)
            snapshot_telemetry = snapshot_document.setdefault("telemetry", {})
            if not isinstance(snapshot_telemetry, dict):
                snapshot_telemetry = {}
                snapshot_document["telemetry"] = snapshot_telemetry
            evaluation_batches = _evaluation_batches(
                snapshot_document,
                books,
                time.time(),
            )
            if streamed_batches_evaluated:
                stored_freshness = snapshot_telemetry.get("book_freshness")
                book_freshness = (
                    stored_freshness
                    if isinstance(stored_freshness, dict)
                    else book_freshness_metrics(books, now=time.time())
                )
            else:
                # Detached/offline evaluations must validate the current age of
                # every batch observation, not trust the historical capture time.
                evaluation_epoch = time.time()
                freshness_books: dict[str, Any] = {}
                for batch_index, batch in enumerate(evaluation_batches, start=1):
                    batch["selection_at_epoch"] = evaluation_epoch
                    batch_books = cast(OrderBooks, batch["books"])
                    freshness_books.update({
                        f"{batch_index}:{name}": book
                        for name, book in batch_books.items()
                    })
                book_freshness = book_freshness_metrics(
                    cast(OrderBooks, freshness_books),
                    now=evaluation_epoch,
                )
                snapshot_telemetry["book_freshness"] = book_freshness
            if "batches" not in snapshot_document:
                funnel_document = snapshot_document.get("funnel", {})
                if not isinstance(funnel_document, dict) or "kept_recipe_ids" not in funnel_document:
                    evaluation_batches[0]["kept_recipe_ids"] = [recipe.recipe_id for recipe in recipes]
                    evaluation_batches[0]["recipe_ids"] = [recipe.recipe_id for recipe in recipes]
            tax_rate = resolve_tax_rate(args.snapshot, args.tax_rate)
            if args.depth_embeds and args.legacy_report:
                raise ValueError("--depth-embeds and --legacy-report cannot be combined")

            if args.depth_embeds:
                batch_results_by_size: dict[int, list[Any]] = {50: [], 100: [], 500: []}
                for batch in evaluation_batches:
                    batch_books = _fresh_books_for_batch(
                        cast(OrderBooks, batch["books"]),
                        float(batch["selection_at_epoch"]),
                    )
                    allowed_ids = set(batch.get("recipe_ids", []))
                    rows_by_size = evaluate_recipes_multi_batch(
                        recipes,
                        batch_books,
                        batch_sizes=(50, 100, 500),
                        tax_rate=tax_rate,
                    )
                    for batch_size, rows in rows_by_size.items():
                        batch_results_by_size[batch_size].extend(
                            row for row in rows
                            if not allowed_ids or row.recipe_id in allowed_ids
                        )
                payloads = build_crafting_depth_payloads(batch_results_by_size, tax_rate=tax_rate)
                if args.dry_run:
                    print(json.dumps(payloads, ensure_ascii=False, indent=2))
                    emit_telemetry()
                    return 0
                qualifying_count = sum(
                    is_qualifying_crafting_result(result)
                    for rows in batch_results_by_size.values()
                    for result in rows
                )
                if qualifying_count == 0:
                    print("INFO: 0 qualifying recipes, skipping Discord notification")
                    emit_telemetry()
                    return 0
                if args.skip_discord:
                    print("INFO: Discord delivery skipped by --skip-discord")
                    emit_telemetry()
                    return 0
                webhook_url = get_webhook_url()
                if not webhook_url:
                    raise ValueError(
                        "Missing DISCORD_CRAFTING_WEBHOOK_URL and DISCORD_WEBHOOK_URL"
                    )
                send_crafting_depth_payloads(session, webhook_url, payloads)
                row_count = sum(len(rows) for rows in batch_results_by_size.values())
                print(
                    "Discord crafting depth report sent: "
                    f"{row_count} recipe/batch rows in {len(payloads)} messages."
                )
                emit_telemetry()
                return 0

            if not args.legacy_report:
                if streamed_batches_evaluated:
                    opportunities = sorted(
                        streamed_opportunities,
                        key=_opportunity_sort_key,
                    )[:args.top_n]
                    audit_opportunities = streamed_audit_opportunities
                    books_by_recipe = streamed_batch_books
                    selection_diagnostics = streamed_selection_metrics
                    audit_diagnostics = streamed_audit_metrics
                    selection_diagnostics["opportunities_returned"] = len(opportunities)
                else:
                    (
                        opportunities,
                        audit_opportunities,
                        books_by_recipe,
                        selection_diagnostics,
                        audit_diagnostics,
                    ) = _select_batched_opportunities(
                        evaluation_batches,
                        recipe_by_id,
                        tax_rate=tax_rate,
                        top_n=args.top_n,
                        max_batch=args.max_batch,
                    )
                audit_false_negatives = len(audit_opportunities)
                if audit_opportunities:
                    audited_ids = ", ".join(
                        opportunity.recipe.recipe_id for opportunity in audit_opportunities
                    )
                    print(f"AUDIT_FN: count={audit_false_negatives} recipe_ids={audited_ids}")
                scan_seconds = time.perf_counter() - run_started
                if args.helm_store or os.getenv("HELM_DB_PATH"):
                    _persist_helm_crafting_run(
                        opportunities,
                        snapshot_document,
                        books,
                        tax_rate,
                        scan_seconds,
                        selection_diagnostics,
                        books_by_recipe,
                    )
                payloads = build_actionable_profit_payloads(
                    opportunities,
                    tax_rate=tax_rate,
                    scan_seconds=scan_seconds,
                    top_n=args.top_n,
                    run_at=(
                        snapshot_document.get("captured_at_utc")
                        if isinstance(snapshot_document.get("captured_at_utc"), str)
                        else None
                    ),
                )
                if not opportunities:
                    print("INFO: 0 actionable opportunities, skipping Discord notification")
                    if args.dry_run:
                        print("[]")
                    emit_telemetry(audit_false_negatives)
                    return 0
                if args.dry_run:
                    print(json.dumps(payloads, ensure_ascii=False, indent=2))
                    emit_telemetry(audit_false_negatives)
                    return 0
                if args.skip_discord:
                    print("INFO: Discord delivery skipped by --skip-discord")
                    emit_telemetry(audit_false_negatives)
                    return 0
                webhook_url = get_webhook_url()
                if not webhook_url:
                    raise ValueError(
                        "Missing DISCORD_CRAFTING_WEBHOOK_URL and DISCORD_WEBHOOK_URL"
                    )
                _add_helm_link(payloads)
                send_crafting_depth_payloads(session, webhook_url, payloads)
                print(
                    "Discord actionable report sent: "
                    f"{len(opportunities)} opportunities (TOP {args.top_n})."
                )
                emit_telemetry(audit_false_negatives)
                return 0

            legacy_opportunities: list[tuple[CraftingArbitrageResult, CraftingVariantResult]] = []
            for batch in evaluation_batches:
                batch_books = _fresh_books_for_batch(
                    cast(OrderBooks, batch["books"]),
                    float(batch["selection_at_epoch"]),
                )
                allowed_ids = set(batch.get("recipe_ids", []))
                batch_results = evaluate_recipes(
                    recipes,
                    batch_books,
                    args.crafts,
                    tax_rate=tax_rate,
                )
                batch_results = [
                    result for result in batch_results
                    if not allowed_ids or result.recipe_id in allowed_ids
                ]
                ranked_batch_opportunities = rank_opportunities(
                    batch_results,
                    recipes,
                    batch_books,
                    crafts=args.crafts,
                    tax_rate=tax_rate,
                    mode=args.mode,
                    min_gph=args.min_gph,
                )
                legacy_opportunities.extend(ranked_batch_opportunities)
            message = format_discord_message(
                legacy_opportunities,
                crafts=args.crafts,
                mode=args.mode,
                tax_rate=tax_rate,
                top=args.top,
            )

            if args.dry_run:
                print(message)
                emit_telemetry()
                return 0

            if args.skip_empty and not legacy_opportunities:
                print("No V3.1 opportunities; Discord notification skipped.")
                emit_telemetry()
                return 0

            if args.skip_discord:
                print("INFO: Discord delivery skipped by --skip-discord")
                emit_telemetry()
                return 0
            webhook_url = get_webhook_url()
            if not webhook_url:
                raise ValueError(
                    "Missing DISCORD_CRAFTING_WEBHOOK_URL and DISCORD_WEBHOOK_URL"
                )
            send_discord_message(session, webhook_url, message)

        print(f"Discord report sent: {len(legacy_opportunities)} qualifying variants.")
        emit_telemetry()
        return 0
    except (
        OSError,
        MarketApiError,
        requests.RequestException,
        DiscordDeliveryError,
        TypeError,
        ValueError,
    ) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        emit_telemetry()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
