"""Safe Discord embeds for multi-batch crafting depth reports."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import requests

from idleclans_market_flipper.crafting_arbitrage import CraftingArbitrageResult
from idleclans_market_flipper.crafting_fast_scan import ActionableOpportunity
from idleclans_market_flipper.discord import (
    DISCORD_TIMEOUT_SECONDS,
    validate_webhook_url,
)

BATCH_SIZES = (50, 100, 500)
MAX_FIELDS_PER_EMBED = 25
DEFAULT_FIELDS_PER_EMBED = 12
MAX_EMBEDS_PER_MESSAGE = 10
MAX_EMBED_CHARACTERS = 6000
MAX_EMBED_TITLE = 256
MAX_EMBED_DESCRIPTION = 4096
MAX_FIELD_NAME = 256
MAX_FIELD_VALUE = 1024
MAX_FOOTER_TEXT = 2048
USER_AGENT = "IdleClansMarketScanner-CraftingDepthDiscord/1.0"

_STATUS_ORDER = {"GREEN": 0, "YELLOW": 1, "RED": 2}
_STATUS_COLOURS = {"GREEN": 0x2ECC71, "YELLOW": 0xF1C40F, "RED": 0xE74C3C}


def _as_decimal(value: object) -> Decimal | None:
    """Convert display values without bool coercion or binary-float arithmetic."""
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, Decimal):
            number = value
        elif isinstance(value, float):
            if not math.isfinite(value):
                return None
            number = Decimal(repr(value))
        elif isinstance(value, (int, str)):
            number = Decimal(value)
        else:
            return None
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _format_number(value: object) -> str:
    """Format a finite number with Polish grouping and decimal separators."""
    number = _as_decimal(value)
    if number is None:
        return "n/d"
    if number == number.to_integral_value():
        rendered = f"{number:,.0f}"
    else:
        rendered = f"{number:,.2f}".rstrip("0").rstrip(".")
    return rendered.replace(",", "\u00a0").replace(".", ",")


def _format_gp(value: object) -> str:
    """Format a gold amount or return n/d when the value is unavailable."""
    rendered = _format_number(value)
    return "n/d" if rendered == "n/d" else f"{rendered} GP"


def _format_pct(value: object) -> str:
    """Format a percentage without treating missing values as zero."""
    rendered = _format_number(value)
    return "n/d" if rendered == "n/d" else f"{rendered}%"


def _format_qty(value: object) -> str:
    """Format a non-negative integer quantity without coercing floats or bools."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return "n/d"
    return f"{value:,}".replace(",", "\u00a0")


def _safe_int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _is_zero_buyable_yellow(result: CraftingArbitrageResult) -> bool:
    """Detect a raw YELLOW quote with no executable instant-craft quantity."""
    quantity = result.q_max_instant
    return (
        result.flag == "YELLOW"
        and isinstance(quantity, int)
        and not isinstance(quantity, bool)
        and quantity == 0
    )


def _status(result: CraftingArbitrageResult) -> str:
    status = result.flag
    if not isinstance(status, str) or status not in _STATUS_ORDER:
        return "RED"
    if _is_zero_buyable_yellow(result):
        return "RED"
    return status


def is_qualifying_crafting_result(result: CraftingArbitrageResult) -> bool:
    """Return whether one normalized result qualifies for a Discord notification."""
    status = _status(result)
    if status == "GREEN":
        profit = _as_decimal(result.net_profit)
        return profit is not None and profit > 0
    if status == "YELLOW":
        return _safe_int(result.q_max_instant) > 0
    return False


def _sort_decimal(value: object) -> Decimal:
    number = _as_decimal(value)
    return number if number is not None else Decimal("-Infinity")


def _discord_ranking_key(
    result: CraftingArbitrageResult,
) -> tuple[Any, ...]:
    """Sort executable GREEN, partial YELLOW, then constrained RED rows deterministically."""
    status = _status(result)
    name = " ".join(result.output_name.split()).casefold()
    recipe_id = result.recipe_id.casefold()
    if status == "GREEN":
        return (
            _STATUS_ORDER[status],
            -_sort_decimal(result.gp_per_hour),
            -_sort_decimal(result.net_profit),
            name,
            recipe_id,
        )
    if status == "YELLOW":
        return (
            _STATUS_ORDER[status],
            -_safe_int(result.q_max_instant),
            -_sort_decimal(result.net_profit_instant),
            name,
            recipe_id,
        )
    return (
        _STATUS_ORDER[status],
        -_safe_int(result.q_max_instant),
        -_safe_int(result.q_max_buy),
        -_safe_int(result.q_max_sell),
        name,
        recipe_id,
    )


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _bottleneck_text(result: CraftingArbitrageResult) -> str:
    item = " ".join((result.bottleneck_item or "n/d").split())
    side = result.bottleneck_side or "n/d"
    return f"{_truncate(item, 180)} ({side})"


