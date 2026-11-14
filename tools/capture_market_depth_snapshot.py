#!/usr/bin/env python3
"""Capture a fresh read-only market snapshot plus order-book depth for ranked candidates.

Run from the repository root:
    python tools/capture_market_depth_snapshot.py
    python tools/capture_market_depth_snapshot.py --max-depth-requests 20

Only GET requests are made. This tool does not open or write SQLite, load scanner
state, send notifications, or place market orders. It writes a timestamped folder
and ZIP containing the normalized snapshot, raw endpoint responses, and a manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import market_scanner as scanner  # noqa: E402

DEFAULT_BASE_URL = "https://query.idleclans.com"
DEFAULT_TIMEOUT_SECONDS = 15
DEPTH_PAUSE_SECONDS = 0.15
MAX_REQUEST_ATTEMPTS = 3
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 30.0


def retry_delay_seconds(attempt: int, response: Any | None = None) -> float:
    """Bounded exponential backoff, preferring a numeric Retry-After header."""
    if response is not None:
        raw = getattr(response, "headers", {}).get("Retry-After")
        if raw is not None:
            try:
                delay = float(raw)
                if math.isfinite(delay) and delay >= 0:
                    return min(delay, MAX_RETRY_AFTER_SECONDS)
            except (TypeError, ValueError, OverflowError):
                pass
    return min(0.5 * (2 ** max(0, attempt - 1)), 4.0)


def get_with_retry(
    session: requests.Session,
    *,
    url: str,
    timeout: int,
    manifest: dict[str, Any],
    request_key: str,
    max_attempts: int = MAX_REQUEST_ATTEMPTS,
) -> tuple[Any, str, str]:
    """GET with bounded retries for throttling, transient server errors and network faults."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    attempt_records = manifest.setdefault("request_attempts", {}).setdefault(
        request_key, []
    )
    last_exception: requests.RequestException | None = None
    for attempt in range(1, max_attempts + 1):
        started = now_utc()
        try:
            response = session.get(url, timeout=timeout)
        except requests.RequestException as exc:
            received = now_utc()
            attempt_records.append(
                {
                    "attempt": attempt,
                    "request_started_utc": started,
                    "response_received_utc": received,
                    "http_status": None,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            last_exception = exc
            if attempt >= max_attempts:
                raise
            time.sleep(retry_delay_seconds(attempt))
            continue

        received = now_utc()
        retryable = response.status_code in RETRYABLE_HTTP_STATUSES
        attempt_records.append(
            {
                "attempt": attempt,
                "request_started_utc": started,
                "response_received_utc": received,
                "http_status": response.status_code,
                "retry_scheduled": retryable and attempt < max_attempts,
                "retry_after_seconds": (
                    retry_delay_seconds(attempt, response)
                    if retryable and attempt < max_attempts
                    else None
                ),
            }
        )
        if retryable and attempt < max_attempts:
            time.sleep(retry_delay_seconds(attempt, response))
            continue
        return response, started, received

    if last_exception is not None:
        raise last_exception
    raise RuntimeError(f"GET failed without a response: {url}")


def now_utc() -> str:
    return datetime.now(UTC).isoformat()


def _valid_id(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        item_id = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return item_id if item_id >= 0 else None


def _record_raw_response(
    output_dir: Path,
    relative_name: str,
    response_bytes: bytes,
    manifest: dict[str, Any],
    *,
    request_started_utc: str,
    response_received_utc: str,
    http_status: int,
) -> None:
    path = output_dir / relative_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response_bytes)
    manifest["files"][relative_name] = {
        "request_started_utc": request_started_utc,
        "response_received_utc": response_received_utc,
        "http_status": http_status,
        "bytes": len(response_bytes),
        "sha256": hashlib.sha256(response_bytes).hexdigest(),
    }


def write_capture_archive(
    output_dir: Path,
    manifest: dict[str, Any],
    *,
    error: str | None = None,
) -> Path:
    """Persist a manifest and ZIP even when only a partial capture was possible."""
    manifest.setdefault("capture_finished_utc", now_utc())
    if error:
        error_path = output_dir / "capture_errors.json"
        error_path.write_text(
            json.dumps(
                {"capture_status": "partial_failure", "error": error},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    archive = output_dir.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(output_dir.rglob("*")):
            if path.is_file():
                zf.write(
                    path, arcname=f"{output_dir.name}/{path.relative_to(output_dir)}"
                )
    return archive


def fetch_json(
    session: requests.Session,
    *,
    base_url: str,
    path: str,
    name: str,
    timeout: int,
    output_dir: Path,
    manifest: dict[str, Any],
) -> Any:
    response, started, received = get_with_retry(
        session,
        url=f"{base_url.rstrip('/')}{path}",
        timeout=timeout,
        manifest=manifest,
        request_key=name,
    )
    raw = response.content
    _record_raw_response(
        output_dir,
        f"responses/{name}.json",
        raw,
        manifest,
        request_started_utc=started,
        response_received_utc=received,
        http_status=response.status_code,
    )
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError(f"Endpoint {name} returned non-JSON data.") from exc


def parse_latest(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict) and "itemId" in payload:
        rows = [payload]
    elif isinstance(payload, dict):
        rows = []
        for key, value in payload.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("itemId", key)
                rows.append(row)
    else:
        raise RuntimeError("Latest-price endpoint returned an unsupported JSON shape.")

    normalized = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item_id = _valid_id(row.get("itemId"))
        if item_id is None:
            continue
        normalized.append(
            {
                "itemId": item_id,
                "lowestSellPrice": row.get("lowestSellPrice"),
                "dailyAveragePrice": row.get("dailyAveragePrice"),
            }
        )
    if not normalized:
        raise RuntimeError("Latest-price endpoint contained no rows with valid itemId.")
    return normalized


def parse_volumes(payload: Any) -> dict[int, float]:
    volumes: dict[int, float] = {}
    if isinstance(payload, dict):
        iterator = ((key, value) for key, value in payload.items())
    elif isinstance(payload, list):
        iterator = (
            (entry.get("itemId"), entry) for entry in payload if isinstance(entry, dict)
        )
    else:
        raise RuntimeError(
            "Market-summary endpoint returned an unsupported JSON shape."
        )

    for key, info in iterator:
        item_id = _valid_id(info.get("itemId", key)) if isinstance(info, dict) else None
        if item_id is None or not isinstance(info, dict):
            continue
        volume = info.get("tradeVolume")
        if volume is not None and scanner.is_nonnegative_number(volume):
            volumes[item_id] = float(volume)
    if not volumes:
        raise RuntimeError("Market-summary endpoint had no valid tradeVolume values.")
    return volumes


def parse_7d_averages(payload: Any) -> dict[int, float]:
    grouped: dict[int, list[tuple[float, float]]] = {}
    if isinstance(payload, dict):
        records: list[tuple[int | None, Any]] = []
        for key, entries in payload.items():
            item_id = _valid_id(key)
            if item_id is None or not isinstance(entries, list):
                continue
            records.extend((item_id, entry) for entry in entries)
    elif isinstance(payload, list):
        records = [
            (_valid_id(entry.get("itemId")), entry)
            for entry in payload
            if isinstance(entry, dict)
        ]
    else:
        raise RuntimeError("Price-history endpoint returned an unsupported JSON shape.")

    for item_id, entry in records:
        if item_id is None or not isinstance(entry, dict):
            continue
        price = entry.get("averagePrice")
        volume = entry.get("tradeVolume")
        if (
            price is not None
            and volume is not None
            and scanner.is_positive_number(price)
            and scanner.is_positive_number(volume)
        ):
            grouped.setdefault(item_id, []).append((float(price), float(volume)))

    averages: dict[int, float] = {}
    for item_id, points in grouped.items():
        if len(points) < scanner.MIN_HISTORY_POINTS:
            continue
        total_volume = sum(volume for _, volume in points)
        if total_volume > 0:
            averages[item_id] = (
                sum(price * volume for price, volume in points) / total_volume
            )
    if not averages:
        raise RuntimeError("Price-history endpoint had no valid 7d weighted averages.")
    return averages


def normalize_offer_levels(raw: Any, *, side: str) -> list[dict[str, float]]:
    if not isinstance(raw, list):
        raise ValueError(f"{side} offers must be a JSON array.")
    levels = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        price = entry.get("key")
        quantity = entry.get("value")
        if (
            price is None
            or quantity is None
            or not scanner.is_positive_number(price)
            or not scanner.is_positive_number(quantity)
        ):
            continue
        levels.append({"price": float(price), "quantity": float(quantity)})
    levels.sort(key=lambda row: row["price"], reverse=(side == "buy"))
    return levels


def normalize_depth_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Comprehensive-depth response must be a JSON object.")
    if (
        "lowestSellPricesWithVolume" not in payload
        or "highestBuyPricesWithVolume" not in payload
    ):
        raise ValueError("Comprehensive-depth response is missing offer-level arrays.")
    sells = normalize_offer_levels(payload["lowestSellPricesWithVolume"], side="sell")
    buys = normalize_offer_levels(payload["highestBuyPricesWithVolume"], side="buy")
    raw_sells = payload["lowestSellPricesWithVolume"]
    raw_buys = payload["highestBuyPricesWithVolume"]
    if (raw_sells and not sells) or (raw_buys and not buys):
        raise ValueError(
            "Comprehensive-depth response has no valid levels in a non-empty side."
        )
    return {
        "status": "ok" if sells and buys else ("partial" if sells or buys else "empty"),
        "item_id": _valid_id(payload.get("itemId")),
        "average_price_1d": payload.get("averagePrice1Day"),
        "average_price_7d": payload.get("averagePrice7Days"),
        "average_price_30d": payload.get("averagePrice30Days"),
        "trade_volume_1d": payload.get("tradeVolume1Day"),
        "best_ask_price": sells[0]["price"] if sells else None,
        "best_ask_quantity": sells[0]["quantity"] if sells else None,
        "best_bid_price": buys[0]["price"] if buys else None,
        "best_bid_quantity": buys[0]["quantity"] if buys else None,
        "sell_levels": sells,
        "buy_levels": buys,
    }


def select_depth_item_ids(
    opportunities: list[dict[str, Any]],
    *,
    max_depth_requests: int,
    include_item_ids: list[int],
) -> tuple[list[int], dict[int, int]]:
    """Select top legacy-ranked IDs and append required IDs without duplicates."""
    if max_depth_requests == 0:
        selected_opportunities = opportunities
    else:
        selected_opportunities = opportunities[:max_depth_requests]
    selected_ids = [int(item["item_id"]) for item in selected_opportunities]
    for item_id in include_item_ids:
        if item_id not in selected_ids:
            selected_ids.append(item_id)
    legacy_rank_by_id = {
        int(item["item_id"]): rank for rank, item in enumerate(opportunities, start=1)
    }
    return selected_ids, legacy_rank_by_id


def fetch_depth(
    session: requests.Session,
    *,
    base_url: str,
    item_id: int,
    timeout: int,
    output_dir: Path,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    started = now_utc()
    try:
        response, started, received = get_with_retry(
            session,
            url=f"{base_url.rstrip('/')}/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
            timeout=timeout,
            manifest=manifest,
            request_key=f"depth_item_{item_id}",
        )
    except requests.RequestException as exc:
        return {
            "status": "request_error",
            "item_id": item_id,
            "request_started_utc": started,
            "response_received_utc": now_utc(),
            "error": f"{type(exc).__name__}: {exc}",
        }

    raw = response.content
    relative_name = f"responses/depth_item_{item_id}.json"
    _record_raw_response(
        output_dir,
        relative_name,
        raw,
        manifest,
        request_started_utc=started,
        response_received_utc=received,
        http_status=response.status_code,
    )
    result: dict[str, Any] = {
        "item_id": item_id,
        "request_started_utc": started,
        "response_received_utc": received,
        "http_status": response.status_code,
        "response_file": relative_name,
    }
    if not response.ok:
        result.update({"status": "http_error", "error": f"HTTP {response.status_code}"})
        return result
    try:
        payload = response.json()
        result.update(normalize_depth_payload(payload))
    except (ValueError, TypeError) as exc:
        result.update({"status": "invalid_payload", "error": str(exc)})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument(
        "--max-depth-requests",
        type=int,
        default=20,
        help="Maximum number of legacy-ranked candidates to capture depth for; 0 means all eligible candidates.",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=5,
        help="Top-N value recorded in the snapshot policy.",
    )
    parser.add_argument(
        "--include-item-ids",
        default="946,367,446,54,226",
        help="Comma-separated item IDs that must get a depth request even if no longer ranked; empty string disables these extra IDs.",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=None, help="Optional output folder."
    )
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be a positive integer")
    if args.max_depth_requests < 0:
        parser.error("--max-depth-requests must be zero or a positive integer")
    if args.top_n < 1:
        parser.error("--top-n must be a positive integer")
    include_item_ids = []
    if args.include_item_ids.strip():
        for raw_id in args.include_item_ids.split(","):
            item_id = _valid_id(raw_id.strip())
            if item_id is None:
                parser.error(f"invalid item ID in --include-item-ids: {raw_id!r}")
            if item_id not in include_item_ids:
                include_item_ids.append(item_id)

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output_dir = args.output_dir or Path(f"market-depth-capture-{stamp}")
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "capture_started_utc": now_utc(),
        "source": args.base_url.rstrip("/"),
        "method": "GET only",
        "uses_database": False,
        "sends_notifications": False,
        "places_orders": False,
        "files": {},
        "depth_results": {},
    }

    paths = {
        "market_settings": "/api/Configuration/market-settings",
        "items_metadata": "/api/Items/metadata",
        "prices_latest": "/api/PlayerMarket/items/prices/latest?includeAveragePrice=true",
        "prices_summary_1d": "/api/PlayerMarket/items/prices/summary?period=1d",
        "prices_history_7d": "/api/PlayerMarket/items/prices/history?period=7d",
    }

    try:
        with requests.Session() as session:
            session.headers.update(
                {
                    "Accept": "application/json",
                    "User-Agent": "IdleClans-Market-Depth-Capture/1.0",
                }
            )
            payloads = {}
            endpoint_errors = {}
            for name, path in paths.items():
                print(f"Pobieranie: {name}")
                try:
                    payloads[name] = fetch_json(
                        session,
                        base_url=args.base_url,
                        path=path,
                        name=name,
                        timeout=args.timeout,
                        output_dir=output_dir,
                        manifest=manifest,
                    )
                except (
                    requests.RequestException,
                    RuntimeError,
                    OSError,
                    ValueError,
                ) as exc:
                    endpoint_errors[name] = f"{type(exc).__name__}: {exc}"
            if endpoint_errors:
                manifest["endpoint_errors"] = endpoint_errors
                raise RuntimeError(
                    "Required API endpoints failed after retries: "
                    + ", ".join(sorted(endpoint_errors))
                )

            settings = payloads["market_settings"]
            if not isinstance(settings, dict) or not scanner.is_nonnegative_number(
                settings.get("sellTaxPercentage")
            ):
                raise RuntimeError("Market settings has no valid sellTaxPercentage.")
            tax_pct = float(settings["sellTaxPercentage"])
            if tax_pct > 100:
                raise RuntimeError("sellTaxPercentage must be between 0 and 100.")

            metadata_rows = payloads["items_metadata"]
            if not isinstance(metadata_rows, list) or not metadata_rows:
                raise RuntimeError(
                    "Items metadata endpoint returned an empty or invalid list."
                )
            catalog: dict[int, dict[str, Any]] = {}
            for item in metadata_rows:
                if isinstance(item, dict):
                    item_id = _valid_id(item.get("id"))
                    if item_id is not None:
                        catalog[item_id] = item
            if not catalog:
                raise RuntimeError("Items metadata has no valid integer IDs.")

            latest_rows = parse_latest(payloads["prices_latest"])
            volumes = parse_volumes(payloads["prices_summary_1d"])
            averages_7d = parse_7d_averages(payloads["prices_history_7d"])

            policy = {
                "min_profit_margin_pct": float(scanner.MIN_PROFIT_MARGIN_PCT),
                "min_buy_price": int(scanner.MIN_BUY_PRICE),
                "min_daily_volume": int(scanner.MIN_DAILY_VOLUME),
                "anti_pump_multiplier": float(scanner.ANTI_PUMP_MULTIPLIER),
                "mega_flip_margin_pct": float(scanner.MEGA_FLIP_MARGIN_PCT),
                "top_n": args.top_n,
            }

            rows_by_id: dict[int, dict[str, Any]] = {}
            opportunities: list[dict[str, Any]] = []
            for row in latest_rows:
                item_id = row["itemId"]
                item_info = catalog.get(item_id, {})
                average_7d = averages_7d.get(item_id)
                normalized_row = {
                    "itemId": item_id,
                    "name": str(item_info.get("name") or f"Item #{item_id}"),
                    "lowestSellPrice": row.get("lowestSellPrice"),
                    "dailyAveragePrice": row.get("dailyAveragePrice"),
                    "tradeVolume": volumes.get(item_id, 0.0),
                }
                if average_7d is not None:
                    normalized_row["averagePrice7d"] = average_7d
                rows_by_id[item_id] = normalized_row
                opportunity = scanner.calculate_opportunity(
                    row,
                    item_id=item_id,
                    catalog=catalog,
                    volumes=volumes,
                    averages_7d=averages_7d,
                    tax_pct=tax_pct,
                )
                if opportunity is not None:
                    opportunities.append(opportunity)

            opportunities.sort(
                key=lambda item: (
                    item.get("profit_raw", item["profit"]),
                    item["volume_24h"],
                ),
                reverse=True,
            )
            selected_ids, legacy_rank_by_id = select_depth_item_ids(
                opportunities,
                max_depth_requests=args.max_depth_requests,
                include_item_ids=include_item_ids,
            )

            depth_by_id: dict[int, dict[str, Any]] = {}
            for index, item_id in enumerate(selected_ids):
                if item_id not in rows_by_id:
                    item_info = catalog.get(item_id, {})
                    rows_by_id[item_id] = {
                        "itemId": item_id,
                        "name": str(item_info.get("name") or f"Item #{item_id}"),
                        "lowestSellPrice": None,
                        "dailyAveragePrice": None,
                        "tradeVolume": 0.0,
                    }
                if index:
                    time.sleep(DEPTH_PAUSE_SECONDS)
                print(f"Głębia rynku: {item_id} ({index + 1}/{len(selected_ids)})")
                depth = fetch_depth(
                    session,
                    base_url=args.base_url,
                    item_id=item_id,
                    timeout=args.timeout,
                    output_dir=output_dir,
                    manifest=manifest,
                )
                depth_by_id[item_id] = depth
                manifest["depth_results"][str(item_id)] = {
                    "status": depth["status"],
                    "legacy_rank": legacy_rank_by_id.get(item_id),
                    "selection_reason": (
                        "legacy_ranked_candidate"
                        if item_id in legacy_rank_by_id
                        else "explicitly_included_item"
                    ),
                    "request_started_utc": depth.get("request_started_utc"),
                    "response_received_utc": depth.get("response_received_utc"),
                    "http_status": depth.get("http_status"),
                    "error": depth.get("error"),
                }

        for item_id, depth in depth_by_id.items():
            rows_by_id[item_id]["market_depth"] = depth

        snapshot: dict[str, Any] = {
            "schema_version": 2,
            "metadata": {
                "name": output_dir.name,
                "source_type": "captured_api",
                "reference_time_utc": manifest["capture_started_utc"],
                "description": (
                    "Fresh read-only API snapshot. Market-depth observations are captured sequentially "
                    "after the price endpoints; each depth row retains its own observation timestamps."
                ),
                "endpoint_response_received_utc": {
                    key: value["response_received_utc"]
                    for key, value in manifest["files"].items()
                    if key.startswith("responses/") and "/depth_item_" not in key
                },
                "policy_source": "market_scanner.py constants/environment at capture time",
            },
            "tax_pct": tax_pct,
            "policy": policy,
            "items": list(rows_by_id.values()),
            "candidate_selection": {
                "algorithm": "market_scanner.calculate_opportunity; sort by profit_raw DESC, volume_24h DESC",
                "eligible_count": len(opportunities),
                "depth_requested_count": len(selected_ids),
                "depth_success_count": sum(
                    1 for row in depth_by_id.values() if row.get("status") == "ok"
                ),
                "max_depth_requests": args.max_depth_requests,
                "explicitly_included_item_ids": include_item_ids,
                "omitted_candidates": [
                    {
                        "item_id": item["item_id"],
                        "name": item["name"],
                        "legacy_rank": rank,
                    }
                    for rank, item in enumerate(opportunities, start=1)
                    if int(item["item_id"]) not in set(selected_ids)
                ],
            },
        }

        snapshot_path = output_dir / "market_snapshot.json"
        snapshot_path.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        manifest["capture_finished_utc"] = now_utc()
        manifest["snapshot_file"] = {
            "path": snapshot_path.name,
            "sha256": hashlib.sha256(snapshot_path.read_bytes()).hexdigest(),
            "bytes": snapshot_path.stat().st_size,
        }
        archive = write_capture_archive(output_dir, manifest)

        print("\\nZakończono migawkę.")
        print(f"Kandydaci według obecnego rankingu: {len(opportunities)}")
        print(
            f"Pobrane głębokości: {len(selected_ids)}; poprawne: {snapshot['candidate_selection']['depth_success_count']}"
        )
        print(f"Snapshot: {snapshot_path}")
        print(f"Archiwum do udostępnienia: {archive}")
        print(f"Rozmiar ZIP: {archive.stat().st_size:,} bajtów")
        return 0
    except (
        requests.RequestException,
        RuntimeError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
    ) as exc:
        error = f"{type(exc).__name__}: {exc}"
        manifest["fatal_error"] = error
        manifest["capture_finished_utc"] = now_utc()
        try:
            archive = write_capture_archive(output_dir, manifest, error=error)
            print(f"Capture failed: {error}", file=sys.stderr)
            print(f"Partial archive saved: {archive}")
        except (OSError, zipfile.BadZipFile) as archive_exc:
            print(f"Capture failed: {error}", file=sys.stderr)
            print(
                f"Could not write partial archive: {type(archive_exc).__name__}: {archive_exc}",
                file=sys.stderr,
            )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
