"""Production market scanner and Discord opportunity notifier."""

import json
import math
import os
import sqlite3
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

from idleclans_market_flipper.sqlite_utils import (
    connect_sqlite,
    market_history_db_path,
    reclaim_incremental_space,
)

PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
UPTIME_KUMA_PUSH_URL = os.getenv("UPTIME_KUMA_MARKET_SCANNER_PUSH_URL")

MIN_PROFIT_MARGIN_PCT = float(os.getenv("MIN_PROFIT_MARGIN_PCT", "8.0"))
MIN_BUY_PRICE = int(os.getenv("MIN_BUY_PRICE", "50"))
MIN_DAILY_VOLUME = int(os.getenv("MIN_DAILY_VOLUME", "10"))
MEGA_FLIP_MARGIN_PCT = float(os.getenv("MEGA_FLIP_MARGIN_PCT", "20.0"))

BASE_URL = "https://query.idleclans.com"
STATE_FILE = PROJECT_DIR / "scanner_state.json"
DB_FILE = market_history_db_path(PROJECT_DIR)
MIN_HISTORY_POINTS = 3
ANTI_PUMP_MULTIPLIER = 1.6
MAX_DEPTH_SNAPSHOT_ITEMS = 5
DEPTH_REQUEST_TIMEOUT_SECONDS = 5


