#!/usr/bin/env python3
"""Add item names to saved market-history CSV reports using a local metadata file.

This tool is deliberately offline: it never calls the IdleClans API. Download or
archive metadata separately, then pass that file with --metadata. Input CSV/CSV.GZ
files are preserved; named CSV files and a reproducibility report are written to
--output-dir.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize_item_id(value: Any) -> str | None:
    """Normalize CSV/API identifiers without silently accepting fractional IDs."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\+?\d+", text):
        return str(int(text))
    # CSV libraries may render an integer-like value as "12.0".
    match = re.fullmatch(r"\+?(\d+)\.0+", text)
    if match:
        return str(int(match.group(1)))
    return None


def load_catalog(metadata_path: Path) -> tuple[dict[str, str], str, int]:
    raw = metadata_path.read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Nie można odczytać JSON metadanych: {exc}") from exc

    if not isinstance(payload, list):
        raise ValueError("Metadane muszą być listą rekordów z polami 'id' i 'name'.")

    catalog: dict[str, str] = {}
    seen_ids: set[str] = set()
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ValueError(f"Metadane: rekord {index} nie jest obiektem JSON.")
        item_id = normalize_item_id(item.get("id"))
        if item_id is None:
            raise ValueError(f"Metadane: niepoprawne ID w rekordzie {index}.")
        if item_id in seen_ids:
            raise ValueError(f"Metadane zawierają zduplikowane ID: {item_id}.")
        seen_ids.add(item_id)
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        catalog[item_id] = name.strip()

    return catalog, hashlib.sha256(raw).hexdigest(), len(payload)


def open_csv_text(path: Path):
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, mode="rt", encoding="utf-8-sig", newline="")
    return path.open(mode="r", encoding="utf-8-sig", newline="")


def output_name_for(input_path: Path) -> str:
    name = input_path.name
    if name.lower().endswith(".csv.gz"):
        name = name[:-7]
    elif name.lower().endswith(".csv"):
        name = name[:-4]
    return f"{name}_named.csv"


def enrich_csv(
    input_path: Path, output_path: Path, catalog: dict[str, str]
) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"Nie znaleziono pliku wejściowego: {input_path}")

    with open_csv_text(input_path) as source:
        reader = csv.DictReader(source)
        original_fields = reader.fieldnames
        if not original_fields or "item_id" not in original_fields:
            raise ValueError(f"{input_path}: brak wymaganej kolumny 'item_id'.")
        if len(set(original_fields)) != len(original_fields):
            raise ValueError(f"{input_path}: zduplikowane nagłówki CSV.")

        # Replace an older item_name rather than creating duplicate columns.
        output_fields = [field for field in original_fields if field != "item_name"]
        item_index = output_fields.index("item_id")
        output_fields.insert(item_index + 1, "item_name")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{output_path.name}.", suffix=".tmp", dir=output_path.parent
        )
        os.close(fd)
        rows = 0
        rows_with_fallback_name = 0
        unmatched_ids: set[str] = set()
        unique_ids: set[str] = set()

        try:
            with open(temp_name, "w", encoding="utf-8-sig", newline="") as target:
                writer = csv.DictWriter(
                    target, fieldnames=output_fields, extrasaction="ignore"
                )
                writer.writeheader()
                for row in reader:
                    if None in row:
                        raise ValueError(
                            f"{input_path}: wiersz {rows + 2} ma nadmiarowe kolumny."
                        )
                    normalized_id = normalize_item_id(row.get("item_id"))
                    if normalized_id is not None:
                        unique_ids.add(normalized_id)
                    name = (
                        catalog.get(normalized_id)
                        if normalized_id is not None
                        else None
                    )
                    if not name:
                        rows_with_fallback_name += 1
                        if normalized_id is not None:
                            unmatched_ids.add(normalized_id)
                        name = (
                            f"Item #{normalized_id}"
                            if normalized_id is not None
                            else "Unknown item"
                        )
                    clean_row = {
                        field: row.get(field, "")
                        for field in original_fields
                        if field != "item_name"
                    }
                    clean_row["item_name"] = name
                    writer.writerow(
                        {field: clean_row.get(field, "") for field in output_fields}
                    )
                    rows += 1
            os.replace(temp_name, output_path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    return {
        "input_file": str(input_path),
        "input_sha256": sha256_file(input_path),
        "output_file": str(output_path),
        "output_sha256": sha256_file(output_path),
        "rows": rows,
        "unique_item_ids": len(unique_ids),
        "rows_with_fallback_name": rows_with_fallback_name,
        "unmatched_item_ids": sorted(unmatched_ids, key=int),
        "output_columns": output_fields,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline: wzbogaca raporty CSV historii rynku o nazwy z lokalnych metadanych."
    )
    parser.add_argument(
        "--metadata",
        required=True,
        type=Path,
        help="Lokalny JSON z listą rekordów id/name.",
    )
    parser.add_argument(
        "--input",
        required=True,
        action="append",
        type=Path,
        help="CSV lub CSV.GZ do wzbogacenia; podaj argument wielokrotnie dla kolejnych plików.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Katalog na wygenerowane raporty.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Ścieżka raportu JSON (domyślnie item_metadata_enrichment_report.json w output-dir).",
    )
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        catalog, metadata_sha256, metadata_records = load_catalog(args.metadata)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        output_paths = [args.output_dir / output_name_for(path) for path in args.input]
        if len(set(path.resolve() for path in output_paths)) != len(output_paths):
            raise ValueError(
                "Nazwy plików wyjściowych kolidują; podaj pliki wejściowe o różnych nazwach."
            )

        results = []
        for input_path, output_path in zip(args.input, output_paths, strict=True):
            result = enrich_csv(input_path, output_path, catalog)
            results.append(result)
            print(
                f"{input_path}: {result['rows']} wierszy, "
                f"{result['rows_with_fallback_name']} wierszy bez nazwy w katalogu"
            )

        report_path = args.report or (
            args.output_dir / "item_metadata_enrichment_report.json"
        )
        report = {
            "metadata_file": str(args.metadata),
            "metadata_sha256": metadata_sha256,
            "metadata_records": metadata_records,
            "metadata_ids_with_nonempty_name": len(catalog),
            "network_access": False,
            "generated_files": results,
        }
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"Raport: {report_path}")
        return 0
    except (OSError, ValueError, csv.Error, json.JSONDecodeError) as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
