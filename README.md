# IdleClans Market Suite

Prywatny projekt narzędzi do analizy rynku Idle Clans. Docelowo łączy dwa moduły: **Market Scanner** (wykrywanie okazji i alerty Discord) oraz **Trend Analyzer** (analiza historii, wskaźniki i wykresy). Handel pozostaje ręczny.

> **Status integracji:** decyzja architektoniczna została zaakceptowana, ale scalenie kodu jeszcze nie zostało wykonane. Repozytorium zawiera obecnie skaner; przed przeniesieniem analizatora trzeba zweryfikować aktywny plik `market_trend_analyzer.py` oraz porównać go z `analyze_market_trends.py`.

## Docelowa architektura

- Jeden projekt i wspólna konfiguracja, logowanie oraz obsługa danych.
- Dwa oddzielne moduły: `market_scanner` i `trend_analyzer`.
- Osobne tabele dla odmiennych typów danych w jednej, jawnie wskazanej bazie SQLite. Schematy nie będą łączone bez migracji i testów.
- Moduły pozostaną uruchamiane niezależnie. Początkowo zachowamy obecne harmonogramy; wspólne pobieranie danych można rozważyć dopiero po porównaniu wymagań API.
- Wszystkie ścieżki plików będą wyznaczane względem katalogu projektu, a nie bieżącego katalogu procesu cron.
- Brak automatycznego handlu i brak automatycznego wdrażania.

## Wymagania

- Python 3.10 lub nowszy
- Dostęp sieciowy do API Idle Clans
- Opcjonalnie webhook Discorda i URL PUSH Uptime Kuma

## Uruchomienie obecnego modułu skanera

1. Utwórz środowisko wirtualne:

   ```bash
   python -m venv .venv
   ```

2. Aktywuj środowisko i zainstaluj zależności:

   ```bash
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```

3. Skopiuj `.env.example` do `.env` i uzupełnij potrzebne wartości.
4. Uruchom skaner:

   ```bash
   python market_scanner.py
   ```

Uruchomienie skanera wykonuje zapytania do API, zapisuje lokalną bazę i może wysłać wiadomość na Discorda. Nie używaj go jako testu instalacji ani w testach jednostkowych.

## Konfiguracja skanera

| Zmienna | Domyślna wartość | Znaczenie |
|---|---:|---|
| `DISCORD_WEBHOOK_URL` | brak | Webhook Discorda; bez niego skaner kończy działanie |
| `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL` | brak | Opcjonalny adres PUSH Uptime Kuma |
| `MIN_PROFIT_MARGIN_PCT` | `8.0` | Minimalna marża po podatku (%) |
| `MIN_BUY_PRICE` | `50` | Minimalna cena zakupu |
| `MIN_DAILY_VOLUME` | `10` | Minimalny wolumen dobowy |
| `MEGA_FLIP_MARGIN_PCT` | `20.0` | Próg oznaczenia MEGA FLIP (%) |

## Pliki lokalne i bezpieczeństwo

- `.env` zawiera sekrety i nigdy nie powinien trafiać do repozytorium.
- `scanner_state.json` przechowuje stan poprzedniego skanowania.
- `market_history.db` zawiera lokalną historię; plików baz danych nie commitujemy.
- Nie dodawaj sekretów, webhooków, baz SQLite, logów ani plików stanu do GitHuba.
- Testy muszą używać danych tymczasowych i nie mogą łączyć się z prawdziwym API ani webhookami.
- VPS pozostaje bez zmian do osobnej, jawnej zgody na wdrożenie.

## Testy

Testy jednostkowe nie wywołują API ani webhooków:

```bash
python -m unittest discover -s tests -v
```

Kontrola składni:

```bash
python -m py_compile market_scanner.py
```

## Plan integracji

Szczegółowy plan, kryteria akceptacji i ograniczenia migracji opisano w [PLAN_REALIZACJI.md](PLAN_REALIZACJI.md). Przed implementacją trzeba ustalić, który analizator trendów jest aktywny oraz jak bezpiecznie zachować dane z dwóch istniejących baz o różnych schematach.