def _sell_bid_limit_text(result: CraftingArbitrageResult) -> str | None:
    """Render the output BID bottleneck explicitly once the buy side covers a batch."""
    threshold = max(50, _safe_int(result.target_crafts))
    if (
        result.bottleneck_side != "sell"
        or _safe_int(result.q_max_buy) < threshold
    ):
        return None
    item = _truncate(" ".join((result.bottleneck_item or "n/d").split()), 180)
    return (
        f"sprzedaż BID limit: {_format_qty(result.q_max_sell)} "
        f"(wąskie gardło: {item})"
    )


def _render_result_field(
    result: CraftingArbitrageResult,
    rank: int,
    status: str,
) -> dict[str, Any]:
    name = " ".join((result.output_name or result.recipe_id).split())
    field_name = _truncate(f"{rank}. {name}", MAX_FIELD_NAME)
    path = result.best_path if result.best_path in {"direct", "expanded"} else "n/d"
    delta = "n/a" if result.delta_pct is None else _format_pct(result.delta_pct)
    sell_bid_limit = _sell_bid_limit_text(result)
    if sell_bid_limit is None:
        common_limit_lines = [
            (
                "Limity craftów: "
                f"BUY {_format_qty(result.q_max_buy)} · "
                f"SELL {_format_qty(result.q_max_sell)} · "
                f"instant {_format_qty(result.q_max_instant)}"
            ),
            f"Wąskie gardło: {_bottleneck_text(result)}",
        ]
        red_limit_lines = [
            f"Limit BUY: {_format_qty(result.q_max_buy)} craftów",
            f"Limit SELL: {_format_qty(result.q_max_sell)} craftów",
            f"Limit instant: {_format_qty(result.q_max_instant)} craftów",
            f"Wąskie gardło: {_bottleneck_text(result)}",
        ]
    else:
        common_limit_lines = [
            f"Limit BUY: {_format_qty(result.q_max_buy)} craftów",
            f"Limit instant: {_format_qty(result.q_max_instant)} craftów",
            sell_bid_limit,
        ]
        red_limit_lines = common_limit_lines

    if status == "GREEN":
        if result.gp_per_hour_status == "instant_craft":
            hourly = "n/a (instant craft)"
        else:
            hourly = _format_gp(result.gp_per_hour)
            if hourly != "n/d":
                hourly += "/h"
        lines = [
            f"Ścieżka: {path}",
            f"delta: {delta}",
            f"net_profit: {_format_gp(result.net_profit)}",
            f"GP/h: {hourly}",
            f"ROI: {_format_pct(result.roi_pct)}",
            *common_limit_lines,
        ]
    elif status == "YELLOW":
        lines = [
            f"Ścieżka: {path}",
            f"delta: {delta}",
            f"gross_instant: {_format_gp(result.gross_instant)}",
            f"net_profit_instant: {_format_gp(result.net_profit_instant)}",
            *common_limit_lines,
            "Stan YELLOW: zakup wejść pokryty, natychmiastowa sprzedaż niepełna.",
        ]
    else:
        reason = (
            "zero_buyable_qty"
            if _is_zero_buyable_yellow(result)
            else " ".join((result.reason or "brak pełnej wykonalności").split())
        )
        lines = [
            f"delta: {delta}",
            *red_limit_lines,
            f"Powód: {_truncate(reason, 240)}",
        ]

    field_value = _truncate("\n".join(lines), MAX_FIELD_VALUE)
    return {"name": field_name, "value": field_value, "inline": False}

def _embed_character_count(embed: Mapping[str, Any]) -> int:
    total = len(str(embed.get("title", ""))) + len(str(embed.get("description", "")))
    footer = embed.get("footer")
    if isinstance(footer, Mapping):
        total += len(str(footer.get("text", "")))
    author = embed.get("author")
    if isinstance(author, Mapping):
        total += len(str(author.get("name", "")))
    fields = embed.get("fields", [])
    if isinstance(fields, list):
        for field in fields:
            if isinstance(field, Mapping):
                total += len(str(field.get("name", ""))) + len(
                    str(field.get("value", ""))
                )
    return total


