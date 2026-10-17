# Testy izolacji przepływu skanera — 2026-10-17

## Zmiana w PR #15

Dodano `tests/test_market_scanner_isolation.py` z dwoma testami regresyjnymi. Wszystkie zależności mogące wywołać skutki uboczne są zastępowane atrapami; testy nie używają prawdziwego API, bazy, pliku stanu ani webhooków.

### Test 1: krytyczny błąd danych wejściowych

`test_critical_market_data_failure_stops_before_writes_and_notifications` wymusza błąd pobierania/odczytu podatku rynkowego i potwierdza, że skaner nie inicjalizuje bazy, nie zapisuje migawki, nie zapisuje stanu, nie wysyła PUSH ani nie wykonuje POST do Discorda.

### Test 2: ranking i payload alertu

`test_ranking_and_discord_payload_are_built_without_real_side_effects` podaje syntetyczne rekordy i atrapę wyniku obliczeń. Sprawdza kolejność trzech okazji według zysku oraz wywołania zapisu i wysyłki wyłącznie na atrapach. Nie testuje prawdziwej semantyki endpointów ani poprawności modelu zysku, a jedynie przepływ i sortowanie w głównej funkcji.

## Wynik w chwili utworzenia wpisu

- Plik testowy dodany do gałęzi PR #15.
- **CI potwierdziło sukces** w runie #52 (`39030291727`, commit `8002ff2569a82e95fac5f0985e0856635a997f2d`): job `Tests and syntax` zakończył się `success`; kroki `Run regression tests` i `Compile production modules` zakończyły się sukcesem.
- Nie zmieniano `market_scanner.py`, konfiguracji CI ani kodu produkcyjnego.
- Nie wykonywano żadnych połączeń z API gry, zapisów do bazy/stanu ani rzeczywistych webhooków.
- Nie uruchamiano deployu i nie zmieniano VPS.

## Wynik workflow

- Workflow: [run #52](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39030291727).
- Commit: `8002ff2569a82e95fac5f0985e0856635a997f2d`.
- `Tests and syntax`: **success**.
- `Run regression tests`: **success**.
- `Compile production modules`: **success**.
- Read-only production audit, state audit, SSH smoke test i deploy: **skipped**. Nie uruchomiono żadnych z tych zadań.

## Co dalej

1. Rozszerzyć testy o przypadki brzegowe: pusta lista okazji i reset stanu, powrót okazji po przerwie, zmiana ceny poza pierwszą piątką oraz bardzo zbliżone zyski po zaokrągleniu.
2. Przed zmianą zachowania stanu lub dokładności rankingu uzgodnić oczekiwany rezultat i przygotować porównanie na stałym zbiorze wejściowym.

Ten wpis odróżnia potwierdzony wynik CI od testów, których jeszcze nie dodano.
