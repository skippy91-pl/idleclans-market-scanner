#!/usr/bin/env python3
"""Read-only diagnostics for production logs and the history-export ZIP.

Runs on the VPS via stdin. It never writes files, opens SQLite, calls the
network, or prints raw market records. Output is bounded and redacted.
"""

from __future__ import annotations

import contextlib
import csv
import gzip
import hashlib
import io
import json
import os
import re
import zipfile
from collections import Counter, deque
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(os.environ.get("IDLECLANS_PROJECT_DIR", "/home/ubuntu/my_project"))
HOME_DIR = Path(os.environ.get("IDLECLANS_HOME_DIR", "/home/ubuntu"))
ARCHIVE_NAME = "idleclans-history-export-an34_tmu.zip"
MAX_LOG_LINES = 1000
MAX_LOG_SAMPLES = 6
MAX_ZIP_MEMBERS = 2000
MAX_TOTAL_UNCOMPRESSED = 256 * 1024 * 1024
MAX_MEMBER_BYTES = 100 * 1024 * 1024
MAX_ROWS = 1_000_000

ISO_TIMESTAMP = re.compile(
    r"(?P<value>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
    r"(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
EU_TIMESTAMP = re.compile(r"(?P<value>\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}:\d{2})")
ERROR_PATTERN = re.compile(
    r"(?i)(\bERROR\b|\bEXCEPTION\b|TRACEBACK|FAILED|FATAL|"
    r"\bbłąd\b|\bprzerwan\w*|nie udało się|nie zapisano|HTTPError|"
    r"ConnectionError|TimeoutError)"
)
WARNING_PATTERN = re.compile(r"(?i)(\bWARN(?:ING)?\b|ostrzeż|⚠)")
NETWORK_PATTERN = re.compile(
    r"(?i)(HTTP\s*[45]\d\d|\b429\b|rate.?limit|timed?\s*out|connection.?error|httpconnectionpool|max retries exceeded|newconnectionerror|connectionrefusederror|failed to establish a new connection)"
)
WEBHOOK_PATTERN = re.compile(r"(?i)(webhook|discord)")
SECRET_PATTERNS = (
    (re.compile(r"(?i)(/api/push/)[A-Za-z0-9_-]{8,}[^\s]*"), r"\1<REDACTED>"),
    (
        re.compile(r"(?i)(discord(?:app)?\.com/api/webhooks/)[^\s\"'<>]+"),
        r"\1<REDACTED>",
    ),
    (re.compile(r"(?i)\b(https?://)[^\s\"'<>]+"), r"\1<URL-REDACTED>"),
    (
        re.compile(
            r"(?i)\b(authorization|token|secret|password|passwd|api[_ -]?key|webhook[_ -]?url)\b(\s*[:=]\s*)([^\s,;]+)"
        ),
        r"\1\2<REDACTED>",
    ),
    (re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"), "<EMAIL-REDACTED>"),
)
FIELD_ALIASES = {
    "item_id": {"item_id", "itemid", "item id", "id"},
    "timestamp": {
        "timestamp",
        "timestamp_utc",
        "observed_at_utc",
        "time",
        "date",
        "datetime",
    },
    "buy_price": {
        "lowest_sell_price",
        "lowestsellprice",
        "lowest_sell",
        "lowessellprice",
        "candidate_buy_price",
        "buy_price",
    },
    "average_24h": {
        "dailyaverageprice",
        "daily_average_price",
        "avg_24h",
        "avg_24h_price",
        "average_price",
        "averageprice",
        "average_24h_price",
    },
    "average_7d": {
        "avg_7d",
        "avg_7d_price",
        "average_price_7d",
        "averageprice7days",
        "average_price_7_days",
        "avg7d",
    },
    "volume": {
        "tradevolume",
        "trade_volume",
        "volume",
        "volume_24h",
        "trade_volume_24h",
    },
    "tax": {
        "tax_pct",
        "tax_percentage",
        "selltaxpercentage",
        "sell_tax_percentage",
        "tax",
    },
}


def normalize_header(value: Any) -> str:
    return re.sub(r"[\s\-]+", "_", str(value or "").strip().lower())


def parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in ("%d.%m.%Y %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def find_timestamp(line: str) -> str | None:
    match = ISO_TIMESTAMP.search(line) or EU_TIMESTAMP.search(line)
    if not match:
        return None
    value = match.group("value")
    parsed = parse_timestamp(value)
    return parsed.isoformat() if parsed else value


def redact_excerpt(line: str, timestamp: str | None) -> str:
    text = line.strip()
    if timestamp:
        match = ISO_TIMESTAMP.search(text) or EU_TIMESTAMP.search(text)
        if match:
            text = text[match.end() :].strip(" \t[]:-")
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\{[^{}]{0,2000}\}", "{<STRUCTURED-PAYLOAD-OMITTED>}", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:180] + ("…" if len(text) > 180 else "")


def classify_line(line: str) -> str | None:
    if ERROR_PATTERN.search(line):
        if NETWORK_PATTERN.search(line):
            return "error_network"
        if WEBHOOK_PATTERN.search(line):
            return "error_webhook"
        return "error_other"
    if WARNING_PATTERN.search(line):
        return "warning"
    if NETWORK_PATTERN.search(line):
        return "network"
    return None


def analyze_log_from_lines(name: str, lines: list[str]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    timestamp_count = 0
    last_timestamp = None
    candidates = []
    for line in lines:
        stamp = find_timestamp(line)
        if stamp:
            timestamp_count += 1
            last_timestamp = stamp
        category = classify_line(line)
        if not category:
            continue
        counts[category] += 1
        candidates.append(
            {
                "category": category,
                "timestamp": stamp or "not-detected-in-line",
                "excerpt": redact_excerpt(line, stamp),
            }
        )
    priority = {
        "error_network": 0,
        "error_webhook": 1,
        "error_other": 2,
        "network": 3,
        "warning": 4,
    }
    candidates.sort(key=lambda item: priority.get(item["category"], 99))
    return {
        "name": name,
        "exists": True,
        "bytes": None,
        "mtime_epoch": None,
        "lines_scanned": len(lines),
        "timestamps_detected": timestamp_count,
        "last_timestamp": last_timestamp or "none-found-in-scanned-lines",
        "categories": dict(sorted(counts.items())),
        "samples": candidates[:MAX_LOG_SAMPLES],
    }


def analyze_log(path: Path, max_lines: int = MAX_LOG_LINES) -> dict[str, Any]:
    if not path.is_file():
        return {"name": path.name, "exists": False}
    try:
        stat = path.stat()
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            tail = list(deque(handle, maxlen=max_lines))
    except OSError as exc:
        return {"name": path.name, "exists": True, "read_error": type(exc).__name__}
    report = analyze_log_from_lines(path.name, tail)
    report["bytes"] = stat.st_size
    report["mtime_epoch"] = int(stat.st_mtime)
    return report


def available_fields(headers: list[str]) -> dict[str, bool]:
    normalized = {normalize_header(h) for h in headers}
    result = {}
    for field, aliases in FIELD_ALIASES.items():
        result[field] = bool(normalized & {normalize_header(a) for a in aliases})
    return result


def inspect_csv_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> dict[str, Any]:
    result: dict[str, Any] = {"member": Path(info.filename).name, "type": "csv"}
    if info.file_size > MAX_MEMBER_BYTES:
        result["status"] = "skipped_member_size_limit"
        return result
    raw = None
    text_stream = None
    try:
        raw = zf.open(info, "r")
        stream = (
            gzip.GzipFile(fileobj=raw, mode="rb")
            if info.filename.lower().endswith(".gz")
            else raw
        )
        text_stream = io.TextIOWrapper(
            stream, encoding="utf-8-sig", errors="replace", newline=""
        )
        delimiter = "\t" if info.filename.lower().endswith((".tsv", ".tsv.gz")) else ","
        reader = csv.DictReader(text_stream, delimiter=delimiter)
        headers = list(reader.fieldnames or [])
        present = available_fields(headers)
        row_count = complete_rows = 0
        field_nonempty: Counter[str] = Counter()
        item_ids: set[str] = set()
        timestamps: list[datetime] = []
        normalized_headers = {normalize_header(h): h for h in headers}
        actual_fields = {
            field: next(
                (
                    normalized_headers[normalize_header(a)]
                    for a in aliases
                    if normalize_header(a) in normalized_headers
                ),
                None,
            )
            for field, aliases in FIELD_ALIASES.items()
        }
        for row in reader:
            row_count += 1
            if row_count > MAX_ROWS:
                break
            for field, actual in actual_fields.items():
                if actual and str(row.get(actual, "") or "").strip():
                    field_nonempty[field] += 1
            if all(present.values()) and all(
                actual_fields[field]
                and str(row.get(actual_fields[field], "") or "").strip()
                for field in FIELD_ALIASES
            ):
                complete_rows += 1
            id_value = (
                row.get(actual_fields["item_id"], "")
                if actual_fields["item_id"]
                else ""
            )
            if id_value and len(item_ids) < 250_000:
                item_ids.add(str(id_value).strip())
            time_value = (
                row.get(actual_fields["timestamp"], "")
                if actual_fields["timestamp"]
                else ""
            )
            parsed = parse_timestamp(time_value)
            if parsed:
                timestamps.append(parsed)
        result.update(
            {
                "status": "ok",
                "headers": [normalize_header(h) for h in headers],
                "data_rows_scanned": min(row_count, MAX_ROWS),
                "row_limit_reached": row_count > MAX_ROWS,
                "distinct_item_ids_seen": len(item_ids),
                "field_columns_present": present,
                "field_nonempty_counts": {
                    field: field_nonempty.get(field, 0) for field in FIELD_ALIASES
                },
                "rows_with_all_replay_fields": complete_rows,
                "timestamp_parse_count": len(timestamps),
                **timestamp_range_report(timestamps),
                "full_replay_schema_present": all(present.values()),
            }
        )
    except Exception as exc:
        result["status"] = f"read_error:{type(exc).__name__}"
    finally:
        with contextlib.suppress(Exception):
            if text_stream:
                text_stream.close()
            elif raw:
                raw.close()
    return result


def inspect_json_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> dict[str, Any]:
    result: dict[str, Any] = {"member": Path(info.filename).name, "type": "json"}
    if info.file_size > MAX_MEMBER_BYTES:
        result["status"] = "skipped_member_size_limit"
        return result
    try:
        with zf.open(info, "r") as member:
            data = json.load(
                io.TextIOWrapper(member, encoding="utf-8-sig", errors="replace")
            )
        keys: set[str] = set()
        records = 0
        item_ids: set[str] = set()
        timestamps: list[datetime] = []
        stack = [data]
        while stack and records < MAX_ROWS:
            node = stack.pop()
            if isinstance(node, dict):
                keys.update(normalize_header(k) for k in node)
                if any(
                    normalize_header(k)
                    in {normalize_header(a) for a in FIELD_ALIASES["item_id"]}
                    for k in node
                ):
                    records += 1
                    for key, value in node.items():
                        normalized = normalize_header(key)
                        if (
                            normalized
                            in {normalize_header(a) for a in FIELD_ALIASES["item_id"]}
                            and value is not None
                            and len(item_ids) < 250_000
                        ):
                            item_ids.add(str(value))
                        if normalized in {
                            normalize_header(a) for a in FIELD_ALIASES["timestamp"]
                        }:
                            parsed = parse_timestamp(value)
                            if parsed:
                                timestamps.append(parsed)
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
        present = available_fields(list(keys))
        result.update(
            {
                "status": "ok",
                "root_type": type(data).__name__,
                "root_length": len(data) if isinstance(data, (list, dict)) else None,
                "keys_seen": sorted(keys)[:100],
                "record_objects_with_item_id": records,
                "distinct_item_ids_seen": len(item_ids),
                "field_keys_present": present,
                "timestamp_parse_count": len(timestamps),
                **timestamp_range_report(timestamps),
                "full_replay_schema_present": all(present.values()),
            }
        )
    except Exception as exc:
        result["status"] = f"read_error:{type(exc).__name__}"
    return result


def timestamp_range_report(values: list[datetime]) -> dict[str, Any]:
    if not values:
        return {
            "timestamp_awareness": "none-parsed",
            "timestamp_min": None,
            "timestamp_max": None,
        }
    aware = [
        value
        for value in values
        if value.tzinfo is not None and value.utcoffset() is not None
    ]
    naive = [
        value for value in values if value.tzinfo is None or value.utcoffset() is None
    ]
    if aware and naive:
        return {
            "timestamp_awareness": "mixed",
            "timestamp_min": None,
            "timestamp_max": None,
            "timestamp_min_aware": min(aware).isoformat(),
            "timestamp_max_aware": max(aware).isoformat(),
            "timestamp_min_naive": min(naive).isoformat(),
            "timestamp_max_naive": max(naive).isoformat(),
        }
    selected = aware or naive
    return {
        "timestamp_awareness": "aware" if aware else "naive",
        "timestamp_min": min(selected).isoformat(),
        "timestamp_max": max(selected).isoformat(),
    }


def inspect_archive(
    home_dir: Path = HOME_DIR, project_dir: Path = PROJECT_DIR
) -> dict[str, Any]:
    archive = next(
        (
            p
            for p in (home_dir / ARCHIVE_NAME, project_dir / ARCHIVE_NAME)
            if p.is_file()
        ),
        None,
    )
    if archive is None:
        return {"exists": False, "expected_basename": ARCHIVE_NAME}
    try:
        stat = archive.stat()
        digest = hashlib.sha256()
        with archive.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        result: dict[str, Any] = {
            "exists": True,
            "basename": archive.name,
            "bytes": stat.st_size,
            "mtime_epoch": int(stat.st_mtime),
            "sha256": digest.hexdigest(),
        }
        with zipfile.ZipFile(archive, "r") as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            total_uncompressed = sum(i.file_size for i in infos)
            result["member_count"] = len(infos)
            result["total_uncompressed_bytes"] = total_uncompressed
            result["members"] = [
                {
                    "basename": Path(i.filename).name,
                    "bytes": i.file_size,
                    "compressed_bytes": i.compress_size,
                }
                for i in infos[:100]
            ]
            if (
                len(infos) > MAX_ZIP_MEMBERS
                or total_uncompressed > MAX_TOTAL_UNCOMPRESSED
            ):
                result["zip_integrity"] = (
                    "not_fully_checked_due_to_size_or_member_limit"
                )
                result["structured_inspection"] = "skipped_due_to_size_or_member_limit"
                return result
            try:
                corrupt = zf.testzip()
                result["zip_integrity"] = (
                    "ok" if corrupt is None else f"corrupt_member:{Path(corrupt).name}"
                )
            except Exception as exc:
                result["zip_integrity"] = f"check_error:{type(exc).__name__}"
            summaries = []
            for info in infos:
                low = info.filename.lower()
                if low.endswith((".csv", ".csv.gz", ".tsv", ".tsv.gz")):
                    summaries.append(inspect_csv_member(zf, info))
                elif low.endswith(".json"):
                    if (
                        Path(info.filename).name.lower() == "manifest.json"
                        and info.file_size <= MAX_MEMBER_BYTES
                    ):
                        try:
                            with zf.open(info, "r") as member:
                                manifest_data = json.load(
                                    io.TextIOWrapper(
                                        member, encoding="utf-8-sig", errors="replace"
                                    )
                                )
                            safe_manifest: dict[str, Any] = (
                                {
                                    "root_keys": sorted(
                                        normalize_header(k) for k in manifest_data
                                    )[:100]
                                }
                                if isinstance(manifest_data, dict)
                                else {"root_type": type(manifest_data).__name__}
                            )
                            if isinstance(manifest_data, dict):
                                for scalar_key in (
                                    "access_mode",
                                    "integrity_check",
                                    "exported_at_utc",
                                    "row_count",
                                ):
                                    scalar_value = manifest_data.get(scalar_key)
                                    if (
                                        isinstance(
                                            scalar_value, (str, int, float, bool)
                                        )
                                        or scalar_value is None
                                    ):
                                        safe_manifest[scalar_key] = scalar_value
                                source_db = manifest_data.get("source_database")
                                if isinstance(source_db, str):
                                    safe_manifest["source_database_basename"] = Path(
                                        source_db
                                    ).name
                                for manifest_table_name in (
                                    "price_history",
                                    "market_snapshots",
                                ):
                                    manifest_table_data = manifest_data.get(
                                        manifest_table_name
                                    )
                                    if isinstance(manifest_table_data, dict):
                                        selected_table_summary = {
                                            k: manifest_table_data.get(k)
                                            for k in (
                                                "row_count",
                                                "min",
                                                "max",
                                                "bytes",
                                                "sha256",
                                                "columns",
                                            )
                                            if k in manifest_table_data
                                        }
                                        safe_manifest[manifest_table_name] = (
                                            selected_table_summary
                                        )
                                result["manifest_summary"] = safe_manifest
                        except Exception as exc:
                            result["manifest_summary"] = {
                                "status": f"read_error:{type(exc).__name__}"
                            }
                    summaries.append(inspect_json_member(zf, info))
            result["data_members"] = summaries[:100]
            result["possible_provenance_metadata_members"] = [
                Path(i.filename).name
                for i in infos
                if any(
                    token in Path(i.filename).name.lower()
                    for token in ("readme", "manifest", "metadata", "about", "source")
                )
            ][:50]
            result["source_provenance_verified"] = False
            result["source_provenance_note"] = (
                "Archive metadata alone cannot prove who supplied the file."
            )
        return result
    except (OSError, zipfile.BadZipFile) as exc:
        return {
            "exists": True,
            "basename": archive.name,
            "status": f"archive_read_error:{type(exc).__name__}",
        }


def main() -> int:
    print("=== READ-ONLY LOG TRIAGE ===")
    for name in ("market_scanner.log", "market_analyzer.log"):
        report = analyze_log(PROJECT_DIR / name)
        print(
            "LOG_SUMMARY "
            + json.dumps(
                {k: v for k, v in report.items() if k != "samples"},
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        for sample in report.get("samples", []):
            print(
                "LOG_SAMPLE "
                + json.dumps(
                    {"file": name, **sample}, ensure_ascii=False, sort_keys=True
                )
            )
    print("=== HISTORY EXPORT INSPECTION ===")
    print(
        "ARCHIVE_SUMMARY "
        + json.dumps(inspect_archive(), ensure_ascii=False, sort_keys=True)
    )
    print("READ_ONLY_DIAGNOSTICS=YES")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
