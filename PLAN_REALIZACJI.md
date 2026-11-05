# Plan realizacji projektu: IdleClans Market Suite

> **Stan planu zaktualizowany 2026-11-05:** commit funkcjonalny pilotażu na `main` to `989ce5e` (pilotaż głębokości rynku i analizator wyjść). PR #28/#29 są zamknięte, a ich kod jest obecny na `main`. CI PR #28: 137 testów i kompilacja zaliczone. Bezpośredni status checks `989ce5e` był pusty, ale pełny CI [#40580299284](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40580299284) na potomnym snapshotcie kodu z PR #30 zakończył się sukcesem; deploy i testy produkcyjne pominięto. Godzinny pilot GET-only jest ustawiony na 2026-10-27 21:17 UTC do 2026-10-28 21:17 UTC; w czasie checkpointu 20:37 UTC pierwsza próbka nie była jeszcze należna. Checklistę wykonania, weryfikacji artefaktów i analizy zapisano w [docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md](docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md). Bazowy audyt #40555838053 zaliczył 108 testów; uzupełniający audyt #40560022646 zaliczył 113 testów, kompilację i inspekcję read-only. Job deployu został pominięty. Wyniki, logi, archiwum i pilne działanie związane z tokenem Uptime Kuma opisuje [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md). Przed następnym deployem zaktualizować webfactory/ssh-agent do wersji zgodnej z Node.js 24.

## Aktualizacja realizacji — 2026-11-05

Pilotaż 7-dniowy i jego prerejestrowana walidacja czasowa zostały wykonane. Szczegółowe wyniki: [raport](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md) i [metodologia](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md).

- [x] Audyt 161 pobranych artefaktów: SHA-256, rozmiary, CRC ZIP i manifesty; 3 555 wpisów bez rozbieżności.
- [x] Kontrola pokrycia harmonogramu i jakości API/ksiąg: 161 migawek, 7 pustych koszyków, 2 715 pełnych i 35 częściowych ksiąg.
- [x] Zachowanie prerejestrowanego podziału kalibracja/embargo/holdout; 54 wejścia holdout miały kompletne 12-godzinne okna.
- [x] Offline replay rankingów i porównanie wariantów, z kontrolą zgodności rekonstrukcji na wcześniejszym 24-godzinnym zbiorze.
- [x] Raport metryk ekonomicznych, pełnych/niepełnych wejść i wyjść, szoków cen bid 1/3/5% oraz agregacji per unikalne ID.
- [ ] Niezależna replikacja na kolejnym okresie 7–14 dni.
- [ ] Poprawa niezawodności zbierania: ograniczyć puste koszyki i luki dłuższe niż 90 minut.
- [ ] Ewentualna zmiana produkcyjnego rankingu, progu marży lub alertów — zablokowana do nowej walidacji i osobnej zgody właściciela.

**Wynik etapu:** NO-GO dla zmian produkcyjnych. Próg 8% i ranking produkcyjny pozostają bez zmian. Capital Velocity i premia za ryzyko nie uzyskały wsparcia w holdoucie; depth-aware pozostaje hipotezą do dalszych testów offline.

## Cel

Rozwijać narzędzia rynku Idle Clans w jednym projekcie, tak aby skaner identyfikował opłacalne i wiarygodne okazje, a analizator trendów dostarczał kontekstu historycznego, wskaźników i wykresów. Alerty mają być krótkie i użyteczne. Handel pozostaje ręczny.

## Niezmienniki bezpieczeństwa

- VPS pozostaje środowiskiem produkcyjnym i nie jest modyfikowany w ramach prac rozwojowych bez osobnej, jawnej zgody właściciela.
- Nie uruchamiać testów na produkcyjnej bazie danych, pliku stanu ani prawdziwych webhookach.
- Nie umieszczać w repozytorium pliku `.env`, sekretów, bazy SQLite, logów ani plików stanu.
- Nie włączać automatycznego handlu ani automatycznego wdrażania.
- Każde wdrożenie musi mieć kopię zapasową, instrukcję wycofania i ręczne zatwierdzenie.
- Nie zakładać, że wersja kodu w repozytorium jest identyczna z plikiem z VPS, dopóki nie zostanie to sprawdzone.
- Nie łączyć baz ani tabel o różnych schematach bez jawnego planu migracji, kopii bezpieczeństwa i testów.

