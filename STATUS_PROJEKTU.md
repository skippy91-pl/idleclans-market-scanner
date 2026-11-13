# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-13  
**Bieżący `main`:** `cf07b4e6f29fc289ecfde769bbaa6fc7080a17e1`  
**Źródło prawdy:** wyłącznie ten dokument. Starsze checkpointy w Issues, planach i raportach historycznych nie opisują bieżącego stanu.

## Bieżący stan repozytorium i ostatnie kamienie milowe

| PR | Zakres | Stan | Commit scalający |
|---|---|---|---|
| [#27](https://github.com/skippy91-pl/idleclans-market-scanner/pull/27) | Izolacja testów i kontrakt klienta API | Scalony | `d79266305cdcd144c4fce27973fbb3261f8ec483` |
| [#35](https://github.com/skippy91-pl/idleclans-market-scanner/pull/35) | Raport i metodologia 7-dniowego pilotażu market-depth | Scalony | `735d07ac1d7ec175112409da8344893b01ff2618` |
| [#48](https://github.com/skippy91-pl/idleclans-market-scanner/pull/48) | Informacyjne baseline Ruff Format i branch coverage w CI | Scalony squash | `f998b2d00e3ccde10a5bd49ceac15bcbf348f00b` |
| [#49](https://github.com/skippy91-pl/idleclans-market-scanner/pull/49) | Konsolidacja dokumentacji i handoffu agenta | Scalony squash | `2cdf3f1f714949c2572e243ebbbc871244557299` |
| [#50](https://github.com/skippy91-pl/idleclans-market-scanner/pull/50) | Rozszerzenie testów API/core i branch coverage | Scalony squash | `66deef548eeda762759b7ecb2d9e6e964bd5f93b` |
| [#51](https://github.com/skippy91-pl/idleclans-market-scanner/pull/51) | Ocena wykonalności realizacji i widocznej płynności Market Flippera | Scalony squash | `cf07b4e6f29fc289ecfde769bbaa6fc7080a17e1` |

PR #49 uporządkował hierarchię dokumentów, protokół pracy agenta i usunął z dokumentacji wrażliwe dane historyczne. PR #50 zwiększył pokrycie testami parserów i analizy księgi. PR #51 dodał rozdzielenie pasywnego potencjału Top 1 od oceny widocznej głębokości i natychmiastowego sweepu. Aktualny `main` wskazuje bezpośrednio na commit scalający PR #51.

## Niezmienne decyzje produkcyjne

- `market_scanner.py` i `analyze_market_trends.py` pozostają w trybie utrzymaniowym.
- Ranking produkcyjny i próg marży `8%` pozostają bez zmian. Ich modyfikacja wymaga osobnej, wyraźnej decyzji operatora.
- 7-dniowy pilot market-depth zakończył się decyzją **NO-GO** dla zmian produkcyjnych. Wynik pilotażu nie stanowi zgody na zmianę rankingu, progu 8% ani wznowienie programu pilotażowego.
- Market Flipper jest głównym kierunkiem rozwoju. Rekomendacje opisują potencjał i warunki widoczne w migawce, nie gwarantowany fill. Handel pozostaje ręczny.
- Samo scalenie PR-a nie jest zgodą na wdrożenie, uruchomienie workflow deployu ani kontakt z VPS.

## Kontrakty danych i modułu Market Flipper

### Market Scanner / Trend Analyzer

Kontrakt `get_comprehensive_depth_and_capital()` w `analyze_market_trends.py`, utrwalony testami w PR #27, rozróżnia brak danych od prawidłowo pustej księgi:

- błąd transportu, HTTP, JSON lub nieprawidłowa struktura: `None`, prezentowane jako `n/d`;
- prawidłowa odpowiedź zawierająca puste listy ofert: metryki `0`;
- nie wolno zastępować awarii transportu/serwera zerowymi cenami, wolumenem ani kapitałem.

### Market Flipper

- `idleclans_market_flipper/api.py` pobiera dane rynku żądaniami GET. Moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert.
- `core.py` zachowuje kompatybilne pola raportu i rozdziela `reference_prices` (pasywne ceny referencyjne Top 1, surowy spread i potencjał po podatku) od `quantity_scenarios[*].execution_feasibility`.
- `execution_feasibility` ocenia wszystkie zwrócone poziomy ASK dla wejścia i BID dla wyjścia. Raportuje `sufficient_visible_liquidity`, `liquidity_limited` albo `incomplete_book`, widoczne i brakujące ilości, fill ratio oraz VWAP.
- PnL sweepu jest podawany tylko przy pełnym pokryciu żądanej ilości po obu stronach. Jedna sekwencyjna migawka nie jest prawdopodobieństwem fillu, gwarancją realizacji, pozycją FIFO, ETA ani zrealizowaną transakcją.
- `discord.py` kwalifikuje nowe raporty do rekomendacji tylko przy dodatnim potencjale pasywnego Top 1 i wystarczającej widocznej płynności dla wymaganej ilości. Ograniczone i niekompletne księgi trafiają do osobnego ostrzeżenia, nie do listy rekomendacji. Zachowana jest obsługa starszych raportów bez nowych pól.
- `notification_state.py` utrzymuje stan nowych/powracających/zmienionych rekomendacji i cooldown. Jawne zapamiętywanie zmian statusu płynności pozostaje kolejnym etapem, opisanym w Handoff.
- `journal.py` zapisuje wyłącznie ręcznie zaobserwowane zdarzenia ofert i rzeczywiste zmiany salda złota. Symulowany sweep ani szacowany PnL nie są księgowane jako realizacja.

## Jakość i CI

Ostatnia pełna weryfikacja PR #51: [GitHub Actions CI #324](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43477217316), commit wejściowy `2ff7cb3b33c88a7724dd2f1390d6afa731ce2de0`, wynik **success**. Workflow uruchomił pełne testy, Ruff, raport branch coverage i kompilację. Zestaw regresyjny został wykonany na 250 testach `unittest`.

| Metryka / moduł | Wynik | Interpretacja |
|---|---:|---|
| Testy regresyjne | 250 | Pełny zestaw `unittest`, CI #324 success |
| `core.py` | 100% branch coverage | 88 gałęzi, 0 częściowo pokrytych gałęzi |
| `api.py` | 98% Cover | Coverage.py łączy pokrycie instrukcji i gałęzi; 22 gałęzie, 1 częściowo pokryta |
| `discord.py` | 90% Cover | Coverage.py łączy pokrycie instrukcji i gałęzi; 68 gałęzi, 12 częściowo pokrytych |
| Pakiet Market Flipper | 80% Cover | Łączny wynik raportu Coverage.py |
| Ruff | `ruff==0.17.5`, `E/F/I/B/UP` | `ruff check` przechodzi |
| Ruff Format | 33 pliki do formatowania | Raport repozytoryjny jest informacyjny i nieblokujący; pliki Python zmienione w PR #51 są sformatowane |

Wartości `98%` dla `api.py` i `90%` dla `discord.py` pochodzą z kolumny `Cover` Coverage.py, która łączy instrukcje i gałęzie. Nie są one deklarowane jako samodzielne procenty branch coverage. W całym repozytorium pozostały 33 wcześniej niesformatowane pliki; nie należy wykonywać masowego formatowania w ramach niezwiązanego zadania.

Sandbox agenta nie ma dostępu do sieci ani DNS. Odczyt GitHub i CI odbywa się przez dostępne narzędzia GitHub. Weryfikację zależności, lintera, testów i kompilacji zapewnia GitHub Actions.

## Dokumenty źródłowe pilotażu

- [Dokument i prerejestracja 7-dniowego pilotażu](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie wyników](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport końcowy i werdykt NO-GO](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

## Punkt startowy dla kolejnej sesji (Handoff)

Przed rozpoczęciem każdego zadania agent ponownie wykonuje protokół z [AGENTS.md](AGENTS.md).

1. **Market Flipper — integracja statusów płynności z powiadomieniami:** rozszerzyć `notification_state.py` o jawne przechowywanie i porównywanie statusu płynności dla przedmiotu i ilości. Zdefiniować zachowanie przy przejściach `sufficient_visible_liquidity` ↔ `liquidity_limited` / `incomplete_book`, zachować deduplikację i cooldown oraz nie utożsamiać zmiany płynności ze zmianą ROI. Dodać deterministyczne testy offline i migrację stanu, jeżeli będzie potrzebna.
2. **Market Flipper — kalibracja offline:** rozszerzyć `thresholds.py` oraz istniejący CLI [`tools/analyze_flipper_thresholds.py`](tools/analyze_flipper_thresholds.py) o analizę `reference_prices` i `execution_feasibility`: rozkłady statusów, fill ratio, VWAP, kompletność głębokości i agregację per `item_id`/ilość między migawkami. Pracować wyłącznie na zamrożonych wejściach; braków nie imputować, a statusu widocznej płynności nie przedstawiać jako prawdopodobieństwa przyszłego fillu.
3. **Market Flipper — walidacja ręcznych realizacji:** porównać prognozy z rzeczywistymi zdarzeniami z `journal.py`, wykorzystując wyłącznie ręcznie przekazane fille i rzeczywiste zmiany złota. Dopiero odpowiednia próbka może uzasadnić metryki rotacji slotów i kapitału.
4. **Crafting Arbitrage V3/V3.1 — badania offline:** zbudować deterministyczny model kosztu receptury, dostępności składników i wyceny wyjścia, a następnie przeprowadzić walidację wrażliwości na tych samych fixture'ach. Bez automatycznego handlu.

Nie uruchamiać kolejnego pilotażu market-depth ani nie zmieniać rankingu skanera/progu 8% bez nowej hipotezy i jawnej decyzji operatora.
