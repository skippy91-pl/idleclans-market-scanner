> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-17  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Audyt testów i punkt startowy ulepszeń skanera — 2026-10-17

## Zakres i ograniczenia

To jest przegląd statyczny plików dostępnych w gałęzi `main`: `market_scanner.py`, `tests/test_market_scanner.py`, `tests/test_analyze_market_trends.py`, `requirements.txt` oraz `.github/workflows/ci-deploy.yml`.

Nie uruchamiano skanera, analizatora ani testów w tym przeglądzie. Nie wykonywano wywołań API, operacji na bazie produkcyjnej, zapisu stanu, wysyłki webhooków ani wdrożenia. Poniższe ustalenia wynikają z czytania kodu, nie z wykonania testów.

## Co już istnieje

- CI uruchamia `python -m unittest discover -s tests -v` oraz kompilację składniową `market_scanner.py` i `analyze_market_trends.py`.
- Testy skanera obejmują walidację liczb, podstawowe obliczenie zysku po podatku, progi ceny/wolumenu/marży, brak historii i filtr skoku ceny.
- Testy skanera używają atrap przy wybranych błędach API oraz sprawdzają ścieżki DB/stanu względem katalogu projektu.
- Testy analizatora obejmują część walidacji, zachowanie przy błędzie podatku, operacje na tymczasowej bazie i ścieżki cache.
- Funkcja `calculate_opportunity` jest oddzielona od głównego przepływu, co ułatwia testowanie logiki bez uruchamiania pełnego skanu.

## Ustalenia i luki do sprawdzenia

1. **Brak potwierdzonego wyniku uruchomienia testów w ramach tego audytu.** Przed zmianą logiki należy uzyskać świeży wynik CI dla aktualnej gałęzi. Sam fakt istnienia testów nie oznacza, że aktualnie przechodzą.
2. **Brakuje widocznego testu całego przepływu skanera z pełną izolacją skutków ubocznych.** Warto dodać testy `scan_all_market_opportunities`, które jawnie podmieniają sesję HTTP, zapis DB, plik stanu, Discord i Uptime Kuma oraz potwierdzają, że błędy danych krytycznych kończą skan bez zapisu i wysyłki.
3. **Zapis migawki jest best-effort.** `save_snapshot_to_db` łapie wyjątki i je wypisuje, po czym główny skan może kontynuować. Trzeba świadomie ustalić, czy brak zapisu historii powinien blokować alert, czy ma być tylko ostrzeżeniem. Nie zmieniać tego zachowania bez decyzji i testów.
4. **Stan przy braku okazji jest czyszczony.** Gdy lista okazji jest pusta, skaner zapisuje pusty stan. Może to powodować ponowne alerty dla tych samych okazji, gdy wrócą w następnym skanie. Należy odróżnić oczekiwane ponowne powiadomienie od niezamierzonego resetu pamięci duplikatów i pokryć to testami.
5. **Wykrywanie nowych okazji analizuje tylko pierwszą piątkę, ale stan przechowuje wszystkie okazje.** To zachowanie warto opisać testami brzegowymi, szczególnie dla zmian rankingu i ceny poza pierwszą piątką.
6. **Historia 7d jest ważona wolumenem rekordów `averagePrice`, a filtr skoku porównuje `avg_24h` z tą średnią.** To konkretna definicja algorytmu, nie dowód stabilności rynku. Przed zmianą wag należy zweryfikować semantykę danych endpointu i dostępność reprezentatywnej historii.
7. **Zaokrąglenie wyników następuje przed sortowaniem.** `profit` i inne pola wyniku są zaokrąglane w `calculate_opportunity`, a następnie ranking sortuje po zapisanym `profit`. Przy bliskich wartościach może to zmienić kolejność względem niezaokrąglonego zysku. To kandydat na małą, mierzalną poprawkę, ale najpierw należy dodać test regresyjny i porównać wyniki na stałym zbiorze danych.
8. **Wolumen jest konwertowany do int przy zapisie wyniku.** Jeśli API zwraca ułamkowe wartości wolumenu, prezentacja je obcina. Trzeba potwierdzić kontrakt API, zanim zmieni się typ lub format.

## Zalecana kolejność

1. Uzyskać świeży zielony wynik CI bez uruchamiania kodu produkcyjnego.
2. Dodać testy regresyjne dla pełnego przepływu skanera z atrapami wszystkich efektów ubocznych.
3. Dodać przypadki brzegowe rankingu: zyski bardzo bliskie sobie, zmiana ceny poza pierwszą piątką, pusty zestaw okazji i ponowne pojawienie się okazji.
4. Na zamrożonym, zanonimizowanym lub syntetycznym zestawie wejściowym porównać ranking przed i po każdej zmianie.
5. Dopiero po tych krokach zmieniać algorytm rankingu lub filtry.

## Status

- Przegląd statyczny: wykonany 2026-10-17.
- Testy uruchomione w ramach tego przeglądu: nie.
- Zmiany w kodzie skanera: brak.
- Zmiany na VPS, produkcyjnej bazie, stanie lub webhookach: brak.
- Pierwszy zalecany etap implementacji: testy izolacji pełnego przepływu i testy regresyjne rankingu.