## Zaakceptowana decyzja architektoniczna

Właściciel zaakceptował połączenie skanera rynku i analizatora trendów w **jeden projekt z dwoma niezależnymi modułami**, zamiast jednego dużego pliku.

Docelowo:
- jeden katalog projektu, wspólna konfiguracja, logowanie i warstwa dostępu do danych;
- osobny moduł Market Scanner do wykrywania okazji, obliczeń zysku po podatku, filtrów jakości i alertów;
- osobny moduł Trend Analyzer do analizy historii, wskaźników i wykresów;
- jeden jawnie wskazany plik bazy SQLite z osobnymi tabelami i kontrolowaną migracją schematu;
- ścieżki do bazy, stanu, cache i logów wyznaczane względem katalogu projektu, a nie bieżącego katalogu roboczego crona;
- moduły początkowo uruchamiane jako oddzielne zadania cron, z zachowaniem dotychczasowych częstotliwości. Wspólne pobieranie danych można rozważyć dopiero po analizie wymagań API i testach.

**Status:** decyzja architektoniczna zatwierdzona. `analyze_market_trends.py` jest w repozytorium i ma testy regresyjne. Audyt tylko do odczytu z 2026-10-27 potwierdził, że `market_scanner.py`, `analyze_market_trends.py` i `market_trend_analyzer.py` są bajtowo zgodne z oczekiwanym kodem na `main`, a pliki analizatora mają ten sam SHA-256. Audyt potwierdził też harmonogramy crona i integralność aktywnej bazy. Testy ścieżek niezależnych od katalogu roboczego są pokryte przez CI. Aktywna baza domowa została usunięta bez migracji; nie odtwarzać jej bez nowej decyzji właściciela. Zewnętrzny `/home/ubuntu/scanner_state.json` nie istnieje, a aktywny `/home/ubuntu/my_project/scanner_state.json` pozostaje w katalogu projektu. Szczegóły historycznych decyzji: `AUDYT_BAZOWY_2026-10-16.md`, `AUDYT_UZUPELNIAJACY_2026-10-17.md` i `POSTEP_PRAC_2026-10-17.md`.

### Blokujące ustalenia przed implementacją

1. [Wstępnie zakończone] Porównanie `market_trend_analyzer.py` (plik cron) z `analyze_market_trends.py`: na VPS miały identyczną sumę SHA-256 w audycie 2026-10-16. Powtórzyć porównanie po kolejnych wdrożeniach, jeśli pliki się zmienią.
2. [x] Audyt schematów obu baz wykonano 2026-10-16. Po audycie właściciel usunął bazę domową bez scalania jej danych z bazą projektu. Aktualna baza projektu przeszła ponowną kontrolę `PRAGMA integrity_check = ok`; szczegóły i historyczne liczby rekordów opisuje `AUDYT_BAZOWY_2026-10-16.md`.
3. [x] Ustalono aktywną lokalizację `scanner_state.json` w katalogu projektu. Właściciel usunął `/home/ubuntu/scanner_state.json` 2026-10-17 po weryfikacji sumy SHA-256. Pochodzenie usuniętego pliku pozostaje nieustalone; plik aktywny w katalogu projektu nie był modyfikowany.
4. Nie migrować danych ze starej bazy domowej: właściciel zdecydował o jej usunięciu bez scalania. Ponowna migracja wymagałaby nowego planu i jawnej zgody.
5. Dodać testy, które potwierdzą, że oba moduły otwierają właściwą bazę niezależnie od katalogu roboczego.

## Ustalone założenia strategii skanera

Na podstawie odpowiedzi właściciela:

