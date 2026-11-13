# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-13  
**Bieżący `main`:** `f991f3af01ca857dcbbd6ab58a12d83106b97cfc`  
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
| [#52](https://github.com/skippy91-pl/idleclans-market-scanner/pull/52) | Synchronizacja dokumentacji po PR #51 | Scalony squash | `257e6597da0e74e627c46078be214a1bbb315cd1` |
| [#53](https://github.com/skippy91-pl/idleclans-market-scanner/pull/53) | Status płynności w powiadomieniach i analiza progów | Scalony squash | `2b1b41495dcc4172f185fa015944cc729a3e07f9` |
| [#54](https://github.com/skippy91-pl/idleclans-market-scanner/pull/54) | Domknięcie przepływu CLI Market Flipper i ilości powiadomień Discord | Scalony squash | `f991f3af01ca857dcbbd6ab58a12d83106b97cfc` |

PR #49 uporządkował hierarchię dokumentów i protokół pracy agenta. PR #50 zwiększył pokrycie testami parserów i analizy księgi. PR #51 dodał ocenę wielopoziomowej głębokości i natychmiastowego sweepu. PR #52 zsynchronizował dokumentację po PR #51, PR #53 wdrożył stan powiadomień per przedmiot/ilość oraz analizę progów świadomą widocznej płynności, a PR #54 domknął przepływ ilości rekomendacji przez CLI, migawkę, stan i payload Discord. Aktualny `main` wskazuje na squash commit PR #54.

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
- `quantity_scenarios[*].priority_passive` (bieżąca gałąź rozwojowa) dodaje wycenę pasywnego pozycjonowania `best_bid + undercut_ticks` / `best_ask - undercut_ticks` bez modyfikowania `reference_prices`. Wariant jest jawnie niewykonalny dla `undercut_ticks == 0`, niepełnej księgi lub spreadu zbyt wąskiego; przy dodatnim spreadzie oblicza wymagany kapitał, przychód po 1%/ustawionym podatku, `net_profit`, `net_roi_pct` i `profitable`.
- `execution_feasibility` ocenia wszystkie zwrócone poziomy ASK dla wejścia i BID dla wyjścia. Raportuje `sufficient_visible_liquidity`, `liquidity_limited` albo `incomplete_book`, widoczne i brakujące ilości, fill ratio oraz VWAP.
- PnL sweepu jest podawany tylko przy pełnym pokryciu żądanej ilości po obu stronach. Jedna sekwencyjna migawka nie jest prawdopodobieństwem fillu, gwarancją realizacji, pozycją FIFO, ETA ani zrealizowaną transakcją.
- `discord.py` kwalifikuje nowe raporty do rekomendacji tylko przy dodatnim potencjale pasywnego Top 1 i wystarczającej widocznej płynności dla wymaganej ilości. Ograniczone i niekompletne księgi trafiają do osobnego ostrzeżenia, nie do listy rekomendacji. Zachowana jest obsługa starszych raportów bez nowych pól.
- Dla `priority_passive` Discord zachowuje Top 1 jako główny plan i dodaje wyłącznie linię porównawczą dla wariantu wykonalnego i zyskownego; wąski spread lub nieopłacalność po podatku są oznaczane tekstowo. Brak nowego pola w starszych raportach nie zmienia ich renderowania.
- `notification_state.py` utrzymuje tabelę `recommendation_state_v2` z kluczem `(item_id, quantity)`, status płynności, aktywność, oczekujące zdarzenie, czas ostatniego skutecznego alertu i bazowy zysk. Migracja v1 przypisuje stare rekordy do domyślnej ilości i statusu `legacy_top1`. Ograniczona/niekompletna płynność nie uruchamia cooldownu; czas i baseline przesuwają się dopiero po potwierdzonym POST Discord.
- `thresholds.py` analizuje `reference_prices` i `execution_feasibility` offline. Nowe raporty wymagają `sufficient_visible_liquidity`, pełnego pokrycia ilości oraz zgodnego `requested_quantity`; historyczne raporty bez `execution_feasibility` zachowują regułę Top 1. Wyniki obejmują statusy, fill ratio, VWAP i agregację per snapshot/item/ilość.
- `journal.py` zapisuje wyłącznie ręcznie zaobserwowane zdarzenia ofert i rzeczywiste zmiany salda złota. Symulowany sweep ani szacowany PnL nie są księgowane jako realizacja.

## Jakość i CI

Ostatnia pełna weryfikacja aktualnego `main`: [GitHub Actions CI #339](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43490386137), commit `f991f3af01ca857dcbbd6ab58a12d83106b97cfc`, wynik **success**. Workflow wykonał Ruff, 296 testów `unittest`, raport branch coverage i kompilację; joby SSH, audytu VPS oraz deployu zostały pominięte. PR #54 raportował `tools/market_flipper.py` na poziomie 98% Cover (134 instrukcje, 36 gałęzi; 1 niepokryta instrukcja i 3 częściowo pokryte gałęzie).

Weryfikacja gałęzi [Draft PR #55](https://github.com/skippy91-pl/idleclans-market-scanner/pull/55): [GitHub Actions CI #347](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43513711354), HEAD `76ee4881aa57d865df8316e7ca47ffaff69b3b59`, wynik **success**. Wykonano 307 testów `unittest`; `ruff check` i kompilacja przeszły. Branch coverage `core.py`: 100% (216 instrukcji, 96 gałęzi, brak niepokrytych/ częściowo pokrytych gałęzi). Coverage.py `Cover`: `discord.py` 91% (184 instrukcje, 84 gałęzie) oraz `tools/market_flipper.py` 98% (143 instrukcje, 38 gałęzi). Globalny, informacyjny `ruff format --check .` zgłosił 25 historycznie nieformatowanych plików, ale żaden z siedmiu zmienionych plików Python w PR #55 nie znajduje się na tej liście. Joby SSH, audytu i deployu zostały pominięte.

| Metryka / moduł | Wynik | Interpretacja |
|---|---:|---|
| Testy regresyjne | 296 | Pełny zestaw `unittest`, CI #339 success |
| `core.py` | 100% branch coverage | 88 gałęzi, 0 częściowo pokrytych gałęzi |
| `api.py` | 98% Cover | Coverage.py łączy pokrycie instrukcji i gałęzi; 22 gałęzie, 1 częściowo pokryta |
| `discord.py` | 90% Cover | Baseline CI #334; Coverage.py łączy pokrycie instrukcji i gałęzi; 68 gałęzi, 12 częściowo pokrytych |
| `notification_state.py` | 97% Cover | 166 instrukcji, 72 gałęzie; 4 częściowo pokryte miejsca gałęziowe |
| `thresholds.py` | 100% Cover | 256 instrukcji, 88 gałęzi; brak niepokrytych instrukcji i gałęzi |
| `tools/market_flipper.py` | 98% Cover | CI PR #54: 134 instrukcje, 36 gałęzi; 1 niepokryta instrukcja i 3 częściowo pokryte gałęzie |
| Pakiet Market Flipper | 82% Cover | Łączny wynik raportu Coverage.py po PR #53 |
| Ruff | `ruff==0.17.5`, `E/F/I/B/UP` | `ruff check` przechodzi |
| Ruff Format | 29 plików do formatowania | Raport repozytoryjny jest informacyjny i nieblokujący; pliki Python zmienione w PR #53 są sformatowane |

Wartości `98%` dla `api.py` i `90%` dla `discord.py` pochodzą z kolumny `Cover` Coverage.py, która łączy instrukcje i gałęzie. Nie są one deklarowane jako samodzielne procenty branch coverage. W całym repozytorium pozostały 33 wcześniej niesformatowane pliki; nie należy wykonywać masowego formatowania w ramach niezwiązanego zadania.

Sandbox agenta nie ma dostępu do sieci ani DNS. Odczyt GitHub i CI odbywa się przez dostępne narzędzia GitHub. Weryfikację zależności, lintera, testów i kompilacji zapewnia GitHub Actions.

## Dokumenty źródłowe pilotażu

- [Dokument i prerejestracja 7-dniowego pilotażu](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie wyników](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport końcowy i werdykt NO-GO](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

## Punkt startowy dla kolejnej sesji (Handoff)

Przed rozpoczęciem każdego zadania agent ponownie wykonuje protokół z [AGENTS.md](AGENTS.md).

1. **Market Flipper — priorytetowe pozycjonowanie pasywne:** [Draft PR #55](https://github.com/skippy91-pl/idleclans-market-scanner/pull/55) na gałęzi `feat/market-flipper-undercut-pricing`; implementacja i 11 nowych testów, CI #347 success (307 testów) oraz wymagane metryki pokrycia potwierdzone. PR pozostaje Draft i nie jest scalony; oczekuje na przegląd.
2. **Market Flipper — walidacja ręcznych realizacji:** porównać prognozy z rzeczywistymi zdarzeniami z `journal.py`, wykorzystując wyłącznie ręcznie przekazane fille i rzeczywiste zmiany złota. Dopiero odpowiednia próbka może uzasadnić metryki rotacji slotów i kapitału.
3. **Crafting Arbitrage V3/V3.1 — badania offline:** zbudować deterministyczny model kosztu receptury, dostępności składników i wyceny wyjścia, a następnie przeprowadzić walidację wrażliwości na tych samych fixture'ach. Bez automatycznego handlu.

Nie uruchamiać kolejnego pilotażu market-depth ani nie zmieniać rankingu skanera/progu 8% bez nowej hipotezy i jawnej decyzji operatora.
