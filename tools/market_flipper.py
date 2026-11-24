#!/usr/bin/env python3
"""Market Flipper CLI: read-only market scan and manual offer journal."""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))

import requests
from dotenv import load_dotenv
from requests import PreparedRequest, Response

from idleclans_market_flipper.api import (
    DEFAULT_BASE_URL,
    MarketApiError,
    capture_market_flipper_snapshot,
)
from idleclans_market_flipper.discord import (
    DEFAULT_RECOMMENDATION_QUANTITY,
    DISCORD_WEBHOOK_ENV,
    DiscordDeliveryError,
    send_discord_report,
)
from idleclans_market_flipper.journal import (
    DEFAULT_DB_PATH,
    append_event,
    build_journal_report,
    create_offer,
    init_journal,
)
from idleclans_market_flipper.notification_state import (
    DEFAULT_CHANGE_THRESHOLD_PCT,
    DEFAULT_COOLDOWN_SECONDS,
    DEFAULT_NOTIFICATION_DB_PATH,
    mark_notifications_sent,
    prepare_notification_candidates,
)

load_dotenv(ROOT / ".env", override=False)




class CountingSession(requests.Session):
    """Count actual HTTP attempts made by one Market Flipper scan."""

    def __init__(self) -> None:
        super().__init__()
        self.http_requests_made = 0
        self.http_429_count = 0

    def send(self, request: PreparedRequest, **kwargs: Any) -> Response:
        self.http_requests_made += 1
        response = super().send(request, **kwargs)
        if response.status_code == 429:
            self.http_429_count += 1
        return response


def _serialize_offer_levels(raw: object) -> list[dict[str, str]]:
    """Serialize market levels as exact Decimal strings."""
    if not isinstance(raw, list):
        return []
    result: list[dict[str, str]] = []
    for level in raw:
        if not isinstance(level, dict):
            continue
        price = level.get("price")
        quantity = level.get("quantity")
        if price is None or quantity is None:
            continue
        result.append(
            {
                "price": str(Decimal(str(price))),
                "quantity": str(Decimal(str(quantity))),
            }
        )
    return result


def persist_helm_market_tax(report: dict[str, Any], cache_db: str) -> bool:
    """Persist a validated API tax when the scan report contains one."""
    settings = report.get("settings")
    if not isinstance(settings, dict) or "sell_tax_percentage" not in settings:
        # Some callers and test doubles provide a reduced report. Missing tax
        # data must not turn an otherwise successful scan into a failure.
        return False
    from tools.helm_inventory import init_market_cache, save_tax

    init_market_cache(cache_db)
    save_tax(cache_db, settings["sell_tax_percentage"])
    return True


