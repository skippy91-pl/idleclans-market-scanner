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
4. **Ranking zysku:** pola prezentacyjne `profit` nadal są zaokrąglane do jednego miejsca, ale dodano `profit_raw` i sortowanie używa tej niezaokrąglonej wartości. Wolumen jest rozstrzygającym kluczem dopiero przy identycznym zysku surowym. Test regresyjny dla 20,04 vs 20,03 sprawdza, że większy zysk wygrywa mimo niższego wolumenu.

## Status CI dla rozszerzonych testów

Commit z dodatkowymi testami: `368fcdcfca2c37326f6e4150ca6467d98a75848e`. Run #54 (`39030396167`) zakończył job `Tests and syntax` wynikiem **success**. Kroki `Run regression tests` i `Compile production modules` zakończyły się sukcesem. Zadania audytu produkcji, audytu stanu, SSH smoke test i deploy zostały pominięte.

## Poprawka algorytmu w PR #15

- `calculate_opportunity` zachowuje surowy zysk netto w polu wewnętrznym `profit_raw`; `profit` pozostaje zaokrąglony do prezentacji.
- Ranking sortuje malejąco po `profit_raw`, a następnie po `volume_24h`. Wolumen nie może już wyprzedzić różnicy zysku, którą ukrywa zaokrąglenie prezentacyjne.
- Dodano test regresyjny: zysk 20,04 z wolumenem 20 powinien wyprzedzić zysk 20,03 z wolumenem 30, mimo że oba są prezentowane jako 20,0.
- Zakres tej poprawki nie zmienia progów kwalifikacji, obliczenia podatku, top 5 ani zasad powiadomień.

## Otwarte decyzje algorytmu

1. Czy pusty skan powinien czyścić stan, czy zachować pamięć ostatnich okazji.
2. Czy zmiana ceny poza top 5 ma powodować alert, czy tylko aktualizować stan.

Te decyzje pozostają osobne, ponieważ wpływają na semantykę alertów. Nie zmieniono ich bez dodatkowej reguły biznesowej.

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
