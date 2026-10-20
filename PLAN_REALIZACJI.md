# Plan realizacji projektu: IdleClans Market Suite

> **Status na 2026-10-20:** bieżący etap to pełna weryfikacja izolacji testów i ścieżek, a następnie przygotowanie replayu historycznego. PR #15 i #16 są scalone; ostatni znany workflow CI dla commita PR #16 (run #75) zakończył się sukcesem. Szczegóły bieżącego stanu i granice weryfikacji: [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Stan produkcji nie był ponownie sprawdzany 2026-10-20.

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

**Status:** decyzja architektoniczna zatwierdzona. `analyze_market_trends.py` jest w repozytorium i ma testy regresyjne. Audyt produkcji z 2026-10-16 potwierdził, że cron uruchamia `market_trend_analyzer.py`, a ten plik na VPS miał identyczną sumę SHA-256 jak `analyze_market_trends.py`. Po audycie właściciel usunął z VPS starsze skrypty `idleclans_trend_analyzer.py`, `milestone_whale_watcher.py`, `my_character_stats.py` oraz bazę `/home/ubuntu/market_history.db`; wpis crona dla starego analizatora został zakomentowany. Baza domowa nie została scalona z bazą projektu. Skaner i analizator wskazują bazę oraz stan względem katalogu projektu. Nadal wymagają prac: potwierdzenie izolacji testów/replay i testy ścieżek niezależnych od katalogu roboczego. Zewnętrzny `/home/ubuntu/scanner_state.json` został usunięty przez właściciela 2026-10-17 po porównaniu SHA-256; aktywny `/home/ubuntu/my_project/scanner_state.json` pozostawiono bez zmian. Pochodzenie usuniętego pliku pozostało nieustalone. Szczegóły: `AUDYT_BAZOWY_2026-10-16.md`, `AUDYT_UZUPELNIAJACY_2026-10-17.md` i `POSTEP_PRAC_2026-10-17.md`.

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
- Discord: do 10 okazji, ale tylko jeśli przejdą filtry jakości; limit nie oznacza obowiązku wysłania 10 sygnałów.
- Powtórny alert: gdy cena zakupu spadnie lub okazja rzeczywiście się poprawi.
- Historia odniesienia: 7 dni.
- Dane historyczne i ograniczenia API: do sprawdzenia; nie zakładać, że baza SQLite zawiera wystarczającą historię.
- Walidacja nowego rankingu: porównanie starego i nowego wyniku na tym samym zapisanym zbiorze danych.
- VPS pozostaje bez zmian. Nie wdrażać bez osobnej, jawnej zgody.

## Etap 0: Potwierdzenie punktu bazowego

**Priorytet: blokujący dla oceny na danych historycznych**

- [x] Przywrócić `market_scanner.py` dokładnie z przesłanego pliku pobranego z VPS i potwierdzić zgodność treści po zapisie w GitHubie.
- [x] Udokumentować różnice bazowe z audytu 2026-10-16; nie nadpisywać działającej produkcji.
- [ ] Zidentyfikować zmienne konfiguracyjne, endpointy API oraz formaty odpowiedzi na podstawie specyfikacji API i kodu.
- [x] Potwierdzić istnienie dwóch baz i porównać ich schematy. Właściciel usunął bazę domową bez migracji; jej dane nie są częścią aktywnej bazy. Nie planować migracji tych danych bez nowej decyzji właściciela.
- [x] Udokumentować cron, częstotliwość i lokalizację logów bez zmiany konfiguracji VPS.
- [ ] Potwierdzić izolację testów i replay: brak prawdziwych wywołań API, webhooków Discord/PUSH oraz użycia produkcyjnej bazy i pliku stanu.
- [x] Potwierdzić nazwę pliku analizatora wskazanego przez cron i zgodność SHA-256 z `analyze_market_trends.py` w chwili audytu.

**Kryterium zakończenia:** znany punkt bazowy, potwierdzone źródła kodu oraz dostępność i jakość danych do porównania.

## Etap 1: Testy i bezpieczeństwo obliczeń

- [x] Dodać testy walidacji liczb, brakujących danych i wartości niepoprawnych.
- [x] Sprawdzić obliczenia zysku po podatku i marży na przykładach kontrolnych.
- [x] Dodać testy progów ceny, wolumenu i marży oraz filtra skoków cenowych i brakującej historii.
- [x] Dodać test krytycznego błędu danych wejściowych i izolacji side-effectów; dalsze pokrycie wariantów błędów API/sieci nadal wymaga rozszerzenia.
- [x] Testy regresyjne z PR #15 są scalone; CI dla późniejszego commita PR #16 (run #75) zakończyło się sukcesem.
- [ ] Dokończyć audyt izolacji: tymczasowa baza/atrapy, brak prawdziwego API i webhooków oraz ścieżki niezależne od katalogu roboczego.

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

