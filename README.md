# IdleClans Market Suite

## Nawigacja dla agentów AI

Przed rozpoczęciem pracy przeczytaj dokumenty w kolejności:

1. [AGENTS.md](AGENTS.md) — obowiązkowy kontrakt operacyjny.
2. [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md) — jedyne źródło prawdy o bieżącym stanie i metrykach.
3. [PLAN_REALIZACJI.md](PLAN_REALIZACJI.md) — mapa dalszego rozwoju.

## Architektura

Repozytorium zawiera trzy niezależnie uruchamiane obszary funkcjonalne:

- `market_scanner.py` — utrzymaniowy skaner rynku. Oblicza i filtruje kandydatów okazji oraz obsługuje alerty. Nie wykonuje transakcji.
- `analyze_market_trends.py` — utrzymaniowy analizator historii cen i trendów, w tym obliczenia oraz raportowanie danych historycznych.
- `idleclans_market_flipper/` — niezależny, analityczny moduł Market Flipper. Nie składa, nie edytuje, nie anuluje ani nie odbiera ofert.

### Moduł `idleclans_market_flipper`

- `api.py` — klient GET-only do odczytu ustawień rynku, katalogu, aktywności i głębokości ofert.
- `core.py` — czyste parsery i obliczenia: potencjał pasywny Top 1 (`reference_prices`), wielopoziomowy marketable sweep oraz ocena widocznej wykonalności dla każdej zadanej ilości (`execution_feasibility`). Nie szacuje prawdopodobieństwa fillu ani ETA.
- `discord.py` — opcjonalne rekomendacje i ostrzeżenia o ograniczonej/niekompletnej widocznej płynności. Dla nowych raportów wymaga dodatniego potencjału pasywnego i wystarczającej widocznej głębokości.
- `notification_state.py` — trwały stan `recommendation_state_v2`, izolowany per `(item_id, quantity)`, śledzący status widocznej płynności, deduplikację, powroty, zmiany ROI i cooldown; migracja zachowuje starszy stan v1.
- `journal.py` — niezależny lokalny dziennik SQLite ręcznie zaobserwowanych ofert, zdarzeń fill i rzeczywistych zmian salda złota.
- `thresholds.py` — analiza offline zapisanych migawek i eksperymentów progów ROI.

### Narzędzia CLI

- `tools/market_flipper.py` — skan rynku, jawne powiadomienia Discord z konfigurowalnym `--discord-quantity` oraz komendy lokalnego dziennika ręcznych ofert. Ilość powiadomienia jest automatycznie dodawana do scenariuszy migawki i stanu per `(item_id, quantity)`.
- `tools/analyze_flipper_thresholds.py` — offline'owa analiza jednego lub wielu zapisanych snapshotów; tworzy raporty JSON, Markdown i CSV, bez żądań sieciowych ani dostępu do bazy danych.
- Pozostałe narzędzia w `tools/` obsługują między innymi replay, inspekcję kontraktu API, zbieranie fixture'ów i diagnostykę. Szczegóły znajdują się w dokumentach [Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md), [kontraktu API](docs/MARKET_API_CONTRACT.md) i analiz offline.

Handel pozostaje ręczny. Market Scanner i Trend Analyzer są utrzymywane bez zmian rankingu produkcyjnego; obowiązujące decyzje opisuje [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Widoczna księga w Market Flipperze jest pojedynczą obserwacją, a nie gwarancją realizacji.

## Nazwy zmiennych środowiskowych

Poniżej wyłącznie nazwy rozpoznawane przez moduły aplikacji. README celowo nie przechowuje wartości, adresów ani przykładów sekretów.

- `DISCORD_WEBHOOK_URL`
- `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`
- `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`
- `MIN_PROFIT_MARGIN_PCT`
- `MIN_BUY_PRICE`
- `MIN_DAILY_VOLUME`
- `MEGA_FLIP_MARGIN_PCT`

## Testy i lint

Pełny zestaw regresyjny obejmuje obecnie **273 testy `unittest`**. Ostatni pełny przebieg na aktualnym `main` zakończył się powodzeniem w [GitHub Actions #335](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43487590406). Aktualne metryki modułów i ograniczenia baseline Ruff znajdują się w [statusie projektu](STATUS_PROJEKTU.md).

```bash
python -m unittest discover -s tests -v
ruff check --output-format=github .
ruff format --check .
coverage run --branch -m unittest discover -s tests -v
coverage report -m
python -m py_compile market_scanner.py analyze_market_trends.py tools/market_flipper.py idleclans_market_flipper/*.py
```
