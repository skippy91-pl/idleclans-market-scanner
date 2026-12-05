> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-20  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

> **Raport historyczny ze stanu na 2026-10-17.** Status PR-ów, CI, danych produkcyjnych i plików runtime poniżej opisuje wyłącznie tamten dzień. PR #15 został później scalony, a bieżący status projektu i następne zadania znajdują się w [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md). Nie traktuj tego raportu jako bieżącego monitoringu VPS.

# Raport postępu prac — 2026-10-17

## Cel etapu

Ustabilizować punkt bazowy i udokumentować stan produkcji przed rozpoczęciem zmian w rankingu oraz replayu historycznym. Prace produkcyjne były ograniczone do odczytu i działań jawnie wykonanych przez właściciela VPS.

## Zmiany w repozytorium

| Element | Stan | Zakres |
|---|---|---|
| PR #12 | Scalony | Read-only post-deploy audit i historyczny audyt archiwum |
| PR #13 | Scalony | Poprawka brakującego importu `sys` w audycie read-only |
| PR #14 | Na `main` | Read-only porównanie struktury skryptów produkcyjnych z repozytorium |
| PR #15 | Otwarty | Dokumentacja audytu i decyzji dotyczącej zewnętrznego pliku stanu |

PR #12 został scalony z commitem `[historyczny SHA pominięty]`, a PR #13 z commitem `[historyczny SHA pominięty]`. Zmiana strukturalnego audytu produkcji była na `main` jako commit `[historyczny SHA pominięty]`.

## Wyniki CI i audytów

- Workflow run #45: testy zakończone sukcesem, post-deploy read-only audit zakończony sukcesem; state audit, SSH smoke test i deploy pominięte.
- Workflow run #46: testy/syntax zakończone sukcesem, read-only scanner state audit zakończony sukcesem; deploy, SSH smoke test i production read-only audit pominięte.
- Brak wykonania deployu w tych przebiegach.
- W audycie struktury pliki `market_scanner.py`, `analyze_market_trends.py` i produkcyjny `market_trend_analyzer.py` były zgodne w zakresie porównanym przez audyt.
- Wcześniejszy raport porównania SHA zawierał błędne wartości oczekiwane i mógł pokazywać fałszywy DIFF; późniejszy bezpośredni audyt struktury potwierdził zgodność. Nie interpretować starego DIFF jako dowodu rozbieżności kodu.

## Stan produkcji odnotowany w audycie

- Katalog projektu: `[ścieżka serwera pominięta]`.
- Aktywny skaner: `market_scanner.py`, cron 09:30, 12:30, 15:30, 18:30, 21:30.
- Analizator uruchamiany przez cron: `market_trend_analyzer.py`, cron 08:00, 11:00, 14:00, 17:00, 20:00, 23:00.
- Aktywna baza: `[ścieżka serwera pominięta]`; kontrola SQLite zwróciła `integrity_check = ok`.
- Ostatni pomiar bazy w audycie 2026-10-17: `character_snapshots` 8, `market_snapshots` 4727, `price_history` 5674, `processed_milestones` 102. Zakres `price_history`: 2026-10-14T11:37:58.915719 do 2026-10-17T10:30:02.567253+00:00.
- Kopie bazy w `.deploy-backups` zachowano; nie scalano ani nie usuwano ich w ramach tych prac.
- Fragmenty logów sprawdzone w audycie nie ujawniły badanych wzorców błędów, ale nie potwierdza to sukcesu każdego przebiegu crona.

Wartości baz danych są migawkami z konkretnego czasu, nie bieżącym monitoringiem.

## Plik stanu skanera

Aktywny skaner wskazuje `[ścieżka serwera pominięta]`. Osobny `[ścieżka serwera pominięta]` miał inną zawartość i nie znaleziono aktywnego odwołania do jego ścieżki w przeszukanych skryptach/konfiguracji. Pochodzenie pliku pozostało nieustalone.

Właściciel podjął jawnie decyzję o usunięciu zewnętrznego pliku. Przed usunięciem potwierdzono oczekiwaną sumę SHA-256, a po poleceniu `rm` kontrola zwróciła `OK: PLIK USUNIETY`. Aktywny plik stanu w katalogu projektu pozostawiono bez zmian.

W repozytorium na `main` w chwili audytu nie było pliku `scanner_state.json`, a `.gitignore` wyklucza `scanner_state.json` i `scanner_state.json.tmp`. Nie wykonano pełnego audytu historii wszystkich commitów ani wszystkich możliwych ścieżek kopiowania w deployu.

## Bezpieczeństwo i zakres

- Nie uruchamiano ręcznie produkcyjnego skanera ani analizatora.
- Nie wykonywano wdrożenia w ramach workflow #45/#46.
- Nie zmieniano aktywnej bazy, aktywnego pliku stanu ani crona w ramach audytów read-only.
- Usunięcie zewnętrznego pliku stanu zostało wykonane przez właściciela po jawnej decyzji.
- Nie wolno scalać PR-ów ani wdrażać bez jawnej zgody właściciela.
- Nie commitować sekretów, baz danych, logów ani runtime.

## Kolejny etap: izolacja testów

Przed rankingiem i replayem należy potwierdzić:

1. Testy używają tymczasowej bazy lub atrap, a nie produkcyjnej bazy.
2. Testy nie wykonują prawdziwych wywołań API Idle Clans.
3. Testy nie wysyłają prawdziwych webhooków Discord ani PUSH.
4. Błędy API, timeouty, błędy sieci i brakujące dane są testowane przez kontrolowane atrapy.
5. Ścieżki do plików nie zależą niejawnie od bieżącego katalogu roboczego.
6. Testy przechodzą w czystym środowisku repozytorium.

Dopiero po tym etapie należy przygotować zakres zmian rankingu i replayu. Ten raport nie stanowi zgody na zmianę produkcji ani wdrożenie.


## Uzupełnienie prac w PR #15

W kolejnej iteracji poprawiono trzy zidentyfikowane ryzyka przepływu:

1. Ranking ma test integracyjny na poziomie głównego przepływu skanera i kolejności pól payloadu Discord, w tym przypadek zysków 20,04 i 20,03 zaokrąglonych prezentacyjnie do 20,0.
2. Pusty skan nie czyści już zapisanego stanu, więc chwilowy brak okazji nie kasuje pamięci antyduplikacyjnej.
3. Dla okazji poza top 5 zachowujemy poprzednią cenę bazową zamiast bezgłośnie zapisywać zmianę, która nie wywołała alertu. Stan nadal aktualizuje ceny top 5; alerty pozostają ograniczone do top 5.

Dodano też test, że nieudana wysyłka webhooka nie przesuwa zapisanego stanu. Wynik CI dla tych zmian należy ocenić na aktualnym commicie PR, nie przenosić wcześniejszego sukcesu runu #59 na nowy kod.

**Bezpieczeństwo:** nie wykonano merge, deployu ani zmian na VPS/DB/state. PR #15 pozostaje do przeglądu.