## Etap 3: Ocena jakości i ranking okazji

- [ ] Zdefiniować jawny wynik jakości sygnału, ale zachować zysk netto na sztuce jako główny klucz rankingu.
- [ ] Wprowadzić dynamiczny próg marży na podstawie stabilności ceny, jakości historii i ryzyka skoku. Konkretne wagi i progi ustalić dopiero po analizie danych.
- [ ] Zachować minimum 10 sztuk wolumenu dziennie jako filtr początkowy; sprawdzić, czy API mierzy wolumen w sposób porównywalny dla wszystkich przedmiotów.
- [ ] Wykorzystać historię 7d do wykrywania anomalii; nie uznawać samej średniej 7d za dowód stabilności.
- [ ] Odrzucać sygnały z brakującymi, nieaktualnymi lub niespójnymi danymi.
- [ ] Logować powód odrzucenia i składowe wyniku, by można było audytować ranking.
- [ ] Porównać stary i nowy ranking na tym samym zbiorze danych historycznych.
- [ ] Ocenić nie tylko teoretyczny zysk, ale także liczbę sygnałów, częstotliwość fałszywych okazji i dostępność historii.

**Kryterium zakończenia:** ranking deterministyczny, wyjaśnialny i porównany ze starą wersją na tych samych danych.

## Etap 4: Alerty Discord i duplikaty

- [ ] Wysyłać maksymalnie 10 najlepszych okazji; wysyłać mniej, gdy tylko tyle przejdzie filtry jakości.
- [ ] Dla każdej okazji pokazywać zysk po podatku, marżę, cenę zakupu, średnią 24h i 7d, wolumen oraz ostrzeżenie o ryzyku, gdy ma zastosowanie.
- [ ] Ponawiać alert, gdy cena zakupu spadnie lub wynik jakości poprawi się o ustalony próg.
- [x] PR #15 poprawił zachowanie stanu przy pustym skanie, okazjach poza top 5 i błędzie webhooka.
- [ ] Porównać faktyczny zakres top 5 z regułą maksimum 10 i ustalić, czy wymaga zmiany.
- [ ] Ustalić próg istotnej zmiany dla powtórnego alertu; nie utożsamiać go z progiem marży 8%.
- [ ] Zapisywać stan dopiero po potwierdzonej wysyłce i obsługiwać błędy webhooka.

**Kryterium zakończenia:** Discord pokazuje do 10 użytecznych, niskiego ryzyka sygnałów bez zbędnych powtórek.

## Etap 5: Test historyczny i decyzja o wdrożeniu

- [ ] Zbudować replay na zapisanych danych z zamrożonym zestawem wejściowym; bez API, bazy produkcyjnej i webhooków. To nadal otwarte, bo nie ma zatwierdzonego fixture historycznego.
- [ ] Uruchomić starą i nową logikę na tych samych danych i porównać wyniki. Test syntetyczny rankingu jest dodany, ale nie zastępuje backtestu.
- [ ] Raportować liczbę okazji, rozkład szacowanego zysku, marże, odrzucone sygnały i powody odrzucenia.
- [ ] Udokumentować ograniczenia testu: replay cen nie dowodzi, że konkretna oferta została faktycznie kupiona lub sprzedana.
- [ ] Przygotować kopię zapasową, instrukcję rollbacku i dokładny plan wdrożenia.
- [ ] Uzyskać osobną, jawną zgodę właściciela przed jakąkolwiek zmianą na VPS.

**Kryterium zakończenia:** wyniki historyczne są porównywalne i udokumentowane; produkcja pozostaje bez zmian do uzyskania zgody.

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

1. Dokończenie audytu izolacji testów i ścieżek.
2. Przygotowanie fixture i bezpiecznego replayu historycznego.
3. Porównanie rankingu na identycznych danych i uzgodnienie nierozstrzygniętych progów.
4. Ulepszenia alertów/duplikatów po decyzjach właściciela.
5. Backup, rollback i osobna zgoda przed ewentualnym wdrożeniem.


## Uzupełnienie decyzji o stanie i alertach

- Pusty skan zachowuje ostatni zapisany stan; nie jest traktowany jako dowód, że wcześniejsze okazje zniknęły na tyle trwale, by resetować pamięć antyduplikacyjną.
- Zmiany cen są konsumowane dla top 5, które mogą być pokazane w alercie. Dla pozycji poza top 5 przechowujemy poprzednią cenę, by awans do top 5 ujawnił zmianę zamiast ją ukryć. Sam alert nadal nie zawiera okazji spoza top 5.
- Nieudany webhook nie aktualizuje stanu, aby kolejny przebieg mógł ponowić próbę.
- Te decyzje zostały scalone w PR #15. Nie oznacza to zgody na zmianę VPS ani deploy.
