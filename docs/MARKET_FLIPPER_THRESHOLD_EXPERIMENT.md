> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-13  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

# Market Flipper — eksperyment progów rentowności

**Status:** eksperyment wykonany 2026-11-12; trzy migawki i analiza offline zakończone; wyniki: [raport wynikowy](MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md)  
**Zatwierdzony zakres:** 2026-11-12  
**Właściciel:** Damian  
**Gałąź robocza:** `experiment/market-flipper-thresholds`

## 1. Cel i decyzje

Celem jest porównanie minimalnego ROI netto **5%, 10% i 15%** oraz ilości **100, 250, 500 i 1 000 sztuk**. Dodatkowo raportuje się ranking według nominalnego potencjalnego zysku i według ROI.

Eksperyment ma ustalić kompromis pomiędzy liczbą kandydatów, rentownością procentową, nominalnym potencjałem zysku, wymaganym kapitałem, widoczną ilością oraz krótkoterminową powtarzalnością sygnału.

Nie zmienia on produkcyjnego rankingu, progów, rekomendacji Discord ani konfiguracji VPS.

## 2. Zatwierdzone parametry

| Parametr | Wartość |
|---|---:|
| Progi ROI netto | 5%, 10%, 15% |
| Ilości | 100, 250, 500, 1 000 |
| Liczba migawek | 3 |
| Odstęp pomiędzy migawkami | 30 minut |
| Łączny czas pomiaru | ok. 60 minut |
| Limit głębokości na migawkę | 100 przedmiotów |
| Rankingi | nominalny potencjalny zysk oraz ROI |
| Discord | wyłączony |
| Zapis do produkcyjnej SQLite | zabroniony |
| Handel automatyczny | poza zakresem |

Każda migawka jest osobnym odczytem rynku. Wybór do 100 przedmiotów nadal opiera się na bieżącej selekcji API Flippera według surowego `tradeVolume` malejąco. Jednostka i semantyka tej wartości pozostają niezweryfikowane. Próbka nie jest zatem reprezentatywnym losowaniem całego rynku.

Podatek jest pobierany na nowo dla każdej migawki z `GET /api/Configuration/market-settings`. Odpowiedź API zawiera camelCase `sellTaxPercentage`, które kolektor normalizuje jawnie do `settings.sell_tax_percentage`. W `settings` migawki zapisywane są również `sell_tax_source_endpoint`, `sell_tax_source_field`, `sell_tax_request_started_at_utc` oraz `sell_tax_fetched_at_utc`. Każdy kandydat zawiera własne `sell_tax_percentage`; analizator wymaga zgodności tej wartości z ustawieniem migawki. Brak/niepoprawny podatek, brak znacznika czasu ze strefą czasową, nieznane źródło lub rozbieżność podatku kandydata blokują analizę tej migawki. Nie istnieje domyślna stawka 0%.

Migawki zapisane przed wprowadzeniem znacznika czasu i metadanych źródła nie spełniają nowych kryteriów audytowalności. Do nowego przebiegu należy wykonać świeże skany; historyczne wyniki już opublikowane pozostają odrębnym zapisem poprzedniego eksperymentu.

## 3. Pozyskanie migawek

Wykonać trzy osobne skany w odstępach 30 minut. Każdy skan musi zapisać pełny raport JSON, zawierający ceny, podatek, poziomy ofert i scenariusze ilościowe.

Przykładowe polecenie (zmienić nazwę pliku dla każdej migawki):

```bash
python tools/market_flipper.py scan --limit 100 --quantities 100,250,500,1000 --output data/flipper_threshold/snapshot_01.json
```

Powtórzyć po 30 i 60 minutach, używając odpowiednio `snapshot_02.json` i `snapshot_03.json`.

Polecenie wykonuje tylko GET. Nie dodawać `--discord`. Każdy raport ma własny `captured_at_utc`; zachować oryginalne pliki wejściowe bez edycji. Jeżeli skan zwróci mniej niż 100 poprawnych ksiąg lub błędy elementów, zachować raport i uwzględnić ograniczenia w interpretacji. Nie ponawiać agresywnie żądań w przypadku 429.

## 4. Metodologia

### 4.1 Pasywny scenariusz BUY → SELL