- Priorytet: bezpieczniejsze okazje, z naciskiem na stabilność danych i ograniczanie podejrzanych sygnałów.
- Typowy kapitał: średni; czas sprzedaży: kilka godzin.
- Podstawowy ranking: najwyższy szacowany zysk w monetach na sztuce, po podatku.
- Minimalna marża: dynamiczna, zależna od przedmiotu i ryzyka; nie ustalono jeszcze wzoru ani progów.
- Minimalny wolumen: 10 sztuk dziennie jako obecny próg startowy.
- Discord: top 5 okazji, tylko jeśli przejdą filtry jakości; limit nie oznacza obowiązku wysłania pięciu sygnałów.
- Powtórny alert: gdy cena zakupu spadnie lub szacowany zysk netto na sztukę wzrośnie o co najmniej 10% względem poprzedniego skutecznie wysłanego alertu.
- Historia odniesienia: 7 dni.
- Dane historyczne i ograniczenia API: przed replayem sprawdzić dostępne pola; użyć tego, co jest dostępne, i jasno opisać ograniczenia oraz wnioski, których dane nie pozwalają wyciągnąć.
- Walidacja rankingu: porównać szacowany zysk netto na sztukę jako główną miarę starej i nowej logiki na tych samych dostępnych danych; wszelkie braki i ograniczenia opisać.
- VPS pozostaje bez zmian. Nie wdrażać bez osobnej, jawnej zgody.

## Etap 0: Potwierdzenie punktu bazowego

**Priorytet: blokujący dla oceny na danych historycznych**

- [x] Przywrócić `market_scanner.py` dokładnie z przesłanego pliku pobranego z VPS i potwierdzić zgodność treści po zapisie w GitHubie.
- [x] Udokumentować różnice bazowe z audytu 2026-10-16; nie nadpisywać działającej produkcji.
- [x] Zidentyfikować zmienne konfiguracyjne, endpointy i formaty odpowiedzi oczekiwane przez kod. Audyt ujawnił braki w OpenAPI (m.in. `servers` i schematy kluczowych odpowiedzi rynkowych); uzupełnienie kontraktu jest osobnym krokiem 2 strategii naprawy.
- [x] Potwierdzić istnienie dwóch baz i porównać ich schematy. Właściciel usunął bazę domową bez migracji; jej dane nie są częścią aktywnej bazy. Nie planować migracji tych danych bez nowej decyzji właściciela.
- [x] Udokumentować cron, częstotliwość i lokalizację logów bez zmiany konfiguracji VPS.
- [x] Potwierdzić izolację lokalnych testów: wywołania HTTP i webhooków są atrapowane, a ścieżki danych są tymczasowe lub zakotwiczone w repozytorium.
- [x] Potwierdzić nazwę pliku analizatora wskazanego przez cron i zgodność SHA-256 z `analyze_market_trends.py` w chwili audytu.

**Kryterium zakończenia:** znany punkt bazowy, potwierdzone źródła kodu oraz jawnie opisane ograniczenia dostępności i jakości danych do porównania. Jeśli wymagane wejścia historyczne nie są dostępne, replay pozostaje zablokowany do czasu przygotowania dopuszczonego fixture.

## Etap 1: Testy i bezpieczeństwo obliczeń

- [x] Dodać testy walidacji liczb, brakujących danych i wartości niepoprawnych.
- [x] Sprawdzić obliczenia zysku po podatku i marży na przykładach kontrolnych.
- [x] Dodać testy progów ceny, wolumenu i marży oraz filtra skoków cenowych i brakującej historii.
- [x] Dodać testy krytycznych błędów danych wejściowych i izolacji skutków ubocznych. Pozostałe luki kontraktu API i przypadków odpowiedzi opisuje `STRATEGIA_NAPRAWY_2026-10-25.md`.
- [x] Testy regresyjne z PR #15 są scalone; CI dla późniejszego commita PR #16 (run #75) zakończyło się sukcesem.
- [x] Audyt izolacji testów: atrapy usług, tymczasowe bazy/ścieżki i testy odporności na zmianę katalogu roboczego.
- [x] Dodać kontrakt klienta API, sześć syntetycznych fixture'ów i testy offline; zakres został scalony przez [PR #23](https://github.com/skippy91-pl/idleclans-market-scanner/pull/23). PR #22 zamknięto bez scalania. Testy syntetyczne nie dowodzą pełnej zgodności z rzeczywistym API; braki schematów upstream opisano w `docs/MARKET_API_CONTRACT.md`.

**Kryterium zakończenia:** testy przechodzą bez usług zewnętrznych i bez skutków ubocznych.

## Etap 2: Wspólna infrastruktura i migracja danych