def persist_helm_flipper_run(
    report: dict[str, Any],
    *,
    wall_time_s: float,
    cache_hits: int,
) -> None:
    """Persist the just-completed scan without extra network requests."""
    try:
        from tools.helm_dashboard_storage import save_scan_run

        candidates = report.get("candidates", [])
        opportunities: list[dict[str, Any]] = []
        for candidate in candidates if isinstance(candidates, list) else []:
            if not isinstance(candidate, dict):
                continue
            asks = _serialize_offer_levels(candidate.get("visible_ask_levels"))
            bids = _serialize_offer_levels(candidate.get("visible_bid_levels"))
            ask_depth = sum((int(Decimal(row["quantity"])) for row in asks), 0)
            bid_depth = sum((int(Decimal(row["quantity"])) for row in bids), 0)
            opportunities.append(
                {
                    "item_id": candidate.get("item_id"),
                    "name": candidate.get("name", "Unknown item"),
                    "scanner": "flipper",
                    "quantity_kind": "units",
                    "max_qty": min(ask_depth, bid_depth),
                    "sell_tax_percentage": str(
                        Decimal(str(candidate.get("sell_tax_percentage", 0)))
                    ),
                    "trade_volume_1d_raw": candidate.get("trade_volume_1d_raw"),
                    "volume_24h": candidate.get("volume_24h"),
                    "trade_volume_unit": candidate.get("trade_volume_unit", "unverified"),
                    "visible_ask_levels": asks,
                    "visible_bid_levels": bids,
                    "depth_status": candidate.get("depth_status"),
                    "reference_prices": candidate.get("reference_prices", {}),
                }
            )
        telemetry = report.get("telemetry", {})
        if not isinstance(telemetry, dict):
            telemetry = {}
        metrics = {
            "wall_time_s": str(Decimal(str(wall_time_s))),
            "http_requests_made": int(telemetry.get("http_requests_made", 0)),
            "cache_hits": cache_hits,
            "funnel_kept": len(opportunities),
            "funnel_rejected": len(report.get("item_errors", [])),
            "http_429_count": int(telemetry.get("http_429_count", 0)),
        }
        run_id = save_scan_run(
            "flipper",
            metrics=metrics,
            opportunities=opportunities,
            db_path=os.getenv("HELM_DB_PATH", "/var/lib/idleclans/helm.sqlite"),
        )
        print(f"HELM: saved Market Flipper run {run_id}", file=sys.stderr)
    except Exception as exc:  # Dashboard storage must not stop the scanner.
        print(
            f"HELM: scan result was not stored ({type(exc).__name__})",
            file=sys.stderr,
        )


def parse_quantities(value: str) -> tuple[int, ...]:
    """Parse a comma-separated list of unique positive quantities."""
    try:
        quantities = tuple(
            int(part.strip()) for part in value.split(",") if part.strip()
        )
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Quantities must be comma-separated positive integers."
        ) from exc
    if (
        not quantities
        or any(q <= 0 for q in quantities)
        or len(set(quantities)) != len(quantities)
    ):
        raise argparse.ArgumentTypeError(
            "Quantities must be unique positive integers, e.g. 1,5,10."
        )
    return quantities


def parse_positive_quantity(value: str) -> int:
    """Parse one positive recommendation quantity."""
    try:
        quantity = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Discord quantity must be a positive integer."
        ) from exc
    if quantity <= 0:
        raise argparse.ArgumentTypeError("Discord quantity must be a positive integer.")
    return quantity


def parse_nonnegative_ticks(value: str) -> int:
    """Parse a non-negative integer number of priority price ticks."""
    try:
        ticks = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Undercut ticks must be a non-negative integer."
        ) from exc
    if ticks < 0:
        raise argparse.ArgumentTypeError(
            "Undercut ticks must be a non-negative integer."
        )
    return ticks


def write_json(payload: Any, output: str | None) -> None:
    """Write a JSON report to a file, or print it when no path is supplied."""
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    if output:
        path = Path(output).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Raport zapisany: {path}")
    else:
        print(rendered)


