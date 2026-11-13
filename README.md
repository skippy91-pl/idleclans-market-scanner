# IdleClans Market Suite

## Nawigacja dla agentów AI

Przed rozpoczęciem pracy przeczytaj dokumenty w kolejności:

1. [AGENTS.md](AGENTS.md) — obowiązkowy kontrakt operacyjny.
2. [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md) — jedyne źródło prawdy o bieżącym stanie.
3. [PLAN_REALIZACJI.md](PLAN_REALIZACJI.md) — mapa dalszego rozwoju.

## Architektura

Repozytorium zawiera trzy niezależnie uruchamiane obszary funkcjonalne:

- `market_scanner.py` — utrzymaniowy skaner rynku. Oblicza i filtruje kandydatów okazji oraz obsługuje alerty. Nie wykonuje transakcji.
- `analyze_market_trends.py` — utrzymaniowy analizator historii cen i trendów, w tym obliczenia oraz raportowanie danych historycznych.
- `idleclans_market_flipper/` — niezależny moduł Market Flipper: analiza księgi BUY/SELL, potencjalnej rentowności i płynności oraz ręczny dziennik ofert. Nie składa ani nie edytuje ofert.
- `tools/` — narzędzia CLI do skanowania Flippera, analizy offline, replayu, inspekcji kontraktu API, zbierania danych testowych i diagnostyki. Poszczególne narzędzia opisano w dokumentach [Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md), [kontraktu API](docs/MARKET_API_CONTRACT.md) i analiz offline.

Handel pozostaje ręczny. Market Scanner i Trend Analyzer są utrzymywane bez zmian rankingu produkcyjnego; bieżące decyzje opisuje [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).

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

```bash
python -m unittest discover -s tests -v
ruff check --output-format=github .
ruff format --check .
coverage run --branch -m unittest discover -s tests -v
coverage report -m
python -m py_compile market_scanner.py analyze_market_trends.py tools/market_flipper.py idleclans_market_flipper/*.py
```
