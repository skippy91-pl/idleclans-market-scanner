#!/usr/bin/env python3
"""Read-only probe for the live Idle Clans market API response shapes.

Run from the repository root:
    python tools/probe_market_api_contract.py
    python tools/probe_market_api_contract.py --item-id 42

This script performs GET requests only. It does not write files, touch SQLite,
load project state, or send notifications. It prints a compact shape summary,
not the full API payload.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import requests

DEFAULT_BASE_URL = "https://query.idleclans.com"
DEFAULT_TIMEOUT_SECONDS = 12


def _scalar_summary(value: Any) -> dict[str, Any]:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "boolean", "sample": value}
    if isinstance(value, (int, float)):
        return {"type": type(value).__name__, "sample": value}
    if isinstance(value, str):
        return {"type": "string", "sample": value[:120]}
    if isinstance(value, dict):
        return {"type": "object", "count": len(value), "keys": list(value)[:40]}
    if isinstance(value, list):
        result: dict[str, Any] = {"type": "array", "count": len(value)}
        if value and isinstance(value[0], dict):
            result["first_item_keys"] = list(value[0])[:40]
        elif value:
            result["first_values"] = value[:5]
        return result
    return {"type": type(value).__name__}


def summarize_payload(value: Any) -> dict[str, Any]:
    """Return a compact, bounded summary useful for comparing response schemas."""
    if isinstance(value, list):
        result: dict[str, Any] = {"type": "array", "count": len(value)}
        if value:
            first = value[0]
            if isinstance(first, dict):
                result["first_item"] = {
                    "type": "object",
                    "keys": list(first)[:40],
                    "fields": {
                        key: _scalar_summary(val)
                        for key, val in list(first.items())[:40]
                    },
                }
            else:
                result["first_values"] = value[:5]
        return result

    if isinstance(value, dict):
        result = {"type": "object", "count": len(value), "keys": list(value)[:40]}
        if value:
            first_key = next(iter(value))
            first_value = value[first_key]
            result["first_entry"] = {
                "key": str(first_key),
                **_scalar_summary(first_value),
            }
            if isinstance(first_value, dict):
                result["first_entry"]["fields"] = {
                    key: _scalar_summary(val)
                    for key, val in list(first_value.items())[:40]
                }
            elif (
                isinstance(first_value, list)
                and first_value
                and isinstance(first_value[0], dict)
            ):
                result["first_entry"]["first_item"] = {
                    "keys": list(first_value[0])[:40],
                    "fields": {
                        key: _scalar_summary(val)
                        for key, val in list(first_value[0].items())[:40]
                    },
                }
        return result

    return _scalar_summary(value)


def infer_item_id(payload: Any) -> int | None:
    """Pick an item ID from a latest-price payload without assuming a fixed ID."""
    if isinstance(payload, list):
        candidates = payload
    elif isinstance(payload, dict):
        if "itemId" in payload:
            candidates = [payload]
        else:
            candidates = []
            for key, value in payload.items():
                if isinstance(value, dict):
                    candidates.append({"itemId": value.get("itemId", key)})
    else:
        candidates = []

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        raw_id = candidate.get("itemId")
        if raw_id is None:
            continue
        try:
            item_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if item_id > 0:
            return item_id
    return None


def probe_endpoint(
    session: requests.Session,
    name: str,
    base_url: str,
    path: str,
    timeout: int,
) -> tuple[dict[str, Any], Any | None]:
    url = f"{base_url.rstrip('/')}{path}"
    record: dict[str, Any] = {"endpoint": name, "method": "GET", "url": url}
    try:
        response = session.get(url, timeout=timeout)
    except requests.RequestException as exc:
        record.update(
            {"result": "request_error", "error": f"{type(exc).__name__}: {exc}"}
        )
        return record, None

    record["http_status"] = response.status_code
    record["content_type"] = response.headers.get("Content-Type", "")
    try:
        payload = response.json()
    except ValueError:
        record.update(
            {
                "result": "not_json",
                "body_excerpt": response.text[:240],
            }
        )
        return record, None

    record["payload_shape"] = summarize_payload(payload)
    if not response.ok:
        record["result"] = "http_error"
        record["body_excerpt"] = response.text[:240]
        return record, payload
    record["result"] = "ok"
    return record, payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="API base URL")
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Per-request timeout in seconds",
    )
    parser.add_argument(
        "--item-id",
        type=int,
        default=None,
        help="Optional item ID for comprehensive depth endpoint",
    )
    args = parser.parse_args()

    if args.timeout < 1:
        parser.error("--timeout must be a positive integer")
    if args.item_id is not None and args.item_id < 1:
        parser.error("--item-id must be a positive integer")

    endpoints = [
        ("market_settings", "/api/Configuration/market-settings"),
        ("items_metadata", "/api/Items/metadata"),
        (
            "prices_latest",
            "/api/PlayerMarket/items/prices/latest?includeAveragePrice=true",
        ),
        ("prices_summary_1d", "/api/PlayerMarket/items/prices/summary?period=1d"),
        ("prices_history_7d", "/api/PlayerMarket/items/prices/history?period=7d"),
    ]
    results: list[dict[str, Any]] = []
    failed = False
    latest_payload: Any | None = None

    with requests.Session() as session:
        session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "IdleClans-Market-Scanner-ReadOnly-Contract-Probe/1.0",
            }
        )
        for name, path in endpoints:
            record, payload = probe_endpoint(
                session, name, args.base_url, path, args.timeout
            )
            results.append(record)
            if record["result"] != "ok":
                failed = True
            if name == "prices_latest":
                latest_payload = payload

        item_id = args.item_id or infer_item_id(latest_payload)
        if item_id is None:
            results.append(
                {
                    "endpoint": "prices_comprehensive",
                    "result": "skipped",
                    "reason": "No itemId found in latest-price response; pass --item-id to probe this endpoint explicitly.",
                }
            )
            failed = True
        else:
            record, _ = probe_endpoint(
                session,
                "prices_comprehensive",
                args.base_url,
                f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
                args.timeout,
            )
            record["item_id"] = item_id
            results.append(record)
            if record["result"] != "ok":
                failed = True

    report = {
        "probe": "Idle Clans market API read-only contract probe",
        "base_url": args.base_url.rstrip("/"),
        "requests_are_get_only": True,
        "writes_files": False,
        "uses_database": False,
        "sends_notifications": False,
        "results": results,
        "next_step": (
            "Compare keys and sample types against docs/MARKET_API_CONTRACT.md. "
            "Share this JSON report if you want the contract updated against the real response."
        ),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
