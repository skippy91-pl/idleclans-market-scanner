> **Status:** AKTUALNY  
> **Zakres:** Kanoniczne podsumowanie zakończonego eksperymentu progów rentowności Market Flippera i jego wniosków.  
> **Ostatnia merytoryczna zmiana:** 2026-12-06  
> **Uwaga:** dokument opisuje wyłącznie eksperyment. Bieżący stan projektu znajduje się w [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Market Flipper — podsumowanie eksperymentu progów

## Status i wniosek

Eksperyment offline z 2026-11-12 został zakończony. Próg 10% pozostał kandydatem do dalszej walidacji, a nie zatwierdzoną zmianą produkcyjną. Nie zmieniono rankingu, progów Discord, harmonogramów, baz ani konfiguracji VPS.

## Zbiór i wyniki

- Wykonano trzy kompletne migawki w odstępach około 30 minut.
- Każda migawka zawierała 97 przedmiotów; łącznie wystąpiło 101 unikalnych `item_id`.
- Analizator przetworzył 3 492 obserwacje bez błędów strukturalnych.
- W 1 164 kompletnych kombinacjach natychmiastowego sweepu wszystkie wyniki PnL były ujemne.
- Scenariusz pasywny BUY → SELL pokazał kompromis między liczbą kandydatów a medianą ROI. Próg 10% był rozsądnym wariantem do kolejnego testu, ale krótka próbka nie uzasadniała zmiany produkcyjnej.

## Ograniczenia i bezpieczeństwo

Widoczny top-of-book nie dowodzi realizacji zlecenia, pozycji FIFO ani stabilności spreadu. Trzy migawki w ciągu godziny nie są backtestem ani walidacją długoterminową. Natychmiastowy sweep i scenariusz pasywny to odrębne modele i nie wolno ich utożsamiać.

Analizator działa offline. Nie automatyzowano składania, edycji ani anulowania ofert. Discord pozostawał wyłączony, a produkcyjne progi, bazy, cron i VPS nie były modyfikowane.

## Źródła scalenia

Pliki źródłowe pozostają zachowane jako szczegółowy protokół i raport wynikowy.

| Źródło pierwotne | Zachowana ścieżka | Status źródła | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| `MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md` | [experiment.md](experiment.md) | HISTORYCZNY | 2026-11-13 |
| `MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md` | [results-2026-11-12.md](results-2026-11-12.md) | HISTORYCZNY | 2026-11-13 |
