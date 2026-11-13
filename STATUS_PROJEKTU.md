# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-13  
**Bieżący `main`:** `f998b2d00e3ccde10a5bd49ceac15bcbf348f00b`  
**Źródło prawdy:** wyłącznie ten dokument. Starsze checkpointy w Issues i raportach nie opisują bieżącego stanu.

## Bieżący stan repozytorium

| PR | Zakres | Stan | Commit scalający |
|---|---|---|---|
| [#35](https://github.com/skippy91-pl/idleclans-market-scanner/pull/35) | Raport i metodologia 7-dniowego pilotażu market-depth | Scalony | `735d07ac1d7ec175112409da8344893b01ff2618` |
| [#27](https://github.com/skippy91-pl/idleclans-market-scanner/pull/27) | Testy izolacji i kontraktu klienta API | Scalony | `d79266305cdcd144c4fce27973fbb3261f8ec483` |
| [#48](https://github.com/skippy91-pl/idleclans-market-scanner/pull/48) | Informacyjne baseline Ruff Format i branch coverage w CI | Scalony squash | `f998b2d00e3ccde10a5bd49ceac15bcbf348f00b` |

PR #48 został scalony bez zmiany plików poza `.github/workflows/ci-deploy.yml`. Nowy commit `main` jest potomkiem wcześniejszego SHA `d79266305cdcd144c4fce27973fbb3261f8ec483`.

## Niezmienne decyzje produkcyjne

- `market_scanner.py` i `analyze_market_trends.py` pozostają w trybie utrzymaniowym.
- Ranking produkcyjny i próg marży `8%` pozostają bez zmian. Ich modyfikacja wymaga osobnej, wyraźnej decyzji operatora.
- 7-dniowy pilot market-depth zakończył się decyzją **NO-GO** dla zmian produkcyjnych. Lepszy wynik pojedynczego wariantu eksperymentalnego nie równoważy ujemnej mediany wyników ani niskiej liczby zyskownych wejść.
- Market Flipper jest głównym kierunkiem rozwoju. Jego rekomendacje opisują potencjał, nie gwarantowany fill; handel pozostaje ręczny.
- Nie wolno traktować merge PR-a jako zgody na deploy lub kontakt z VPS.

## Kontrakt danych głębokości rynku

Kontrakt `get_comprehensive_depth_and_capital()` w `analyze_market_trends.py`, utrwalony testami w PR #27, rozróżnia brak danych od prawidłowo pustej księgi:

- błąd transportu, HTTP, JSON lub nieprawidłowa struktura: `None`, prezentowane jako `n/d`;
- prawidłowa odpowiedź zawierająca puste listy ofert: metryki `0`;
- nie wolno zastępować awarii transportu/serwera zerowymi cenami, wolumenem ani kapitałem.

## Jakość i CI

| Metryka / mechanizm | Baseline / konfiguracja |
|---|---|
| Testy regresyjne | 214 testów `unittest` |
| Coverage | 78% baseline |
| Ruff | przypięty `ruff==0.17.5`, reguły `E/F/I/B/UP` |
| Ruff Format | 31 z 66 plików zgodnych z `ruff format --check`; 35 wymaga formatowania |
| Formatowanie | raport informacyjny, nieblokujący, publikowany w GitHub Step Summary |
| Branch coverage | `coverage run --branch` i `coverage report -m`, raport informacyjny w GitHub Step Summary |

Sandbox agenta nie ma dostępu do sieci ani DNS. Lokalnie nie należy zakładać możliwości pobrania zależności lub sprawdzenia usług zewnętrznych. Weryfikację zależności, lintera, testów i kompilacji zapewnia GitHub Actions CI.

## Dokumenty źródłowe pilotażu

- [Dokument i prerejestracja 7-dniowego pilotażu](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie wyników](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport końcowy i werdykt NO-GO](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

## Punkt startowy dla kolejnej sesji (Handoff)

Poniższe zadania są niezależnymi punktami wejścia. Przed rozpoczęciem każdego z nich agent ponownie wykonuje protokół z [AGENTS.md](AGENTS.md).

1. **Market Flipper — jakość raportowania offline:** rozbudować analizator wyników o agregację unikalnych `item_id`, mediany/percentyle i rozrzut oraz pełne statystyki sweepu. Pracować na dostarczonych, zamrożonych danych; bez pobierania danych z sieci.
2. **Crafting Arbitrage V3 — model bazowy offline:** opisać wejścia, koszty łańcucha craftingu i wycenę wyjścia, a następnie przygotować deterministyczny model porównawczy na fixture. Wynik ma odróżniać teoretyczny spread od możliwej realizacji.
3. **Crafting Arbitrage V3.1 — walidacja odporności offline:** niezależnie zweryfikować model V3 na tych samych wejściach, przeprowadzić analizę wrażliwości kosztów i płynności oraz opisać braki danych. Bez zmian produkcyjnych i bez automatycznego handlu.
4. **Market Flipper — walidacja ręcznych realizacji:** przygotować format analizy dla zdarzeń z dziennika ofert i oddzielić fill, partial fill, anulowanie oraz brak realizacji. Wykorzystywać wyłącznie dane przekazane przez operatora.

Nie uruchamiać kolejnego pilotażu market-depth ani nie zmieniać rankingu skanera/progu 8% bez nowej hipotezy i jawnej decyzji operatora.
