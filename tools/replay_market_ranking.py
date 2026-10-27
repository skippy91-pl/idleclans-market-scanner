#!/usr/bin/env python3
"""Deterministic offline baseline replay for a frozen market snapshot.

This tool deliberately performs no API requests and calls no production side
effects. The committed fixture is synthetic and is only a technical smoke test,
not a historical profitability backtest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import market_scanner as scanner  # noqa: E402

DEFAULT_FIXTURE = PROJECT_DIR / "tests" / "fixtures" / "replay" / "synthetic_market_snapshot.json"

def build_limitations(source_type: str, has_market_depth: bool) -> list[str]:
    """Describe the actual fixture provenance and available order-book evidence."""
    if source_type == "synthetic":
        provenance = (
            "The input data is synthetic and is only a deterministic technical fixture; "
            "it is not a captured API market snapshot."
        )
    elif source_type in {"captured_api", "api_capture", "live_api"}:
        provenance = (
            "The input is a captured API snapshot at one reference time, not a historical "
            "sequence of market states."
        )
    else:
        provenance = (
            f"The input declares source_type={source_type!r}; its provenance has not been "
            "classified by this tool and should be verified before interpreting results."
        )

    limitations = [
        provenance,
        "A price replay cannot prove an offer was fillable or that the assumed resale price was executable.",
        "The current scanner calculation does not enforce the strategy's 12-hour exit-time target; this is not an implemented filter.",
        "The replay itself does not call API, SQLite, Discord, or Uptime Kuma.",
    ]
    if has_market_depth:
        limitations.append(
            "Market-depth rows are observations captured separately per item; the book can change between requests and does not guarantee execution."
        )
        limitations.append(
            "The current baseline ranking does not use market_depth fields; they are recorded for subsequent depth-aware analysis."
        )
    else:
        limitations.append(
            "This snapshot contains no successful market-depth observations, so executable bid prices and available order quantities cannot be evaluated."
        )
    return limitations


def _rejection_reason(item: dict[str, Any], policy: dict[str, Any], tax_pct: Any) -> str | None:
    """Explain which current calculate_opportunity filter rejected a row."""
    buy = item.get("lowestSellPrice")
    avg_24h = item.get("dailyAveragePrice")
    if not scanner.is_positive_number(buy):
        return "missing_or_invalid_lowest_sell_price"
    if not scanner.is_positive_number(avg_24h):
        return "missing_or_invalid_daily_average_price"
    volume = item.get("tradeVolume", 0)
    if not scanner.is_nonnegative_number(volume):
        return "invalid_daily_volume"
    if float(volume) < float(policy["min_daily_volume"]):
        return "volume_below_minimum"
    if float(buy) < float(policy["min_buy_price"]):
        return "buy_price_below_minimum"
    if not scanner.is_nonnegative_number(tax_pct) or float(tax_pct) > 100:
        return "invalid_tax_percentage"
    avg_7d = item.get("averagePrice7d")
    if not scanner.is_positive_number(avg_7d):
        return "missing_or_invalid_7d_average"
    if float(avg_24h) > float(avg_7d) * float(policy["anti_pump_multiplier"]):
        return "anti_pump_filter"
    net_revenue = float(avg_24h) * (1.0 - float(tax_pct) / 100.0)
    margin_pct = ((net_revenue - float(buy)) / float(buy)) * 100.0
    if margin_pct < float(policy["min_profit_margin_pct"]):
        return "margin_below_minimum"
    return None


def replay_snapshot(payload: dict[str, Any], fixture_sha256: str) -> dict[str, Any]:
    """Run the current production opportunity calculation on frozen fixture rows."""
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Fixture must contain a metadata object.")
    source_type = metadata.get("source_type")
    if not isinstance(source_type, str) or not source_type.strip():
        raise ValueError("Fixture metadata.source_type must identify data provenance.")
    observed_at = metadata.get("reference_time_utc")
    if not isinstance(observed_at, str) or not observed_at.strip():
        raise ValueError("Fixture metadata.reference_time_utc is required.")

    tax_pct = payload.get("tax_pct")
    if not scanner.is_nonnegative_number(tax_pct) or float(tax_pct) > 100:
        raise ValueError("Fixture tax_pct must be a finite number between 0 and 100.")
    policy = payload.get("policy")
    rows = payload.get("items")
    if not isinstance(policy, dict) or not isinstance(rows, list):
        raise ValueError("Fixture must contain policy object and items array.")
    required_policy = (
        "min_profit_margin_pct", "min_buy_price", "min_daily_volume",
        "anti_pump_multiplier", "mega_flip_margin_pct", "top_n",
    )
    if not all(key in policy for key in required_policy):
        raise ValueError("Fixture policy is missing required keys.")
    if isinstance(policy["top_n"], bool) or not isinstance(policy["top_n"], int) or policy["top_n"] < 1:
        raise ValueError("policy.top_n must be a positive integer.")

    seen_ids: set[int] = set()
    market_data: list[dict[str, Any]] = []
    catalog: dict[int, dict[str, str]] = {}
    volumes: dict[int, Any] = {}
    averages_7d: dict[int, Any] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Every fixture item must be an object.")
        item_id = row.get("itemId")
        if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 0:
            raise ValueError("Every fixture item must have a non-negative integer itemId.")
        if item_id in seen_ids:
            raise ValueError(f"Duplicate itemId in fixture: {item_id}")
        seen_ids.add(item_id)
        market_data.append({
            "itemId": item_id,
            "lowestSellPrice": row.get("lowestSellPrice"),
            "dailyAveragePrice": row.get("dailyAveragePrice"),
        })
        catalog[item_id] = {"name": str(row.get("name") or f"Item #{item_id}")}
        volumes[item_id] = row.get("tradeVolume", 0)
        if "averagePrice7d" in row:
            averages_7d[item_id] = row["averagePrice7d"]

    old_values = {
        "MIN_PROFIT_MARGIN_PCT": scanner.MIN_PROFIT_MARGIN_PCT,
        "MIN_BUY_PRICE": scanner.MIN_BUY_PRICE,
        "MIN_DAILY_VOLUME": scanner.MIN_DAILY_VOLUME,
        "ANTI_PUMP_MULTIPLIER": scanner.ANTI_PUMP_MULTIPLIER,
        "MEGA_FLIP_MARGIN_PCT": scanner.MEGA_FLIP_MARGIN_PCT,
    }
    try:
        scanner.MIN_PROFIT_MARGIN_PCT = float(policy["min_profit_margin_pct"])
        scanner.MIN_BUY_PRICE = int(policy["min_buy_price"])
        scanner.MIN_DAILY_VOLUME = int(policy["min_daily_volume"])
        scanner.ANTI_PUMP_MULTIPLIER = float(policy["anti_pump_multiplier"])
        scanner.MEGA_FLIP_MARGIN_PCT = float(policy["mega_flip_margin_pct"])
        ranked: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        original_by_id = {row["itemId"]: row for row in rows}

        for price_row in market_data:
            item_id = price_row["itemId"]
            opportunity = scanner.calculate_opportunity(
                price_row, item_id=item_id, catalog=catalog, volumes=volumes,
                averages_7d=averages_7d, tax_pct=float(tax_pct),
            )
            if opportunity is None:
                rejected.append({
                    "item_id": item_id,
                    "reason": _rejection_reason(original_by_id[item_id], policy, tax_pct)
                    or "rejected_by_current_calculator",
                })
            else:
                ranked.append(opportunity)

        # Exactly the current production sort key.
        ranked.sort(
            key=lambda item: (
                item.get("profit_raw", item["profit"]),
                item["volume_24h"],
            ),
            reverse=True,
        )
    finally:
        for key, value in old_values.items():
            setattr(scanner, key, value)

    def present(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "item_id": item["item_id"],
            "name": item["name"],
            "buy_price": item["buy_price"],
            "avg_24h": item["avg_24h"],
            "avg_7d": item["avg_7d"],
            "profit_net_per_item": round(float(item["profit_raw"]), 8),
            "margin_pct": item["margin_pct"],
            "volume_24h": item["volume_24h"],
            "is_mega_flip": item["is_mega_flip"],
        }

    reason_counts = Counter(entry["reason"] for entry in rejected)
    return {
        "report_type": "offline-market-ranking-replay",
        "fixture": {
            "name": metadata.get("name", "unnamed"),
            "source_type": source_type,
            "reference_time_utc": observed_at,
            "sha256": fixture_sha256,
            "item_count": len(rows),
        },
        "policy": {key: policy[key] for key in required_policy},
        "baseline": {
            "algorithm": "market_scanner.calculate_opportunity; sort by profit_raw DESC, volume_24h DESC",
            "eligible_count": len(ranked),
            "rejected_count": len(rejected),
            "rejection_reason_counts": dict(sorted(reason_counts.items())),
            "rejected_items": rejected,
            "ranked_items": [present(item) for item in ranked],
            "alert_top_n": [present(item) for item in ranked[:policy["top_n"]]],
        },
        "comparison": {
            "status": "blocked_no_candidate",
            "reason": (
                "No separate candidate ranking algorithm has been defined. This run validates "
                "deterministic baseline execution only; it is not an old-versus-new comparison."
            ),
        },
        "limitations": build_limitations(
            source_type,
            any(
                isinstance(row.get("market_depth"), dict)
                and row["market_depth"].get("status") == "ok"
                for row in rows
            ),
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_FIXTURE, help="Frozen JSON fixture")
    parser.add_argument("--output", type=Path, default=None, help="Optional path for the JSON report")
    args = parser.parse_args()
    try:
        raw = args.input.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Fixture root must be a JSON object.")
        report = replay_snapshot(payload, hashlib.sha256(raw).hexdigest())
        rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"Replay error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
