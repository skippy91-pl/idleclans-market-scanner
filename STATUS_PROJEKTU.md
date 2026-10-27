# Status projektu — IdleClans Market Suite

**Odczyt repozytorium:** 2026-10-27 (najnowszy commit `main`: `711e364`, `fix: prevent Discord embed 400 errors`)  
**Ostatnia weryfikacja VPS:** 2026-10-27 — audyt tylko do odczytu, workflow [#40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053)  
**Repozytorium:** https://github.com/skippy91-pl/idleclans-market-scanner  
**Domyślna gałąź:** `main`  
**Charakter dokumentu:** bieżąca notatka przekazania pracy między sesjami. Aktualizuj ją po istotnym zakończonym etapie.

## Cel projektu

Projekt zawiera dwa niezależne moduły: Market Scanner do wyszukiwania okazji rynkowych i wysyłania alertów oraz Trend Analyzer do analizy historii, wskaźników i wykresów. Handel pozostaje ręczny.

## Stan repozytorium (odczyt 2026-10-27)

- Najnowszy commit `main`: `711e364` — poprawka limitów embedów Discorda i bezpieczniejszego logowania błędów.
- PR #23 (kontrakt API, parser comprehensive i narzędzia offline) oraz PR #24 (limity embedów Discorda) są scalone. PR #20 i #22 zamknięto bez scalania. Zakres kontraktu API z PR #22 przejęto w PR #23; synchronizacja dokumentacji/statusu z PR #20 jest teraz proponowana w PR #25.
- Ostatni CI oraz ręczny audyt produkcji: [workflow #40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053), uruchomiony 2026-10-27 dla commita `711e364`. Testy i składnia: **108 testów zaliczonych**, `py_compile` zaliczony. Job audytu tylko do odczytu zakończył się sukcesem.
- Job deployu, osobny SSH smoke test i osobny job audytu stanu zostały w tym przebiegu pominięte. Nie wykonywano wdrożenia w ramach audytu.
- Audyt potwierdził zgodność SHA-256 trzech skryptów produkcyjnych z `main`, integralność aktywnej bazy i sprawdzonych kopii zapasowych oraz zachowanie harmonogramów crona. Szczegóły i ograniczenia: [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md).
- Logi wymagają osobnej analizy: prosty filtr znalazł 39 pasujących wierszy w `market_scanner.log` i 46 w `market_analyzer.log`, ale parser nie rozpoznał timestampów. Nie traktować tych liczb jako potwierdzonej liczby awarii.
- Stan historycznego replayu: aktywna baza zawiera 39 630 wpisów `price_history` i 50 snapshotów `market_depth_snapshots`. Pierwsza tabela nie zawiera historii średniej 7d ani podatku; druga zawiera takie pola tylko dla ograniczonego zbioru snapshotów. Wykryto też archiwum eksportu historii jako kandydata do sprawdzenia, ale jego zawartość i pochodzenie nie zostały zweryfikowane.
- Przed kolejnym wdrożeniem zaktualizować `webfactory/ssh-agent@v0.9.0` do wersji zgodnej z Node.js 24; ostatni workflow zgłosił ostrzeżenie deprecacyjne.
- GitHub jest źródłem prawdy dla kodu. Wynik CI nie zastępuje audytu produkcji; audyt z 2026-10-27 jest jednorazową migawką, nie ciągłym monitoringiem.

## Odczytowy audyt VPS — 2026-10-20

Wykonano tylko odczyty: nazwa hosta/czasu, SHA-256 skryptów, wpisy crona i metadane plików. Nie zmieniano VPS, bazy, stanu, crona ani konfiguracji.

- Host: `instance-20261010-1906`.
- Cron uruchamia `market_trend_analyzer.py` o 08:00, 11:00, 14:00, 17:00, 20:00 i 23:00; `market_scanner.py` o 09:30, 12:30, 15:30, 18:30 i 21:30.
- Aktywna baza: `/home/ubuntu/my_project/market_history.db`; 1 372 160 bajtów, mtime 2026-10-20 11:00:05 +02:00. Nie odczytywano zawartości bazy.
- Aktywny stan skanera: `/home/ubuntu/my_project/scanner_state.json`; 76 bajtów, mtime 2026-10-20 09:30:04 +02:00. Zewnętrzny `/home/ubuntu/scanner_state.json` nie istnieje; jego usunięcie właściciel potwierdził 2026-10-17.
- SHA-256 na VPS: `market_scanner.py` — `a0ec395cde9a0299648590757140947ac85e59a80014014e50917d3d13ed1853`; `analyze_market_trends.py` — `427294cad49ce0fd54625fe0c78da3fe8afd4e6c5a38d4f2e293fe46b01f6d0e`; `market_trend_analyzer.py` ma taki sam hash jak ten drugi plik.
- SHA-256 bieżącej wersji repozytorium `main`: `market_scanner.py` — `257bb9700a305711b7da419fa2beA707eaFC70C5FC02E7449023BF7AFCA62D51`; `analyze_market_trends.py` — `701139695ed9bac7aac4c4c9c7637ee7e0e0d8a2cacc7feaffA292e68c0ff93`. Oba różnią się od produkcyjnych plików. To potwierdza rozjazd bajt-po-bajcie, ale nie wyjaśnia jeszcze pochodzenia ani zakresu różnic.
- Porównanie znormalizowanego AST wykazało identyczną strukturę całego modułu dla obu skryptów. SHA-256 znormalizowanego AST: skaner `f32bedc91c0d0619a3d1ea894047bcd41c75bfffcca523bfb129d422a87f10f2`, analizator `6c5bd2c7060c9ff9d71213157fa61eb7c01163131a8464ade377326879a766bd`; skróty AST każdej funkcji również były identyczne. Surowe pliki różnią się bajtowo (np. formatowaniem, komentarzami lub końcami linii), ale normalny AST nie wykazuje różnic w strukturze programu. Audyt nie porównywał konfiguracji, zależności ani środowiska runtime. Nie ma obecnie podstaw do zmiany kodu; nie wdrażać ani nie nadpisywać plików VPS.
- Audyt zwrócił kod zakończenia 1 wyłącznie dlatego, że brakujący zewnętrzny plik stanu został przekazany do `stat`; odczyty wskazanych istniejących plików zakończyły się poprawnie.

## Wdrożenie PR #18 — 2026-10-20

- PR #18 wdrożono na VPS z `main` (`ca310d00ac7ec9943d899f5995abb25156ff2db6`) przez ręczny GitHub Actions workflow #90: [wynik workflow](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410126841).
- Joby testów/składni oraz deployu zakończyły się sukcesem. Deploy zajął 14 s; `PRAGMA integrity_check` aktywnej bazy zwróciło `ok`.
- Workflow wykonał kopię aktywnej bazy i skryptów w `/home/ubuntu/my_project/.deploy-backups/20261020_124540_381572_ca310d00`.
- Zainstalowano `market_scanner.py`, `analyze_market_trends.py` oraz kopię analizatora pod nazwą `market_trend_analyzer.py`.
- Workflow potwierdził, że baza, stan skanera i cron nie zostały zmienione. Osobne joby smoke testu SSH i audytów read-only były pominięte (nie włączono ich w dispatchu); wynik deployu potwierdza wykonanie procedury, nie pełny audyt powdrożeniowy.
- Ostrzeżenie CI: `webfactory/ssh-agent@v0.9.0` celuje w Node.js 20, które GitHub wycofuje i wymusza Node.js 24. Nie wpłynęło to na wdrożenie. Zaplanować aktualizację akcji do wersji kompatybilnej z Node.js 24 i sprawdzić ją w CI przed kolejnym deployem.
## Wykonane i potwierdzone

- PR #9 dodał izolowane testy błędów API/sieci i separacji ścieżek.
- PR #12–#14 dodały audyty produkcyjne działające w trybie read-only.
- PR #15 dodał m.in. test rankingu przez główny przepływ skanera, zachowanie stanu przy pustym skanie, obsługę okazji poza top 5 i brak przesunięcia stanu po błędzie webhooka.
- PR #16 poprawił detekcję wpisów cron i porównanie raw SHA-256.
- PR #17 dodał bieżącą notatkę przekazania; ta aktualizacja uzupełnia ją o wyniki lokalnych testów i odczytowego audytu VPS.

## Następne zadania

1. **Przejrzeć logi w trybie tylko do odczytu.** Poprawić rozpoznawanie timestampów i zebrać zredagowane przykłady wierszy, które pasują do filtra błędów. Nie zakładać, że 39/46 dopasowań to potwierdzone awarie.
2. **Zweryfikować archiwum historii.** Audyt znalazł `idleclans-history-export-an34_tmu.zip` (944 602 bajty), ale nie sprawdzał jego zawartości ani pochodzenia. Zweryfikować źródło, schemat i kompletność; zachować SHA-256; nie commitować archiwum ani raportów zawierających dane runtime.
3. **Ocenić możliwość replayu.** Obecna `price_history` ma zakres od 2026-10-14 do 2026-10-27, ale brak jej historycznej średniej 7d i podatku. `market_depth_snapshots` zawiera te pola w 50 zapisanych snapshotach, co nie wystarcza do pełnego rankingu całego rynku.
4. **Dopiero potem zdefiniować kandydata rankingu** i porównać go z logiką bazową na dokładnie tym samym, zamrożonym datasetcie. Główna miara pozostaje szacowany zysk netto na sztukę; ograniczenia danych muszą być jawne.
5. Przed kolejnym wdrożeniem zaktualizować `webfactory/ssh-agent` do wydania zgodnego z Node.js 24 i potwierdzić CI.
6. Zachować dwa niezależne moduły, oddzielne harmonogramy cron i zasadę osobnej, jawnej zgody przed jakąkolwiek zmianą produkcyjną.

## Uzgodnione parametry i kwestie otwarte

- Główny klucz rankingu: szacowany zysk netto po podatku na sztukę, po przejściu filtrów jakości.
- Minimalny wolumen: 10 sztuk dziennie.
- Minimalna marża: zachować 8% do czasu kalibracji.
- Szacowany horyzont sprzedaży: maksymalnie 12 godzin.
- Ustalony limit wysyłki: top 5 okazji na cykl; nie ma wymogu wysłania pięciu.
- Historia referencyjna: 7 dni, jeśli dane pozwalają na rzetelne porównanie.
- Główna miara replayu: szacowany zysk netto na sztukę. Używać dostępnych danych i jasno opisać brakujące pola oraz ograniczenia wniosków.
- Właściciel potwierdził pozostawienie top 5 jako limitu alertu. Powtórny alert: spadek ceny zakupu albo co najmniej 10% wzrostu szacowanego zysku netto na sztukę względem poprzedniego skutecznie wysłanego alertu. PR #18 implementuje próg i przechowuje zysk w stanie; stare wpisy stanu zawierające tylko cenę pozostają obsługiwane. Dla takiego wpisu próg zysku zacznie działać po kolejnym skutecznym alercie zapisującym zysk.
- `sources/swagger.json` w projekcie ChatGPT jest specyfikacją API v1, nie gwarancją bieżącego zachowania usługi. `sources/plan_prac_2026-10-17.md` to historyczny plan. Pliki w `sources/` są tylko do odczytu.

## Zasady pracy

- Zmiany w repozytorium przygotowywać na osobnej gałęzi i przez PR; nie scalać samodzielnie.
- VPS jest produkcją. Bez osobnej, jawnej zgody właściciela określającej zakres nie zmieniać VPS, crona, aktywnej bazy ani plików stanu.
- Testy używają danych tymczasowych/atrap. Nie commitować sekretów, pliku `.env`, baz SQLite, logów ani plików runtime.
- CI, PR, merge ani konfiguracja ręcznego workflow nie stanowią zgody na wdrożenie.
- Przed wdrożeniem wymagana jest osobna zgoda właściciela, kopia zapasowa, plan rollbacku i weryfikacja zakresu.
- Wyniki audytu statycznego, CI, testów lokalnych i zdalnego audytu VPS opisywać oddzielnie.

## Dokumenty referencyjne

- `README.md` — wprowadzenie i wskazówki operacyjne.
- `STRATEGIA_NAPRAWY_2026-10-25.md` — aktualna kolejność naprawy dokumentacji, kontraktu API, replayu, rankingu i przygotowania wdrożenia.
- `ZASADY_PROJEKTU.md` — nadrzędne reguły bezpieczeństwa i zaakceptowane parametry.
- `PLAN_REALIZACJI.md` — roadmapa i kryteria etapów.
- `AUDYT_BAZOWY_2026-10-16.md`, `AUDYT_UZUPELNIAJACY_2026-10-17.md`, `POSTEP_PRAC_2026-10-17.md` — historyczne raporty.
- `sources/` — referencje projektu ChatGPT, tylko do odczytu, poza dokumentacją śledzoną w repozytorium.


## Weryfikacja API i replay offline — 2026-10-25

- Użytkownik uruchomił probe API z Androida/Google Colab. Wszystkie sześć żądań GET zwróciło HTTP 200: market settings, metadane przedmiotów (1009 rekordów), latest prices (630), summary 1d (547 kluczy), history 7d (610 kluczy) i comprehensive dla ID 548.
- Rzeczywista struktura comprehensive: `lowestSellPricesWithVolume` i `highestBuyPricesWithVolume`; rekord oferty ma `key` (cena) oraz `value` (ilość). Parser został dostosowany w gałęzi PR #23.
- Dostarczony Swagger potwierdza, że `summary.prices` i `summary.volumes` to równoległe tablice kubełków ułożone oldest-first, a kubełki bez transakcji są pomijane. Nadal nie podaje długości kubełka ani dokładnej metody agregacji średniej ceny.
- Dodano testowy harness offline i fixture syntetyczny, który sprawdza deterministyczność obliczeń obecnego rankingu, SHA-256 wejścia, liczbę kwalifikujących się/odrzuconych pozycji oraz powody odrzucenia. To test techniczny, nie backtest historyczny.
- Nie ma zatwierdzonego datasetu historycznego do pełnego replayu w repozytorium. Audyt VPS z 2026-10-27 wykrył kandydackie archiwum eksportu historii, ale jego zawartości i pochodzenia nie sprawdzono. Porównanie old-vs-new pozostaje zablokowane także dlatego, że nie zdefiniowano osobnej implementacji kandydata rankingu.
- Historyczny CI dla gałęzi PR #23 przed scaleniem: [run 40239830399](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40239830399) zakończył się sukcesem: **89 testów zaliczonych** i `py_compile` zakończony sukcesem. Ten przebieg obejmował 7 nowych testów wzbogacania historii o nazwy; joby VPS były pominięte.
- **Stan historyczny na koniec weryfikacji API 2026-10-25:** w tamtym przebiegu nie wykonywano audytu VPS. Późniejszy audyt tylko do odczytu wykonano 2026-10-27; wynik znajduje się w `AUDYT_ODCZYTOWY_2026-10-27.md`. Zielone CI nadal nie zastępuje audytu VPS ani nie stanowi zgody na wdrożenie.

## Wzbogacanie raportów historii o nazwy — 2026-10-25

- Dodano `tools/enrich_market_history_names.py`, offline narzędzie dopasowujące `item_name` po `item_id` w CSV i CSV.GZ. Instrukcja: [docs/MARKET_HISTORY_NAME_ENRICHMENT.md](docs/MARKET_HISTORY_NAME_ENRICHMENT.md).
- Sprawdzono narzędzie na przekazanym archiwum metadanych z API: 1009 rekordów metadanych z niepustą nazwą, 31 538 wierszy historii, 639 wierszy pokrycia i 583 wiersze porównania cen. Brak ID bez dopasowanej nazwy we wszystkich trzech raportach.
- Testy narzędzia obejmują gzip, zachowanie kolumn i liczby wierszy, brak nazw, duplikaty ID oraz uruchomienie CLI. Testy są izolowane; narzędzie nie ma dostępu sieciowego.
- Dane historyczne, JSON metadanych i wygenerowane raporty nie są commitowane. To pozostaje lokalny materiał do analizy, nie fixture CI.
- **Status historyczny tej sekcji:** zmiany z PR #23 zostały później scalone. Kolejny ręczny workflow wdrożeniowy 2026-10-25 zakończył job deployu sukcesem; następny audyt z 2026-10-27 potwierdził zgodność skryptów z `main`. Nie wykonywano wdrożenia podczas samego audytu z 2026-10-27.

## Analiza trendów cenowych na rocznej historii — 2026-10-25

- Dodano `tools/analyze_market_history_trends.py` — deterministyczny analizator offline dla CSV/CSV.GZ. Generuje CSV per przedmiot, podsumowanie JSON i raport Markdown. Instrukcja: [docs/MARKET_HISTORY_TREND_ANALYSIS.md](docs/MARKET_HISTORY_TREND_ANALYSIS.md).
- Analiza lokalnego zbioru: 31 538 punktów, 639 przedmiotów, 53 timestampy rozdzielone odstępami po 7 dni; zakres 2025-10-23 do 2026-10-22 (364 dni).
- Porównanie dokładnych punktów krańcowych 13 tygodni jest dostępne dla 583 przedmiotów. Mediana zmiany średniej ceny: **+6,6%**, P25 **-14,7%**, P75 **+39,2%**; 347 wzrostów, 229 spadków, 7 bez zmiany.
- Porównanie krańców pełnego dostępnego zakresu jest dostępne dla 550 przedmiotów. Mediana zmiany: **-14,2%**, P25 **-49,5%**, P75 **+26,6%**; 228 wzrostów, 321 spadków, 1 bez zmiany.
- Zmiany liczone są wyłącznie przy dokładnych punktach krańcowych, bez interpolacji. API pomija kubełki bez transakcji, więc brak obserwacji nie jest automatycznie błędem pobrania.
- Dodano 8 testów syntetycznych analizatora: zakres 13 tygodni, brak interpolacji, CSV.GZ, duplikaty, timestamp bez strefy, wartości niefinitywne, schemat i CLI.
- Raport rzeczywistej historii i dane per przedmiot pozostają poza repozytorium. Analiza nie zawiera historycznych ofert kupna i nie jest backtestem rentowności.
- Nie zmieniano rankingu produkcyjnego, progów, bazy, stanu, crona, webhooków ani VPS.


## Audyt powdrożeniowy tylko do odczytu — 2026-10-27

Pełny raport: [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md). Workflow [#40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053) zaliczył 108 testów i kompilację, a job audytu produkcji zakończył się sukcesem. Hash plików skryptów na VPS był zgodny z `main`; baza i sprawdzone kopie zapasowe przeszły kontrolę integralności. Nie wykonywano wdrożenia ani modyfikacji VPS. Do dalszej weryfikacji pozostają logi i potencjalny archiwalny dataset.