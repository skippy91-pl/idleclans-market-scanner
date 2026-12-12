import json
import math
import os
import time
from datetime import UTC, datetime
from zoneinfo import ZoneInfo
from pathlib import Path

# Import biblioteki graficznej z rozszerzeniem bez okna (headless backend)
import matplotlib
import requests
from dotenv import load_dotenv

from idleclans_market_flipper.api import MarketApiError, get_json
from idleclans_market_flipper.sqlite_utils import (
    connect_sqlite,
    market_history_db_path,
    reclaim_incremental_space,
)

matplotlib.use('Agg')
import matplotlib.pyplot as plt

# Ścieżki są zakotwiczone w katalogu projektu, niezależnie od katalogu crona.
PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "")
UPTIME_KUMA_PUSH_URL = os.getenv("UPTIME_KUMA_MARKET_TRENDS_PUSH_URL", "")
BASE_URL = "https://query.idleclans.com"
CHART_TIMEZONE = ZoneInfo("Europe/Warsaw")


def _get_api_json(path, *, timeout):
    """Use the shared bounded GET retry policy for market API reads."""
    return get_json(requests, base_url=BASE_URL, path=path, timeout=timeout)


CACHE_FILE = PROJECT_DIR / "items_cache.json"
CACHE_TTL = 86400
DB_FILE = market_history_db_path(PROJECT_DIR)
MAX_DB_SIZE_MB = 1024
CHART_FILE = PROJECT_DIR / "top_opportunity_chart.png"


def _read_min_daily_volume(value):
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else 10
    except (TypeError, ValueError):
        return 10


MIN_DAILY_VOLUME = _read_min_daily_volume(os.getenv("MIN_DAILY_VOLUME", "10"))


def _finite_number(value, *, minimum=None):
    if isinstance(value, bool):
        return False
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(parsed) and (minimum is None or parsed >= minimum)


def send_push_to_uptime_kuma():
    """Wysyła sygnał PUSH do Uptime Kuma."""
    if not UPTIME_KUMA_PUSH_URL:
        print("⚠️ Brak UPTIME_KUMA_MARKET_TRENDS_PUSH_URL w .env")
        return
    try:
        res = requests.get(UPTIME_KUMA_PUSH_URL, timeout=10)
        if res.status_code == 200:
            print("🟢 Sygnał PUSH wysłany pomyślnie do Uptime Kuma.")
        else:
            print(f"⚠️ Uptime Kuma odpowiedział kodem: {res.status_code}")
    except Exception as e:
        print(f"⚠️ Błąd wysyłania PUSH do Uptime Kuma: {e}")

DISCORD_MAX_FIELD_VALUE_CHARS = 1024
DISCORD_MAX_FIELD_NAME_CHARS = 256
DISCORD_MAX_EMBED_TEXT_CHARS = 6000


def _discord_text_length(value):
    """Count UTF-16 code units, matching Discord's JavaScript-side length limits."""
    return len(str(value).encode("utf-16-le")) // 2


def _truncate_discord_text(value, max_chars):
    """Truncate text to a Discord UTF-16 character limit without splitting a code point."""
    text = str(value or "")
    if max_chars <= 0:
        return ""
    if _discord_text_length(text) <= max_chars:
        return text

    room = max_chars - 1
    output = []
    used = 0
    for char in text:
        units = 2 if ord(char) > 0xFFFF else 1
        if used + units > room:
            break
        output.append(char)
        used += units
    return "".join(output) + "…"


def _split_discord_line(line, max_chars):
    """Split a single line by Discord UTF-16 length, keeping Unicode intact."""
    chunks = []
    current = []
    used = 0
    for char in line:
        units = 2 if ord(char) > 0xFFFF else 1
        if current and used + units > max_chars:
            chunks.append("".join(current))
            current = []
            used = 0
        current.append(char)
        used += units
    if current or not chunks:
        chunks.append("".join(current))
    return chunks


