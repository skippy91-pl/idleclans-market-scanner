# Status projektu — IdleClans Market Suite

**Ostatnia weryfikacja GitHuba i VPS:** 2026-10-20  
**Repozytorium:** https://github.com/skippy91-pl/idleclans-market-scanner  
**Domyślna gałąź:** `main`  
**Charakter dokumentu:** bieżąca notatka przekazania pracy między sesjami. Aktualizuj ją po istotnym zakończonym etapie.

## Cel projektu

Projekt zawiera dwa niezależne moduły: Market Scanner do wyszukiwania okazji rynkowych i wysyłania alertów oraz Trend Analyzer do analizy historii, wskaźników i wykresów. Handel pozostaje ręczny.

## Stan repozytorium na 2026-10-20

- PR #18 został scalony. Bieżący HEAD `main`: `ca310d0` — `feat: alert on ten percent net profit improvement`.
- PR #16 jest scalony; jego commit `c78ec7f` poprawił wykrywanie wpisów cron i porównanie raw SHA-256 w audycie read-only.
- PR #15 dodał testy regresyjne przepływu skanera, rankingu i obsługi stanu alertów.
- PR #8 ustawił workflow: testy uruchamiają się dla PR, pushu na `main` i ręcznego dispatchu. Produkcyjny deploy wymaga ręcznego dispatchu na `main` z `confirm_production_deploy=true`; smoke test i audyty mają osobne zgody, domyślnie `false`.
- Lokalnie uruchomiono 60 testów jednostkowych: wszystkie przeszły po ustawieniu kodowania konsoli UTF-8. CI dla commita PR #18 zawierającego kod i testy (run #86) zakończyło się sukcesem; job testów i składni przeszedł, a deploy, SSH smoke test i audyty VPS zostały pominięte. Późniejsze commity PR #18 zmieniały już tylko dokumentację; w chwili sprawdzenia nie miały osobnego wyniku workflow. Bez UTF-8 część testów kończyła się błędem kodowania emoji do windowsowej strony kodowej, a nie błędem logiki.
- `py_compile` zakończył się poprawnie dla skryptów Pythona. Przegląd testów potwierdził atrapowanie wywołań HTTP, webhooków i PUSH oraz użycie baz/plików tymczasowych. Dodano testy progu 10% wzrostu zysku, braku alertu poniżej progu i aktualizacji punktu odniesienia dopiero po skutecznej wysyłce. Testy sprawdzają też ścieżki zakotwiczone w katalogu skryptów i działanie z innego katalogu roboczego. Zależności testowe zainstalowano poza repozytorium; nie zmieniono plików runtime projektu.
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

1. Traktować rozbieżność surowych SHA jako różnicę bajtową; znormalizowany AST skryptów jest zgodny na VPS i w `main`.
2. Sprawdzenie izolacji testów i niezależności ścieżek od katalogu roboczego: zakończone przeglądem testów oraz 57 lokalnymi testami.
3. Sprawdzić, czy istnieją dane do zamrożonego, offline fixture replayu. Nie umieszczać danych runtime w repozytorium.
4. Przygotować replay dostępnych danych; jako główną miarę porównania zastosować szacowany zysk netto na sztukę, a ograniczenia danych opisać w raporcie.
5. Przed kolejnym wdrożeniem zaktualizować `webfactory/ssh-agent` do wydania zgodnego z Node.js 24; uruchomić CI i potwierdzić brak ostrzeżenia deprecacyjnego.
6. Każde przyszłe wdrożenie wymaga osobnej, jawnej zgody, kopii zapasowej i planu rollbacku.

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
- `ZASADY_PROJEKTU.md` — nadrzędne reguły bezpieczeństwa i zaakceptowane parametry.
- `PLAN_REALIZACJI.md` — roadmapa i kryteria etapów.
- `AUDYT_BAZOWY_2026-10-16.md`, `AUDYT_UZUPELNIAJACY_2026-10-17.md`, `POSTEP_PRAC_2026-10-17.md` — historyczne raporty.
- `sources/` — referencje projektu ChatGPT, tylko do odczytu, poza dokumentacją śledzoną w repozytorium.