def _validate_embed(embed: Mapping[str, Any]) -> None:
    title = str(embed.get("title", ""))
    description = str(embed.get("description", ""))
    if len(title) > MAX_EMBED_TITLE:
        raise ValueError("Discord embed title exceeds 256 characters")
    if len(description) > MAX_EMBED_DESCRIPTION:
        raise ValueError("Discord embed description exceeds 4096 characters")
    fields = embed.get("fields", [])
    if not isinstance(fields, list) or len(fields) > MAX_FIELDS_PER_EMBED:
        raise ValueError("Discord embed must contain at most 25 fields")
    for field in fields:
        if not isinstance(field, Mapping):
            raise ValueError("Discord embed fields must be objects")
        if not str(field.get("name", "")) or not str(field.get("value", "")):
            raise ValueError("Discord embed field name and value cannot be empty")
        if len(str(field["name"])) > MAX_FIELD_NAME:
            raise ValueError("Discord embed field name exceeds 256 characters")
        if len(str(field["value"])) > MAX_FIELD_VALUE:
            raise ValueError("Discord embed field value exceeds 1024 characters")
    footer = embed.get("footer")
    if isinstance(footer, Mapping) and len(str(footer.get("text", ""))) > MAX_FOOTER_TEXT:
        raise ValueError("Discord embed footer exceeds 2048 characters")
    if _embed_character_count(embed) > MAX_EMBED_CHARACTERS:
        raise ValueError("Discord embed exceeds the 6000-character aggregate limit")