def _split_discord_field(field):
    """Split overlong field values into multiple valid fields rather than losing report lines."""
    name = _truncate_discord_text(field.get("name", "Informacja"), DISCORD_MAX_FIELD_NAME_CHARS)
    value = str(field.get("value") or "Brak danych")
    inline = bool(field.get("inline", False))

    pieces = []
    for line in value.splitlines() or [value]:
        pieces.extend(_split_discord_line(line, DISCORD_MAX_FIELD_VALUE_CHARS))

    chunks = []
    current = ""
    for piece in pieces:
        combined_length = _discord_text_length(current) + (1 if current else 0) + _discord_text_length(piece)
        if current and combined_length > DISCORD_MAX_FIELD_VALUE_CHARS:
            chunks.append(current)
            current = piece
        elif not current:
            current = piece
        else:
            current += "\n" + piece
    if current or not chunks:
        chunks.append(current or "—")

    result = []
    for index, chunk in enumerate(chunks):
        if index == 0:
            chunk_name = name
        else:
            suffix = f" (ciąg dalszy {index + 1})"
            chunk_name = _truncate_discord_text(
                name, max(1, DISCORD_MAX_FIELD_NAME_CHARS - _discord_text_length(suffix))
            ) + suffix
        result.append({"name": chunk_name, "value": chunk or "—", "inline": inline})
    return result


def _discord_embed_text_length(embed):
    total = _discord_text_length(embed.get("title", ""))
    total += _discord_text_length(embed.get("description", ""))
    footer = embed.get("footer")
    if isinstance(footer, dict):
        total += _discord_text_length(footer.get("text", ""))
    author = embed.get("author")
    if isinstance(author, dict):
        total += _discord_text_length(author.get("name", ""))
    for field in embed.get("fields", []):
        total += _discord_text_length(field.get("name", ""))
        total += _discord_text_length(field.get("value", ""))
    return total


def _prepare_discord_embed(embed):
    """Return an embed that fits Discord's per-field and aggregate text limits."""
    result = dict(embed)
    result["title"] = _truncate_discord_text(result.get("title", ""), 256)
    result["description"] = _truncate_discord_text(result.get("description", ""), 4096)

    footer = result.get("footer")
    if isinstance(footer, dict):
        footer = dict(footer)
        footer["text"] = _truncate_discord_text(footer.get("text", ""), 2048)
        result["footer"] = footer

    author = result.get("author")
    if isinstance(author, dict):
        author = dict(author)
        author["name"] = _truncate_discord_text(author.get("name", ""), 256)
        result["author"] = author

    fields = []
    for field in result.get("fields", []):
        if isinstance(field, dict):
            fields.extend(_split_discord_field(field))
    if len(fields) > 25:
        print("⚠️ Raport Discord: przekroczono limit 25 pól; końcowe pola zostały pominięte.")
        fields = fields[:25]
    result["fields"] = fields

    # Prefer trimming the last sections if the aggregate 6000-character embed limit is exceeded.
    while _discord_embed_text_length(result) > DISCORD_MAX_EMBED_TEXT_CHARS:
        excess = _discord_embed_text_length(result) - DISCORD_MAX_EMBED_TEXT_CHARS
        changed = False
        for field in reversed(result["fields"]):
            current = field["value"]
            current_length = _discord_text_length(current)
            if current_length <= 1:
                continue
            target_length = max(1, current_length - excess)
            field["value"] = _truncate_discord_text(current, target_length)
            changed = True
            break
        if changed:
            continue

        footer = result.get("footer")
        if isinstance(footer, dict) and _discord_text_length(footer.get("text", "")) > 1:
            footer_text = footer["text"]
            footer["text"] = _truncate_discord_text(
                footer_text, max(1, _discord_text_length(footer_text) - excess)
            )
            continue
        description = result.get("description", "")
        if _discord_text_length(description) > 1:
            result["description"] = _truncate_discord_text(
                description, max(1, _discord_text_length(description) - excess)
            )
            continue
        title = result.get("title", "")
        if _discord_text_length(title) > 1:
            result["title"] = _truncate_discord_text(
                title, max(1, _discord_text_length(title) - excess)
            )
            continue
        for field in reversed(result["fields"]):
            if _discord_text_length(field.get("name", "")) > 1:
                field["name"] = _truncate_discord_text(
                    field["name"], max(1, _discord_text_length(field["name"]) - excess)
                )
                changed = True
                break
        if not changed:
            break
    return result