def init_db():
    """Inicjalizuje bazę SQLite."""
    with connect_sqlite(DB_FILE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                lowest_sell INTEGER,
                avg_24h REAL,
                volume_24h INTEGER
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS market_depth_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_at_utc TEXT NOT NULL,
                item_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                source_rank INTEGER NOT NULL,
                candidate_buy_price REAL NOT NULL,
                avg_24h_price REAL NOT NULL,
                avg_7d_price REAL NOT NULL,
                tax_pct REAL NOT NULL,
                estimated_profit_per_item REAL NOT NULL,
                estimated_margin_pct REAL NOT NULL,
                volume_24h REAL NOT NULL,
                top1_sell_price REAL,
                top1_sell_amount REAL,
                top1_buy_price REAL,
                top1_buy_amount REAL,
                spread_pct REAL,
                sell_depth_5_volume REAL,
                sell_depth_5_cost REAL,
                buy_depth_5_volume REAL,
                buy_depth_5_value REAL,
                depth_status TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_market_depth_observed_item
            ON market_depth_snapshots (observed_at_utc, item_id)
        """)
        deleted_snapshots = conn.execute("""
            DELETE FROM market_depth_snapshots
            WHERE julianday(observed_at_utc) < julianday('now', '-30 days')
        """).rowcount
    if deleted_snapshots > 0:
        with connect_sqlite(DB_FILE) as maintenance_conn:
            reclaim_incremental_space(maintenance_conn)


def save_snapshot_to_db(market_data, volumes):
    """Zapisuje migawkę; brakujące ceny pozostają NULL, nie są udawane jako zero."""
    try:
        now_iso = datetime.now(UTC).isoformat()
        records = []

        for item in market_data:
            item_id = item.get("itemId")
            if item_id is None:
                continue

            lowest = item.get("lowestSellPrice")
            average = item.get("dailyAveragePrice")
            volume = volumes.get(int(item_id))

            lowest = lowest if is_positive_number(lowest) else None
            average = average if is_positive_number(average) else None
            volume = int(volume) if is_nonnegative_number(volume) else None

            records.append((int(item_id), now_iso, lowest, average, volume))

        with connect_sqlite(DB_FILE) as conn:
            conn.executemany("""
                INSERT INTO price_history
                    (item_id, timestamp, lowest_sell, avg_24h, volume_24h)
                VALUES (?, ?, ?, ?, ?)
            """, records)
            deleted_history_rows = conn.execute("""
                DELETE FROM price_history
                WHERE julianday(timestamp) < julianday('now', '-30 days')
            """).rowcount
    except Exception as exc:
        print(f"⚠️ Błąd zapisu do SQLite: {type(exc).__name__}: {exc}")
        return

    # Maintenance is deliberately outside the INSERT error handler: a failed
    # checkpoint must not be reported as a failed snapshot write.
    if deleted_history_rows > 0:
        with connect_sqlite(DB_FILE) as maintenance_conn:
            reclaim_incremental_space(maintenance_conn)

    print(f"💾 Zapisano migawkę rynku: {len(records)} rekordów.")


def is_positive_number(value):
    try:
        number = float(value)
        return math.isfinite(number) and number > 0
    except (TypeError, ValueError):
        return False


def is_nonnegative_number(value):
    try:
        number = float(value)
        return math.isfinite(number) and number >= 0
    except (TypeError, ValueError):
        return False


def _empty_market_depth_snapshot(status):
    return {
        "top1_sell_price": None,
        "top1_sell_amount": None,
        "top1_buy_price": None,
        "top1_buy_amount": None,
        "spread_pct": None,
        "sell_depth_5_volume": None,
        "sell_depth_5_cost": None,
        "buy_depth_5_volume": None,
        "buy_depth_5_value": None,
        "depth_status": status,
    }


def _parse_market_offer_levels(raw_offers, *, reverse):
    offers = []
    for offer in raw_offers:
        if not isinstance(offer, dict):
            continue
        price = offer.get("key")
        amount = offer.get("value")
        if not is_positive_number(price) or not is_positive_number(amount):
            continue
        offers.append({
            "price": float(price),
            "amount": float(amount),
        })
    return sorted(offers, key=lambda offer: offer["price"], reverse=reverse)


def parse_market_depth_payload(payload):
    """Parse API order levels where key=price and value=amount."""
    empty = _empty_market_depth_snapshot("invalid_payload")
    if not isinstance(payload, dict):
        return empty

    raw_sell = payload.get("lowestSellPricesWithVolume")
    raw_buy = payload.get("highestBuyPricesWithVolume")
    if not isinstance(raw_sell, list) or not isinstance(raw_buy, list):
        return empty

    sell_offers = _parse_market_offer_levels(raw_sell, reverse=False)
    buy_offers = _parse_market_offer_levels(raw_buy, reverse=True)
    if (raw_sell and not sell_offers) or (raw_buy and not buy_offers):
        return empty

    if sell_offers and buy_offers:
        status = "ok"
    elif sell_offers or buy_offers:
        status = "partial"
    else:
        status = "empty"

    result = _empty_market_depth_snapshot(status)
    if sell_offers:
        result["top1_sell_price"] = sell_offers[0]["price"]
        result["top1_sell_amount"] = sell_offers[0]["amount"]
        sell_top5 = sell_offers[:5]
        result["sell_depth_5_volume"] = sum(offer["amount"] for offer in sell_top5)
        result["sell_depth_5_cost"] = sum(
            offer["price"] * offer["amount"] for offer in sell_top5
        )

    if buy_offers:
        result["top1_buy_price"] = buy_offers[0]["price"]
        result["top1_buy_amount"] = buy_offers[0]["amount"]
        buy_top5 = buy_offers[:5]
        result["buy_depth_5_volume"] = sum(offer["amount"] for offer in buy_top5)
        result["buy_depth_5_value"] = sum(
            offer["price"] * offer["amount"] for offer in buy_top5
        )

    if sell_offers and buy_offers:
        ask = sell_offers[0]["price"]
        bid = buy_offers[0]["price"]
        result["spread_pct"] = ((ask - bid) / ask) * 100.0

    return result


def fetch_market_depth_snapshot(session, item_id):
    """Fetch one order book using GET only. Caller limits requests per scan."""
    try:
        response = session.get(
            f"{BASE_URL}/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
            timeout=DEPTH_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException:
        return _empty_market_depth_snapshot("request_error")

    try:
        payload = response.json()
    except (ValueError, TypeError):
        return _empty_market_depth_snapshot("invalid_payload")
    return parse_market_depth_payload(payload)


def save_market_depth_snapshots(records):
    """Persist candidate model inputs and observed top-five order-book depth."""
    if not records:
        return

    columns = (
        "observed_at_utc", "item_id", "item_name", "source_rank",
        "candidate_buy_price", "avg_24h_price", "avg_7d_price", "tax_pct",
        "estimated_profit_per_item", "estimated_margin_pct", "volume_24h",
        "top1_sell_price", "top1_sell_amount", "top1_buy_price", "top1_buy_amount",
        "spread_pct", "sell_depth_5_volume", "sell_depth_5_cost",
        "buy_depth_5_volume", "buy_depth_5_value", "depth_status",
    )
    rows = [tuple(record.get(column) for column in columns) for record in records]
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(columns)

    try:
        with connect_sqlite(DB_FILE) as conn:
            conn.executemany(
                f"INSERT INTO market_depth_snapshots ({column_sql}) VALUES ({placeholders})",
                rows,
            )
        print(f"💾 Zapisano snapshoty głębokości rynku: {len(rows)}.")
    except (sqlite3.Error, TypeError, ValueError) as exc:
        # Telemetry must not suppress the main scanner alert.
        print(f"⚠️ Nie zapisano snapshotów głębokości rynku: {type(exc).__name__}: {exc}")


def send_push_to_uptime_kuma():
    if not UPTIME_KUMA_PUSH_URL:
        return

    try:
        with urllib.request.urlopen(UPTIME_KUMA_PUSH_URL, timeout=10) as response:
            status = getattr(response, "status", 200)
            if not 200 <= status < 300:
                raise RuntimeError(f"HTTP {status}")
        print("🟢 Sygnał PUSH wysłany do Uptime Kuma.")
    except Exception as exc:
        print(f"⚠️ Błąd PUSH do Uptime Kuma: {type(exc).__name__}: {exc}")


def get_market_tax(session):
    """Zwraca potwierdzony podatek; przy błędzie zatrzymuje skan."""
    response = session.get(
        f"{BASE_URL}/api/Configuration/market-settings", timeout=10
    )
    response.raise_for_status()
    data = response.json()

    if not isinstance(data, dict) or "sellTaxPercentage" not in data:
        raise RuntimeError("API nie zwróciło pola sellTaxPercentage.")

    tax_pct = data["sellTaxPercentage"]
    if not is_nonnegative_number(tax_pct) or float(tax_pct) > 100:
        raise RuntimeError(f"Nieprawidłowa wartość sellTaxPercentage: {tax_pct!r}")

    return float(tax_pct)


def get_all_items_catalog(session):
    response = session.get(f"{BASE_URL}/api/Items/metadata", timeout=10)
    response.raise_for_status()
    data = response.json()

    if not isinstance(data, list) or not data:
        raise RuntimeError("API katalogu zwróciło nieprawidłową lub pustą listę.")

    catalog = {}
    for item in data:
        if isinstance(item, dict) and isinstance(item.get("id"), int):
            catalog[item["id"]] = item

    if not catalog:
        raise RuntimeError("Katalog nie zawiera poprawnych identyfikatorów.")
    try:
        persist_items_catalog(catalog)
    except (OSError, sqlite3.Error) as exc:
        print(f"⚠️ Nie udało się zsynchronizować katalogu HELM: {exc}")
    return catalog


def persist_items_catalog(catalog, path=None):
    """Publish validated metadata to HELM's shared cache in one SQLite transaction."""
    cache_path = Path(path or os.getenv("IDLECLANS_CACHE_DB", "/var/lib/idleclans/cache.sqlite"))
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).isoformat()
    with sqlite3.connect(cache_path, timeout=5.0) as connection:
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("""CREATE TABLE IF NOT EXISTS helm_item_catalog (
            item_id INTEGER PRIMARY KEY, item_name TEXT NOT NULL, tradeable INTEGER NULL,
            discontinued INTEGER NULL, updated_at TEXT NOT NULL)""")
        connection.execute("BEGIN IMMEDIATE")
        connection.executemany(
            "INSERT INTO helm_item_catalog(item_id,item_name,tradeable,discontinued,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(item_id) DO UPDATE SET item_name=excluded.item_name,tradeable=excluded.tradeable,discontinued=excluded.discontinued,updated_at=excluded.updated_at",
            [(int(item_id), str(item.get("name") or f"Item #{item_id}"),
              int(item["tradeable"]) if isinstance(item.get("tradeable"), bool) else None,
              int(item["discontinued"]) if isinstance(item.get("discontinued"), bool) else None,
              timestamp) for item_id, item in catalog.items()],
        )