def build_parser() -> argparse.ArgumentParser:
    """Create the scanner and manual-journal command-line interface."""
    parser = argparse.ArgumentParser(
        description="Idle Clans Market Flipper (GET-only scanner + manual journal)"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser(
        "scan", help="Read market settings/activity and a bounded number of order books"
    )
    scan.add_argument("--base-url", default=DEFAULT_BASE_URL)
    scan.add_argument("--cache-db", default=os.getenv("IDLECLANS_CACHE_DB", "/var/lib/idleclans/cache.sqlite"), help="shared SQLite WAL cache and global request limiter")
    scan.add_argument("--helm-store", action="store_true", help="persist this scan result to the local HELM dashboard database")
    scan.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum comprehensive-depth GET requests (1..100)",
    )
    scan.add_argument("--timeout", type=int, default=15)
    scan.add_argument("--quantities", type=parse_quantities, default=(1, 5, 10))
    scan.add_argument(
        "--undercut-ticks",
        type=parse_nonnegative_ticks,
        default=1,
        help="Priority passive price offset in ticks per side (default: 1; 0 disables)",
    )
    scan.add_argument("--output", help="Optional JSON report path")
    scan.add_argument(
        "--discord",
        action="store_true",
        help=f"Send a compact summary to Discord using {DISCORD_WEBHOOK_ENV} (off by default)",
    )
    scan.add_argument(
        "--discord-quantity",
        type=parse_positive_quantity,
        default=DEFAULT_RECOMMENDATION_QUANTITY,
        help="Target quantity tracked independently in notification state (default: 1000)",
    )
    scan.add_argument(
        "--discord-max-items",
        type=int,
        default=5,
        help="Maximum eligible recommendations included in Discord (1..10; default 5)",
    )
    scan.add_argument(
        "--discord-state-db",
        default=str(DEFAULT_NOTIFICATION_DB_PATH),
        help="Independent SQLite state used to suppress duplicate Discord recommendations",
    )
    scan.add_argument(
        "--discord-change-threshold-pct",
        type=float,
        default=DEFAULT_CHANGE_THRESHOLD_PCT,
        help="Minimum net-profit change versus the last delivered alert (default: 5%%)",
    )
    scan.add_argument(
        "--discord-cooldown-minutes",
        type=float,
        default=DEFAULT_COOLDOWN_SECONDS / 60,
        help="Minimum time between alerts for the same item (default: 120 minutes)",
    )

    journal = commands.add_parser(
        "journal", help="Manage the local manual offer journal"
    )
    journal.add_argument(
        "--db", default=str(DEFAULT_DB_PATH), help="Independent local SQLite path"
    )
    journal_commands = journal.add_subparsers(dest="journal_command", required=True)
    journal_commands.add_parser("init", help="Create the journal schema")

    add = journal_commands.add_parser(
        "add-offer", help="Record a manually listed BUY or SELL offer"
    )
    add.add_argument("--offer-id", required=True)
    add.add_argument("--cycle-id", required=True)
    add.add_argument("--item-id", type=int, required=True)
    add.add_argument("--side", choices=("BUY", "SELL"), required=True)
    add.add_argument("--price", type=float, required=True)
    add.add_argument("--quantity", type=float, required=True)
    add.add_argument(
        "--listed-at", help="ISO-8601 timestamp with timezone; defaults to current UTC"
    )
    add.add_argument("--note")

    event = journal_commands.add_parser(
        "event", help="Append a manually observed offer event"
    )
    event.add_argument("--offer-id", required=True)
    event.add_argument(
        "--type",
        dest="event_type",
        choices=(
            "PARTIAL_FILL",
            "PRICE_CHANGED",
            "CANCELLED",
            "COMPLETED",
            "COLLECTED",
        ),
        required=True,
    )
    event.add_argument(
        "--event-at", help="ISO-8601 timestamp with timezone; defaults to current UTC"
    )
    event.add_argument("--price", type=float)
    event.add_argument("--fill-quantity", type=float, default=0)
    event.add_argument(
        "--actual-gold-delta",
        type=float,
        help="Actual account gold change; seller proceeds must be net of tax",
    )
    event.add_argument("--note")

    journal_commands.add_parser(
        "report", help="Summarize completed cycles and realized slot efficiency"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one CLI command and return its process exit status."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            from idleclans_market_flipper.crafting_fast_scan import SQLiteMarketCache

            if args.timeout <= 0:
                parser.error("--timeout must be positive")
            if not 1 <= args.discord_max_items <= 10:
                parser.error("--discord-max-items must be between 1 and 10")
            if (
                not math.isfinite(args.discord_change_threshold_pct)
                or args.discord_change_threshold_pct <= 0
            ):
                parser.error(
                    "--discord-change-threshold-pct must be a finite positive number"
                )
            if (
                not math.isfinite(args.discord_cooldown_minutes)
                or args.discord_cooldown_minutes < 0
            ):
                parser.error(
                    "--discord-cooldown-minutes must be a finite non-negative number"
                )
            webhook_url = None
            scan_quantities = args.quantities
            if args.discord:
                scan_quantities = tuple(
                    dict.fromkeys((*args.quantities, args.discord_quantity))
                )

                webhook_url = os.environ.get(DISCORD_WEBHOOK_ENV)
                if not webhook_url:
                    raise DiscordDeliveryError(
                        f"{DISCORD_WEBHOOK_ENV} is required when --discord is used."
                    )
            scan_started = time.perf_counter()
            with CountingSession() as session:
                session.headers.update(
                    {
                        "Accept": "application/json",
                        "User-Agent": "IdleClans-Market-Flipper/0.1.0",
                    }
                )
                request_limiter = SQLiteMarketCache(args.cache_db)
                report = capture_market_flipper_snapshot(
                    session,
                    base_url=args.base_url,
                    limit=args.limit,
                    quantities=scan_quantities,
                    undercut_ticks=args.undercut_ticks,
                    timeout=args.timeout,
                    request_limiter=request_limiter,
                )
                report["telemetry"] = {
                    "http_requests_made": session.http_requests_made,
                    "cache_hits": request_limiter.cache_hits,
                    "http_429_count": session.http_429_count,
                    "wall_time_s": str(
                        Decimal(str(time.perf_counter() - scan_started))
                    ),
                }
            persist_helm_market_tax(report, args.cache_db)
            if args.helm_store or os.getenv("HELM_DB_PATH"):
                persist_helm_flipper_run(
                    report,
                    wall_time_s=time.perf_counter() - scan_started,
                    cache_hits=request_limiter.cache_hits,
                )
            write_json(report, args.output)
            if args.discord:
                notification_candidates = prepare_notification_candidates(
                    args.discord_state_db,
                    report,
                    max_items=args.discord_max_items,
                    change_threshold_pct=args.discord_change_threshold_pct,
                    cooldown_seconds=args.discord_cooldown_minutes * 60,
                    quantity=args.discord_quantity,
                )
                if not notification_candidates:
                    print(
                        "Discord: bez wysyłki; brak nowych, powracających "
                        "lub istotnie zmienionych rekomendacji."
                    )
                else:
                    discord_report = dict(report)
                    discord_report["candidates"] = notification_candidates
                    if webhook_url is None:
                        raise DiscordDeliveryError(
                            f"{DISCORD_WEBHOOK_ENV} is required when --discord is used."
                        )
                    with requests.Session() as discord_session:
                        delivery = send_discord_report(
                            discord_session,
                            webhook_url=webhook_url,
                            report=discord_report,
                            max_items=args.discord_max_items,
                            quantity=args.discord_quantity,
                            undercut_ticks=args.undercut_ticks,
                        )
                    mark_notifications_sent(
                        args.discord_state_db,
                        notification_candidates,
                    )
                    print(
                        "Discord: wysłano zmiany; "
                        f"rekomendacje dostępne dla {args.discord_quantity:,} szt.: {delivery['eligible_candidate_count']}, "
                        f"pokazane: {delivery['included_candidate_count']}."
                    )
            return 0

        if args.journal_command == "init":
            path = init_journal(args.db)
            print(f"Dziennik gotowy: {path}")
        elif args.journal_command == "add-offer":
            create_offer(
                db_path=args.db,
                offer_id=args.offer_id,
                cycle_id=args.cycle_id,
                item_id=args.item_id,
                side=args.side,
                limit_price=args.price,
                quantity=args.quantity,
                listed_at=args.listed_at,
                note=args.note,
            )
            print(f"Zapisano ofertę {args.offer_id}.")
        elif args.journal_command == "event":
            append_event(
                db_path=args.db,
                offer_id=args.offer_id,
                event_type=args.event_type,
                event_at=args.event_at,
                limit_price=args.price,
                fill_quantity_delta=args.fill_quantity,
                actual_gold_delta=args.actual_gold_delta,
                note=args.note,
            )
            print(f"Zapisano zdarzenie {args.event_type} dla {args.offer_id}.")
        elif args.journal_command == "report":
            write_json(build_journal_report(args.db), None)
        return 0
    except (MarketApiError, ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"Błąd: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
