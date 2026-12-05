> **Status:** AKTUALNY  
> **Zakres:** Instrukcja deterministycznej analizy trendów na lokalnych danych historii cen.  
> **Ostatnia merytoryczna zmiana:** 2026-11-18  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Analiza trendów z historii cen IdleClans

Narzędzie `tools/analyze_market_history_trends.py` wykonuje lokalną, deterministyczną analizę zagregowanych obserwacji cen. Obsługuje znormalizowany CSV oraz CSV.GZ z kolumnami `item_id`, `timestamp_utc`, `average_price`, `trade_volume`. Kolumna `item_name` jest opcjonalna.

## Uruchomienie

Pobierz lokalnie wzbogacony raport historii z Colaba, następnie uruchom z katalogu repozytorium:

~~~bash
python tools/analyze_market_history_trends.py \
  --input /ścieżka/do/idleclans_market_history_1y_normalized_named.csv \
  --output-dir /ścieżka/do/market-history-report
~~~

Narzędzie utworzy trzy pliki w katalogu wyjściowym:

- `market_history_trends_by_item.csv`: metryki dla każdego ID, m.in. liczba obserwacji, zakres cen, zmiana na dostępnych końcach, dokładna zmiana 13-tygodniowa, dostępna zmiana całego zakresu, wiek ostatniej obserwacji oraz wolumen.
- `market_history_trends_summary.json`: zagregowane metryki, rozkład zmian, zakres timestampów i liczbę przedmiotów z porównywalnymi punktami krańcowymi.
- `market_history_trends_report.md`: raport po polsku z medianą, kwartylami oraz największymi wzrostami i spadkami.

Dla oryginalnego CSV.GZ można wskazać bezpośrednio plik skompresowany. Narzędzie nie pobiera API, nie czyta SQLite i nie wysyła webhooków.

## Zależność offline

Polars jest zależnością opcjonalną i nie należy do produkcyjnego `requirements.txt`.
W środowisku używanym do lokalnej analizy zainstaluj ją osobno:

~~~bash
python -m pip install -r requirements-offline.txt
~~~

Wczytywanie CSV/CSV.GZ korzysta z `polars.scan_csv`, jawnych typów kolumn,
filtrowania walidacyjnego i deduplikacji po `(item_id, timestamp)` z zachowaniem
ostatniej obserwacji. Potok jest materializowany przez `collect(engine="streaming")`.
Brak Polars powoduje czytelny komunikat instalacyjny; produkcyjny VPS nie wymaga
tej zależności.

## Deduplikacja rekordów

Wcześniejszy parser odrzucał plik przez `ValueError`, gdy napotkał powtórzony
klucz `(item_id, timestamp_utc)`. Aktualny potok Polars celowo zmienia tę
politykę: `unique(subset=["item_id", "timestamp"], keep="last")` zachowuje
ostatni wiersz dla danego przedmiotu i timestampu. W praktyce późniejsza
obserwacja zastępuje wcześniejszą, a raportowane metryki są liczone na zbiorze
po deduplikacji. Jest to świadoma zmiana kontraktu wejściowego, a nie
równoważne zachowanie starego parsera.

## Metodologia

- 13 tygodni to dokładne porównanie timestampu końcowego ze timestampem o 91 dni wcześniejszym.
- Pełny dostępny zakres wymaga punktu na pierwszym i ostatnim timestampie zbioru. W zebranym archiwum to 364 dni.
- Brak dokładnego punktu krańcowego oznacza brak wyniku dla danego okresu. Nie interpolujemy ceny.
- API pomija kubełki, w których nie było transakcji. Brak rekordu przedmiotu dla timestampu nie jest automatycznie błędem pobrania.
- Zmiany między sąsiednimi obserwacjami są opisywane jako ruch pomiędzy obserwacjami, nie jako ruch tygodniowy, ponieważ odstęp może przekraczać siedem dni.
- Do testów nie dodaje się zewnętrznego rocznego archiwum ani raportów wygenerowanych z niego. Testy używają danych syntetycznych.

## Ograniczenia

Historia jest zagregowana. Nie zawiera każdej transakcji ani historycznych migawek najwyższej oferty kupna. Zmiana średniej ceny nie dowodzi, że można było kupić lub sprzedać przedmiot po wskazanej cenie. To analiza opisowa, nie backtest rentowności ani ranking okazji arbitrażowych.

## Testy

~~~bash
python -m unittest discover -s tests -p 'test_market_history_trends.py' -v
python -m unittest discover -s tests -v
~~~
