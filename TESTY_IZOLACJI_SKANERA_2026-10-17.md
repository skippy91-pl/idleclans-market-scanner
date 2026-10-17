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

## Dodatkowe przypadki brzegowe dodane do PR

Dodano `tests/test_market_scanner_edge_cases.py` z czterema testami:

1. **Brak okazji:** obecny kod zapisuje pusty stan i nie wysyła alertu Discord. Test dokumentuje tę semantykę.
2. **Powrót okazji po pustym skanie:** ponieważ stan jest czyszczony, okazja pojawiająca się ponownie jest traktowana jako nowa i powoduje alert. To zachowanie zostało uchwycone testem, ale decyzja, czy jest pożądane, pozostaje otwarta.
3. **Zmiana ceny poza pierwszą piątką:** obecny kod nie wysyła alertu, jeśli zmiana dotyczy pozycji poza top 5 i pierwsza piątka nie zawiera nowych okazji ani niższych cen. Mimo braku alertu nowa cena zostaje zapisana w stanie, więc późniejsza zmiana tej samej ceny może nie wywołać alertu. To potencjalny problem projektowy, nie poprawiano go w tej zmianie.
4. **Zysk po zaokrągleniu:** surowe zyski 20,04 i 20,03 są oba zwracane jako 20,0; ranking przechodzi wtedy do drugiego klucza, wolumenu. Test potwierdza obecne zachowanie. Nie zmieniano jeszcze rankingu na podstawie surowych wartości.

## Status CI dla rozszerzonych testów

Commit z dodatkowymi testami: `368fcdcfca2c37326f6e4150ca6467d98a75848e`. W chwili aktualizacji nie znaleziono przypisanego runu workflow ani statusu check dla tego commita. **Nie twierdzimy więc, że nowe testy przeszły CI.** Wcześniejszy run #52 potwierdzał sukces poprzedniego zestawu testów, przed dodaniem tych czterech przypadków.

## Następny krok

1. Uzyskać wynik CI dla rozszerzonych testów.
2. Podjąć świadomą decyzję, czy reset stanu po pustym skanie jest zamierzony oraz czy zmiany poza top 5 mają generować alert.
3. Jeśli zmieniamy ranking, przejść na sortowanie według niezaokrąglonego zysku i zaokrąglać dopiero prezentację, po dodaniu porównania regresyjnego.

Testy dokumentują aktualne zachowanie, nie przesądzają, że wszystkie te reguły są optymalne.
