# IdleClans Market Suite

> **FEATURE FREEZE — aktywny od 2026-11-24.** Do czasu pełnej stabilizacji, zakończenia testów integracyjnych i potwierdzenia działania istniejących usług realizujemy wyłącznie prace naprawcze `fix/*`, testowe `test/*` i dokumentacyjne `docs/*`. Nie inicjujemy nowych modułów funkcjonalnych.

## Punkty wejścia

- [AGENTS.md](AGENTS.md) — obowiązujący kontrakt operacyjny agentów.
- [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md) — jedyne źródło prawdy o bieżącym stanie, CI, wdrożeniach i decyzjach produkcyjnych.
- [PLAN_REALIZACJI.md](PLAN_REALIZACJI.md) — mapa dalszych prac, nie drugi rejestr statusu.
- [KNOWN_ISSUES.md](KNOWN_ISSUES.md) — rejestr potwierdzonych usterek i uwag UX.
- [docs/INDEX.md](docs/INDEX.md) — jedyna mapa szczegółowej dokumentacji projektu.

## Zakres systemu

Repozytorium zawiera kilka niezależnych, analitycznych komponentów:

- **Market Scanner** — utrzymaniowy skaner okazji rynkowych. Produkcyjny ranking i próg marży 8% pozostają niezmienione.
- **Trend Analyzer** — analiza historii cen i wolumenu na podstawie lokalnych danych.
- **Market Flipper** — klient API GET-only, analiza widocznego spreadu i głębokości oraz lokalny dziennik ręcznych ofert. Nie składa zleceń.
- **Crafting Arbitrage** — offline wycena receptur i wariantów produkcji. Nie automatyzuje handlu.
- **HELM** — prywatny dashboard FastAPI do analizy skanów, zapasów i ręcznie rejestrowanych cykli. Nie jest publicznym API gry ani systemem automatycznego handlu.

Bieżący stan wdrożenia każdego komponentu należy sprawdzać w `STATUS_PROJEKTU.md`, a nie wywnioskowywać z obecności plików w repozytorium.

## Podstawowe komendy

```bash
python -m unittest discover -s tests -v
python tools/market_flipper.py scan
python tools/crafting_arbitrage.py --snapshot SNAPSHOT.json
python tools/analyze_market_history_trends.py --input HISTORY.csv.gz --output-dir REPORT
```

Pełne kontrakty CLI, API, baz danych, testów i narzędzi są opisane w [docs/INDEX.md](docs/INDEX.md).

## Bezpieczeństwo i ograniczenia

- Handel pozostaje ręczny. Widoczna księga nie gwarantuje realizacji oferty.
- Wynik pilotażu market-depth pozostaje **NO-GO** dla zmian produkcyjnego rankingu i progu 8%.
- Nie commituj sekretów, baz SQLite, logów, snapshotów ani surowych danych runtime.
- Nie wykonuj operacji na VPS, produkcyjnych bazach, harmonogramach ani webhookach bez osobnej autoryzacji operatora.
- Zmiany workflow/deployu wymagają odrębnej zgody. Sam merge PR nie jest zgodą na wdrożenie.

## Jakość

Pełne bramki CI, przypięte wersje narzędzi, zakresy lintowania i reguły testów opisuje `AGENTS.md`. Aktualny wynik GitHub Actions jest raportowany wyłącznie w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).
