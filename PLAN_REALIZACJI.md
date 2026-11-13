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
6. **Analiza progów offline:** istnieją `thresholds.py` oraz CLI `tools/analyze_flipper_thresholds.py`, które przetwarzają zapisane migawki bez sieci i bazy danych. Dotychczasowy eksperyment 5/10/15% pozostaje materiałem badawczym; próg 10% jest hipotezą do walidacji, nie zmianą produkcyjną.

### Następne etapy

1. **Stan płynności w `notification_state.py`:**
   - zapisywać status płynności per przedmiot i ilość docelową, bez utożsamiania go z samą wartością ROI;
   - definiować przejścia między `sufficient_visible_liquidity`, `liquidity_limited` i `incomplete_book`;
   - powiązać zmiany statusu z deduplikacją i cooldownem w sposób, który nie generuje alertów przy każdym skanie;
   - zachować regułę, że stan ostatniego skutecznego powiadomienia zmienia się dopiero po udanym POST;
   - dodać migracje i testy offline dla istniejącej bazy stanu oraz wszystkich przejść.
2. **Kalibracja płynności w `thresholds.py` i `tools/analyze_flipper_thresholds.py`:**
   - rozszerzyć wejście o `reference_prices` i `execution_feasibility`, zachowując obsługę historycznych snapshotów;
   - raportować kompletność księgi, statusy płynności, widoczne fill ratio, VWAP wejścia/wyjścia i PnL wyłącznie dla pełnego pokrycia;
   - agregować obserwacje per `item_id`, ilość i migawkę, w tym mediany/percentyle oraz stabilność między migawkami;
   - zachować rozróżnienie braku danych, niekompletnej księgi i wartości zero. Wszystkie testy i kalibracje pozostają offline.
3. **Dłuższa obserwacja i walidacja ręczna:**
   - używać tylko jawnie zatwierdzonych i zachowanych migawek z timestampami;
   - porównywać potencjał Top 1 i symulację sweepu z rzeczywistymi fillami zapisanymi w dzienniku;
   - mierzyć czas pierwszego fillu, pełnej realizacji, slot-hours i gold-hours dopiero na rzeczywistych zdarzeniach;
   - nie wyciągać prawdopodobieństwa fillu lub ETA z pojedynczej migawki.
4. **Ocena wpływu i decyzja produkcyjna:** ewentualna zmiana kryteriów rekomendacji, progów lub powiadomień wymaga osobnej hipotezy, offline'owej walidacji, PR/CI i jawnej decyzji operatora. Bez automatycznego składania lub edycji ofert.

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

