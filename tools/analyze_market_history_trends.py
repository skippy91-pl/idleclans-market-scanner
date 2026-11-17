#!/usr/bin/env python3
"""Offline descriptive analysis of aggregated IdleClans market-history CSV data."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REQUIRED = {"item_id", "timestamp_utc", "average_price", "trade_volume"}


def parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp_utc jest puste.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Niepoprawny timestamp_utc: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp_utc musi zawierać strefę czasową: {value!r}")
    return parsed.astimezone(UTC)


def number(value, field):
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Niepoprawna wartość {field}: {value!r}") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{field} musi być skończona i nieujemna: {value!r}")
    return parsed


def load_history(path: Path):
    """Load normalized CSV/CSV.GZ through a typed Polars lazy pipeline."""
    try:
        import polars as pl
    except ImportError as exc:
        raise ImportError(
            "Analiza historii wymaga opcjonalnego pakietu Polars. "
            "Zainstaluj go poleceniem: pip install -r requirements-offline.txt"
        ) from exc

    scan_options: dict[str, Any] = {
        "infer_schema": False,
        "encoding": "utf8",
    }
    try:
        opener = gzip.open if path.name.lower().endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", newline="") as stream:
            raw_header = next(csv.reader(stream), [])
        if not raw_header:
            raise ValueError("CSV nie zawiera nagłówka.")
        # Positional overrides keep every column as text and work whether the
        # CSV parser exposes the BOM as part of the first header name or not.
        scan_options["schema_overrides"] = [pl.String] * len(raw_header)

        source = pl.scan_csv(path, **scan_options)
        raw_names = source.collect_schema().names()
        if not raw_names:
            raise ValueError("CSV nie zawiera nagłówka.")
        names = [name.removeprefix("\\ufeff") for name in raw_names]
        if names != raw_names:
            source = source.rename({
                raw_name: name
                for raw_name, name in zip(raw_names, names, strict=True)
                if raw_name != name
            })
        missing = REQUIRED - set(names)
        if missing:
            raise ValueError("Brak wymaganych kolumn: " + ", ".join(sorted(missing)))
        if len(names) != len(set(names)):
            raise ValueError("CSV zawiera zduplikowane nazwy kolumn.")

        source = source.with_row_index("_source_row", offset=2).with_columns(
            pl.col("item_id").str.strip_chars().alias("_raw_item_id"),
            pl.col("timestamp_utc").str.strip_chars().alias("_raw_timestamp"),
            pl.col("average_price").cast(pl.Float64, strict=False).alias("_average"),
            pl.col("trade_volume").cast(pl.Float64, strict=False).alias("_volume"),
        ).with_columns(
            pl.col("_raw_item_id").cast(pl.Int64, strict=False).alias("item_id"),
            pl.col("_raw_timestamp")
            .str.replace(r"Z$", "+00:00")
            .str.replace(r"([+-][0-9]{2})([0-9]{2})$", "$1:$2")
            .str.to_datetime(time_zone="UTC", strict=False)
            .alias("timestamp"),
            pl.col("item_name").fill_null("").str.strip_chars().alias("_item_name")
            if "item_name" in names
            else pl.lit("").alias("_item_name"),
            pl.col("_raw_timestamp")
            .str.contains(r"(?:Z|[+-][0-9]{2}(?::?[0-9]{2})?)$")
            .alias("_has_timezone"),
        ).with_columns(
            (
                pl.col("_raw_item_id").str.contains(r"^[0-9]+$")
                & pl.col("item_id").is_not_null()
            ).fill_null(False).alias("_valid_id"),
            (
                pl.col("_has_timezone") & pl.col("timestamp").is_not_null()
            ).fill_null(False).alias("_valid_timestamp"),
            (
                pl.col("_average").is_not_null()
                & pl.col("_average").is_finite()
                & (pl.col("_average") >= 0)
            ).fill_null(False).alias("_valid_average"),
            (
                pl.col("_volume").is_not_null()
                & pl.col("_volume").is_finite()
                & (pl.col("_volume") >= 0)
            ).fill_null(False).alias("_valid_volume"),
        )

        valid_columns = [
            "_valid_id",
            "_valid_timestamp",
            "_valid_average",
            "_valid_volume",
        ]
        invalid = (
            source.filter(~pl.all_horizontal([pl.col(name) for name in valid_columns]))
            .select(
                "_source_row",
                "_raw_item_id",
                "_raw_timestamp",
                "_average",
                "_volume",
                *valid_columns,
            )
            .limit(1)
            .collect(engine="streaming")
        )
        if invalid.height:
            row = invalid.row(0, named=True)
            line = row["_source_row"]
            if not row["_valid_id"]:
                detail = f"Niepoprawny item_id: {row['_raw_item_id']!r}"
            elif not row["_valid_timestamp"]:
                detail = (
                    "timestamp_utc musi zawierać strefę czasową lub mieć poprawny format: "
                    f"{row['_raw_timestamp']!r}"
                )
            elif not row["_valid_average"]:
                detail = (
                    "average_price musi być skończona i nieujemna: "
                    f"{row['_average']!r}"
                )
            else:
                detail = (
                    "trade_volume musi być skończona i nieujemna: "
                    f"{row['_volume']!r}"
                )
            raise ValueError(f"{path}, wiersz {line}: {detail}")

        selected = (
            source.select(
                "item_id",
                pl.when(pl.col("_item_name") == "")
                .then(pl.concat_str([pl.lit("Item #"), pl.col("item_id").cast(pl.String)]))
                .otherwise(pl.col("_item_name"))
                .alias("item_name"),
                "timestamp",
                pl.col("_average").alias("average_price"),
                pl.col("_volume").alias("trade_volume"),
                "_source_row",
            )
            .unique(subset=["item_id", "timestamp"], keep="last")
            .sort(["item_id", "timestamp"])
            .collect(engine="streaming")
        )
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Nie można odczytać CSV {path}: {exc}") from exc

    if selected.is_empty():
        raise ValueError("CSV nie zawiera punktów historii.")
    return [
        {
            "item_id": int(row["item_id"]),
            "item_name": row["item_name"],
            "timestamp": parse_timestamp(row["timestamp"].isoformat()),
            "average_price": number(row["average_price"], "average_price"),
            "trade_volume": number(row["trade_volume"], "trade_volume"),
        }
        for row in selected.iter_rows(named=True)
    ]


def pct_change(start, end):
    if start is None or end is None or start <= 0:
        return None
    return (end - start) / start * 100.0


def stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else ""


def distribution(values):
    values = sorted(values)
    if not values:
        return {
            "count": 0,
            "median_pct": None,
            "p25_pct": None,
            "p75_pct": None,
            "positive_count": 0,
            "negative_count": 0,
            "flat_count": 0,
        }

    def quantile(p):
        pos = (len(values) - 1) * p
        low, high = math.floor(pos), math.ceil(pos)
        return values[low] + (values[high] - values[low]) * (pos - low)

    return {
        "count": len(values),
        "median_pct": statistics.median(values),
        "p25_pct": quantile(0.25),
        "p75_pct": quantile(0.75),
        "positive_count": sum(v > 0 for v in values),
        "negative_count": sum(v < 0 for v in values),
        "flat_count": sum(v == 0 for v in values),
    }


def summarize(rows):
    if not rows:
        raise ValueError("Brak punktów historii.")
    dates = sorted({r["timestamp"] for r in rows})
    start, end = dates[0], dates[-1]
    anchor_13w, anchor_52w = end - timedelta(weeks=13), start
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["item_id"]].append(row)
    summaries = []

    for item_id, points in sorted(grouped.items()):
        points.sort(key=lambda r: r["timestamp"])
        first, last = points[0], points[-1]
        exact = {r["timestamp"]: r for r in points}
        p13_start, p13_end = exact.get(anchor_13w), exact.get(end)
        p52_start, p52_end = exact.get(anchor_52w), exact.get(end)
        moves, up, down, flat = [], 0, 0, 0
        # Adjacent observations use shifted slices that intentionally differ in length.
        for before, after in zip(points, points[1:], strict=False):
            move = pct_change(before["average_price"], after["average_price"])
            if move is None:
                continue
            moves.append(abs(move))
            up += move > 0
            down += move < 0
            flat += move == 0

        summaries.append(
            {
                "item_id": item_id,
                "item_name": last["item_name"],
                "observation_count": len(points),
                "first_timestamp_utc": stamp(first["timestamp"]),
                "last_timestamp_utc": stamp(last["timestamp"]),
                "observed_span_days": (last["timestamp"] - first["timestamp"]).days,
                "latest_point_age_days": (end - last["timestamp"]).days,
                "first_average_price": first["average_price"],
                "last_average_price": last["average_price"],
                "observed_span_change_pct": pct_change(
                    first["average_price"], last["average_price"]
                ),
                "average_price_13w_start": p13_start["average_price"]
                if p13_start
                else None,
                "average_price_13w_end": p13_end["average_price"] if p13_end else None,
                "change_13w_pct": pct_change(
                    p13_start["average_price"], p13_end["average_price"]
                )
                if p13_start and p13_end
                else None,
                "average_price_52w_start": p52_start["average_price"]
                if p52_start
                else None,
                "average_price_52w_end": p52_end["average_price"] if p52_end else None,
                "change_52w_pct": pct_change(
                    p52_start["average_price"], p52_end["average_price"]
                )
                if p52_start and p52_end
                else None,
                "has_exact_13w_endpoints": bool(p13_start and p13_end),
                "has_exact_52w_endpoints": bool(p52_start and p52_end),
                "positive_observed_steps": up,
                "negative_observed_steps": down,
                "unchanged_observed_steps": flat,
                "median_abs_observed_step_change_pct": statistics.median(moves)
                if moves
                else None,
                "median_observed_trade_volume": statistics.median(
                    r["trade_volume"] for r in points
                ),
                "last_observed_trade_volume": last["trade_volume"],
                "sum_observed_trade_volume": sum(r["trade_volume"] for r in points),
            }
        )

    # Adjacent dates use shifted slices that intentionally differ in length.
    gaps = Counter((b - a).days for a, b in zip(dates, dates[1:], strict=False))
    changes_13w = [
        r["change_13w_pct"] for r in summaries if r["change_13w_pct"] is not None
    ]
    changes_52w = [
        r["change_52w_pct"] for r in summaries if r["change_52w_pct"] is not None
    ]
    meta = {
        "source_description": "Aggregated API history observations; not transaction-level data.",
        "input_rows": len(rows),
        "item_count": len(grouped),
        "distinct_timestamps": len(dates),
        "first_timestamp_utc": stamp(start),
        "last_timestamp_utc": stamp(end),
        "observed_period_days": (end - start).days,
        "timestamp_gap_days_counts": {str(k): v for k, v in sorted(gaps.items())},
        "items_with_exact_13w_endpoints": sum(
            r["has_exact_13w_endpoints"] for r in summaries
        ),
        "items_with_exact_52w_endpoints": sum(
            r["has_exact_52w_endpoints"] for r in summaries
        ),
        "change_13w_pct_distribution": distribution(changes_13w),
        "change_52w_pct_distribution": distribution(changes_52w),
        "missing_buckets_note": "The API omits buckets without trades. A missing item/timestamp pair is not automatically a failed data collection.",
    }
    return meta, summaries


def render_report(meta, summaries, source_name):
    def pct(value):
        return "n/d" if value is None else f"{value:+.1f}%"

    def price(value):
        return "n/d" if value is None else f"{value:,.2f}".replace(",", " ")

    lines = [
        "# Raport trendów cenowych IdleClans",
        "",
        f"Źródło: {source_name}. Analiza wygenerowana lokalnie i offline.",
        "",
        "## Zakres danych",
        "",
        f"- Przedmioty: **{meta['item_count']}**",
        f"- Punkty obserwacji: **{meta['input_rows']}**",
        f"- Daty obserwacji: **{meta['distinct_timestamps']}**",
        f"- Zakres UTC: **{meta['first_timestamp_utc']} – {meta['last_timestamp_utc']}**",
        f"- Długość zakresu: **{meta['observed_period_days']} dni**",
        f"- Przedmioty z dokładnymi punktami krańcowymi 13 tygodni: **{meta['items_with_exact_13w_endpoints']}**",
        f"- Przedmioty z dokładnymi punktami na obu końcach dostępnego zakresu: **{meta['items_with_exact_52w_endpoints']}**",
        "",
        "## Rozkład zmian średniej ceny",
        "",
        "Zmianę liczymy wyłącznie między punktami na dokładnych timestampach granicznych. Brakujących punktów nie interpolujemy.",
        "",
    ]
    for label, key in (
        ("13 tygodni", "change_13w_pct_distribution"),
        ("Pełny dostępny zakres (~52 tygodnie)", "change_52w_pct_distribution"),
    ):
        d = meta[key]
        lines.extend(
            [
                f"### {label}",
                "",
                f"- Porównywalne przedmioty: {d['count']}",
                f"- Mediana zmiany: {pct(d['median_pct'])}",
                f"- P25 / P75: {pct(d['p25_pct'])} / {pct(d['p75_pct'])}",
                f"- Wzrost / spadek / bez zmiany: {d['positive_count']} / {d['negative_count']} / {d['flat_count']}",
                "",
            ]
        )

    for title, key, start_col, end_col, reverse in (
        (
            "Największe wzrosty w 13 tygodni",
            "change_13w_pct",
            "average_price_13w_start",
            "average_price_13w_end",
            True,
        ),
        (
            "Największe spadki w 13 tygodni",
            "change_13w_pct",
            "average_price_13w_start",
            "average_price_13w_end",
            False,
        ),
        (
            "Największe wzrosty w pełnym dostępnym zakresie",
            "change_52w_pct",
            "average_price_52w_start",
            "average_price_52w_end",
            True,
        ),
        (
            "Największe spadki w pełnym dostępnym zakresie",
            "change_52w_pct",
            "average_price_52w_start",
            "average_price_52w_end",
            False,
        ),
    ):
        chosen = [r for r in summaries if r[key] is not None]
        chosen.sort(key=lambda r: (r[key], r["item_name"].casefold()), reverse=reverse)
        lines.extend(
            [
                f"## {title}",
                "",
                "| Przedmiot | ID | Zmiana | Cena startowa | Cena końcowa | Punkty historii |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for row in chosen[:10]:
            safe_name = row["item_name"].replace("|", "\\|")
            lines.append(
                f"| {safe_name} | {row['item_id']} | {pct(row[key])} | "
                f"{price(row[start_col])} | {price(row[end_col])} | {row['observation_count']} |"
            )
        if not chosen:
            lines.append("| Brak porównywalnych punktów | | | | | |")
        lines.append("")

    lines.extend(
        [
            "## Ograniczenia interpretacji",
            "",
            "- Endpoint zwraca zagregowane obserwacje, a nie każdą transakcję ani historyczne migawki ofert kupna.",
            "- API pomija kubełki bez transakcji. Brak rekordu w danym timestampie nie dowodzi błędu pobrania.",
            "- Zmiana średniej ceny nie jest zrealizowanym zyskiem i nie potwierdza, że przedmiot można było kupić lub sprzedać po tej cenie.",
            "- Dane nie zawierają historycznej najwyższej oferty kupna; raport nie wylicza spreadu ani opłacalności arbitrażu.",
            "- Skrajne procenty mogą wynikać z niskiej ceny początkowej. Sprawdź cenę, wolumen oraz liczbę obserwacji.",
            "- To analiza opisowa, nie rekomendacja handlowa ani backtest rankingu scannera.",
            "",
            "## Metodologia",
            "",
            "- Okno 13-tygodniowe: dokładny punkt global_end minus 91 dni i dokładny ostatni timestamp zbioru.",
            "- Pełny dostępny zakres: dokładne punkty na pierwszym i ostatnim timestampie zbioru (w tym zbiorze 364 dni).",
            "- Jeśli przedmiot nie ma obu punktów granicznych, zmiana dla tego okresu pozostaje pusta.",
            "- Zmiany między sąsiednimi obserwacjami nie są nazywane zmianami tygodniowymi, bo odstępy mogą być dłuższe.",
            "",
        ]
    )
    return "\n".join(lines)


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Offline opisowa analiza trendów z historii cen IdleClans."
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Znormalizowana historia CSV lub CSV.GZ.",
    )
    parser.add_argument(
        "--output-dir", required=True, type=Path, help="Katalog raportów wyjściowych."
    )
    args = parser.parse_args(argv)
    try:
        rows = load_history(args.input)
        meta, summaries = summarize(rows)
        meta["input_file"] = args.input.name
        args.output_dir.mkdir(parents=True, exist_ok=True)
        write_csv(args.output_dir / "market_history_trends_by_item.csv", summaries)
        (args.output_dir / "market_history_trends_summary.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (args.output_dir / "market_history_trends_report.md").write_text(
            render_report(meta, summaries, args.input.name), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "items": meta["item_count"],
                    "points": meta["input_rows"],
                    "report_dir": str(args.output_dir),
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (OSError, ValueError, csv.Error, ImportError) as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