def get_market_volumes(session):
    """Pobiera wolumeny; błąd endpointu nie jest zamieniany na pusty słownik."""
    response = session.get(
        f"{BASE_URL}/api/PlayerMarket/items/prices/summary?period=1d",
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    volumes = {}

    if isinstance(data, dict):
        for item_id_text, info in data.items():
            try:
                item_id = int(item_id_text)
            except (TypeError, ValueError):
                continue
            if not isinstance(info, dict):
                continue
            volume = info.get("tradeVolume")
            if is_nonnegative_number(volume):
                volumes[item_id] = float(volume)
    elif isinstance(data, list):
        for info in data:
            if not isinstance(info, dict):
                continue
            item_id = info.get("itemId")
            volume = info.get("tradeVolume")
            if item_id is not None and is_nonnegative_number(volume):
                volumes[int(item_id)] = float(volume)
    else:
        raise RuntimeError("Nieznany format odpowiedzi endpointu wolumenu.")

    if not volumes:
        raise RuntimeError("Endpoint wolumenu nie zwrócił żadnych poprawnych danych.")
    return volumes


def get_7d_price_averages(session):
    """
    Liczy średnią 7d ważoną tradeVolume z rekordów averagePrice.
    Wymaga co najmniej MIN_HISTORY_POINTS prawidłowych rekordów na przedmiot.
    """
    response = session.get(
        f"{BASE_URL}/api/PlayerMarket/items/prices/history?period=7d",
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    grouped = {}

    if isinstance(data, dict):
        for item_id_text, entries in data.items():
            try:
                item_id = int(item_id_text)
            except (TypeError, ValueError):
                continue
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                price = entry.get("averagePrice")
                volume = entry.get("tradeVolume")
                if is_positive_number(price) and is_positive_number(volume):
                    grouped.setdefault(item_id, []).append(
                        (float(price), float(volume))
                    )

    elif isinstance(data, list):
        for entry in data:
            if not isinstance(entry, dict):
                continue
            item_id = entry.get("itemId")
            price = entry.get("averagePrice")
            volume = entry.get("tradeVolume")
            if (
                item_id is not None
                and is_positive_number(price)
                and is_positive_number(volume)
            ):
                grouped.setdefault(int(item_id), []).append(
                    (float(price), float(volume))
                )
    else:
        raise RuntimeError("Nieznany format odpowiedzi historii 7d.")

    averages = {}
    for item_id, points in grouped.items():
        if len(points) < MIN_HISTORY_POINTS:
            continue
        total_volume = sum(volume for _, volume in points)
        if total_volume <= 0:
            continue
        averages[item_id] = (
            sum(price * volume for price, volume in points) / total_volume
        )

    if not averages:
        raise RuntimeError(
            "Historia 7d nie zawiera wystarczających poprawnych rekordów averagePrice."
        )
    return averages


def load_previous_state():
    path = Path(STATE_FILE)
    if not path.is_file():
        return {}

    try:
        with path.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
        return state if isinstance(state, dict) else {}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"⚠️ Nie można odczytać stanu skanera: {exc}")
        return {}


def _state_buy_price(state_entry):
    if isinstance(state_entry, dict):
        return state_entry.get("buy_price")
    # Obsługa starszego formatu, w którym wartością była sama cena.
    return state_entry


def _state_profit(state_entry):
    if isinstance(state_entry, dict):
        return state_entry.get("profit_raw")
    # W starym formacie nie zapisywano zysku z poprzedniego alertu.
    return None


def _profit_improved_by_ten_percent(item, previous_entry):
    previous_profit = _state_profit(previous_entry)
    current_profit = item.get("profit_raw", item.get("profit"))
    if not is_positive_number(previous_profit) or not is_positive_number(current_profit):
        return False
    threshold = float(previous_profit) * 1.10
    return float(current_profit) >= threshold or math.isclose(
        float(current_profit), threshold, rel_tol=1e-12
    )


def save_current_state(state):
    """Zapis atomowy, aby przerwanie procesu nie zostawiło połowy pliku."""
    path = Path(STATE_FILE)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    try:
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        return True
    except Exception as exc:
        print(f"⚠️ Błąd zapisu stanu skanera: {type(exc).__name__}: {exc}")
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def calculate_opportunity(
    item_price, item_id, catalog, volumes, averages_7d, tax_pct
):
    """Czyste obliczenia jednej okazji; brak historii oznacza pominięcie."""
    lowest_sell = item_price.get("lowestSellPrice")
    avg_24h = item_price.get("dailyAveragePrice")

    if not is_positive_number(lowest_sell) or not is_positive_number(avg_24h):
        return None

    lowest_sell = float(lowest_sell)
    avg_24h = float(avg_24h)
    volume = volumes.get(item_id, 0)

    if not is_nonnegative_number(volume):
        return None
    volume = float(volume)
    if volume < MIN_DAILY_VOLUME:
        return None
    if lowest_sell < MIN_BUY_PRICE:
        return None
    if not is_nonnegative_number(tax_pct) or float(tax_pct) > 100:
        return None
    tax_pct = float(tax_pct)

    avg_7d = averages_7d.get(item_id)
    if not is_positive_number(avg_7d):
        return None

    if avg_24h > float(avg_7d) * ANTI_PUMP_MULTIPLIER:
        return None

    net_revenue = avg_24h * (1.0 - tax_pct / 100.0)
    profit = net_revenue - lowest_sell
    margin_pct = (profit / lowest_sell) * 100.0

    if margin_pct < MIN_PROFIT_MARGIN_PCT:
        return None

    item_info = catalog.get(item_id, {})
    return {
        "item_id": item_id,
        "name": item_info.get("name", f"Przedmiot #{item_id}"),
        "buy_price": int(lowest_sell) if lowest_sell.is_integer() else lowest_sell,
        "avg_24h": round(avg_24h, 1),
        "avg_7d": round(float(avg_7d), 1),
        "avg_24h_raw": avg_24h,
        "avg_7d_raw": float(avg_7d),
        # Zachowujemy precyzję do rankingu; zaokrąglenie jest wyłącznie prezentacyjne.
        "profit_raw": profit,
        "profit": round(profit, 1),
        "margin_pct": round(margin_pct, 1),
        "margin_pct_raw": margin_pct,
        "volume_24h": int(volume),
        "is_mega_flip": (
            margin_pct >= MEGA_FLIP_MARGIN_PCT
            and volume >= MIN_DAILY_VOLUME * 2
        ),
    }


def scan_all_market_opportunities():
    if not DISCORD_WEBHOOK_URL:
        print("❌ Brak DISCORD_WEBHOOK_URL w pliku .env.")
        return

    try:
        with requests.Session() as session:
            tax_pct = get_market_tax(session)
            catalog = get_all_items_catalog(session)
            volumes = get_market_volumes(session)
            averages_7d = get_7d_price_averages(session)

            response = session.get(
                f"{BASE_URL}/api/PlayerMarket/items/prices/latest"
                "?includeAveragePrice=true",
                timeout=15,
            )
            response.raise_for_status()
            market_data = response.json()

            if not isinstance(market_data, list) or not market_data:
                raise RuntimeError("API cen zwróciło nieprawidłową lub pustą listę.")

            # Dopiero po pobraniu i walidacji wszystkich krytycznych danych zapisujemy migawkę.
            init_db()
            save_snapshot_to_db(market_data, volumes)

            opportunities = []
            for item_price in market_data:
                if not isinstance(item_price, dict):
                    continue
                item_id = item_price.get("itemId")
                if not isinstance(item_id, int):
                    continue
                opportunity = calculate_opportunity(
                    item_price, item_id, catalog, volumes, averages_7d, tax_pct
                )
                if opportunity:
                    opportunities.append(opportunity)

            # Nie udajemy, że wolumen całego rynku jest zyskiem z jednego slotu.
            opportunities.sort(
                key=lambda item: (
                    item.get("profit_raw", item["profit"]),
                    item["volume_24h"],
                ),
                reverse=True,
            )

            if not opportunities:
                # Pusty wynik nie dowodzi, że poprzednie okazje przestały istnieć:
                # może to być chwilowy brak/zmiana danych. Zachowaj pamięć alertów.
                print("ℹ️ Brak okazji spełniających kryteria; poprzedni stan pozostaje bez zmian.")
                send_push_to_uptime_kuma()
                return

            # Capture depth on each successful scan, not only when an alert changes.
            # The cap bounds extra read-only GET requests to five items per scan.
            depth_records = []
            for source_rank, item in enumerate(
                opportunities[:MAX_DEPTH_SNAPSHOT_ITEMS], start=1
            ):
                depth = fetch_market_depth_snapshot(session, item["item_id"])
                depth_records.append({
                    "observed_at_utc": datetime.now(UTC).isoformat(),
                    "item_id": item["item_id"],
                    "item_name": item["name"],
                    "source_rank": source_rank,
                    "candidate_buy_price": item["buy_price"],
                    "avg_24h_price": item.get("avg_24h_raw", item["avg_24h"]),
                    "avg_7d_price": item.get("avg_7d_raw", item["avg_7d"]),
                    "tax_pct": tax_pct,
                    "estimated_profit_per_item": item.get("profit_raw", item["profit"]),
                    "estimated_margin_pct": item.get("margin_pct_raw", item["margin_pct"]),
                    "volume_24h": item["volume_24h"],
                    **depth,
                })
            save_market_depth_snapshots(depth_records)

            previous_state = load_previous_state()
            top_items = opportunities[:5]
            current_state = {}
            for item in top_items:
                item_key = str(item["item_id"])
                previous_entry = previous_state.get(item_key)
                current_state[item_key] = {
                    "buy_price": item["buy_price"],
                    # Zysk jest punktem odniesienia ostatniego skutecznego
                    # alertu; nie aktualizujemy go przy skanie bez alertu.
                    "profit_raw": _state_profit(previous_entry),
                }

            # Poza top 5 zachowujemy poprzedni stan, aby nie konsumować zmian,
            # zanim okazja będzie ponownie widoczna w alercie.
            for item in opportunities[5:]:
                item_key = str(item["item_id"])
                if item_key in previous_state:
                    current_state[item_key] = previous_state[item_key]

            def has_alert_worthy_change(item):
                item_key = str(item["item_id"])
                previous_entry = previous_state.get(item_key)
                if previous_entry is None:
                    return True

                previous_buy_price = _state_buy_price(previous_entry)
                price_decreased = (
                    is_positive_number(previous_buy_price)
                    and item["buy_price"] < float(previous_buy_price)
                )
                profit_improved = _profit_improved_by_ten_percent(
                    item, previous_entry
                )
                return price_decreased or profit_improved

            has_new_deals = any(has_alert_worthy_change(item) for item in top_items)

            if not has_new_deals and previous_state:
                print("ℹ️ Brak nowych okazji lub niższych cen w pierwszej piątce.")
                save_current_state(current_state)
                send_push_to_uptime_kuma()
                return

            top_items = opportunities[:5]
            has_mega = any(item["is_mega_flip"] for item in top_items)
            fields = []

            for item in top_items:
                tag = "🚨 [MEGA FLIP] " if item["is_mega_flip"] else "🛒 "
                fields.append({
                    "name": f"{tag}{item['name']}"[:256],
                    "value": (
                        f"• **Najniższa oferta sprzedaży:** `{item['buy_price']:,.1f}` monet\n"
                        f"• **Średnia 24h / średnia ważona 7d:** "
                        f"`{item['avg_24h']:,.1f}` / `{item['avg_7d']:,.1f}` monet\n"
                        f"• **Szacowany zysk po podatku/szt.:** "
                        f"`{item['profit']:+,.1f}` monet (**{item['margin_pct']:+.1f}%**)\n"
                        f"• **Wolumen rynkowy 24h:** `{item['volume_24h']:,}` szt."
                    )[:1024],
                    "inline": False,
                })

            now_str = datetime.now().strftime("%d.%m.%Y, %H:%M")
            embed = {
                "title": (
                    "🚨 MEGA FLIP DETECTED — MARKET SCANNER"
                    if has_mega else "💰 GLOBALNY SKANER MARKETU"
                ),
                "description": (
                    f"Przeanalizowano {len(market_data)} rekordów cen i "
                    f"znaleziono {len(opportunities)} okazji.\n"
                    f"Ranking: szacowany zysk na sztuce, następnie wolumen rynkowy. "
                    f"({now_str})"
                ),
                "color": 15158332 if has_mega else 3066993,
                "fields": fields,
                "footer": {
                    "text": (
                        f"Skippy Market Engine • Podatek: {tax_pct:g}% • "
                        f"Min. wolumen: {MIN_DAILY_VOLUME}"
                    )
                },
            }

            # Dopiero skuteczna wysyłka przesuwa próg zysku dla top 5.
            for item in top_items:
                current_state[str(item["item_id"])]["profit_raw"] = item.get(
                    "profit_raw", item.get("profit")
                )

            # Stan zapisujemy dopiero po potwierdzeniu wysyłki.
            discord_response = session.post(
                DISCORD_WEBHOOK_URL,
                json={"embeds": [embed]},
                timeout=10,
            )
            discord_response.raise_for_status()
            print(
                f"✅ Discord potwierdził wysyłkę. "
                f"Znaleziono {len(opportunities)} okazji."
            )

            if not save_current_state(current_state):
                print("⚠️ Powiadomienie wysłane, ale stan nie został zapisany.")
            send_push_to_uptime_kuma()

    except Exception as exc:
        print(
            f"❌ Skan przerwany bez uznania go za udany: "
            f"{type(exc).__name__}: {exc}"
        )


if __name__ == "__main__":
    scan_all_market_opportunities()
