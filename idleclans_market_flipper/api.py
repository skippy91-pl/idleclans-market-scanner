"""GET-only Idle Clans market API client for Market Flipper."""

from __future__ import annotations

import math
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import requests

from .core import (
    analyze_order_book,
    parse_activity_summary,
    parse_catalog,
    parse_depth_payload,
    parse_market_settings,
)

DEFAULT_BASE_URL = "https://query.idleclans.com"
DEFAULT_TIMEOUT_SECONDS = 15
MAX_REQUEST_ATTEMPTS = 3
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 10.0


class MarketApiError(RuntimeError):
    """Raised when a required market API response cannot be trusted."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
        cause_type: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.cause_type = cause_type


def _retry_after_seconds(response: Any | None = None) -> float | None:
    if response is None:
        return None
    try:
        value = response.headers.get("Retry-After")
    except (AttributeError, TypeError):
        return None
    if value is None:
        return None
    try:
        delay = float(value)
    except (TypeError, ValueError, OverflowError):
        try:
            retry_at = parsedate_to_datetime(str(value))
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            delay = (retry_at.astimezone(UTC) - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    if not math.isfinite(delay) or delay < 0:
        return None
    return delay


def _retry_delay(attempt: int, response: Any | None = None) -> float:
    delay = _retry_after_seconds(response)
    if delay is not None:
        return min(delay, MAX_RETRY_AFTER_SECONDS)
    return min(0.5 * (2 ** (attempt - 1)), 4.0)


def get_json(
    session: requests.Session,
    *,
    base_url: str,
    path: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    max_attempts: int = MAX_REQUEST_ATTEMPTS,
    timing: dict[str, str] | None = None,
    request_limiter: Any | None = None,
    retry_on_rate_limit: bool = True,
) -> Any:
    """GET one endpoint with bounded retries; never sends writes or credentials.

    When timing is provided, it records the full request window, including retries,
    and the successful response receipt time in UTC.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive.")
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    request_started_at_utc = datetime.now(UTC).isoformat()
    for attempt in range(1, max_attempts + 1):
        response = None
        try:
            if request_limiter is not None:
                request_limiter.acquire_request_slot()
            response = session.get(url, timeout=timeout)
            response.raise_for_status()
            status_code = getattr(response, "status_code", 200)
            if isinstance(status_code, int) and status_code != 200:
                raise MarketApiError(
                    f"GET {path} returned HTTP {status_code}; expected HTTP 200.",
                    status_code=status_code,
                    cause_type="UnexpectedStatus",
                )
            if timing is not None:
                timing.update(
                    {
                        "request_started_at_utc": request_started_at_utc,
                        "response_received_at_utc": datetime.now(UTC).isoformat(),
                    }
                )
            return response.json()
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is None and response is not None:
                status = getattr(response, "status_code", None)
            retryable = (
                status in RETRYABLE_STATUSES
                and (status != 429 or retry_on_rate_limit)
            ) or isinstance(exc, (requests.Timeout, requests.ConnectionError))
            if not retryable or attempt >= max_attempts:
                error_response = response or getattr(exc, "response", None)
                raise MarketApiError(
                    f"GET {path} failed: {type(exc).__name__}: {exc}",
                    status_code=status,
                    retry_after_seconds=_retry_after_seconds(error_response),
                    cause_type=type(exc).__name__,
                ) from exc
            time.sleep(_retry_delay(attempt, response))
        except (ValueError, TypeError) as exc:
            raise MarketApiError(
                f"GET {path} returned invalid JSON: {exc}",
                status_code=getattr(response, "status_code", None),
                cause_type="InvalidResponse",
            ) from exc
    raise MarketApiError(f"GET {path} failed after {max_attempts} attempts.")