- [ ] Zdecydować o docelowym katalogu projektu i układzie modułów.
- [ ] Wyodrębnić wspólną konfigurację oraz bezpieczne, jawne ścieżki do bazy, cache, stanu i logów.
- [ ] Udokumentować schemat aktywnej bazy projektu i projektować ewentualne migracje schematu na kopiach tymczasowych, nie na VPS.
- [x] Decyzja właściciela po audycie: usunąć bazę domową bez migracji; jej dane nie zostały scalone z bazą projektu.
- [ ] Upewnić się, że każdy moduł może działać niezależnie i awaria wykresów nie blokuje skanera.
- Stara baza domowa została usunięta bez migracji; migracja jej danych nie jest zadaniem, chyba że właściciel podejmie nową, jawną decyzję.
- [ ] Zachować harmonogramy cron na pierwszym etapie; wspólne pobieranie danych oceniać osobno.

**Kryterium zakończenia:** oba moduły używają jednoznacznej konfiguracji i przewidywalnego schematu; ewentualne przyszłe migracje schematu są testowane na kopiach i mają plan wycofania.

## Etap 3: Ocena jakości, ekonomiki i rankingu okazji

- [ ] Zdefiniować jawny wynik jakości sygnału, ale zachować zysk netto na sztuce jako punkt odniesienia bazowego rankingu.
- [ ] Zachować istniejący próg marży 8% jako baseline; nie wprowadzać dynamicznego progu do produkcji przed walidacją.
- [ ] Zakończyć 24-godzinny pilot głębokości rynku i sprawdzić kompletność przebiegów, manifesty, SHA-256, statusy HTTP/payload, spójność timestampów oraz pokrycie ksiąg.
- [ ] Utworzyć osobny raport porównawczy offline z metrykami Capital Velocity: zysk po podatku, wymagany kapitał, czas do zaobserwowanego wyjścia i efektywność kapitału w czasie. Nie traktować osiągnięcia ceny jako dowodu realizacji.
- [ ] Rozszerzyć analizę o market impact dla ilości 1, 5, 10 i 50 wyłącznie przy wystarczającej głębokości; dla niepełnego book fill raportować brak danych/niekompletną symulację, bez ekstrapolowania.
- [ ] Dodać scenariusze wyjścia przy spadku ceny oraz undercuttingu; jednostkę ticka stosować dopiero po potwierdzeniu jej semantyki w API.
- [ ] Policzyć zmienność, maksymalne obsunięcie ceny, zmienność spreadu/głębokości i ryzyko braku wyjścia w 12h, o ile jakość i gęstość timestampów na to pozwalają.
- [ ] Rozważyć metryki mediany, percentyli/IQR, rozbieżności średnich i relacji ceny do wolumenu tylko w zakresie, jaki rzeczywiście pozwalają wyliczyć dane API. Nie deklarować detekcji wash tradingu/spoofingu na podstawie samych zagregowanych średnich.
- [ ] Rozdzielić obserwowane osiągnięcie poziomu cenowego, pełne wyjście widoczne w późniejszej migawce i rzeczywistą realizację zlecenia. Model kolejki/maker fill wymaga danych walidacyjnych, których same godzinne migawki nie zapewniają.
- [ ] Porównać na identycznych snapshotach: ranking bazowy, ranking według Capital Velocity i wariant z premią za zmienność/płynność. Uwzględnić braki danych, cenzurowane okna i zależne kohorty tych samych przedmiotów.
- [ ] Oddzielić okres kalibracji od walidacji poza próbą; raportować liczby obserwacji, ograniczenia pokrycia i wyniki negatywne.
- [ ] Nie zmieniać rankingu produkcyjnego, progu 8%, alertów ani VPS w ramach raportu eksperymentalnego.

Szczegółowe metryki, założenia, etapy i kryteria dojrzałości są opisane w [`docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md`](docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md).

**Kryterium zakończenia:** nowy model jest porównany z baseline na identycznych danych, przetestowany na odrębnym okresie walidacyjnym i wyraźnie odróżnia potencjalny zysk od obserwowanych warunków wyjścia oraz rzeczywistej realizacji. Każda zmiana produkcyjna wymaga osobnej jawnej zgody właściciela.

## Etap 4: Alerty Discord i duplikaty