Obecny Flipper wylicza jednostkowy potencjał po podatku:

```text
net_profit_per_unit = best_ask_price * (1 - sell_tax_percentage / 100) - best_bid_price
passive_roi_pct = net_profit_per_unit / best_bid_price * 100
```

Dla ilości `q`:

- wymagany kapitał = `best_bid_price × q`;
- potencjalny zysk netto = `net_profit_per_unit × q`;
- ROI pozostaje równy `net_margin_pct`.

Kandydat dla danej ilości kwalifikuje się do tabeli ilościowej tylko wtedy, gdy ROI osiąga dany próg, a najlepszy poziom BUY i SELL pokrywa całą ilość (`top_level_covers_quantity`). Pokrycie poziomu jest wyłącznie filtrem widocznej ilości, nie szacunkiem prawdopodobieństwa realizacji ani pozycji FIFO. Wynik zakłada pasywne wypełnienie po obserwowanych cenach.

### 4.2 Natychmiastowy sweep księgi

To odrębna analiza. Dla każdej ilości używa istniejącego `quantity_scenarios[q].immediate_book_sweep`. Wynik PnL i ROI jest raportowany tylko, jeśli obie strony mogą zostać w całości wypełnione na zwróconych poziomach.

- koszt wejścia = `buy_through_asks.gross_value_for_visible_fill`;
- przychód netto = `sell_through_bids.gross_value_for_visible_fill × (1 - tax)`;
- PnL = przychód netto − koszt wejścia;
- ROI sweep = PnL / koszt wejścia × 100%.

Nie imputować brakujących poziomów. Nie traktować sweep jako strategii pasywnej ani potencjalnego zysku z późniejszej sprzedaży.

### 4.3 Rankingi i statystyki

Dla każdego progu i ilości raportować liczbę kwalifikujących się przedmiotów, medianę ROI, medianę i maksimum nominalnego potencjalnego zysku, medianę wymaganego kapitału oraz dane o pokryciu ilości. Oddzielnie tworzyć rankingi Top 10 według nominalnego zysku i ROI.

Statystyki obejmują wyłącznie poprawne, kompletne obserwacje. Brak danych nie jest zerem. Wartości z różnych migawek są obserwacjami, a nie unikalnymi przedmiotami; raport rozróżnia liczbę obserwacji i liczbę unikalnych ID. Rankingi Top 10 są jednak agregowane i deduplikowane po item_id: każdy przedmiot występuje w rankingu maksymalnie raz, a sortowanie wykorzystuje medianę z kwalifikujących się migawek. Agregat per item_id/próg/ilość pokazuje obecność, kwalifikacje oraz medianę/minimum/maksimum ROI.

### 4.4 Stabilność

Łączyć obserwacje między migawkami po `item_id`. Dla przedmiotów obecnych w co najmniej jednej migawce raportować liczbę wystąpień, liczbę możliwych migawek, medianę/minimum/maksimum ROI oraz zmianę cen i widocznej ilości, gdy dane są dostępne. Brak przedmiotu w kolejnej migawce nie oznacza ROI=0; może wynikać ze zmiany selekcji 100 kandydatów lub błędu API.

Trzy migawki w ciągu godziny mierzą wyłącznie krótkoterminową powtarzalność. Nie dowodzą długoterminowej trwałości spreadu, prawdopodobieństwa fillu ani zrealizowanej rentowności.

## 5. Artefakty

Analizator offline `tools/analyze_flipper_thresholds.py` przyjmuje trzy pliki JSON i generuje:

- `<prefix>.json` — pełne podsumowanie, tabele progów/ilości, rankingi i stabilność;
- `<prefix>.md` — raport czytelny dla człowieka;
- `<prefix>.csv` — obserwacje per migawka, przedmiot, próg i ilość.

Przykład:

```bash
python tools/analyze_flipper_thresholds.py \
  --input data/flipper_threshold/snapshot_01.json \
  --input data/flipper_threshold/snapshot_02.json \
  --input data/flipper_threshold/snapshot_03.json \
  --output-prefix data/flipper_threshold/results
```