def send_discord_embed(embed):
    """Send a report while keeping secrets out of logs and exposing Discord's API error body."""
    if not DISCORD_WEBHOOK_URL:
        print("⚠️ Brak DISCORD_WEBHOOK_URL w .env; raport nie został wysłany.")
        return False

    safe_embed = _prepare_discord_embed(embed)
    chart_path = Path(CHART_FILE)
    attachment_url = f"attachment://{chart_path.name}"
    attach_chart = (
        isinstance(safe_embed.get("image"), dict)
        and safe_embed["image"].get("url") == attachment_url
        and chart_path.is_file()
    )
    if safe_embed.get("image") and not attach_chart:
        # Never send an attachment:// reference without the matching uploaded file.
        safe_embed.pop("image", None)

    try:
        payload = {"embeds": [safe_embed]}
        if attach_chart:
            with chart_path.open("rb") as image_file:
                response = requests.post(
                    DISCORD_WEBHOOK_URL,
                    data={"payload_json": json.dumps(payload, ensure_ascii=False)},
                    files={"file": (chart_path.name, image_file, "image/png")},
                    timeout=10,
                )
                response.raise_for_status()
        else:
            response = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)
            response.raise_for_status()
    except requests.HTTPError as exc:
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", "unknown")
        body = str(getattr(response, "text", "") or "").strip()
        if body:
            print(f"⚠️ Discord odrzucił raport (HTTP {status_code}): {body[:1000]}")
        else:
            print(f"⚠️ Discord odrzucił raport (HTTP {status_code}); odpowiedź nie zawiera treści.")
        return False
    except requests.RequestException as exc:
        print(
            f"⚠️ Błąd połączenia z Discordem ({type(exc).__name__}); "
            "raport nie został wysłany."
        )
        return False
    except OSError as exc:
        print(
            f"⚠️ Nie można odczytać wykresu dla Discorda ({type(exc).__name__}); "
            "raport nie został wysłany."
        )
        return False

    print("✅ Analiza ukończona! Wysłano raport do Discorda.")
    return True


def init_db():
    """Inicjalizuje bazę SQLite."""
    conn = connect_sqlite(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp INTEGER,
            item_id INTEGER,
            volume INTEGER,
            first_price REAL,
            last_price REAL,
            avg_24h_price REAL,
            net_margin_pct REAL
        )
    """)
    conn.commit()
    conn.close()

def save_snapshot_to_db(items_data):
    """Zapisuje poprawne rekordy i ogranicza rozmiar tabeli historii."""
    rows = []
    now_ts = int(time.time())
    for item in items_data:
        required = ("id", "volume", "first_price", "last_price", "avg_24h", "net_margin_pct")
        if not all(key in item for key in required):
            continue
        if not _finite_number(item["id"], minimum=0) or not _finite_number(item["volume"], minimum=0):
            continue
        if not all(_finite_number(item[key], minimum=0) for key in ("first_price", "last_price", "avg_24h")):
            continue
        if not _finite_number(item["net_margin_pct"]):
            continue
        rows.append((now_ts, int(item["id"]), int(item["volume"]), float(item["first_price"]),
                     float(item["last_price"]), float(item["avg_24h"]), float(item["net_margin_pct"])))
    if not rows:
        return

    conn = connect_sqlite(DB_FILE)
    try:
        conn.executemany("""
            INSERT INTO market_snapshots
            (timestamp, item_id, volume, first_price, last_price, avg_24h_price, net_margin_pct)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, rows)
        conn.commit()
    finally:
        conn.close()

    try:
        db_size_mb = os.path.getsize(DB_FILE) / (1024 * 1024)
    except OSError:
        return
    if db_size_mb > MAX_DB_SIZE_MB:
        print(f"🧹 Czyszczenie 20% danych (rozmiar {db_size_mb:.1f} MB > {MAX_DB_SIZE_MB} MB)...")
        conn = connect_sqlite(DB_FILE)
        try:
            deleted_rows = conn.execute("""
                DELETE FROM market_snapshots
                WHERE id IN (
                    SELECT id FROM market_snapshots
                    ORDER BY timestamp ASC, id ASC
                    LIMIT (SELECT CAST(COUNT(*) * 0.2 AS INTEGER) FROM market_snapshots)
                )
            """).rowcount
            conn.commit()
            if deleted_rows > 0:
                reclaim_incremental_space(conn)
        finally:
            conn.close()


