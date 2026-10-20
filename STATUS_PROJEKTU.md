# Status projektu — IdleClans Market Suite

**Ostatnia weryfikacja GitHuba:** 2026-10-20  
**Repozytorium:** https://github.com/skippy91-pl/idleclans-market-scanner  
**Domyślna gałąź:** `main`  
**Charakter dokumentu:** bieżąca notatka przekazania pracy między sesjami. Aktualizuj ją po istotnym zakończonym etapie.

## Cel projektu

Projekt zawiera dwa niezależne moduły: Market Scanner do wyszukiwania okazji rynkowych i wysyłania alertów oraz Trend Analyzer do analizy historii, wskaźników i wykresów. Handel pozostaje ręczny.

## Stan repozytorium na 2026-10-20

- Ostatni widoczny commit na `main`: `c78ec7f` z 2026-10-17, poprawka wykrywania wpisów cron i porównania surowego SHA-256 w audycie read-only.
- PR #16 jest scalony; CI dla jego commita zakończyło się sukcesem (workflow run #75).
- PR #15 jest scalony; obejmuje testy regresyjne przepływu skanera, rankingu i obsługi stanu alertów.
- PR #8 jest scalony. Bieżący `.github/workflows/ci-deploy.yml` uruchamia testy przy PR, pushu do `main` i ręcznym dispatchu. Deploy może wystąpić wyłącznie dla ręcznego `workflow_dispatch` na `main`, gdy `confirm_production_deploy=true`. SSH smoke test oraz oba audyty produkcyjne mają osobne inputy zgody, domyślnie `false`.
- Nie ma otwartych PR-ów. Otwarte pozostają issue #1 (roadmapa skanera) i issue #2 (integracja modułów); ich treść może nie odzwierciedlać wszystkich późniejszych zmian.
- GitHub jest źródłem prawdy dla wersji kodu. Ta notatka opisuje stan repozytorium, nie bieżący monitoring produkcji.

## Ostatni potwierdzony stan produkcji

Ostatnie udokumentowane odczyty produkcji pochodzą z audytu 2026-10-17. Nie wykonano nowego audytu VPS podczas aktualizacji tej notatki. Harmonogram, zawartość bazy, logi, pliki stanu i zgodność kodu z VPS należy traktować jako migawki z dat audytu, nie jako aktualne pomiary.

W audycie 2026-10-17 aktywna baza znajdowała się w `/home/ubuntu/my_project/market_history.db`, a skaner używał `/home/ubuntu/my_project/scanner_state.json`. Zewnętrzny `/home/ubuntu/scanner_state.json` został usunięty przez właściciela po sprawdzeniu SHA-256; jego pochodzenie pozostało nieustalone. Aktywny plik stanu pozostawiono bez zmian. Szczegóły i ograniczenia są w `AUDYT_UZUPELNIAJACY_2026-10-17.md` oraz `POSTEP_PRAC_2026-10-17.md`.

## Wykonane i potwierdzone w repozytorium

- PR #9 dodał izolowane testy błędów API/sieci i separacji ścieżek.
- PR #12–#14 dodały audyty produkcyjne działające w trybie read-only.
- PR #15 dodał m.in. test rankingu przez główny przepływ skanera, zachowanie stanu przy pustym skanie, obsługę okazji poza top 5 i brak przesunięcia stanu po błędzie webhooka.
- PR #16 poprawił detekcję wpisów cron i porównanie raw SHA-256; dotyczy workflow/audytu, nie logiki produkcyjnego skanera.
- Run #75 dla commita PR #16 zakończył się sukcesem. Nie jest to dowód bieżącego działania VPS ani pełny audyt produkcji.

## Bieżący etap i następne zadania

**Bieżący etap:** dokończyć weryfikację izolacji testów i ścieżek, następnie przygotować bezpieczny replay historyczny. Nie zmieniać rankingu przed sprawdzeniem, czy dostępne dane pozwalają na porównanie.