Raport zachowuje źródłowe timestampy, progi i ilości. JSON schema v2 zawiera item_aggregates (agregacja per item_id/próg/ilość) i sweep_summaries (kompletność, dodatni/zerowy/ujemny PnL, mediany i zakresy), a rankingi Top 10 są deduplikowane po item_id. CSV nadal eksportuje szczegółowe obserwacje wraz z wartością podatku i timestampem jej pobrania dla każdej migawki. Analizator nie wykonuje żądań sieciowych, nie otwiera SQLite i nie wysyła webhooków.

## 6. Testy i kryteria ukończenia

Testy jednostkowe muszą pokrywać obliczenia po podatku, walidację źródła i timestampu podatku dla każdej migawki, zgodność podatku wiersza kandydata z ustawieniami migawki, granice progów, ilości, pokrycie top-of-book, sweep kompletny/niekompletny, brakujące dane, stabilność między migawkami oraz deterministyczne generowanie artefaktów.

Eksperyment jest gotowy do oceny, gdy:
1. istnieją trzy migawki z timestampami i zachowanymi błędami;
2. raport offline przetwarza je bez brakujących/niepoprawnych danych krytycznych;
3. wszystkie testy przechodzą;
4. można odtworzyć raport z tych samych wejść;
5. ograniczenia próby i metodologii są jawnie przedstawione.

Jeżeli migawki nie są kompletne, nie uzupełniać braków zerami ani nie przedstawiać częściowego zbioru jako pełnego eksperymentu.

## 7. Ograniczenia i interpretacja

- `tradeVolume` pozostaje surowe, o niepotwierdzonej jednostce; selekcja 100 przedmiotów może pomijać mniej aktywne, ale atrakcyjne pozycje.
- Migawki są sekwencyjne, nie atomowe. Dane poszczególnych endpointów mogą pochodzić z nieco różnych chwil.
- Najlepszy BID/ASK i widoczna ilość nie dowodzą, że nasza oferta zostanie zrealizowana.
- Pasywny potencjał nie jest zrealizowanym PnL; nie uwzględnia czasu oczekiwania, konkurencji, zmian cen ani kosztu alternatywnego slotu.
- Natychmiastowy sweep jest osobnym scenariuszem i może być ujemny nawet przy dodatnim pasywnym spreadzie.
- Trzy migawki w jednej godzinie nie są backtestem ani walidacją strategii w długim okresie.

## 8. Granica wdrożenia

Wynik eksperymentu jest materiałem decyzyjnym. Nie zmienia automatycznie progu Discord, jego deduplikacji, rankingu produkcyjnego, crona, baz ani konfiguracji VPS. Ewentualna zmiana produkcyjna wymaga osobnej decyzji właściciela i osobnego PR/etapu wdrożenia.

## 9. Dziennik realizacji

| Data | Etap | Wynik |
|---|---|---|
| 2026-11-12 | Plan zatwierdzony | 3 progi, 4 ilości, 3 migawki, limit 100 |
| 2026-11-12 | Implementacja | Analizator offline, CLI i testy gotowe; 196 testów CI zaliczonych |
| 2026-11-12 | Migawki | 3 kompletne migawki co ok. 30 min; 97 przedmiotów na migawkę; bez błędów strukturalnych |
| 2026-11-12 | Analiza | JSON, Markdown i CSV wygenerowane; wyniki i plan dalszych działań w raporcie wynikowym |

## 10. Wynik pierwszego przebiegu i dalszy plan

Pierwszy przebieg zakończył się 2026-11-12. Trzy migawki wykonano o 18:51:10, 19:21:10 i 19:51:10 UTC. Analizator przetworzył 3 492 wiersze obserwacji i nie zgłosił błędów strukturalnych. Próg 10% został wskazany jako hipoteza do dalszej walidacji, nie jako zatwierdzona zmiana produkcyjna.

W 1 164 unikalnych (migawka, item_id, ilość) kompletnych sweepach wszystkie wyniki PnL były ujemne. Oznacza to brak opłacalnego natychmiastowego round-trip w badanej próbce; nie jest to test pasywnego fillu.

Pełne tabele wyników, przypadki ograniczonej płynności, ograniczenia metodologii i plan następnych etapów opisuje [raport wynikowy](MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md). Nie zmieniono kodu produkcyjnego, rankingu, progów Discord, crona ani konfiguracji VPS.
