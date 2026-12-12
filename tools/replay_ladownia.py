Warning: content was declared with const; use let for reassignable variables.
"""Deterministic, offline replay for the HELM inventory liquidation advisor."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from tools.helm_inventory import liquidation_advice


def _time(value: object) -> datetime:
    result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Replay timestamps must include a timezone")
    return result.astimezone(UTC)


def _baseline(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Reproduce the legacy ASK percentile reference for comparison only."""
    asks = [Decimal(str(value)) for value in snapshot.get("ask_history", [])
            if Decimal(str(value)) >= 0]
    asks.sort()
    if asks:
        index = max(0, (len(asks) * 75 + 99) // 100 - 1)
        p75 = asks[index]
    else:
        p75 = None
    quantity = int(snapshot["quantity"])
    remaining = quantity
    proceeds = Decimal("0")
    for level in sorted(snapshot.get("bids", []), key=lambda row: Decimal(str(row["price"])), reverse=True):
        take = min(remaining, int(level["quantity"]))
        proceeds += Decimal(str(level["price"])) * take
        remaining -= take
        if remaining <= 0:
            break
    return {"ask_p75_reference_gp": str(p75) if p75 is not None else None,
            "legacy_net_now_gp": str(proceeds * (Decimal("1") - Decimal(str(snapshot["tax_rate"])) ))}


def _available_history(snapshot: dict[str, Any], at: datetime) -> dict[str, Any]:
    history = snapshot.get("history") or {}
    buckets = []
    for row in history.get("buckets", []):
        if _time(row["available_at"]) <= at and _time(row["timestamp"]) <= at:
            buckets.append(row)
    status = str(history.get("status", "MISSING"))
    if history.get("fetched_at") and _time(history["fetched_at"]) > at:
        return {"status": "MISSING", "buckets": [], "fetched_at": None}
    if not buckets and status == "OK":
        status = "MISSING"
    return {"status": status, "buckets": buckets,
            "fetched_at": history.get("fetched_at") if buckets else None}


def replay_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    at = _time(snapshot["decision_at"])
    history = _available_history(snapshot, at)
    baseline = _baseline(snapshot)
    candidate = liquidation_advice(
        quantity=int(snapshot["quantity"]),
        bids=snapshot.get("bids", []),
        tax=Decimal(str(snapshot["tax_rate"])),
        history=history,
        profile=str(snapshot.get("profile", "BALANCED")),
        book_status=str(snapshot.get("book_status", "fresh")),
        tax_status=str(snapshot.get("tax_status", "OK")),
        tradeable=bool(snapshot.get("tradeable", True)),
        now=at,
    )
    return {"scenario_id": snapshot["scenario_id"], "decision_at": at.isoformat(),
            "baseline": baseline, "candidate": {
                key: (str(value) if isinstance(value, Decimal) else value)
                for key, value in candidate.items()
            }, "input_digest": hashlib.sha256(
                json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()}


def replay_manifest(path: str | Path) -> dict[str, Any]:
    manifest_path = Path(path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or manifest.get("source_type") not in {"synthetic", "captured_api"}:
        raise ValueError("Unsupported Ladownia Replay manifest")
    reports = []
    for entry in manifest.get("fixtures", []):
        fixture_path = manifest_path.parent / entry["path"]
        raw = fixture_path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError(f"Fixture digest mismatch: {entry['path']}")
        fixture = json.loads(raw.decode("utf-8"))
        if fixture.get("metadata", {}).get("source_type") != manifest["source_type"]:
            raise ValueError(f"Fixture provenance mismatch: {entry['path']}")
        reports.extend(replay_snapshot(snapshot) for snapshot in fixture["snapshots"])
    digest = hashlib.sha256(json.dumps(reports, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    candidate = [row["candidate"] for row in reports]
    covered = sum(int(row["covered_quantity"] or 0) for row in candidate)
    stock = sum(int(row["quantity"]) for row in candidate)
    return {"schema_version": 1, "source_type": manifest["source_type"],
            "scenario_count": len(reports), "scenarios": reports,
            "metrics": {"covered_quantity": covered, "stock_quantity": stock,
                        "coverage_ratio": str(Decimal(covered) / stock) if stock else None,
                        "data_status_counts": _count(candidate, "data_status"),
                        "liquidity_status_counts": _count(candidate, "liquidity_status"),
                        "recommendation_counts": _count(candidate, "recommendation"),
                        "prediction_accuracy": None},
            "trace_sha256": digest,
            "limitations": [
                "Offline fixture replay validates deterministic rules, not future market outcomes.",
                "ASK baseline and BID liquidation are different measures; their difference is not forecast accuracy.",
                "Bucket averages are not individual trade prices or transaction percentiles.",
                "No fill probability, queue position, FIFO, ROI or time-to-sale is inferred.",
            ]}


def _count(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        name = str(row.get(key, "UNKNOWN"))
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = replay_manifest(args.manifest)
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