def _build_status_embed(
    *,
    batch_size: int,
    status: str,
    summary: str,
    page_index: int,
    page_count: int,
    fields: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build one Discord embed for a single batch and status page."""
    return {
        "title": (
            f"Crafting depth · batch {batch_size} · {status} "
            f"({page_index}/{page_count})"
        ),
        "description": summary,
        "color": _STATUS_COLOURS[status],
        "fields": fields,
        "footer": {
            "text": (
                f"Partia {batch_size} · {status} · "
                f"strona {page_index}/{page_count}"
            )
        },
    }


def _split_status_fields(
    group: Sequence[CraftingArbitrageResult],
    *,
    batch_size: int,
    status: str,
    summary: str,
    max_per_embed: int,
) -> list[list[dict[str, Any]]]:
    """Split a status group by both recipe-field count and embed characters."""
    chunks: list[list[dict[str, Any]]] = []
    current_fields: list[dict[str, Any]] = []
    for rank, result in enumerate(group, start=1):
        field = _render_result_field(result, rank, status)
        candidate_fields = [*current_fields, field]
        candidate_embed = _build_status_embed(
            batch_size=batch_size,
            status=status,
            summary=summary,
            page_index=len(chunks) + 1,
            page_count=len(group),
            fields=candidate_fields,
        )
        exceeds_fields = len(candidate_fields) > max_per_embed
        exceeds_characters = (
            _embed_character_count(candidate_embed) > MAX_EMBED_CHARACTERS
        )
        if current_fields and (exceeds_fields or exceeds_characters):
            chunks.append(current_fields)
            current_fields = [field]
        else:
            current_fields = candidate_fields

    if current_fields:
        chunks.append(current_fields)
    return chunks


def _build_status_embeds(
    group: Sequence[CraftingArbitrageResult],
    *,
    batch_size: int,
    status: str,
    summary: str,
    max_per_embed: int,
) -> list[dict[str, Any]]:
    """Render every page for one status and validate final page metadata."""
    if not group:
        return []
    chunks = _split_status_fields(
        group,
        batch_size=batch_size,
        status=status,
        summary=summary,
        max_per_embed=max_per_embed,
    )
    page_count = len(chunks)
    embeds = [
        _build_status_embed(
            batch_size=batch_size,
            status=status,
            summary=summary,
            page_index=page_index,
            page_count=page_count,
            fields=fields,
        )
        for page_index, fields in enumerate(chunks, start=1)
    ]
    for embed in embeds:
        _validate_embed(embed)
    return embeds


def _chunk_embeds(
    results: Sequence[CraftingArbitrageResult],
    *,
    batch_size: int,
    tax_rate: Decimal | float,
    max_per_embed: int = DEFAULT_FIELDS_PER_EMBED,
) -> list[dict[str, Any]]:
    """Render one batch into status-specific embeds with at most 12 recipe fields each."""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if (
        isinstance(max_per_embed, bool)
        or not isinstance(max_per_embed, int)
        or not 1 <= max_per_embed <= MAX_FIELDS_PER_EMBED
    ):
        raise ValueError("max_per_embed must be an integer in the range 1..25")
    rate = _as_decimal(tax_rate)
    if rate is None or not Decimal("0") <= rate <= Decimal("1"):
        raise ValueError("tax_rate must be a finite fraction in the range 0..1")

    ordered = sorted(results, key=_discord_ranking_key)
    counts = {
        status: sum(1 for result in ordered if _status(result) == status)
        for status in _STATUS_ORDER
    }
    summary = (
        f"Receptury: {len(ordered)} · GREEN: {counts['GREEN']} · "
        f"YELLOW: {counts['YELLOW']} · RED: {counts['RED']} · "
        f"podatek: {_format_pct(rate * Decimal('100'))}"
    )
    if not ordered:
        embed = {
            "title": f"Crafting depth · batch {batch_size} · brak danych",
            "description": "Brak wyników dla tej partii.",
            "color": 0x5865F2,
            "footer": {"text": f"Batch {batch_size} · narzędzie diagnostyczne"},
        }
        _validate_embed(embed)
        return [embed]

    groups = {
        status: [
            result for result in ordered if _status(result) == status
        ]
        for status in ("GREEN", "YELLOW", "RED")
    }
    return [
        embed
        for status in ("GREEN", "YELLOW", "RED")
        for embed in _build_status_embeds(
            groups[status],
            batch_size=batch_size,
            status=status,
            summary=summary,
            max_per_embed=max_per_embed,
        )
    ]


def _validate_discord_payload(payload: Mapping[str, Any]) -> None:
    embeds = payload.get("embeds")
    if not isinstance(embeds, list) or not 1 <= len(embeds) <= MAX_EMBEDS_PER_MESSAGE:
        raise ValueError("Discord message must contain between 1 and 10 embeds")
    total = 0
    for embed in embeds:
        if not isinstance(embed, Mapping):
            raise ValueError("Discord embeds must be objects")
        _validate_embed(embed)
        total += _embed_character_count(embed)
    if total > MAX_EMBED_CHARACTERS:
        raise ValueError("Discord message embeds exceed the 6000-character aggregate limit")


def build_crafting_depth_payloads(
    batch_results: Mapping[int, Sequence[CraftingArbitrageResult]],
    *,
    tax_rate: Decimal | float,
) -> list[dict[str, Any]]:
    """Build complete 50/100/500 reports and split them to Discord message limits."""
    if set(batch_results) != set(BATCH_SIZES):
        raise ValueError("batch_results must contain exactly the 50, 100 and 500 batches")

    embeds: list[dict[str, Any]] = []
    for batch_size in BATCH_SIZES:
        embeds.extend(
            _chunk_embeds(
                batch_results[batch_size],
                batch_size=batch_size,
                tax_rate=tax_rate,
            )
        )

    payloads: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_characters = 0
    for embed in embeds:
        embed_characters = _embed_character_count(embed)
        if embed_characters > MAX_EMBED_CHARACTERS:
            raise ValueError("a single Discord embed exceeds the 6000-character limit")
        if current and (
            len(current) >= MAX_EMBEDS_PER_MESSAGE
            or current_characters + embed_characters > MAX_EMBED_CHARACTERS
        ):
            payload = {
                "embeds": current,
                "allowed_mentions": {"parse": []},
            }
            _validate_discord_payload(payload)
            payloads.append(payload)
            current = []
            current_characters = 0
        current.append(embed)
        current_characters += embed_characters

    if current:
        payload = {
            "embeds": current,
            "allowed_mentions": {"parse": []},
        }
        _validate_discord_payload(payload)
        payloads.append(payload)
    return payloads


def send_crafting_depth_payloads(
    session: requests.Session,
    webhook_url: str,
    payloads: Sequence[Mapping[str, Any]],
) -> None:
    """Send prevalidated webhook payloads sequentially; stop on the first failure."""
    url = validate_webhook_url(webhook_url)
    validated: list[dict[str, Any]] = []
    for payload in payloads:
        _validate_discord_payload(payload)
        validated.append(dict(payload))
    for payload in validated:
        response = session.post(
            url,
            json=payload,
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json",
            },
            timeout=DISCORD_TIMEOUT_SECONDS,
        )
        response.raise_for_status()


def _actionable_recipe_field(
    opportunity: ActionableOpportunity,
    rank: int,
) -> dict[str, Any]:
    """Render one concise, practical crafting card without internal diagnostics."""
    recipe_name = " ".join(opportunity.recipe.output_name.split())
    route = "przerób od zera" if opportunity.path == "expanded" else "z półproduktów"
    field_name = _truncate(
        f"🟢 {rank}. {recipe_name} ({route})",
        MAX_FIELD_NAME,
    )
    buy_steps = ", ".join(
        f"{_format_qty(quantity)}× {name}"
        for name, quantity in opportunity.requirements.items()
    ) or "brak składników"
    intermediate_steps = [
        f"wytwórz {_format_qty(count)}× {name}"
        for name, count in opportunity.intermediate_steps
    ]
    intermediate_steps.append(
        f"wytwórz {_format_qty(opportunity.crafts)} razy "
        f"({_format_qty(opportunity.q_opt)}× {recipe_name})"
    )
    steps = " → ".join(
        [f"Kup {buy_steps}", *intermediate_steps, "sprzedaj na BID"]
    )
    hourly = (
        "n/d (instant craft)"
        if opportunity.quote.gp_per_hour is None
        else f"{_format_gp(opportunity.quote.gp_per_hour)}/h"
    )
    lines = [
        f"Zrób teraz: {_format_qty(opportunity.q_opt)} szt. (zejdzie od ręki na BID)",
        (
            f"Wyłóż: {_format_gp(opportunity.invested_gp)} → "
            f"Zarobisz na czysto: +{_format_gp(opportunity.net_profit)} "
            f"(+{_format_pct(opportunity.quote.roi_pct)}) • {hourly}"
        ),
        f"Krok po kroku: {_truncate(steps, 900)}",
    ]
    return {
        "name": field_name,
        "value": _truncate("\n".join(lines), MAX_FIELD_VALUE),
        "inline": False,
    }


def build_actionable_profit_payloads(
    opportunities: Sequence[ActionableOpportunity],
    *,
    tax_rate: Decimal | float,
    scan_seconds: float,
    top_n: int = 5,
    run_at: str | None = None,
) -> list[dict[str, Any]]:
    """Build one mobile-friendly TOP-N embed containing only positive GREEN quotes."""
    if isinstance(top_n, bool) or not isinstance(top_n, int) or not 1 <= top_n <= 5:
        raise ValueError("top_n must be an integer between 1 and 5")
    rate = _as_decimal(tax_rate)
    if rate is None or not Decimal("0") <= rate <= Decimal("1"):
        raise ValueError("tax_rate must be a finite fraction in the range 0..1")
    if not math.isfinite(scan_seconds) or scan_seconds < 0:
        raise ValueError("scan_seconds must be a finite non-negative number")
    selected = [
        opportunity
        for opportunity in opportunities
        if opportunity.quote.flag == "GREEN" and opportunity.net_profit > 0
    ][:top_n]
    if not selected:
        return []
    fields = [
        _actionable_recipe_field(opportunity, rank)
        for rank, opportunity in enumerate(selected, start=1)
    ]
    run_timestamp = (
        run_at.strip()
        if isinstance(run_at, str) and run_at.strip()
        else datetime.now(UTC).isoformat(timespec="seconds")
    )
    embed = {
        "title": f"📊 Idle Clans — Najlepsze okazje craftingowe (TOP {len(selected)})",
        "description": (
            f"Czas przebiegu: {run_timestamp} · "
            f"Podatek: {_format_pct(rate * Decimal('100'))} · "
            f"Czas skanu: {scan_seconds:.1f} s · "
            f"Model: zakup ASK i natychmiastowa sprzedaż BID"
        ),
        "color": _STATUS_COLOURS["GREEN"],
        "fields": fields,
    }
    _validate_embed(embed)
    payload = {"embeds": [embed], "allowed_mentions": {"parse": []}}
    _validate_discord_payload(payload)
    return [payload]