1. Przejrzeć testy i potwierdzić, które używają atrap lub danych tymczasowych.
2. Potwierdzić, że testy/replay nie wywołują prawdziwego API, nie wysyłają prawdziwych webhooków i nie otwierają produkcyjnej bazy ani plików stanu.
3. Sprawdzić niezależność ścieżek od bieżącego katalogu roboczego dla obu modułów.
4. Ustalić, czy można zbudować zamrożony fixture historyczny z odpowiednią głębokością i jakością danych. Dane runtime nie mogą trafić do repozytorium.
5. Uruchomić starą i nową logikę na identycznym, izolowanym zbiorze; opisać ograniczenia replayu.
6. Dopiero potem ustalić algorytm oceny jakości okazji i progi, które wymagają decyzji właściciela.
7. Przed jakimkolwiek wdrożeniem przygotować backup i rollback oraz uzyskać osobną, jawną zgodę właściciela.

## Uzgodnione parametry i kwestie otwarte

- Główny klucz rankingu: szacowany zysk netto po podatku na sztukę, po przejściu filtrów jakości.
- Minimalny wolumen: 10 sztuk dziennie.
- Minimalna marża: zachować 8% do czasu kalibracji.
- Szacowany horyzont sprzedaży: maksymalnie 12 godzin.
- Maksymalnie 10 alertów na cykl; nie ma wymogu minimalnej liczby.
- Historia referencyjna: 7 dni, jeśli dostępne dane pozwalają na rzetelne porównanie.
- Do ustalenia: metodologia/miary jakości rankingu, próg istotnej poprawy dla powtórnych alertów, wystarczalność danych do replayu.
- PR #15 dokumentuje zachowanie alertów w top 5. Uzgodnione maksimum 10 i obecny zakres top 5 trzeba porównać z kodem i rozstrzygnąć przed zmianą tego zachowania.
- `sources/swagger.json` w projekcie ChatGPT jest specyfikacją API v1, m.in. ustawień rynku/podatku oraz endpointów cen, historii i wolumenu. To materiał referencyjny, nie gwarancja bieżącego zachowania usługi.
- `sources/plan_prac_2026-10-17.md` jest historycznym planem z projektu ChatGPT, nie raportem wykonania ani źródłem bieżącego statusu. Pliki w `sources/` są materiałem tylko do odczytu.

## Zasady pracy

- Zmiany w repozytorium przygotowywać na osobnej gałęzi i przez PR; nie scalać samodzielnie.
- VPS jest produkcją. Bez osobnej, jawnej zgody właściciela określającej zakres nie zmieniać VPS, crona, aktywnej bazy ani plików stanu.
- Testy używają danych tymczasowych/atrap. Nie commitować sekretów, pliku `.env`, baz SQLite, logów ani plików runtime.
- CI, PR, merge ani konfiguracja ręcznego workflow nie stanowią zgody na wdrożenie.
- Przed wdrożeniem wymagana jest osobna zgoda właściciela, kopia zapasowa, plan rollbacku i weryfikacja zakresu.
- Wyniki audytu statycznego, CI i zdalnego audytu VPS opisywać oddzielnie; nie przedstawiać jednego jako dowodu drugiego.

## Dokumenty referencyjne

- `README.md` — wprowadzenie i operacyjne wskazówki.
- `ZASADY_PROJEKTU.md` — nadrzędne reguły bezpieczeństwa i zaakceptowane parametry.
- `PLAN_REALIZACJI.md` — szczegółowa roadmapa i kryteria etapów.
- `AUDYT_BAZOWY_2026-10-16.md`, `AUDYT_UZUPELNIAJACY_2026-10-17.md`, `POSTEP_PRAC_2026-10-17.md` — historyczne raporty audytów i prac.
- `sources/` — referencje z projektu ChatGPT, tylko do odczytu; nie są częścią śledzonej dokumentacji repozytorium.
