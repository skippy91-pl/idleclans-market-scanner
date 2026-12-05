> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-17  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Testy izolacji przepływu skanera — 2026-10-17

## Zmiana w PR #15

Dodano `tests/test_market_scanner_isolation.py` z dwoma testami regresyjnymi. Wszystkie zależności mogące wywołać skutki uboczne są zastępowane atrapami; testy nie używają prawdziwego API, bazy, pliku stanu ani webhooków.

### Test 1: krytyczny błąd danych wejściowych

`test_critical_market_data_failure_stops_before_writes_and_notifications` wymusza błąd pobierania/odczytu podatku rynkowego i potwierdza, że skaner nie inicjalizuje bazy, nie zapisuje migawki, nie zapisuje stanu, nie wysyła PUSH ani nie wykonuje POST do Discorda.

### Test 2: ranking i payload alertu

`test_ranking_and_discord_payload_are_built_without_real_side_effects` podaje syntetyczne rekordy i atrapę wyniku obliczeń. Sprawdza kolejność trzech okazji według zysku oraz wywołania zapisu i wysyłki wyłącznie na atrapach. Nie testuje prawdziwej semantyki endpointów ani poprawności modelu zysku, a jedynie przepływ i sortowanie w głównej funkcji.

## Wynik w chwili utworzenia wpisu

- Plik testowy dodany do gałęzi PR #15.
- **CI potwierdziło sukces** w runie #52 (`39030291727`, commit `[historyczny SHA pominięty]`): job `Tests and syntax` zakończył się `success`; kroki `Run regression tests` i `Compile production modules` zakończyły się sukcesem.
- Nie zmieniano `market_scanner.py`, konfiguracji CI ani kodu produkcyjnego.
- Nie wykonywano żadnych połączeń z API gry, zapisów do bazy/stanu ani rzeczywistych webhooków.
- Nie uruchamiano deployu i nie zmieniano VPS.

## Wynik workflow

- Workflow: [run #52](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39030291727).
- Commit: `[historyczny SHA pominięty]`.
- `Tests and syntax`: **success**.
- `Run regression tests`: **success**.
- `Compile production modules`: **success**.
- Read-only production audit, state audit, SSH smoke test i deploy: **skipped**. Nie uruchomiono żadnych z tych zadań.

## Dodatkowe przypadki brzegowe dodane do PR

Dodano `tests/test_market_scanner_edge_cases.py` z czterema testami:

1. **Brak okazji:** kod nie zapisuje nowego stanu i nie wysyła alertu Discord; zachowuje poprzednią pamięć antyduplikacyjną.
2. **Powrót okazji po pustym skanie:** ponieważ stan jest czyszczony, okazja pojawiająca się ponownie jest traktowana jako nowa i powoduje alert. To zachowanie zostało uchwycone testem, ale decyzja, czy jest pożądane, pozostaje otwarta.
3. **Zmiana ceny poza pierwszą piątką:** sama nie wysyła alertu. Poprawka zachowuje jednak poprzednią cenę bazową zamiast konsumować zmianę w stanie, więc spadek może zostać wykryty, gdy pozycja wejdzie do top 5.
4. **Ranking zysku:** pola prezentacyjne `profit` nadal są zaokrąglane do jednego miejsca, ale dodano `profit_raw` i sortowanie używa tej niezaokrąglonej wartości. Wolumen jest rozstrzygającym kluczem dopiero przy identycznym zysku surowym. Test regresyjny dla 20,04 vs 20,03 sprawdza, że większy zysk wygrywa mimo niższego wolumenu.

## Status CI dla rozszerzonych testów

Commit z dodatkowymi testami: `[historyczny SHA pominięty]`. Run #54 (`39030396167`) zakończył job `Tests and syntax` wynikiem **success**. Kroki `Run regression tests` i `Compile production modules` zakończyły się sukcesem. Zadania audytu produkcji, audytu stanu, SSH smoke test i deploy zostały pominięte.

## Poprawka algorytmu w PR #15

- `calculate_opportunity` zachowuje surowy zysk netto w polu wewnętrznym `profit_raw`; `profit` pozostaje zaokrąglony do prezentacji.
- Ranking sortuje malejąco po `profit_raw`, a następnie po `volume_24h`. Wolumen nie może już wyprzedzić różnicy zysku, którą ukrywa zaokrąglenie prezentacyjne.
- Dodano test regresyjny: zysk 20,04 z wolumenem 20 powinien wyprzedzić zysk 20,03 z wolumenem 30, mimo że oba są prezentowane jako 20,0.
- Zakres tej poprawki nie zmienia progów kwalifikacji, obliczenia podatku, top 5 ani zasad powiadomień.

## Przyjęte reguły stanu i alertów

1. Pusty skan zachowuje poprzedni stan, by chwilowy brak okazji nie resetował ochrony przed duplikatami.
2. Alerty pozostają ograniczone do top 5. Dla pozycji poza top 5 poprzednia cena bazowa nie jest aktualizowana bez alertu; pozycja może zostać ponownie oceniona, gdy awansuje.
3. Stan po alercie zapisuje się dopiero po potwierdzeniu wysyłki webhooka.

Testy dokumentują aktualne zachowanie, nie przesądzają, że wszystkie te reguły są optymalne.


## Realizacje uzupełniające w PR #15

- Ranking jest teraz testowany przez `scan_all_market_opportunities()`, a asercja sprawdza kolejność elementów w payloadzie Discord. Test nie duplikuje klucza sortowania w samym teście.
- Pusty skan nie nadpisuje pliku stanu pustym słownikiem. Zachowuje ostatnią pamięć cen/alertów, aby chwilowy brak kwalifikujących się danych nie resetował ochrony przed duplikatami.
- Dla pozycji poza top 5 zachowywana jest poprzednia cena bazowa. Zmiana poza top 5 nie generuje osobnego alertu i nie jest konsumowana przez zapis stanu; gdy pozycja awansuje do top 5, zmiana może zostać wykryta. Nowa pozycja spoza top 5 nie jest zapisywana jako obserwowana, więc zostanie rozpoznana po wejściu do top 5.
- Dodano regresję błędu webhooka: stan nie jest zapisywany, gdy Discord nie potwierdzi wysyłki.
- Zmiany są ograniczone do gałęzi PR #15. Nie uruchamiano skanera produkcyjnego, API gry, bazy VPS ani prawdziwych webhooków.

## Ograniczenia nadal obowiązujące

- Zapis migawki DB pozostaje best-effort, ponieważ `save_snapshot_to_db` łapie i loguje wyjątki. To zachowanie jest jawne, ale nadal wymaga decyzji, czy brak historii powinien blokować alert.
- Testy syntetyczne sprawdzają deterministyczną kolejność i skutki uboczne przez atrapy; nie stanowią backtestu rynku ani dowodu zrealizowanego zysku.


## Test syntetyczny a backtest

Weryfikacja syntetyczna potwierdza regułę rankingu w głównym przepływie: 20,04 ma pierwszeństwo przed 20,03 mimo identycznego zaokrąglonego pola prezentacyjnego i większego wolumenu drugiej pozycji. Nie wykonano jeszcze pełnego replayu historycznego, ponieważ wymagane jest zamrożone, bezpieczne wejście z historią cen i konfiguracją podatku; nie wolno zastępować go danymi produkcyjnymi ani wywoływać skanera na VPS.

**Aktualny CI:** ostatni commit PR #15 nie ma jeszcze potwierdzonego runu testowego. Wcześniejsze zielone runy nie walidują najnowszych zmian.
