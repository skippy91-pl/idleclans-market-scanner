# Plan realizacji — mapa dalszego rozwoju

Ten dokument jest mapą kierunków pracy, nie rejestrem bieżącego statusu. Stan, decyzje, SHA i metryki znajdują się wyłącznie w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Zasady operacyjne agenta określa [AGENTS.md](AGENTS.md).

## Główny kierunek: Market Flipper

Market Flipper pozostaje głównym obszarem nowych funkcji. Prace mają poprawiać wiarygodność oceny rentowności, głębokości rynku, płynności, wykorzystania slotów i rotacji kapitału. Handel pozostaje ręczny, a narzędzia analityczne nie mogą przedstawiać widocznej księgi jako gwarancji realizacji.

### Zrealizowane etapy

1. **Odczyt i walidacja danych rynku:** niezależny klient API GET-only, parsowanie ustawień, katalogu, aktywności i poziomów księgi; rozróżnienie księgi pustej, niekompletnej i błędnej odpowiedzi.
2. **Potencjał pasywny Top 1:** ceny referencyjne, spread przed podatkiem i potencjalny wynik po podatku są jawnie oddzielone od wykonania transakcji.
3. **Ocena wykonalności i płynności — PR #51:** wdrożono `reference_prices` oraz `quantity_scenarios[*].execution_feasibility`. Model analizuje wszystkie zwrócone poziomy ASK (wejście) i BID (wyjście), szacuje widoczne ilości, brakujące ilości, fill ratio i VWAP, a następnie klasyfikuje przypadek jako `sufficient_visible_liquidity`, `liquidity_limited` lub `incomplete_book`. PnL sweepu jest dostępny wyłącznie przy pełnym pokryciu obu stron.
4. **Raportowanie Discord:** rekomendacje nowych raportów wymagają dodatniego pasywnego potencjału Top 1 i wystarczającej widocznej głębokości dla ilości docelowej. Ograniczone/niekompletne księgi są przedstawiane osobno jako ostrzeżenia. Raporty starszego schematu zachowują kompatybilność.
5. **Dziennik ręcznych ofert:** lokalny SQLite rejestruje ręcznie wprowadzone oferty, zdarzenia fill/partial fill, anulowanie, zakończenie, odbiór i rzeczywiste zmiany złota. Raport zysku na slot na godzinę wymaga zamkniętego, zbilansowanego cyklu i potwierdzonego rozliczenia.
6. **Analiza progów offline — PR #53:** `thresholds.py` i CLI `tools/analyze_flipper_thresholds.py` analizują zapisane migawki, oddzielając pasywny Top 1 od sweepu, statusy płynności, fill ratio, VWAP oraz agregacje per przedmiot/ilość. CLI zapisuje JSON, Markdown i CSV bez sieci ani bazy danych. Eksperyment 5/10/15% pozostaje materiałem badawczym; próg 10% nie jest zmianą produkcyjną.
7. **Stan powiadomień v2 — PR #53:** trwałe śledzenie `recommendation_state_v2` per `(item_id, quantity)`, migracja v1, rejestrowanie statusów widocznej płynności i cooldown uruchamiany wyłącznie po skutecznej wysyłce alertu.
8. **Ilość rekomendacji Discord w CLI — PR #54:** `--discord-quantity` płynie bez rozjazdu przez scenariusze migawki, selekcję, stan powiadomień per `(item_id, quantity)` i payload Discord; narzędzie offline progów ma wielokrotne wejścia i trzy formaty raportu.
9. **Priorytetowe pozycjonowanie pasywne — [PR #55](https://github.com/skippy91-pl/idleclans-market-scanner/pull/55):** scalony squash na `main` (`a91ae6d7b622e86704476b4ba1368b78b16e2556`). `priority_passive` wycenia `best_bid + undercut_ticks` i `best_ask - undercut_ticks`, odrzuca przecięcie spreadu, liczy wynik po podatku i pozostawia Top 1 jako bazę.

### Następne etapy

1. **Walidacja ręcznych realizacji:** porównać potencjał Top 1 i wariant priorytetowy z ręcznie zgłoszonymi fillami oraz rzeczywistymi zmianami salda zapisanymi w `journal.py`. Nie wnioskować o kolejce, ETA ani fill probability z pojedynczej migawki.
2. **Dłuższa obserwacja i walidacja ręczna:**
   - używać tylko jawnie zatwierdzonych i zachowanych migawek z timestampami;
   - mierzyć czas pierwszego fillu, pełnej realizacji, slot-hours i gold-hours dopiero na rzeczywistych zdarzeniach;
   - nie wyciągać prawdopodobieństwa fillu lub ETA z pojedynczej migawki.
3. **Ocena wpływu i decyzja produkcyjna:** ewentualna zmiana kryteriów rekomendacji, progów lub powiadomień wymaga osobnej hipotezy, offline'owej walidacji, PR/CI i jawnej decyzji operatora. Bez automatycznego składania lub edycji ofert.

Dokumenty implementacyjne: [instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md), [projekt i ograniczenia](docs/MARKET_FLIPPER_DESIGN.md), [metodologia eksperymentu progów](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md) i [wyniki eksperymentu](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md).

## Badania offline arbitrażu craftingowego

### V3 — model bazowy

- Zdefiniować reprezentację receptur i zależności składników jako jawny graf.
- Obliczać koszt wejściowy pełnego łańcucha oraz wartość wyjściową produktu końcowego na wspólnym, zamrożonym zbiorze danych.
- Oddzielnie raportować koszty, podatek, dostępne ilości i teoretyczny wynik netto.
- Oznaczać brakujące ceny, niedostępną ilość i niepotwierdzone założenia zamiast imputować je zerami.
- Zapewnić deterministyczne fixture'y i testy offline.

### V3.1 — walidacja i analiza wrażliwości

- Porównać wyniki z V3 na dokładnie tym samym wejściu.
- Sprawdzić wrażliwość wyniku na zmianę kosztów składników, ceny wyjściowej, podatku i dostępnej ilości.
- Uwzględnić ograniczenia płynności na wejściu i wyjściu oraz scenariusze niepełnego łańcucha.
- Raportować zakres wyniku i przyczyny odrzucenia, nie tylko pojedynczy ROI.
- Utrzymać badania poza produkcją; nie składać ofert ani nie automatyzować craftingu.

## Archiwum 7-dniowego pilotażu market-depth

To materiały źródłowe do wniosków historycznych, a nie aktywny backlog ani zgoda na zmianę produkcji:

- [Dokument i prerejestracja](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie danych](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport wyników](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

