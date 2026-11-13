# Status projektu — IdleClans Market Suite

**Najnowszy checkpoint funkcjonalny:** 2026-11-12 — Market Flipper PR #41, commit `4b25fe7c13028fdcc3db30916b688a9599dd0c8d`; analizator i eksperyment progów ROI zakończone, wyniki udokumentowane.  
**Najnowszy merge:** PR #41 został scalony do `main` 2026-11-12 metodą squash; commit `4b25fe7c13028fdcc3db30916b688a9599dd0c8d`. Deduplikacja powiadomień Discord Market Flipper została wdrożona na VPS przez workflow #268 (2026-11-09, deploy success).  
**CI PR #39:** [workflow #42702783175](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/42702783175) zakończony sukcesem: 190 testów i kompilacja modułów. Joby SSH, audytu VPS i deployu pominięte.  
**Potwierdzenie działania VPS:** 2026-11-09 — właściciel potwierdził poprawne działanie po wdrożeniu Market Flipper. Jest to potwierdzenie użytkownika, nie niezależny audyt całego VPS.  
**Ostatni niezależny audyt read-only VPS:** 2026-10-27 — [workflow #40560022646](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40560022646); raport: [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md)  
**Repozytorium:** https://github.com/skippy91-pl/idleclans-market-scanner  
**Domyślna gałąź:** `main`  
**Charakter dokumentu:** bieżąca notatka przekazania pracy między sesjami. Aktualizuj ją po istotnym zakończonym etapie.

## Aktualny checkpoint: eksperyment progów ROI Market Flipper — 2026-11-12

- PR #41 `Add Market Flipper ROI threshold experiment` został scalony do `main` metodą squash (commit `4b25fe7c13028fdcc3db30916b688a9599dd0c8d`).
- Pipeline po merge [#43259817895](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43259817895) zakończył się sukcesem; testy i kompilacja przeszły, a deploy został pominięty zgodnie z warunkiem ręcznego dispatchu.
- Właściciel potwierdził wykonanie deployu VPS, stabilne działanie i przejście testów. Jest to potwierdzenie właściciela, nie niezależny audyt powdrożeniowy.
- Eksperyment wykonano na trzech migawkach z 2026-11-12 (18:51:10, 19:21:10, 19:51:10 UTC), po 97 przedmiotów na migawkę. Analiza 3 492 obserwacji zakończyła się bez błędów strukturalnych.
- Przetestowano ROI 5/10/15% oraz ilości 100/250/500/1 000. Dla 1 000 szt. próg 10% dał 158 kwalifikujących obserwacji, 67 ID w całym zbiorze i 41 ID spełniających warunki w każdej z trzech migawek; mediana ROI wyniosła 30,26%.
- Wszystkie 1 164 kompletne kombinacje natychmiastowego sweepu miały ujemny PnL (mediana ROI od -18,93% do -20,81%, zależnie od ilości). To test natychmiastowego przekroczenia spreadu, nie scenariusz pasywnego fillu.
- Wysokie ROI nie gwarantowało płynności dla zadanej ilości. Przykładowo Raw piranha (560%) nie pokrywała 1 000 szt.; Porcini (335,60%) miała 297 szt. na najlepszym ASK; Diamond amulet (77,80%) miał tylko 1 szt. na najlepszym BID.
- Wniosek: 10% pozostaje kandydatem do dłuższej walidacji, nie progiem wdrożonym produkcyjnie. Nie zmieniono rankingu, Discorda, progów, crona, baz ani konfiguracji VPS.
- Pełny raport wynikowy i plan: [docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md); metodologia i dziennik: [docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md).

### Następne priorytety Market Flipper

1. Ulepszyć analizator offline: rankingi unikalnych item_id, agregacja mediany/rozrzutu i pełne statystyki sweepu.
2. Wykonać osobną 24-godzinną obserwację co 2 godziny (13 migawek, limit 100; maks. ok. 1 300 zapytań depth), sekwencyjnie i z kontrolą throttlingu.
3. Ręcznie zweryfikować rzeczywiste fill/partial fill i PnL netto dla niewielkiej grupy kandydatów przez dziennik Market Flippera.
4. Dopiero po dłuższych danych i obserwowanych realizacjach rozważyć osobny PR dotyczący produkcyjnych progów/rankingu. Do tego czasu produkcja pozostaje bez zmian.
## Cel projektu

Projekt zawiera trzy niezależne narzędzia: Market Scanner, Trend Analyzer i Market Flipper. Handel pozostaje ręczny. Od 2026-11-09 głównym kierunkiem aktywnego rozwoju jest Market Flipper; dwa pozostałe narzędzia utrzymujemy bez rozbudowy funkcjonalnej, z wyjątkiem koniecznych poprawek jakości, bezpieczeństwa, niezawodności i zgodności.

## Decyzja strategiczna i wynik pilotażu — 2026-11-09

- **Market Flipper jest jedynym głównym obszarem nowych funkcji.** Prace mają poprawiać jakość i wiarygodność kandydatów, ocenę płynności oraz ryzyka zamrożenia kapitału, użyteczność alertów i możliwość weryfikowania wyników na podstawie ręcznie rejestrowanych realizacji.
- **Market Scanner i Trend Analyzer przechodzą w tryb utrzymaniowy.** Zachowujemy działanie, istniejące harmonogramy i dotychczasowe funkcje. Dopuszczalne są poprawki błędów, bezpieczeństwa, niezawodności i kompatybilności. Nowe funkcje wymagają wykazania bezpośredniej korzyści dla Market Flippera albo osobnej decyzji właściciela.
- **Wynik siedmiodniowego pilotażu głębokości rynku jest negatywny dla jego celu:** według analizy właściciela żaden przedmiot nie przeszedł przyjętego progu rentowności/kwalifikacji. Pilot nie dostarczył kandydatów uzasadniających dalszy rozwój osobnego rankingu skanera.
- Nie przedłużać automatycznie pilotażu, nie uruchamiać kolejnego analogicznego zbierania danych i nie obniżać progów wyłącznie po to, aby uzyskać rekomendacje. Do tematu można wrócić po sformułowaniu nowej, sprawdzalnej hipotezy, która bezpośrednio wspiera Market Flipper.
- Nie zmieniać z tego powodu produkcyjnego progu 8%, rankingu, cronów, baz, webhooków ani konfiguracji VPS. Tryb utrzymaniowy nie oznacza wyłączenia istniejących usług.
- Szczegóły wyniku: [docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md). Wcześniejsza propozycja analiz mikrostrukturalnych pozostaje materiałem referencyjnym, a nie aktywnym backlogiem: [docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md](docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md).

## Szczegółowy wynik pilotażu market-depth — 2026-11-05

- Zweryfikowano 161/161 artefaktów, 3 555 wpisów manifestów bez rozbieżności i 161 migawek pokrywających 167,19 h; wystąpiło 7 pustych godzinowych koszyków, a maksymalna luka wyniosła 109,3 min.
- Prerejestrowany podział kalibracja / embargo / holdout został zachowany; wszystkie 54 wejścia holdout miały pełne 12-godzinne okna obserwacji.
- Wyniki nie uzasadniają zmiany rankingu ani progu 8%. Wariant depth-aware miał 3 zyskowne wejścia q=1 na 190 z późniejszą księgą wobec 1/224 dla baseline, lecz mediana najlepszego obserwowanego PnL pozostawała ujemna. Capital Velocity i risk-premium nie wykazały zyskownych pełnych wyjść w holdoucie.
- **Decyzja: NO-GO dla zmian produkcyjnych.** Ranking i próg 8% pozostają bez zmian. Eksperymenty pozostają poza produkcją; nie wznowić automatycznie osobnego pilotażu.
- Dokumenty: [raport końcowy](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md), [metodologia i pochodzenie](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md), [dokument/prerejestracja pilotażu](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md).

## Aktualny checkpoint: Market Flipper — 2026-11-09

- PR #37 `Simplify Market Flipper Discord recommendations` został scalony do `main` metodą squash. Commit: `5282d95d73b2b94e9fcc7d87a8beb4b8f5074574`.
- CI dla PR #37: [workflow #42693378320](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/42693378320) zakończył się sukcesem: 177 testów przeszło, a kompilacja modułów Pythona zakończyła się poprawnie.
- Właściciel potwierdził poprawne działanie po wdrożeniu na VPS 2026-11-09. Nie odnotowano w tej notatce numeru osobnego workflow deployu ani niezależnego audytu powdrożeniowego tego modułu.
- Discord wysyła maksymalnie 5 rekomendacji dla scenariusza 1 000 sztuk. Pozycje muszą mieć dodatni potencjał netto po podatku oraz co najmniej 1 000 sztuk widocznych na najlepszym poziomie BUY i SELL.
- Każda pozycja pokazuje nazwę i ID, ilość/cenę kupna (najlepszy bid), wymagany kapitał, cenę sprzedaży (najlepszy ask) oraz szacowany zysk netto dla 1 000 sztuk po podatku sprzedawcy. Ranking rekomendacji jest sortowany malejąco według potencjalnego zysku netto na sztukę.
- Wysyłka Discord nadal wymaga jawnej flagi `--discord` i używa istniejącego `DISCORD_WEBHOOK_URL` z `.env`. Domyślnie nie wysyła powiadomień.
- Wskazany zysk zakłada pasywny zakup po najlepszym bidzie i późniejszą sprzedaż po najlepszym asku. Widoczna ilość nie gwarantuje fillu, kolejka FIFO ani ETA nie są estymowane. Moduł nie wykonuje transakcji w grze.
- Moduł korzysta z własnego pakietu `idleclans_market_flipper` oraz oddzielnej lokalnej bazy dziennika `~/.idleclans-market-flipper/market_flipper.db`. Nie używa produkcyjnej SQLite, `scanner_state.json` ani crona Market Scanner/Trend Analyzer.
- Instrukcja operacyjna: [`docs/MARKET_FLIPPER_QUICKSTART.md`](docs/MARKET_FLIPPER_QUICKSTART.md). Założenia i ograniczenia: [`docs/MARKET_FLIPPER_DESIGN.md`](docs/MARKET_FLIPPER_DESIGN.md).

## Merge i deploy #39 — deduplikacja alertów Discord Market Flipper

- PR #39 został scalony do main 2026-11-09 metodą squash. Commit funkcjonalny: `8fea9b1a16e4e70ae76dc365f5ad49f779c3944c`.
- Produkcyjny deploy wykonany 2026-11-09 przez [workflow #42710684711 / run #268](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/42710684711), na main SHA `6eed4e7c35b0d4d536662636bc9a462a1baf1a16`. Job „Deploy tested main to VPS” zakończył się sukcesem.
- CI deployu: 190 testów zaliczonych, kompilacja modułów poprawna. Read-only state audit i post-deploy audit zakończone sukcesem.
- Deployment log potwierdza kopię zapasową kodu i bazy, `PRAGMA integrity_check = ok`, instalację pakietu/skryptu Market Flipper oraz brak zmian w aktywnej bazie, scanner_state.json, cronie, .env i webhooku Discord.
- Pierwszy przebieg crona po wdrożeniu oraz utworzenie `~/.idleclans-market-flipper/notifications.db` wymagają jeszcze potwierdzenia operacyjnego. Sama instalacja i test `--help` nie tworzą bazy stanu; utworzy ją pierwszy skan z flagą `--discord`.
- Do Discorda trafiają wyłącznie nowe pozycje bieżącego Top 5, powroty po wypadnięciu z Top 5 oraz istotne zmiany zysku netto.
- Zmiana jest istotna od progu 5% względem ostatniego skutecznie wysłanego alertu. Dla każdego item_id obowiązuje cooldown 120 minut.
- Nowe/powracające zdarzenie zablokowane cooldownem pozostaje oczekujące, o ile przedmiot nadal znajduje się w Top 5. Zniknięcie pozycji samo w sobie nie generuje wiadomości.
- Brak zdarzeń oznacza brak requestu POST do Discorda. Stan skutecznego alertu jest przesuwany dopiero po udanej odpowiedzi webhooka.
- Trwały stan deduplikacji: `~/.idleclans-market-flipper/notifications.db`. Jest to baza oddzielna od `market_flipper.db`, produkcyjnej `market_history.db` i `scanner_state.json`.
- Parametry CLI: `--discord-change-threshold-pct` (domyślnie 5), `--discord-cooldown-minutes` (domyślnie 120), `--discord-state-db`.
- PR nie zmieniał crona, webhooka ani sekretów. Kod został wdrożony przez workflow #268; katalog i baza stanu powiadomień zostaną utworzone przez pierwszy przebieg Market Flipper z flagą --discord.

## Historyczny stan repozytorium (odczyt 2026-10-27)



- Commit funkcjonalny pilotażu na `main`: `989ce5e` — dodano ograniczony godzinny pilotaż głębokości rynku i analizator wyjść. Nowsze commity mogą zawierać wyłącznie dokumentację. Szczegóły checkpointu: [`docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md`](docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md).
- Synchronizacja dokumentacji/statusu została scalona w PR #25; narzędzia diagnostyczne i bramka audytu read-only zostały scalone w PR #26.
- Bazowy audyt VPS [#40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053) zaliczył 108 testów i kompilację. Uzupełniający audyt [#40560022646](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40560022646) zaliczył 113 testów i kompilację oraz zakończył się sukcesem w trybie tylko do odczytu. Job deployu został pominięty.
- Job deployu, osobny SSH smoke test i osobny job audytu stanu zostały w tym przebiegu pominięte. Nie wykonywano wdrożenia w ramach audytu.
- Audyt potwierdził zgodność SHA-256 trzech skryptów produkcyjnych z `main`, integralność aktywnej bazy i sprawdzonych kopii zapasowych oraz zachowanie harmonogramów crona. Szczegóły i ograniczenia: [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md).
- Uzupełniająca diagnostyka sklasyfikowała 39 wierszy błędów sieciowych w market_scanner.log i 46 w market_analyzer.log; próbki pokazują powtarzające się timeouty PUSH do Uptime Kuma. W logach nie rozpoznano timestampów na poziomie wpisu, więc liczby nie odpowiadają liczbie unikalnych incydentów. Nie ma dowodu, że błędy PUSH oznaczają błąd alertów Discord.
- Eksport idleclans-history-export-an34_tmu.zip został sprawdzony: ZIP ma prawidłową integralność, 3 członków, SHA-256 e768b7e47384eaaa6878e16ef4eb5366549f411f28bda096cc6190c39911c382 i manifest deklarujący integrity_check=ok. price_history.csv zawiera 33 346 wierszy/640 ID, market_snapshots.csv 30 410 wierszy/587 ID. Eksport nie ma historycznej średniej 7d ani podatku, część pól cen/wolumenu jest pusta, a timestampy w historii mają mieszany zapis ze strefą i bez niej. Pełny replay pozostaje zablokowany; archiwum nadaje się co najwyżej do ograniczonej analizy opisowej.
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

## Aktualne priorytety

1. **Potwierdzić pierwszy przebieg Market Flipper po wdrożeniu PR #39.** Sprawdzić log, utworzenie `~/.idleclans-market-flipper/notifications.db` i zachowanie deduplikacji po kolejnych cyklach. Nie usuwać ani nie resetować tej bazy, bo zawiera trwały stan powiadomień.
2. **Ocenić jakość sygnałów Flippera, a nie samą liczbę alertów.** Sprawdzać, czy kandydaci utrzymują się w kolejnych skanach, czy widoczna ilość i ceny pozostają wiarygodne oraz czy ręcznie rejestrowane wyniki potwierdzają założenia.
3. **Rozwijać tylko elementy bezpośrednio poprawiające decyzje Flippera:** jakość i świeżość danych, płynność/głębokość, konkurencję ofert, kapitał wymagany do wejścia, czas zajęcia slotu na podstawie rzeczywistych zdarzeń oraz czytelność powodów kwalifikacji/odrzucenia. Nie przedstawiać symulacji jako gwarantowanego fillu.
4. **Market Scanner i Trend Analyzer: utrzymanie.** Priorytetem są poprawki błędów oraz bezpieczeństwa i niezawodności, w tym timeoutów Uptime Kuma. Operator potwierdził rotację wszystkich tokenów PUSH na VPS i aktualizację konfiguracji środowiska; wykonanie zostało zweryfikowane. Nie przechowywać wartości sekretów w repozytorium ani nie modyfikować konfiguracji VPS bez odrębnej zgody.
5. **Nie wznawiać projektu mikrostrukturalnego skanera jako osobnego strumienia prac.** Ewentualne analizy mają mieć nową hipotezę, mierzalne kryterium sukcesu i uzasadnienie dla Market Flippera.
6. Każdą zmianę produkcyjną nadal poprzedzać osobną, jawną zgodą właściciela, kopią zapasową, planem rollbacku i weryfikacją zakresu.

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
- `STRATEGIA_NAPRAWY_2026-10-25.md` — historyczna strategia naprawy; nie jest bieżącym backlogiem.
- `ZASADY_PROJEKTU.md` — nadrzędne reguły bezpieczeństwa i zaakceptowane parametry.
- `PLAN_REALIZACJI.md` — historyczny plan dla Market Scannera i Trend Analyzera; aktywny kierunek projektu określa sekcja „Decyzja strategiczna” powyżej.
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

Bazowy audyt: [workflow #40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053), 108 testów; uzupełniający audyt logów/eksportu: [workflow #40560022646](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40560022646), 113 testów. Oba audyty i kompilacja zakończyły się sukcesem; w przebiegu uzupełniającym job deployu został pominięty. Raport zawiera wyniki zgodności plików, integralności SQLite, logów, metadanych stanu i archiwum.

**Wynik uzupełniający:** próbki logów z 2026-10-27 potwierdzały powtarzające się timeouty połączenia do Uptime Kuma PUSH, bez rozpoznawalnych timestampów w wierszach. ZIP historycznego eksportu jest poprawny, ale braki pól nie pozwalają na wierny replay obecnego rankingu. Pierwsza diagnostyka ujawniła token PUSH w logu GitHub Actions. Operator potwierdził później rotację wszystkich tokenów PUSH na VPS i aktualizację konfiguracji środowiska; wykonanie zostało zweryfikowane. Wartości sekretów nie są przechowywane w repozytorium. Szczegóły historycznego audytu: [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md).

Nie wykonywano deployu ani modyfikacji bazy, stanu, crona lub konfiguracji VPS. Uzupełniający skrypt diagnostyczny i testy zostały scalone w [PR #26](https://github.com/skippy91-pl/idleclans-market-scanner/pull/26); synchronizacja dokumentacji została scalona w [PR #25](https://github.com/skippy91-pl/idleclans-market-scanner/pull/25).

## Historyczny checkpoint przed startem pilotażu głębokości rynku — 2026-10-27

- PR #28 i PR #29 są zamknięte, a ich odpowiedni kod jest obecny na `main`. PR #28 miał potwierdzony CI dla poprzedzającej go wersji: 137 testów i kompilacja Pythona przeszły.
- W repozytorium istnieje `.github/workflows/market-depth-pilot.yml`: GET-only, harmonogram co godzinę o :17 UTC, okno od 2026-10-27 21:17 UTC do 2026-10-28 21:17 UTC, artefakty z retencją 14 dni.
- W czasie kontroli 2026-10-27 20:37 UTC pierwsza próbka nie była jeszcze należna; w tamtym momencie wynik nie był jeszcze dostępny. To zapis stanu sprzed startu, a nie końcowy rezultat. Końcowe wyniki i decyzję NO-GO opisano w sekcji „Szczegółowy wynik pilotażu market-depth — 2026-11-05” oraz w raporcie 7-dniowym.
- Bezpośredni status checks dla `989ce5e` był pusty, ale późniejszy pełny CI [#40580299284](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40580299284) na potomnym snapshotcie kodu pilotażu zakończył się sukcesem; deploy, SSH i audyty produkcyjne pominięto.
- Plan działań, kryteria zakończenia i ograniczenia analizy opisuje [`docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md`](docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md).
- Brak zmian w VPS, SQLite produkcyjnej, stanie skanera, cronie, Discordzie, Uptime Kuma i wdrożeniu. Wyniki pilotażu nie mogą same w sobie zatwierdzić zmiany rankingu produkcyjnego.


## Kierunek rozwoju ekonomicznego i mikrostrukturalnego — 2026-10-27

- Audyt PR #28 wykazał, że obecna funkcjonalność poprawia kontrolę świeżości danych i symulację fillu z widocznej głębokości, ale nie modeluje jeszcze Capital Velocity, wpływu naszej wielkości zlecenia na przyszły rynek, prawdopodobieństwa realizacji maker ani bezpośrednio nie wykrywa wash tradingu/spoofingu.
- Zapisano plan kolejnego etapu: [`docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md`](docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md).
- `PLAN_REALIZACJI.md`, Etap 3, oraz kolejność priorytetów zostały zaktualizowane: najpierw zakończenie i kontrola danych pilotażu, następnie raport ekonomiczny offline i porównanie rankingów na identycznych snapshotach, potem walidacja poza próbą.
- Próg produkcyjny 8%, ranking i zachowanie skanera pozostają bez zmian do czasu przeprowadzenia walidacji i uzyskania oddzielnej decyzji. Z samych godzinnych migawek nie wyciągamy wniosków o faktycznej kolejce ani fillu.


## Aktualizacja checkpointu — eksperyment progów Market Flipper (2026-11-12)

- Właściciel zatwierdził eksperyment: ROI netto 5%, 10%, 15%; ilości 100, 250, 500, 1 000; trzy migawki w odstępach 30 minut; limit 100 przedmiotów na migawkę; rankingi nominalnego zysku i ROI.
- Specyfikacja: [docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md).
- Implementacja analityki offline jest gotowa na gałęzi `experiment/market-flipper-thresholds`; obejmuje `idleclans_market_flipper/thresholds.py`, CLI `tools/analyze_flipper_thresholds.py` i testy `tests/test_market_flipper_thresholds.py`.
- Analizator nie wykonuje żądań sieciowych, nie otwiera SQLite i nie wysyła Discorda. Nie zmienia kodu produkcyjnego skanowania ani konfiguracji VPS.
- Migawki rynkowe nie zostały jeszcze zebrane; nie ma wyników ani rekomendacji progu. Po zakończeniu CI należy wykonać trzy osobne skany z `--limit 100 --quantities 100,250,500,1000` w odstępach 30 minut, a następnie uruchomić analizator zgodnie z planem.
- PR #41: https://github.com/skippy91-pl/idleclans-market-scanner/pull/41. Status tej gałęzi nie oznacza merge ani wdrożenia. Wymagany jest przegląd PR; produkcyjne zmiany wymagają osobnej decyzji właściciela.
