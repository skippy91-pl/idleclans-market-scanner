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
        raise DiscordDeliveryError(
            f"{DISCORD_WEBHOOK_ENV} does not look like a complete Discord webhook URL."
        )
    return url


def _scenario_feasibility(
    row: dict[str, Any],
    quantity: int,
) -> dict[str, Any] | None:
    scenarios = row.get("quantity_scenarios")
    scenario = scenarios.get(str(quantity)) if isinstance(scenarios, dict) else None
    if not isinstance(scenario, dict):
        return None
    feasibility = scenario.get("execution_feasibility")
    return feasibility if isinstance(feasibility, dict) else None


def _scenario_priority_passive(
    row: dict[str, Any],
    quantity: int,
) -> dict[str, Any] | None:
    scenarios = row.get("quantity_scenarios")
    scenario = scenarios.get(str(quantity)) if isinstance(scenarios, dict) else None
    if not isinstance(scenario, dict):
        return None
    priority = scenario.get("priority_passive")
    return priority if isinstance(priority, dict) else None


def eligible_candidates(
    report: dict[str, Any],
    *,
    quantity: int,
) -> list[dict[str, Any]]:
    """Select positive passive references with sufficient visible depth when available.

    Legacy snapshots without execution_feasibility retain the former Top 1 quantity
    contract. New snapshots require both visible sides to cover the requested size.
    """
    candidates = report.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("Scan report is missing the candidates array.")

    eligible: list[dict[str, Any]] = []
    for row in candidates:
        if (
            not isinstance(row, dict)
            or row.get("opportunity_status") != "positive_after_tax"
        ):
            continue
        bid = _number(row.get("best_bid_price"))
        ask = _number(row.get("best_ask_price"))
        bid_quantity = _number(row.get("best_bid_quantity"))
        ask_quantity = _number(row.get("best_ask_quantity"))
        net_per_unit = _number(row.get("net_profit_per_unit"))
        if (
            bid is None
            or ask is None
            or net_per_unit is None
            or bid <= 0
            or ask <= 0
            or net_per_unit <= 0
        ):
            continue

        feasibility = _scenario_feasibility(row, quantity)
        if feasibility is not None:
            if (
                feasibility.get("liquidity_status") != "sufficient_visible_liquidity"
                or feasibility.get("visible_depth_covers_requested_quantity")
                is not True
            ):
                continue
        elif (
            bid_quantity is None
            or ask_quantity is None
            or bid_quantity < quantity
            or ask_quantity < quantity
        ):
            continue

        eligible.append(row)

    eligible.sort(
        key=lambda row: _number(row.get("net_profit_per_unit")) or 0.0,
        reverse=True,
    )
    return eligible


def _liquidity_limited_candidates(
    report: dict[str, Any],
    *,
    quantity: int,
) -> list[dict[str, Any]]:
    candidates = report.get("candidates")
    if not isinstance(candidates, list):
        return []
    limited = []
    for row in candidates:
        if not isinstance(row, dict):
            continue
        feasibility = _scenario_feasibility(row, quantity)
        if feasibility is None:
            continue
        status = feasibility.get("liquidity_status")
        if status == "incomplete_book" or (
            row.get("opportunity_status") == "positive_after_tax"
            and (
                status != "sufficient_visible_liquidity"
                or feasibility.get("visible_depth_covers_requested_quantity")
                is not True
            )
        ):
            limited.append(row)
    return limited


def _render_fill_estimate(fill: Any, quantity: int) -> str:
    if not isinstance(fill, dict):
        return f"n/d / {quantity}"
    visible = _number(fill.get("visible_fill_quantity"))
    average_price = _number(fill.get("average_execution_price"))
    rendered = f"{_fmt_gold(visible)} / {quantity}"
    if average_price is not None:
        rendered += f" @ VWAP {_fmt_gold(average_price)}"
    return rendered


def _liquidity_warning(
    candidates: list[dict[str, Any]],
    *,
    quantity: int,
    max_items: int,
) -> dict[str, Any] | None:
    if not candidates:
        return None
    lines = []
    for row in candidates[:max_items]:
        item_id = row.get("item_id")
        name = str(row.get("name") or f"Item #{item_id}")
        feasibility = _scenario_feasibility(row, quantity) or {}
        status = feasibility.get("liquidity_status")
        label = {
            "liquidity_limited": "niewystarczająca głębokość",
            "incomplete_book": "niekompletna księga",
        }.get(str(status) if status is not None else "", "brak wiarygodnej oceny")
        entry = _render_fill_estimate(feasibility.get("entry_fill_estimate"), quantity)
        exit_fill = _render_fill_estimate(
            feasibility.get("exit_fill_estimate"), quantity
        )
        lines.append(
            f"**{name[:80]} (#{item_id})**: {label}; "
            f"wejście {entry}; wyjście {exit_fill}."
        )
    return {
        "name": "Ograniczenie realizacji — nie są to rekomendacje",
        "value": "\n".join(lines)[:1024],
        "inline": False,
    }


def _validate_discord_payload_options(
    max_items: int, quantity: int, undercut_ticks: int
) -> None:
    if (
        isinstance(max_items, bool)
        or not isinstance(max_items, int)
        or not 1 <= max_items <= 10
    ):
        raise ValueError("max_items must be an integer between 1 and 10.")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    if (
        isinstance(undercut_ticks, bool)
        or not isinstance(undercut_ticks, int)
        or undercut_ticks < 0
    ):
        raise ValueError("undercut_ticks must be a non-negative integer.")