def calculate_rsi(item_id, periods=14):
    """Oblicza wskaźnik RSI na podstawie historii z bazy SQLite."""
    conn = connect_sqlite(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT last_price FROM market_snapshots 
        WHERE item_id = ? ORDER BY timestamp DESC LIMIT ?
    """, (item_id, periods + 1))
    rows = cursor.fetchall()
    conn.close()

    if len(rows) < periods + 1:
        return None

    prices = [r[0] for r in reversed(rows)]
    gains = []
    losses = []

    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        if change > 0:
            gains.append(change)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(change))

    avg_gain = sum(gains) / periods
    avg_loss = sum(losses) / periods

    if avg_loss == 0 and avg_gain == 0:
        return 50.0
    if avg_loss == 0:
        return 100.0
    if avg_gain == 0:
        return 0.0

    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return round(rsi, 1)

def _format_chart_datetime(timestamp):
    """Format Unix timestamps in the project's explicit chart timezone."""
    return datetime.fromtimestamp(timestamp, tz=UTC).astimezone(CHART_TIMEZONE).strftime(
        "%m-%d %H:%M %Z"
    )


def generate_price_chart(item_id, item_name):
    """Rysuje wykres z 50 najnowszych pomiarów w kolejności chronologicznej."""
    conn = connect_sqlite(DB_FILE)
    try:
        rows = conn.execute("""
            SELECT timestamp, last_price FROM market_snapshots
            WHERE item_id = ? ORDER BY timestamp DESC, id DESC LIMIT 50
        """, (item_id,)).fetchall()
    finally:
        conn.close()
    rows.reverse()
    if len(rows) < 2:
        return False
    dates = [_format_chart_datetime(row[0]) for row in rows]
    prices = [r[1] for r in rows]
    fig, ax = plt.subplots(figsize=(8, 4))
    try:
        ax.plot(dates, prices, marker="o", color="#2ecc71", linewidth=2, markersize=4)
        ax.set_title(f"Trend cenowy: {item_name}", fontsize=12, fontweight="bold", color="white")
        ax.set_xlabel("Czas (Europe/Warsaw)", fontsize=9, color="white")
        ax.set_ylabel("Cena (Gold)", fontsize=9, color="white")
        ax.tick_params(axis="x", labelrotation=45, colors="white", labelsize=8)
        ax.tick_params(axis="y", colors="white", labelsize=8)
        ax.grid(True, linestyle="--", alpha=0.3)
        ax.set_facecolor("#2c2f33")
        fig.patch.set_facecolor("#23272a")
        fig.tight_layout()
        fig.savefig(CHART_FILE, dpi=120, facecolor=fig.get_facecolor())
    finally:
        plt.close(fig)
    return True


def is_delta_significant(top_losers):
    """Wysyła raport, gdy zmienia się skład Top 5 okazji lub cena o >2%."""
    conn = connect_sqlite(DB_FILE)
    try:
        timestamps = conn.execute(
            "SELECT DISTINCT timestamp FROM market_snapshots ORDER BY timestamp DESC LIMIT 2"
        ).fetchall()
        if len(timestamps) < 2:
            return True
        prev_ts = timestamps[1][0]
        prev_rows = conn.execute("""
            SELECT item_id, last_price, volume, net_margin_pct
            FROM market_snapshots WHERE timestamp = ?
        """, (prev_ts,)).fetchall()
    finally:
        conn.close()
    prev_prices = {row[0]: row[1] for row in prev_rows}
    previous_losers = [
        row for row in prev_rows
        if _finite_number(row[2], minimum=MIN_DAILY_VOLUME)
        and _finite_number(row[3]) and float(row[3]) < 0
    ]
    previous_losers.sort(key=lambda row: float(row[3]))
    previous_ids = {row[0] for row in previous_losers[:5]}
    current_ids = {item["id"] for item in top_losers}
    if current_ids != previous_ids:
        return True
    for item in top_losers:
        previous_price = prev_prices.get(item["id"])
        current_price = item.get("last_price")
        if not _finite_number(previous_price, minimum=0) or not _finite_number(current_price, minimum=0):
            return True
        if previous_price == 0:
            if current_price != 0:
                return True
        elif abs(float(current_price) - float(previous_price)) / float(previous_price) > 0.02:
            return True
    return False


def get_market_tax():
    """Zwraca potwierdzony podatek; przy braku danych nie zgaduje stawki."""
    try:
        payload = _get_api_json("/api/Configuration/market-settings", timeout=10)
        if not isinstance(payload, dict) or "sellTaxPercentage" not in payload:
            return None
        tax = payload["sellTaxPercentage"]
        if _finite_number(tax, minimum=0) and float(tax) <= 100:
            return float(tax)
    except (requests.RequestException, ValueError, TypeError, AttributeError, RuntimeError):
        pass
    return None


def get_item_catalog():
    """Pobiera katalog przedmiotów z cache."""
    if os.path.exists(CACHE_FILE):
        if time.time() - os.path.getmtime(CACHE_FILE) < CACHE_TTL:
            try:
                with open(CACHE_FILE, encoding="utf-8") as f:
                    return {int(k): v for k, v in json.load(f).items()}
            except Exception:
                pass

    payload = _get_api_json("/api/Items/metadata", timeout=10)
    if not isinstance(payload, list):
        raise MarketApiError("GET /api/Items/metadata returned an invalid catalog schema.")
    catalog = {
        item["id"]: item.get("name", f"Item #{item['id']}")
        for item in payload
        if isinstance(item, dict) and isinstance(item.get("id"), int)
    }
    if not catalog:
        raise MarketApiError("GET /api/Items/metadata returned no valid catalog items.")
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(catalog, f, ensure_ascii=False, indent=2)
    except OSError as exc:
        print(f"⚠️ Nie udało się zapisać cache katalogu: {type(exc).__name__}")
    return catalog

def get_comprehensive_depth_and_capital(item_id):
    """Return depth metrics, or None when the API result is unavailable/invalid.

    A valid response containing two empty offer arrays is a real empty book and
    therefore returns zero metrics. Transport, HTTP and schema failures remain
    unknown rather than being represented as fabricated zero prices/volume.
    """
    try:
        data = _get_api_json(
            f"/api/PlayerMarket/items/prices/latest/comprehensive/{item_id}",
            timeout=5,
        )
        if not isinstance(data, dict):
            return None

        required_fields = (
            "lowestSellPricesWithVolume",
            "highestBuyPricesWithVolume",
        )
        if any(field not in data for field in required_fields):
            return None

        def parse_offers(field):
            raw_offers = data[field]
            if not isinstance(raw_offers, list):
                return None

            offers = []
            for offer in raw_offers:
                if not isinstance(offer, dict):
                    return None
                price = offer.get("key")
                amount = offer.get("value")
                if (
                    not _finite_number(price, minimum=0)
                    or float(price) <= 0
                    or not _finite_number(amount, minimum=0)
                    or float(amount) <= 0
                ):
                    return None

                price = float(price)
                amount = float(amount)
                offers.append({
                    "price": int(price) if price.is_integer() else price,
                    "amount": int(amount) if amount.is_integer() else amount,
                })
            return offers

        lowest_offers = parse_offers("lowestSellPricesWithVolume")
        highest_buy_offers = parse_offers("highestBuyPricesWithVolume")
        if lowest_offers is None or highest_buy_offers is None:
            return None

        top1_sell = lowest_offers[0]["price"] if lowest_offers else 0
        top1_buy = highest_buy_offers[0]["price"] if highest_buy_offers else 0
        spread_pct = (
            round(((top1_sell - top1_buy) / top1_sell) * 100.0, 1)
            if top1_sell > 0 and top1_buy > 0
            else 0.0
        )

        # API orders are price/volume pairs: key=price and value=quantity.
        # Use at most the first five valid sell offers for the buyout estimate.
        buyout_cost = sum(
            offer["price"] * offer["amount"] for offer in lowest_offers[:5]
        )
        buyout_volume = sum(offer["amount"] for offer in lowest_offers[:5])
        if isinstance(buyout_cost, float) and buyout_cost.is_integer():
            buyout_cost = int(buyout_cost)
        if isinstance(buyout_volume, float) and buyout_volume.is_integer():
            buyout_volume = int(buyout_volume)

        return {
            "top1_sell": top1_sell,
            "top1_buy": top1_buy,
            "spread_pct": spread_pct,
            "buyout_cost": buyout_cost,
            "buyout_volume": buyout_volume,
        }
    except (
        requests.RequestException,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
    ):
        return None

def analyze_market_trends():
    sell_tax = get_market_tax()
    if sell_tax is None:
        print("❌ Nie można potwierdzić podatku rynkowego; pomijam analizę.")
        return

    init_db()
    catalog = get_item_catalog()

    print("📈 Pobieranie podsumowania trendów rynkowych (1d)...")
    try:
        data = _get_api_json(
            "/api/PlayerMarket/items/prices/summary?period=1d", timeout=10
        )
    except Exception as e:
        print(f"❌ Wyjątek podczas pobierania trendów: {e}")
        return

    items_analysis = []
    if not isinstance(data, dict):
        print("❌ Nieprawidłowy format odpowiedzi API trendów.")
        return
    for item_id_str, summary in data.items():
        try:
            item_id = int(item_id_str)
        except (ValueError, TypeError):
            continue
        if not isinstance(summary, dict):
            continue
        item_name = catalog.get(item_id, f"Item #{item_id}")
        volume = summary.get("tradeVolume", 0)
        prices = summary.get("prices", [])
        if not _finite_number(volume, minimum=0) or float(volume) <= 0:
            continue
        volume = int(float(volume))
        if volume <= 0 or not isinstance(prices, list) or len(prices) < 2:
            continue
        if not all(_finite_number(price, minimum=0) for price in prices):
            continue
        prices = [float(price) for price in prices]
        first_price = prices[0]
        last_price = prices[-1]
        if first_price <= 0:
            continue
        avg_24h = sum(prices) / len(prices)
        if avg_24h <= 0:
            continue
        gross_change_pct = ((last_price - first_price) / first_price) * 100.0
        net_sell_price = last_price * (1.0 - (sell_tax / 100.0))
        net_margin_pct = ((net_sell_price - first_price) / first_price) * 100.0

        deviation_from_avg = ((last_price - avg_24h) / avg_24h) * 100.0
        is_anomaly = abs(deviation_from_avg) >= 50.0 and volume >= MIN_DAILY_VOLUME

        # Liquidity Exit Time (szacowanie czasu wyjścia z pozycji dla 100 sztuk)
        hourly_vol = volume / 24.0
        exit_time_hours = round(100.0 / hourly_vol, 1) if hourly_vol > 0 else 999.0

        items_analysis.append({
            "id": item_id,
            "name": item_name,
            "volume": volume,
            "first_price": first_price,
            "last_price": last_price,
            "avg_24h": avg_24h,
            "gross_change_pct": round(gross_change_pct, 1),
            "net_margin_pct": round(net_margin_pct, 1),
            "is_anomaly": is_anomaly,
            "exit_time_hours": exit_time_hours
        })

    if not items_analysis:
        print("ℹ️ Brak wystarczających danych transakcyjnych.")
        return

    save_snapshot_to_db(items_analysis)

    top_volume = sorted(items_analysis, key=lambda x: x["volume"], reverse=True)[:5]
    liquid_items = [x for x in items_analysis if x["volume"] >= MIN_DAILY_VOLUME]

    top_gainers = sorted([x for x in liquid_items if x["gross_change_pct"] > 0], key=lambda x: x["gross_change_pct"], reverse=True)[:5]
    top_losers = sorted([x for x in liquid_items if x["net_margin_pct"] < 0], key=lambda x: x["net_margin_pct"])[:5]

    # Delta Raport — sprawdzenie czy są zmiany warte wysłania na Discorda
    if not is_delta_significant(top_losers):
        print("ℹ️ Brak istotnych zmian cenowych na rynku (Delta Guard). Pomijam wysyłkę na Discorda.")
        send_push_to_uptime_kuma()
        return

    print("🔍 Analiza głębokości rynku, RSI i wskaźników...")
    for item in top_losers:
        depth = get_comprehensive_depth_and_capital(item["id"])
        if depth is None:
            item.update({
                "top1_sell": None,
                "top1_buy": None,
                "spread_pct": None,
                "buyout_cost": None,
                "buyout_volume": None,
            })
        else:
            item.update(depth)
        item["rsi"] = calculate_rsi(item["id"])

    # Generowanie wykresu cenowego dla Top 1 Okazji
    chart_generated = False
    if top_losers:
        chart_generated = generate_price_chart(top_losers[0]["id"], top_losers[0]["name"])

    # Budowanie Embedu Discorda
    fields = []
    fields.append({
        "name": "🔥 TOP 5 NAJPOPULARNIEJSZYCH (WOLUMEN 24H)",
        "value": "\n".join([f"• **{i['name']}**: `{i['volume']:,} szt.` (Cena: `{int(i['last_price']):,} gold`)" for i in top_volume]) or "Brak danych",
        "inline": False
    })

    gainers_lines = []
    for i in top_gainers:
        anomaly_tag = " ⚠️ **[ANOMALIA / PUMP]**" if i["is_anomaly"] else ""
        gainers_lines.append(f"• 🟢 **{i['name']}**: **+{i['gross_change_pct']}%** (`{int(i['first_price']):,}` ➔ `{int(i['last_price']):,} gold`){anomaly_tag}")

    fields.append({
        "name": f"🚀 TOP 5 WZROSTÓW CENOWYCH (Wolumen ≥ {MIN_DAILY_VOLUME})",
        "value": "\n".join(gainers_lines) or "Brak wzrostów",
        "inline": False
    })

    losers_lines = []
    for i in top_losers:
        rsi_str = f" | RSI: `{i['rsi']}`" if i.get("rsi") is not None else ""
        craft_tag = " 🛠️ **[TANIO DLA CRAFTINGU]**" if i["gross_change_pct"] <= -20.0 else ""
        capital_str = (
            f"Wykup Top 5: `{i['buyout_cost']:,} gold` ({i['buyout_volume']:,} szt.)"
            if i["buyout_cost"] is not None and i["buyout_cost"] > 0
            else ""
        )
        spread_str = f"{i['spread_pct']}%" if i["spread_pct"] is not None else "n/d"
        exit_str = f"Wyjście (100 szt.): ~{i['exit_time_hours']}h"

        line = (
            f"• 🔴 **{i['name']}**{craft_tag}: **{i['gross_change_pct']}%** (Netto: **{i['net_margin_pct']}%**)\n"
            f"  ➔ `{int(i['first_price']):,}` ➔ `{int(i['last_price']):,} gold` | Spread: `{spread_str}`{rsi_str}\n"
            f"  ➔ 💰 {capital_str} | ⏱️ {exit_str}"
        )
        losers_lines.append(line)

    fields.append({
        "name": f"📉 TOP 5 SPADKÓW / OKAZJE (Podatek: {sell_tax}%, Wolumen ≥ {MIN_DAILY_VOLUME})",
        "value": "\n".join(losers_lines) or "Brak spadków spełniających kryteria",
        "inline": False
    })

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    embed = {
        "title": "📊 MARKET TREND ANALYZER – ADVANCED INTELLIGENCE",
        "description": f"Analityka trendów, marż, RSI, płynności i wykresów cenowych (`{now_str}`).",
        "color": 3447003,
        "fields": fields,
        "footer": {"text": f"Skippy Intelligence • DB: Active (1GB Limit) • Tax: {sell_tax}%"}
    }

    if chart_generated:
        embed["image"] = {"url": f"attachment://{Path(CHART_FILE).name}"}

    try:
        send_discord_embed(embed)
    finally:
        send_push_to_uptime_kuma()

if __name__ == "__main__":
    analyze_market_trends()