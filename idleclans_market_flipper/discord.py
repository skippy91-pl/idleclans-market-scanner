"""Explicit, optional Discord reporting for Market Flipper scans."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import requests

DISCORD_WEBHOOK_ENV = "MARKET_FLIPPER_DISCORD_WEBHOOK_URL"
DEFAULT_MAX_ITEMS = 10
DISCORD_TIMEOUT_SECONDS = 10


class DiscordDeliveryError(RuntimeError):
    """Raised when an explicitly requested Discord notification cannot be sent."""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _fmt(value: Any, *, digits: int = 2) -> str:
    number = _number(value)
    return "n/d" if number is None else f"{number:,.{digits}f}"


def validate_webhook_url(webhook_url: str) -> str:
    """Accept only canonical Discord webhook URLs; never log or return token fragments."""
    if not isinstance(webhook_url, str) or not webhook_url.strip():
        raise DiscordDeliveryError(f"Missing {DISCORD_WEBHOOK_ENV}.")
    url = webhook_url.strip()
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"discord.com", "discordapp.com"}
        or not parsed.path.startswith("/api/webhooks/")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise DiscordDeliveryError(
            f"{DISCORD_WEBHOOK_ENV} must contain a canonical HTTPS Discord webhook URL."
        )
    if len(parsed.path.split("/")) < 5 or not parsed.path.split("/")[-1]:
        raise DiscordDeliveryError(f"{DISCORD_WEBHOOK_ENV} does not look like a complete Discord webhook URL.")
    return url


def build_discord_payload(report: dict[str, Any], *, max_items: int = DEFAULT_MAX_ITEMS) -> dict[str, Any]:
    """Build a compact embed containing only positive after-tax candidates."""
    if isinstance(max_items, bool) or not isinstance(max_items, int) or not 1 <= max_items <= 10:
        raise ValueError("max_items must be an integer between 1 and 10.")
    candidates = report.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("Scan report is missing the candidates array.")

    positives = [
        row for row in candidates
        if isinstance(row, dict)
        and row.get("opportunity_status") == "positive_after_tax"
        and _number(row.get("net_profit_per_unit")) is not None
    ]
    selected = positives[:max_items]
    tax = report.get("settings", {}).get("sell_tax_percentage")
    captured_at = report.get("captured_at_utc")

    description = (
        f"Dodatni potencjał po podatku: **{len(positives)}** z **{len(candidates)}** "
        f"przeanalizowanych przedmiotów. Podatek sprzedawcy: **{_fmt(tax, digits=2)}%**."
    )
    embed: dict[str, Any] = {
        "title": "Idle Clans Market Flipper",
        "description": description,
        "color": 0x2D8A62 if selected else 0x777777,
        "fields": [],
        "footer": {
            "text": "Potencjał Top 1, nie gwarancja fillu • Queue FIFO/ETA nie są estymowane"
        },
    }

    for row in selected:
        item_id = row.get("item_id")
        name = str(row.get("name") or f"Item #{item_id}")
        ask = row.get("best_ask_price")
        ask_qty = row.get("best_ask_quantity")
        bid = row.get("best_bid_price")
        bid_qty = row.get("best_bid_quantity")
        quantity = row.get("top_level_visible_quantity_both_sides")
        value = (
            f"**BUY bid:** {_fmt(bid)} × {_fmt(bid_qty, digits=0)}\n"
            f"**SELL ask:** {_fmt(ask)} × {_fmt(ask_qty, digits=0)}\n"
            f"**Spread:** {_fmt(row.get('spread_pct'))}%  •  "
            f"**Net/szt.:** {_fmt(row.get('net_profit_per_unit'))}\n"
            f"**Net margin:** {_fmt(row.get('net_margin_pct'))}%  •  "
            f"**Top 1 qty po obu stronach:** {_fmt(quantity, digits=0)}"
        )
        scenarios = row.get("quantity_scenarios")
        if isinstance(scenarios, dict) and scenarios:
            first_key = next(iter(scenarios))
            scenario = scenarios[first_key]
            sweep = scenario.get("immediate_book_sweep", {}) if isinstance(scenario, dict) else {}
            sweep_pnl = sweep.get("potential_net_pnl_after_tax") if isinstance(sweep, dict) else None
            value += (
                f"\n**Sweep {first_key} szt.:** "
                + (_fmt(sweep_pnl) if _number(sweep_pnl) is not None else "niepełna widoczna księga")
            )
        if len(value) > 1024:
            value = value[:1018] + "…"
        embed["fields"].append({
            "name": f"{name[:180]} (#{item_id})",
            "value": value,
            "inline": False,
        })

    if not selected:
        embed["fields"].append({
            "name": "Brak dodatnich kandydatów",
            "value": "W tej migawce nie znaleziono dodatniego potencjału po podatku.",
            "inline": False,
        })

    if isinstance(captured_at, str):
        try:
            parsed_time = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
            if parsed_time.tzinfo is not None:
                embed["timestamp"] = parsed_time.isoformat()
        except ValueError:
            pass

    return {
        "username": "Market Flipper",
        "allowed_mentions": {"parse": []},
        "embeds": [embed],
    }


def send_discord_report(
    session: requests.Session,
    *,
    webhook_url: str,
    report: dict[str, Any],
    max_items: int = DEFAULT_MAX_ITEMS,
    timeout: int = DISCORD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """POST one notification only when explicitly invoked by the CLI."""
    url = validate_webhook_url(webhook_url)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise ValueError("timeout must be a positive integer.")
    payload = build_discord_payload(report, max_items=max_items)
    try:
        response = session.post(url, json=payload, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        suffix = f" (HTTP {status})" if status is not None else ""
        raise DiscordDeliveryError(
            f"Discord webhook delivery failed{suffix}; scan report remains available locally."
        ) from exc
    return {
        "status": "sent",
        "positive_candidate_count": sum(
            1 for row in report.get("candidates", [])
            if isinstance(row, dict) and row.get("opportunity_status") == "positive_after_tax"
        ),
        "included_candidate_count": len(payload["embeds"][0]["fields"])
        if payload["embeds"][0]["fields"][0]["name"] != "Brak dodatnich kandydatów"
        else 0,
    }