def _priority_passive_note(
    row: dict[str, Any], quantity: int, undercut_ticks: int
) -> str | None:
    if undercut_ticks <= 0:
        return None
    priority = _scenario_priority_passive(row, quantity)
    if priority is None or priority.get("undercut_ticks") != undercut_ticks:
        return None
    if priority.get("viable") is True:
        priority_profit = _number(priority.get("net_profit"))
        if priority_profit is not None and priority_profit > 0:
            return (
                f"Priorytet ±{undercut_ticks}: "
                f"KUP po **{_fmt_gold(priority.get('priority_buy_price'))}** "
                f"(kapitał **{_fmt_gold(priority.get('required_capital'))}**) "
                f"→ SPRZEDAJ po **{_fmt_gold(priority.get('priority_sell_price'))}** "
                f"| Zysk netto: **+{_fmt_gold(priority_profit)}**"
            )
        return f"Priorytet ±{undercut_ticks}: brak zysku po podatku"
    reason = priority.get("reason")
    notes = {
        "spread_too_narrow": f"Priorytet ±{undercut_ticks}: brak miejsca w spreadzie",
        "incomplete_book": f"Priorytet ±{undercut_ticks}: brak pełnej księgi",
    }
    return notes.get(reason) if isinstance(reason, str) else None


def _candidate_discord_field(
    row: dict[str, Any], quantity: int, undercut_ticks: int
) -> dict[str, Any]:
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
    priority_note = _priority_passive_note(row, quantity, undercut_ticks)
    if priority_note is not None:
        value += f"\n{priority_note}"
    feasibility = _scenario_feasibility(row, quantity)
    if feasibility is not None:
        value += (
            "\n\n**Widoczny sweep (nie pasywny fill):** "
            f"wejście {_render_fill_estimate(feasibility.get('entry_fill_estimate'), quantity)}; "
            f"wyjście {_render_fill_estimate(feasibility.get('exit_fill_estimate'), quantity)}."
        )
    reason_prefix = {
        "new": "🆕 ",
        "return": "↩️ ",
        "changed": "📈 ",
    }.get(str(row.get("notification_reason") or ""), "")
    return {
        "name": f"{reason_prefix}{name[:175]} (#{item_id})",
        "value": value,
        "inline": False,
    }


def _discord_footer(report: dict[str, Any], quantity: int) -> str:
    rows = report.get("candidates", [])
    has_execution_assessment = isinstance(rows, list) and any(
        isinstance(row, dict) and _scenario_feasibility(row, quantity) is not None
        for row in rows
    )
    if has_execution_assessment:
        return (
            "Widoczna głębokość to pojedyncza migawka, nie gwarancja realizacji ofert. "
            "Sweep nie jest zrealizowaną transakcją; FIFO i ETA pozostają nieznane."
        )
    return "Zysk potencjalny, nie gwarancja realizacji ofert."


def _capture_timestamp(captured_at: Any) -> str | None:
    if not isinstance(captured_at, str):
        return None
    try:
        parsed_time = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed_time.isoformat() if parsed_time.tzinfo is not None else None


def build_discord_payload(
    report: dict[str, Any],
    *,
    max_items: int = DEFAULT_MAX_ITEMS,
    quantity: int = DEFAULT_RECOMMENDATION_QUANTITY,
    undercut_ticks: int = 1,
) -> dict[str, Any]:
    """Build passive-buy recommendations and explicitly label liquidity constraints."""
    _validate_discord_payload_options(max_items, quantity, undercut_ticks)
    eligible = eligible_candidates(report, quantity=quantity)
    selected = eligible[:max_items]
    limited = _liquidity_limited_candidates(report, quantity=quantity)
    embed: dict[str, Any] = {
        "title": "Market Flipper | Rekomendacje zakupowe",
        "description": (
            f"Plan pasywny dla **{quantity:,} sztuk** na każdą pozycję. "
            "Zysk Top 1 jest potencjalny i zakłada realizację pasywnych BUY/SELL."
        ).replace(",", " "),
        "color": 0x2D8A62 if selected else 0x777777,
        "fields": [],
        "footer": {"text": _discord_footer(report, quantity)},
    }
    for row in selected:
        embed["fields"].append(
            _candidate_discord_field(row, quantity, undercut_ticks)
        )
    if not selected:
        embed["fields"].append(
            {
                "name": "Brak rekomendacji dla tej ilości",
                "value": (
                    f"Nie znaleziono przedmiotu z dodatnim wynikiem po podatku i "
                    f"wystarczającą widoczną głębokością dla {quantity:,} sztuk."
                ).replace(",", " "),
                "inline": False,
            }
        )
    warning = _liquidity_warning(limited, quantity=quantity, max_items=max_items)
    if warning is not None:
        embed["fields"].append(warning)
    timestamp = _capture_timestamp(report.get("captured_at_utc"))
    if timestamp is not None:
        embed["timestamp"] = timestamp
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
    undercut_ticks: int = 1,
    timeout: int = DISCORD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """POST one notification only when explicitly invoked by the CLI."""
    url = validate_webhook_url(webhook_url)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise ValueError("timeout must be a positive integer.")
    payload = build_discord_payload(
        report,
        max_items=max_items,
        quantity=quantity,
        undercut_ticks=undercut_ticks,
    )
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
        "included_candidate_count": len(
            eligible_candidates(report, quantity=quantity)[:max_items]
        ),
    }
