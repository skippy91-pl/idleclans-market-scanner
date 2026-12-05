> **Status:** AKTUALNY  
> **Zakres:** Instrukcja offline wzbogacania raportów historii rynku o nazwy przedmiotów.  
> **Ostatnia merytoryczna zmiana:** 2026-10-25  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Wzbogacanie raportów historii rynku o nazwy przedmiotów

Narzędzie **tools/enrich_market_history_names.py** dodaje kolumnę **item_name** do istniejących raportów CSV, dopasowując ją po stabilnym identyfikatorze **item_id**. Obsługuje wejścia CSV oraz CSV.GZ. Nie zmienia źródła i zapisuje nowe pliki z sufiksem **_named.csv**.

## Dane wejściowe

1. Lokalny zrzut metadanych z GET https://query.idleclans.com/api/Items/metadata, zapisany jako JSON (lista rekordów zawierających **id** i **name**). Pobranie należy wykonać osobno. Narzędzie wzbogacające jest offline i nie wykonuje żądań sieciowych.
2. Jeden lub więcej raportów CSV z kolumną **item_id**.

Nie commituj całego historycznego archiwum ani produkcyjnych danych do repozytorium. Zrzut metadanych i raporty wygeneruj poza repo albo w katalogu lokalnym ignorowanym przez Git.

## Uruchomienie

~~~bash
python tools/enrich_market_history_names.py \
  --metadata /ścieżka/do/idleclans_items_metadata.json \
  --input /ścieżka/do/idleclans_market_history_1y_normalized.csv.gz \
  --input /ścieżka/do/idleclans_market_history_1y_item_coverage.csv \
  --input /ścieżka/do/idleclans_market_history_13_week_average_price_change.csv \
  --output-dir /ścieżka/do/named-reports
~~~

Narzędzie tworzy trzy odpowiednio nazwane pliki CSV oraz **item_metadata_enrichment_report.json**. Raport zawiera hashe SHA-256 wejść/wyjść, liczbę wierszy, liczbę unikalnych identyfikatorów i listę ID bez nazwy w katalogu.

## Reguły walidacji

- **item_id** jest kluczem dopasowania; nazwa przedmiotu nie jest kluczem.
- Zduplikowane ID w metadanych są błędem, a nie powodem do arbitralnego wyboru nazwy.
- Kolumna **item_name** jest umieszczana bezpośrednio za **item_id**; istniejąca kolumna o tej nazwie jest zastępowana.
- Nieznane ID pozostają w raporcie jako **Item #<id>**; brakujące/niepoprawne ID jako **Unknown item**. Raport jawnie rejestruje brakujące nazwy.
- Liczba wierszy i pozostałe kolumny muszą pozostać niezmienione.
- Metadane i CSV są wejściami zewnętrznymi. Kod nie zapisuje niczego do API, bazy SQLite, stanu scannera ani webhooków.

## Testy

~~~bash
python -m unittest discover -s tests -p 'test_market_history_enrichment.py' -v
python -m unittest discover -s tests -v
~~~
