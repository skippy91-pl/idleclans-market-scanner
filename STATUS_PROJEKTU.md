# Status projektu — IdleClans Market Suite

**Odczyt repozytorium:** 2026-10-25 (najnowszy commit `main`: `389e254`, `docs: align consumer OpenAPI schema syntax`)  
**Ostatnia weryfikacja VPS:** 2026-10-20 (nie wykonano nowego audytu produkcji 2026-10-25)  
**Repozytorium:** https://github.com/skippy91-pl/idleclans-market-scanner  
**Domyślna gałąź:** `main`  
**Charakter dokumentu:** bieżąca notatka przekazania pracy między sesjami. Aktualizuj ją po istotnym zakończonym etapie.

## Cel projektu

Projekt zawiera dwa niezależne moduły: Market Scanner do wyszukiwania okazji rynkowych i wysyłania alertów oraz Trend Analyzer do analizy historii, wskaźników i wykresów. Handel pozostaje ręczny.

## Stan repozytorium (odczyt 2026-10-25)

- Najnowszy odczytany commit `main`: `389e254` — `docs: align consumer OpenAPI schema syntax`. Kod ostatnio wdrożony na VPS: `ca310d0` — `feat: alert on ten percent net profit improvement` (PR #18). Nie utożsamiać aktualnego HEAD repozytorium z commitem kodu wdrożonego na produkcji.
- PR #16 jest scalony; jego commit `c78ec7f` poprawił wykrywanie wpisów cron i porównanie raw SHA-256 w audycie read-only.
- PR #15 dodał testy regresyjne przepływu skanera, rankingu i obsługi stanu alertów.
- PR #8 ustawił workflow: testy uruchamiają się dla PR, pushu na `main` i ręcznego dispatchu. Produkcyjny deploy wymaga ręcznego dispatchu na `main` z `confirm_production_deploy=true`; smoke test i audyty mają osobne zgody, domyślnie `false`.
- Najnowszy odczytany przebieg CI dla `main` po PR #19: [run 39410653812](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410653812). Testy regresyjne i kompilacja składniowa zakończyły się sukcesem; log potwierdza **60 testów zaliczonych** (`Ran 60 tests ... OK`). Deploy, SSH smoke test, audyt plików stanu i audyt produkcyjny w tym przebiegu były pominięte.
- Osobny ręczny przebieg [run 39410126841](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410126841) dla kodu `ca310d0` zakończył się sukcesem dla testów, kompilacji i deployu. Nie uruchomiono w nim osobnych jobów SSH smoke testu ani audytu powdrożeniowego w trybie read-only.
- Wcześniejsza notatka zawierająca liczbę 57 testów jest nieaktualna; używać 60 tylko w odniesieniu do wspomnianego przebiegu CI. Dawna lokalna uwaga o kodowaniu konsoli Windows jest osobnym problemem środowiska i nie zmienia wyniku CI na Pythonie 3.12/Linux.
- GitHub pozostaje źródłem prawdy dla kodu. Wynik testów lokalnych nie potwierdza działania VPS.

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

1. **Krok #2 — kontrakt klienta API:** PR [#22](https://github.com/skippy91-pl/idleclans-market-scanner/pull/22) zawiera `docs/MARKET_API_CONTRACT.md`, suplement OpenAPI `docs/market-api-client-contract.openapi.json`, sześć syntetycznych fixture'ów oraz offline testy. Ostatni zakończony CI run [40234618995](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40234618995) zaliczył 70 testów i kompilację, ale poprzedza najnowsze poprawki składni OpenAPI i dodatkowe asercje; bieżący commit wymaga ponownego CI. PR pozostaje otwarty i niescalony.
2. Potwierdzić rzeczywiste odpowiedzi upstream, zwłaszcza `summary["prices"]`, format `history` i schematy `latest/comprehensive`. Fixture'y są syntetyczne, więc nie dowodzą formatu odpowiedzi serwera.
3. Sprawdzić, czy dostępne są dozwolone dane do zamrożonego, offline fixture replayu. Nie umieszczać danych runtime w repozytorium.
4. Przygotować replay dostępnych danych i porównać starą oraz nową logikę na identycznym zbiorze; główną miarą pozostaje szacowany zysk netto na sztukę.
5. Po replayu ocenić dynamiczny próg marży, jawne powody odrzucenia oraz semantykę punktów odniesienia alertów.
6. Przed kolejnym wdrożeniem zaktualizować `webfactory/ssh-agent` do wersji zgodnej z Node.js 24 i potwierdzić brak ostrzeżenia deprecacyjnego w CI.
7. Każde przyszłe wdrożenie wymaga osobnej, jawnej zgody, kopii zapasowej i planu rollbacku.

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
- Nie ma jeszcze zatwierdzonego, rzeczywistego datasetu historycznego w repozytorium. Porównanie starego i nowego rankingu pozostaje zablokowane, bo nie zdefiniowano osobnej implementacji kandydata.
- CI dla aktualnej gałęzi PR #23: [run 40239830399](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40239830399) zakończył się sukcesem: **89 testów zaliczonych**, `py_compile` zakończony sukcesem. To zawiera 7 nowych testów wzbogacania historii o nazwy. Deploy, SSH smoke test i audyty VPS zostały pominięte.
- **Produkcja pozostaje nietknięta.** Ostatnia udokumentowana weryfikacja VPS nadal pochodzi z 2026-10-20; zielone CI nie jest audytem VPS ani zgodą na wdrożenie.

## Wzbogacanie raportów historii o nazwy — 2026-10-25

- Dodano `tools/enrich_market_history_names.py`, offline narzędzie dopasowujące `item_name` po `item_id` w CSV i CSV.GZ. Instrukcja: [docs/MARKET_HISTORY_NAME_ENRICHMENT.md](docs/MARKET_HISTORY_NAME_ENRICHMENT.md).
- Sprawdzono narzędzie na przekazanym archiwum metadanych z API: 1009 rekordów metadanych z niepustą nazwą, 31 538 wierszy historii, 639 wierszy pokrycia i 583 wiersze porównania cen. Brak ID bez dopasowanej nazwy we wszystkich trzech raportach.
- Testy narzędzia obejmują gzip, zachowanie kolumn i liczby wierszy, brak nazw, duplikaty ID oraz uruchomienie CLI. Testy są izolowane; narzędzie nie ma dostępu sieciowego.
- Dane historyczne, JSON metadanych i wygenerowane raporty nie są commitowane. To pozostaje lokalny materiał do analizy, nie fixture CI.
- Zmiany w tej gałęzi są propozycją w PR #23. Nie wykonywano merge, deploy ani operacji na VPS.

## Analiza trendów cenowych na rocznej historii — 2026-10-25

- Dodano `tools/analyze_market_history_trends.py` — deterministyczny analizator offline dla CSV/CSV.GZ. Generuje CSV per przedmiot, podsumowanie JSON i raport Markdown. Instrukcja: [docs/MARKET_HISTORY_TREND_ANALYSIS.md](docs/MARKET_HISTORY_TREND_ANALYSIS.md).
- Analiza lokalnego zbioru: 31 538 punktów, 639 przedmiotów, 53 timestampy rozdzielone odstępami po 7 dni; zakres 2025-10-23 do 2026-10-22 (364 dni).
- Porównanie dokładnych punktów krańcowych 13 tygodni jest dostępne dla 583 przedmiotów. Mediana zmiany średniej ceny: **+6,6%**, P25 **-14,7%**, P75 **+39,2%**; 347 wzrostów, 229 spadków, 7 bez zmiany.
- Porównanie krańców pełnego dostępnego zakresu jest dostępne dla 550 przedmiotów. Mediana zmiany: **-14,2%**, P25 **-49,5%**, P75 **+26,6%**; 228 wzrostów, 321 spadków, 1 bez zmiany.
- Zmiany liczone są wyłącznie przy dokładnych punktach krańcowych, bez interpolacji. API pomija kubełki bez transakcji, więc brak obserwacji nie jest automatycznie błędem pobrania.
- Dodano 8 testów syntetycznych analizatora: zakres 13 tygodni, brak interpolacji, CSV.GZ, duplikaty, timestamp bez strefy, wartości niefinitywne, schemat i CLI.
- Raport rzeczywistej historii i dane per przedmiot pozostają poza repozytorium. Analiza nie zawiera historycznych ofert kupna i nie jest backtestem rentowności.
- Nie zmieniano rankingu produkcyjnego, progów, bazy, stanu, crona, webhooków ani VPS.