- [x] Utrzymać limit top 5; wysyłać mniej, gdy tylko tyle przejdzie filtry jakości (decyzja właściciela; zgodne z bieżącym skanerem).
- [ ] Dla każdej okazji pokazywać zysk po podatku, marżę, cenę zakupu, średnią 24h i 7d, wolumen oraz ostrzeżenie o ryzyku, gdy ma zastosowanie.
- [x] Ponawiać alert, gdy cena zakupu spadnie albo szacowany zysk netto na sztukę wzrośnie o co najmniej 10% od poprzedniego skutecznego alertu (PR #18; testy lokalne).
- [x] PR #15 poprawił zachowanie stanu przy pustym skanie, okazjach poza top 5 i błędzie webhooka.
- [x] Ustalić limit alertu: top 5 (decyzja właściciela z 2026-10-20).
- [x] Ustalić próg istotnej zmiany powtórnego alertu: co najmniej 10% szacowanego zysku netto na sztukę; nie utożsamiać z progiem marży 8%.
- [x] Nie przesuwać punktu odniesienia zysku z ostatniego alertu (`profit_raw`) przed potwierdzoną wysyłką; testy pokrywają sukces, wzrost poniżej progu i błąd webhooka. **Doprecyzowanie:** `buy_price` może zostać zaktualizowany podczas skanu bez nowego alertu; nie jest tym samym co punkt odniesienia zysku alertu.

**Kryterium zakończenia:** Discord pokazuje do 5 użytecznych, niskiego ryzyka sygnałów bez zbędnych powtórek.

## Etap 5: Test historyczny i decyzja o wdrożeniu

- [x] Harness baseline replay działa deterministycznie na syntetycznym fixture; raportuje SHA-256 wejścia, pozycje przyjęte/odrzucone, powody i Top 5. To test techniczny, nie backtest.
- [x] Narzędzia do analizy trendów oraz wzbogacania nazw zostały przetestowane na przekazanym zbiorze historycznym poza repozytorium. Analiza opisowa nie zawiera wszystkich wejść potrzebnych do odtworzenia historycznego rankingu.
- [x] Archiwum idleclans-history-export-an34_tmu.zip zostało sprawdzone w trybie read-only. ZIP ma poprawną integralność, 3 członków i SHA-256 e768b7e47384eaaa6878e16ef4eb5366549f411f28bda096cc6190c39911c382. Manifest deklaruje tryb SQLite read-only i integrity_check=ok; to metadane eksportu, nie niezależne potwierdzenie pochodzenia.
- [x] Potwierdzono strukturę eksportu: price_history.csv ma 33 346 wierszy i 640 ID; market_snapshots.csv ma 30 410 wierszy i 587 ID. Timestampy w price_history.csv mieszają wartości ze strefą i bez niej; format timestamp w market_snapshots.csv nie został rozpoznany przez diagnostykę.
- [ ] Pełny replay pozostaje zablokowany: eksport nie zawiera historycznej średniej 7d ani podatku, a w price_history.csv część wartości ceny, średniej 24h i wolumenu jest pusta. Nie wypełniać braków przez zgadywanie.
- [ ] Przygotować dopuszczony, zamrożony dataset poza repozytorium z udokumentowanym źródłem i SHA-256, gdy dostępne będą wszystkie wymagane wejścia.
- [ ] Zdefiniować osobną wersję kandydującego rankingu i uruchomić logikę bazową oraz kandydata na identycznych wejściach. Porównać zysk netto na sztukę, liczbę okazji, marże, wolumen, przewidywany czas sprzedaży i powody odrzucenia.
- [ ] Opisać ograniczenia testu: replay cen nie dowodzi, że konkretna oferta była dostępna i możliwa do zrealizowania.
- [ ] Przygotować kopię zapasową, instrukcję rollbacku i dokładny plan wdrożenia dopiero po akceptacji wyników.
- [ ] Uzyskać osobną, jawną zgodę właściciela przed jakąkolwiek zmianą na VPS.

**Kryterium zakończenia:** stary i nowy ranking są porównane na tych samych, dopuszczonych danych; wynik i ograniczenia są udokumentowane. Produkcja pozostaje bez zmian do uzyskania osobnej zgody właściciela.

## Zasady pracy w GitHubie

- Repozytorium: `skippy91-pl/idleclans-market-scanner`.
- Preferowany tryb pracy to Pull Requesty. Aktualny `.github/workflows/ci-deploy.yml` uruchamia testy przy PR, pushu do `main` i ręcznym dispatchu. Deploy jest ograniczony do ręcznego `workflow_dispatch` na `main` z `confirm_production_deploy=true`; merge dokumentacji do `main` sam nie spełnia warunku deployu.
- SSH smoke test i audyty read-only mają osobne inputy zgody, domyślnie wyłączone. Przed zmianą zasad workflow sprawdzić sam plik YAML na `main`.
- Nie commitować sekretów, lokalnych danych ani plików runtime.
- Nie konfigurować automatycznego wdrażania na VPS. Ręczne potwierdzenie w workflow nie zastępuje osobnej, jawnej zgody właściciela.
- PR-y mogą dokumentować audyty, ale ich merge nie zastępuje osobnej zgody na deploy. Wyniki workflow #45 i #46 są historycznymi wynikami z 2026-10-17, opisanymi w `POSTEP_PRAC_2026-10-17.md`.
- Każdy ukończony etap powinien mieć krótki opis zmian i wynik testów.

## Poza zakresem

- Automatyczny zakup lub sprzedaż w grze.
- Automatyczne wdrażanie na VPS.
- Zmiany w innych projektach lub usługach poza uzgodnioną integracją skanera i analizatora trendów.
- Zmiany w działającej produkcji bez osobnego zatwierdzenia.

## Kolejność priorytetów

1. **Pilne:** zrotować token Uptime Kuma PUSH ujawniony w logu pierwszej diagnostyki [#40559365048](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40559365048) i zaktualizować konfigurację po stronie właściciela. Następnie sprawdzić łączność z usługą. Audyt nie zmieniał produkcyjnej konfiguracji.
2. Sprawdzić i poprawić logowanie timeoutów PUSH. Uzupełniający audyt [#40560022646](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40560022646) znalazł 39 dopasowań sieciowych w logu skanera i 46 w logu analizatora; nie ma timestampów na poziomie wpisów, więc nie są to potwierdzone unikalne incydenty.
3. Eksport ZIP jest czytelny, ale niekompletny do pełnego replayu. Udokumentować jego schemat i ograniczenia; nie dodawać eksportu ani danych runtime do repozytorium.
4. Ustalić pochodzenie i semantykę danych przed użyciem. Rozwiązać mieszane timestampy i brak średniej 7d/podatku bez imputacji.
5. Zakończyć 24-godzinny pilot głębokości rynku i ocenić kompletność danych oraz obserwacje wyjść; procedura: [`docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md`](docs/MARKET_DEPTH_PILOT_STATUS_2026-10-27.md).
6. Przygotować raport ekonomiczny offline z Capital Velocity, wpływem wielkości pozycji, zmiennością, ryzykiem zapasu i ograniczeniami ceny referencyjnej; plan: [`docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md`](docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md).
7. Porównać ranking bazowy z wariantami eksperymentalnymi na identycznych danych, a następnie na odrębnym okresie walidacyjnym. Nie zmieniać produkcyjnego progu 8% ani rankingu na podstawie jednej próbki.
8. Przed kolejnym wdrożeniem zaktualizować webfactory/ssh-agent do wersji zgodnej z Node.js 24.
9. Dopiero po akceptacji właściciela przygotować wdrożenie, kopię zapasową i rollback.

## Uzupełnienie decyzji o stanie i alertach

- Pusty skan zachowuje ostatni zapisany stan; nie jest traktowany jako dowód, że wcześniejsze okazje zniknęły na tyle trwale, by resetować pamięć antyduplikacyjną.
- Zmiany cen są konsumowane dla top 5, które mogą być pokazane w alercie. Dla pozycji poza top 5 przechowujemy poprzednią cenę, by awans do top 5 ujawnił zmianę zamiast ją ukryć. Sam alert nadal nie zawiera okazji spoza top 5.
- Nieudany webhook nie aktualizuje stanu, aby kolejny przebieg mógł ponowić próbę.
- Te decyzje zostały scalone w PR #15. Nie oznacza to zgody na zmianę VPS ani deploy.
