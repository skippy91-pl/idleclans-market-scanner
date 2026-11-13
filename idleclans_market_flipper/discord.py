"""Explicit, optional Discord reporting for Market Flipper scans."""
from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import requests

DISCORD_WEBHOOK_ENV = "DISCORD_WEBHOOK_URL"
DEFAULT_MAX_ITEMS = 5
DEFAULT_RECOMMENDATION_QUANTITY = 1000
DISCORD_TIMEOUT_SECONDS = 10


class DiscordDeliveryError(RuntimeError):
    """Raised when an explicitly requested Discord notification cannot be sent."""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _fmt_gold(value: Any) -> str:
    """Format game currency with Polish thousands and decimal separators."""
    number = _number(value)
    if number is None:
        return "n/d"
    nearest_integer = round(number)
    if math.isclose(number, nearest_integer, rel_tol=0.0, abs_tol=1e-9):
        return f"{nearest_integer:,}".replace(",", " ")
    rendered = f"{number:,.2f}".replace(",", "_").replace(".", ",").replace("_", " ")
    return rendered.rstrip("0").rstrip(",")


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


def eligible_candidates(
    report: dict[str, Any],
    *,
    quantity: int,
) -> list[dict[str, Any]]:
    """Select positive after-tax candidates with enough depth at both best prices."""
    candidates = report.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("Scan report is missing the candidates array.")

    eligible: list[dict[str, Any]] = []
    for row in candidates:
        if not isinstance(row, dict) or row.get("opportunity_status") != "positive_after_tax":
            continue
        bid = _number(row.get("best_bid_price"))
        ask = _number(row.get("best_ask_price"))
        bid_quantity = _number(row.get("best_bid_quantity"))
        ask_quantity = _number(row.get("best_ask_quantity"))
        net_per_unit = _number(row.get("net_profit_per_unit"))
        if (
            bid is None or ask is None or bid_quantity is None or ask_quantity is None
            or net_per_unit is None or bid <= 0 or ask <= 0 or net_per_unit <= 0
            or bid_quantity < quantity or ask_quantity < quantity
        ):
            continue
        eligible.append(row)

    eligible.sort(
        key=lambda row: _number(row.get("net_profit_per_unit")) or 0.0,
        reverse=True,
    )
    return eligible


def build_discord_payload(
    report: dict[str, Any],
    *,
    max_items: int = DEFAULT_MAX_ITEMS,
    quantity: int = DEFAULT_RECOMMENDATION_QUANTITY,
) -> dict[str, Any]:
    """Build concise passive-buy recommendations for one fixed target quantity."""
    if isinstance(max_items, bool) or not isinstance(max_items, int) or not 1 <= max_items <= 10:
        raise ValueError("max_items must be an integer between 1 and 10.")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")

    eligible = eligible_candidates(report, quantity=quantity)
    selected = eligible[:max_items]
    captured_at = report.get("captured_at_utc")

    embed: dict[str, Any] = {
        "title": "Market Flipper | Rekomendacje zakupowe",
        "description": (
            f"Plan dla **{quantity:,} sztuk** na każdą pozycję. "
            "Zysk jest szacowany po podatku sprzedawcy i zakłada pasywne zlecenia BUY/SELL."
        ).replace(",", " "),
        "color": 0x2D8A62 if selected else 0x777777,
        "fields": [],
        "footer": {
            "text": "Zysk potencjalny, nie gwarancja realizacji ofert."
        },
    }

    for row in selected:
        item_id = row.get("item_id")
        name = str(row.get("name") or f"Item #{item_id}")
        bid = Decimal(str(row["best_bid_price"]))
        ask = Decimal(str(row["best_ask_price"]))
        net_per_unit = Decimal(str(row["net_profit_per_unit"]))
        buy_total = bid * quantity
        expected_profit = net_per_unit * quantity

        value = (
            f"🟢 **KUP:** {quantity:,} szt. po **{_fmt_gold(bid)}**\n"
            f"   Kapitał: **{_fmt_gold(buy_total)}**\n"
            f"🔵 **SPRZEDAJ:** {quantity:,} szt. po **{_fmt_gold(ask)}**\n"
            f"💰 **SZACOWANY ZYSK NETTO:** **+{_fmt_gold(expected_profit)}**"
        ).replace(",", " ")
        reason_prefix = {
            "new": "🆕 ",
            "return": "↩️ ",
            "changed": "📈 ",
        }.get(row.get("notification_reason"), "")
        embed["fields"].append({
            "name": f"{reason_prefix}{name[:175]} (#{item_id})",
            "value": value,
            "inline": False,
        })

    if not selected:
        embed["fields"].append({
            "name": "Brak rekomendacji dla tej ilości",
            "value": (
                f"Nie znaleziono przedmiotu z dodatnim wynikiem po podatku i widoczną "
                f"ilością co najmniej {quantity:,} szt. zarówno po stronie BUY, jak i SELL."
            ).replace(",", " "),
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
    quantity: int = DEFAULT_RECOMMENDATION_QUANTITY,
    timeout: int = DISCORD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """POST one notification only when explicitly invoked by the CLI."""
    url = validate_webhook_url(webhook_url)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise ValueError("timeout must be a positive integer.")
    payload = build_discord_payload(report, max_items=max_items, quantity=quantity)
    response = None
    try:
        response = session.post(url, json=payload, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status is None and response is not None:
            status = getattr(response, "status_code", None)
        suffix = f" (HTTP {status})" if status is not None else ""
        raise DiscordDeliveryError(
            f"Discord webhook delivery failed{suffix}; scan report remains available locally."
        ) from exc
    return {
        "status": "sent",
        "eligible_candidate_count": len(eligible_candidates(report, quantity=quantity)),
        "included_candidate_count": len(payload["embeds"][0]["fields"])
        if payload["embeds"][0]["fields"][0]["name"] != "Brak rekomendacji dla tej ilości"
        else 0,
    }
