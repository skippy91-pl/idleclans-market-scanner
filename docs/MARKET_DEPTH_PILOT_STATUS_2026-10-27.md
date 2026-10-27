# Checkpoint operacyjny pilotażu głębokości rynku — 2026-10-27

## Stan w chwili kontroli

- Czas kontroli: 2026-10-27 20:37 UTC (21:37 w strefie Europe/Warsaw).
- Aktualny commit zawierający konfigurację pilotażu: `989ce5e7db223cde4d051f8bc715ded11ee3948d` — `Add bounded hourly market-depth pilot and exit analyzer`.
- PR #28 i #29 mają stan `closed`. Sprawdzenie plików na `main` potwierdza obecność zmian dotyczących kontroli wieku danych, capture i pilotażu. Stan PR nie jest sam w sobie potwierdzeniem wykonania pomiaru.
- Ostatni potwierdzony wcześniej CI dla PR #28: [run #40575480506](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40575480506), 137 testów zaliczonych i kompilacja Pythona zaliczona.
- Bezpośredni odczyt status checks dla commita `989ce5e` zwrócił pustą listę. Późniejszy [GitHub Actions run #40580299284](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40580299284) dla potomnego commita `0d528dcd941a7f87781539ff8e45b55462d3b2a6` na PR #30, zawierającego kod pilotażu oraz wyłącznie późniejsze zmiany dokumentacji, zakończył się sukcesem: testy regresyjne i kompilacja przeszły. Deploy, SSH i audyty produkcyjne zostały pominięte. Zatem kod funkcjonalny pilotażu jest objęty zielonym pełnym CI, choć bezpośredni status dla `989ce5e` nie jest przypięty do tego commita.
- Zbieranie nie było jeszcze należne w chwili kontroli: pilot jest ustawiony na start `2026-10-27T21:17:00Z`, czyli 40 minut po czasie kontroli. Nie znaleziono artefaktu potwierdzającego pierwszą próbkę. To na tym etapie oczekiwane, a nie dowód awarii.

## Konfiguracja potwierdzona w repozytorium

Plik: `.github/workflows/market-depth-pilot.yml`

- Harmonogram: co godzinę o minucie 17 UTC.
- Okno: od `2026-10-27T21:17:00Z` do `2026-10-28T21:17:00Z`, z tolerancją 20 minut na opóźnione wykonanie ostatniej próbki.
- Pobieranie wyłącznie GET; uprawnienia repozytorium ograniczone do `contents: read`.
- Wspólne endpointy: ustawienia rynku, metadane przedmiotów, ceny najnowsze, podsumowanie 1d i historia 7d.
- Księgi zleceń: do 20 bieżących kandydatów rankingu oraz wymuszone ID `946,367,446,54,226`.
- Artefakty mają retencję 14 dni; krok uploadu używa `always()`, aby próbować zachować diagnostykę również po błędzie capture.
- W workflow nie ma `workflow_dispatch`; ten pilot ma wystartować ze schedulera. Zdarzenia harmonogramu GitHub Actions mogą być opóźnione, więc czas rozpoczęcia trzeba potwierdzić w historii Actions.
- Projekt pilotażu nie obejmuje VPS/SSH, deployu, SQLite, stanu skanera, crona, Discorda ani składania zleceń.

## Dalsze działania w kolejności

### A. Przed i podczas zbierania

- [ ] Sprawdzić w GitHub Actions wynik push-CI dla commita `989ce5e7db223cde4d051f8bc715ded11ee3948d`. Zapisać link do przebiegu oraz wynik testów i kompilacji.
- [ ] Po `2026-10-27T21:17:00Z` sprawdzić pierwsze wykonanie workflow **Market depth pilot (24 hours)**.
- [ ] Sprawdzić, czy powstał artefakt `market-depth-pilot-<run_id>-<attempt>`. Zawartość powinna obejmować znormalizowany snapshot, surowe odpowiedzi JSON, manifest, sumy SHA-256 i ZIP diagnostyczny.
- [ ] Dla każdego przebiegu zapisywać stan: sukces/niepowodzenie, obecność artefaktu, liczba odpowiedzi, błędy HTTP/payload, rozpiętość timestampów i liczba poprawnych ksiąg.
- [ ] Nie uznawać przebiegu z błędem krytycznego endpointu za kompletną próbkę, nawet jeśli artefakt diagnostyczny został przesłany.

### B. Po zakończeniu okna

- [ ] Po ostatnim zaplanowanym przebiegu i tolerancji opóźnienia pobrać wszystkie artefakty z okna pilotażu poza repozytorium.
- [ ] Uruchomić analizator na katalogu z wyodrębnionymi artefaktami:
  ```bash
  python tools/analyze_market_depth_pilot.py --input ./pilot-artifacts --output-dir ./pilot-report
  ```
- [ ] Zachować poza repozytorium raporty `market_depth_pilot_report.md`, `market_depth_pilot_report.json`, `market_depth_pilot_trades.csv` i `market_depth_pilot_rank_comparison.csv`. Nie commitować surowych danych rynkowych ani artefaktów.
- [ ] Ocenić kompletność harmonogramu, odsetek poprawnych snapshotów, zgodność timestampów, pełne wypełnienie wejścia dla ilości 1/5/10, obserwacje przyszłych ksiąg oraz dodatnie wyjścia po podatku w ciągu 12 godzin.
- [ ] Rozdzielić wynik „brak zaobserwowanej rentownej sprzedaży” od „brak przyszłej obserwacji” i „niewystarczająca głębokość”. Te ostatnie przypadki oznaczają ograniczenie pokrycia, a nie potwierdzoną stratę.
- [ ] Nie traktować obserwowanej księgi godzinę później jako gwarancji wykonania zlecenia między próbkami. Powtarzające się kohorty tego samego przedmiotu nie są niezależnymi transakcjami.

### C. Decyzja po pilotażu

- [ ] Opublikować w repozytorium krótki wynik agregatowy bez surowych danych, z linkami do workflow i informacją o ograniczeniach.
- [ ] Rozważyć przedłużenie zbierania do 7–14 dni dopiero po kontroli jakości próbek z 24 godzin.
- [ ] Nie zmieniać produkcyjnego rankingu ani wdrożenia na podstawie jednego pilotażu. Każda zmiana VPS wymaga osobnej, jawnej zgody właściciela.

## Kryteria uznania pilotażu za zakończony

Pilotaż jest zakończony dopiero, gdy:
1. minie całe zaplanowane okno i tolerancja opóźnienia;
2. artefakty są dostępne albo każdy brakujący przebieg jest jawnie odnotowany;
3. manifesty, sumy i timestampy zostały sprawdzone;
4. analizator wygenerował raporty i nie ma nierozwiązanych błędów jakości danych;
5. interpretacja rozróżnia wynik handlowy od braków pokrycia i ograniczeń próbkowania.

**W chwili tego checkpointu pilotaż nie jest jeszcze zakończony i nie ma wyników ekonomicznych do interpretacji.**