def capture_market_flipper_snapshot(
    session: requests.Session,
    *,
    base_url: str = DEFAULT_BASE_URL,
    limit: int = 20,
    quantities: tuple[int, ...] = (1, 5, 10),
    undercut_ticks: int = 1,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    request_pause_seconds: float = 0.15,
    request_limiter: Any | None = None,
) -> dict[str, Any]:
    """Capture a bounded read-only sample and rank by passive top-of-book economics."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100.")
    if request_pause_seconds < 0:
        raise ValueError("request_pause_seconds cannot be negative.")

    settings_timing: dict[str, str] = {}
    settings_endpoint = "/api/Configuration/market-settings"
    settings_payload = get_json(
        session,
        base_url=base_url,
        path=settings_endpoint,
        timeout=timeout,
        timing=settings_timing,
        request_limiter=request_limiter,
    )
    metadata_payload = get_json(
        session, base_url=base_url, path="/api/Items/metadata", timeout=timeout,
        request_limiter=request_limiter,
    )
    summary_payload = get_json(
        session,
        base_url=base_url,
        path="/api/PlayerMarket/items/prices/summary?period=1d",
        timeout=timeout,
        request_limiter=request_limiter,
    )

    settings = parse_market_settings(settings_payload)
    settings.update(
        {
            "sell_tax_source_endpoint": settings_endpoint,
            "sell_tax_source_field": "sellTaxPercentage",
            "sell_tax_request_started_at_utc": settings_timing[
                "request_started_at_utc"
            ],
            "sell_tax_fetched_at_utc": settings_timing["response_received_at_utc"],
        }
    )
    catalog = parse_catalog(metadata_payload)
    activity = parse_activity_summary(summary_payload)

    candidate_ids = [
        item_id
        for item_id, info in catalog.items()
        if info.get("tradeable") is not False
        and info.get("discontinued") is not True
        and item_id in activity
    ]
    candidate_ids.sort(
        key=lambda item_id: (activity[item_id]["trade_volume_1d_raw"], item_id),
        reverse=True,
    )
    selected_ids = candidate_ids[:limit]

    captured_at = datetime.now(UTC).isoformat()
    candidates: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, item_id in enumerate(selected_ids):
        if index and request_pause_seconds:
            time.sleep(request_pause_seconds)
        try:
            payload = get_json(
                session,
                base_url=base_url,
                path=f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
                timeout=timeout,
                request_limiter=request_limiter,
            )
            depth = parse_depth_payload(payload, expected_item_id=item_id)
            candidates.append(
                analyze_order_book(
                    item_id=item_id,
                    name=catalog[item_id]["name"],
                    depth=depth,
                    sell_tax_percentage=settings["sell_tax_percentage"],
                    activity=activity[item_id],
                    quantities=quantities,
                    undercut_ticks=undercut_ticks,
                )
            )
        except (MarketApiError, ValueError) as exc:
            errors.append({"item_id": item_id, "error": f"{type(exc).__name__}: {exc}"})

    candidates.sort(
        key=lambda row: (
            row.get("opportunity_status") == "positive_after_tax",
            row.get("net_profit_per_unit")
            if row.get("net_profit_per_unit") is not None
            else float("-inf"),
            row.get("top_level_visible_quantity_both_sides", 0.0),
            row.get("trade_volume_1d_raw")
            if row.get("trade_volume_1d_raw") is not None
            else 0.0,
        ),
        reverse=True,
    )

    return {
        "schema_version": 1,
        "captured_at_utc": captured_at,
        "source": "idleclans_public_api_get_only",
        "settings": settings,
        "candidate_selection": {
            "limit": limit,
            "selected_count": len(selected_ids),
            "selection_metric": "tradeVolume item units traded over 1d descending",
        },
        "trade_volume_semantics": (
            "item units traded over the requested period; this scan requests 1d; "
            "not a fill probability or ETA"
        ),
        "queue_semantics": "same-price priority unknown; no FIFO or fill probability is inferred",
        "candidates": candidates,
        "item_errors": errors,
        "limitations": [
            "Top-of-book prices and quantities are a point-in-time observation, not a fill guarantee.",
            "Displayed same-price quantities do not reveal exact queue position or time priority.",
            "tradeVolume is item units traded in the 1d window; it does not predict current offer fills or ETA.",
            "Potential net profit assumes passive fills at the observed best bid and ask; it is not realized PnL.",
            "Top-level quantity coverage is not a probability of fill and does not model changes while an offer is open.",
        ],
    }
