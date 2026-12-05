> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-30  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# HELM telemetry — Etap 0 i plan naprawczy

**Status:** kod diagnostyczny z PR #118 jest scalony, ale sam nie usuwa ograniczenia filesystemu w produkcyjnym sandboxie. Read-only testy z 26.11.2026 zawęziły przyczynę do dostępu SQLite WAL/sidecarów zależnego od lokalizacji. Proponowana poprawka kodu ujednolica `MARKET_HISTORY_DB_PATH` dla writerów i HELM; migracja danych oraz zmiana `.env` wymagają osobnej autoryzacji operatora. Deploy nadal niepotwierdzony.

## 1. `market_history.db` raportuje `UNAVAILABLE`

### Co wynika z aktualnego kodu

1. `tools/helm_dashboard_storage.py` wyznacza domyślną ścieżkę jako `Path(__file__).resolve().parents[1] / "market_history.db"`. Dla układu `/home/ubuntu/my_project/tools/helm_dashboard_storage.py` prowadzi ona do `/home/ubuntu/my_project/market_history.db`. To nie jest ścieżka względna od `WorkingDirectory` ani ścieżka pod `StateDirectory`. `MARKET_HISTORY_DB_PATH` może tę wartość nadpisać.
2. Wersjonowana jednostka HELM ma `WorkingDirectory=/home/ubuntu/my_project`, `StateDirectory=idleclans`, `ProtectSystem=strict` i `ReadOnlyPaths=/home/ubuntu/my_project`. Ta konfiguracja jest spójna z domyślną ścieżką historii: HELM ma ją czytać, nie zapisywać.
3. `market_history_status()` używa już helpera `_read_only()`, który otwiera SQLite przez URI `mode=ro`, `uri=True`, i nie ustawia `journal_mode`. Sam brak `mode=ro` nie wyjaśnia aktualnego błędu statusu.
4. `tools/helm_inventory.py::percentiles()` otwiera tę samą bazę osobnym, również jawnie read-only połączeniem. Przy `sqlite3.Error` zwraca pustą próbkę; w UI problem może więc wyglądać jak `LOW_DATA` zamiast niedostępnej historii.
5. Odczyt historii odbywa się z `GET /api/status` i `GET /api/dashboard` przez `market_history_status()`, a z `GET /api/inventory` i workera odświeżającego dane Ładowni przez `percentiles()`. To wszystkie obecne punkty dostępu z tych modułów.
6. `market_history_status()` przechwytuje `sqlite3.Error` i zwraca tylko `{"status": "unavailable"}`. Brakuje diagnostyki, która odróżni złą ścieżkę, `PermissionError`, błąd URI, brak tabeli, `SQLITE_BUSY` i błąd sidecarów WAL.

### Wyniki diagnostyki i zawężenie przyczyny — 26.11.2026

Testy wykonane w transient systemd sandbox (opisane w komentarzach issue #113) potwierdziły:

- Usługa działa jako użytkownik `ubuntu`; katalog projektu jest tylko do odczytu przez `ReadOnlyPaths`, a `StateDirectory=idleclans` jest osobnym zapisywalnym obszarem.
- Efektywna ścieżka HELM wskazywała tę samą bazę co skaner. W chwili kontroli pliki `-wal` i `-shm` nie istniały.
- `mode=ro` pozwalał utworzyć połączenie z oryginalnym plikiem, ale pierwsze SELECT kończyło się `SQLITE_CANTOPEN (14)`.
- Identyczna kopia bazy w zapisywalnym `/tmp` działała z normalnym `mode=ro`; SELECT zwrócił 94 845 rekordów, a journal mode kopii wyniósł `wal`.
- Odczyt oryginału przez `immutable=1` także działał, ale zwrócił `delete` i nie jest wiarygodnym sposobem odczytu aktywnej bazy WAL.

**Wniosek:** silne, powtarzalne dowody wskazują na zależny od lokalizacji problem dostępu SQLite do koordynacji WAL/SHM w katalogu tylko do odczytu. Nie ma podstaw, by uznać bazę za uszkodzoną. Nie zebrano śladu syscall, więc nie wskazujemy konkretnego syscall jako dowiedzionego.

Bezpieczny kierunek: przenieść wspólną bazę pod zapisywalny `StateDirectory=idleclans` i ustawić tę samą bezwzględną wartość `MARKET_HISTORY_DB_PATH` w HELM, Market Scanner i Trend Analyzer. Katalog kodu pozostaje tylko do odczytu, a SQLite zachowuje normalne blokady i obsługę sidecarów. Nie używać `immutable=1` ani nie rozszerzać `ReadWritePaths` na katalog aplikacji.

### Read-only plan diagnostyczny (zebrane dowody; migracja nadal oczekuje)

1. Bez wypisywania całego środowiska procesu odczytać wyłącznie `WorkingDirectory`, `StateDirectory`, `ReadOnlyPaths` oraz wartość samej zmiennej `MARKET_HISTORY_DB_PATH` (jeśli istnieje); nie ujawniać pozostałych wartości `.env`.
2. Porównać rozstrzygniętą ścieżkę z `/home/ubuntu/my_project/market_history.db`; odczytać `stat`/prawa dostępu pliku i katalogu oraz obecność i prawa `market_history.db-wal` i `market_history.db-shm`. Nie tworzyć, nie usuwać, nie chmodować i nie checkpointować żadnego z tych plików.
3. Zanotować bez sekretów dokładny wyjątek SQLite i `sqlite_errorname`/`sqlite_errorcode` w telemetrii. Uruchomić minimalny test `SELECT` z URI `mode=ro` pod identycznym użytkownikiem i sandboxem usługi; żadnych `PRAGMA` zmieniających stan.
4. Ustalić `PRAGMA journal_mode` tylko przez połączenie read-only i potwierdzić wersję SQLite. Nie używać `immutable=1` bez dowodu, że plik wraz z WAL jest statycznym snapshotem: immutable przy aktywnym writerze może ukryć świeże dane.
5. Zweryfikować `price_history` jednym read-only `SELECT COUNT(*)` oraz jednym filtrowanym odczytem `lowest_sell`; nie kopiować bazy ani nie dotykać live DB w ramach testu.

### Plan implementacji po GO

1. **Wykonano:** wspólny `connect_read_only()` używa `Path.as_uri()`, `uri=True`, timeoutu i `sqlite3.Row`; nie tworzy bazy ani katalogów i nie ustawia PRAGMA zapisu.
2. **Wykonano:** `market_history_status()` i `percentiles()` korzystają ze wspólnego helpera. Połączenia są zamykane jawnie.
3. **Wykonano:** awaria odczytu percentyli zwraca `HISTORY_UNAVAILABLE`; doradca wymusza `HOLD` zamiast zachowywać poprzedni sygnał sprzedaży.
4. **Wykonano:** telemetryka zwraca typ oraz kod/nazwę błędu SQLite bez komunikatu wyjątku i bez ścieżki pliku. UI pokazuje bezpieczny szczegół błędu.
5. **Dodano testy:** kodowanie ścieżek ze znakami specjalnymi, read-only, brak tworzenia brakującej bazy, `SQLITE_NOTADB`, fail-closed i ekspozycja diagnostyki przez API. Pełny wynik CI pozostaje do potwierdzenia.
6. **Dodano w tej poprawce:** wspólny resolver `MARKET_HISTORY_DB_PATH` używany przez skaner, Trend Analyzer i HELM; lokalny default pozostaje bez zmian.
7. **Pozostaje po stronie operatora:** przed migracją dostosować ścieżkę audytu read-only i backupu w workflow CI (obecnie wskazują legacy ścieżkę projektu), utworzyć spójną kopię przez SQLite Backup API do zapisywalnego `StateDirectory`, ustawić tę samą wartość środowiskową dla wszystkich procesów, wykonać osobno autoryzowane przełączenie/deploy i zweryfikować telemetry. Nie modyfikować produkcyjnych sidecarów ani praw dostępu.

## 2. Fałszywe alarmy `INACTIVE` dla usług oneshot

### Stan kodu

PR #144 rozszerzył `systemd_unit_status()` o `Type`, bieżący stan usługi, wynik/kod procesu, czas startu oraz sparowany stan i kolejny termin timera. Wprowadził też renderowanie `RUNNING`, `WAITING`, `SUCCESS`, `FAILED` i stanu niedostępności.

Przegląd kodu po odczycie produkcyjnego zrzutu wykazał dwa błędy implementacyjne:
- `_systemd_properties()` używało `systemctl show --value` i przypisywało wiersze do właściwości przez `zip()`. Taki parser opierał się na kolejności wyjścia i kompletności wszystkich pozycji; puste lub pominięte pole mogło przesunąć kolejne wartości do niewłaściwych kluczy.
- `renderStatus()` sprawdzało historyczne `FAILED` przed bieżącym `RUNNING`. Zachowany wynik poprzedniego uruchomienia mógł więc przykryć aktywny proces `Type=simple`.

Follow-up na gałęzi `fix/helm-systemd-telemetry-parser` odczytuje jawne pary `Nazwa=Wartość`, zachowuje brakujące pola jako `unknown`, dodaje czas zakończenia usługi i ostatnie wyzwolenie timera oraz rozdziela bieżący stan procesu od wyniku ostatniego przebiegu. Dla `oneshot` stan `WAITING` wymaga aktywnego timera w podstanie `waiting` i znanego następnego terminu; nieudany ostatni przebieg pozostaje `FAILED`. Brak danych otrzymuje neutralny `UNKNOWN`.

Repozytorium zawiera wersjonowaną jednostkę `helm-dashboard.service`, ale nie zawiera definicji jednostek `.timer` ani usług Market Scanner, Trend Analyzer, Market Flipper i Crafting Alert. Nazwy i mapowanie timerów pochodzą z konfiguracji hosta i nie są zmieniane przez ten follow-up.

### Docelowy kontrakt odczytu

1. Rozpoznawać jednostki okresowe jawnie skonfigurowaną parą `<service>.service` / `<service>.timer`; odczytywać `ActiveState` i `NextElapseUSecRealtime`/`LastTriggerUSec` timera.
2. Odczytywać usługę przez `Type`, `ActiveState`, `Result`, `ExecMainStatus` oraz czas zakończenia ostatniego wykonania. `inactive (dead)` dla `Type=oneshot` samo w sobie nie oznacza awarii.
3. Pokazywać stan **WAITING / OK**, gdy timer jest aktywny i ma zaplanowane następne wyzwolenie, a ostatni przebieg zakończył się `Result=success` oraz `ExecMainStatus=0`. Jeśli to pierwszy przebieg, aktywny timer z następnym terminem oznacza `WAITING`, bez fałszywego błędu.
4. Pokazywać **RUNNING**, gdy jednostka usługi jest aktywna w czasie wykonywania. Pokazywać **FAILED**, gdy timer jest wymagany, lecz nieaktywny/brakujący, ostatni przebieg zwrócił `Result != success` lub `ExecMainStatus != 0`, bądź termin przebiegu przekroczył uzgodnione okno świeżości.
5. Brak danych/permission error/systemctl error ma osobny stan **UNKNOWN**, nie `OK`. Nie maskować awarii odczytu jako sprawnego timera.
6. Frontend ma rozróżniać te statusy tekstem i kolorem; karta pokaże nazwę service i timer, ostatni wynik oraz następny termin. Jednostki HELM `Type=simple` nadal oceniać bezpośrednio przez `ActiveState`.

Timerowe właściwości `NextElapseUSecRealtime` i `LastTriggerUSec` są opisane w [interfejsie D-Bus systemd](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html); `systemd.timer` opisuje związanie timerów z jednostkami usług i wyzwalanie okresowe ([manual `systemd.timer`](https://freedesktop.org/software/systemd/man/latest/systemd.timer.html)).

### Testy akceptacyjne korekty telemetryki

- Oneshoot nie jest oznaczony jako awaria, gdy jest nieaktywny po udanym runie i ma aktywny timer z następnym terminem.
- Nieudany ostatni run, nieaktywny wymagany timer i przekroczony limit świeżości dają `FAILED`.
- Nieznana jednostka lub niedostępny `systemctl` daje `UNKNOWN`.
- Usługa aktualnie wykonująca się daje `RUNNING`; po poprawnym jednorazowym przebiegu bez timerowego powiązania stosuje się reguła właściwa dla tej usługi.
- Testy DOM weryfikują `WAITING / OK`, `RUNNING`, `FAILED`, `UNKNOWN` i dotychczasowy stan długotrwałego `Type=simple` dashboardu.
- Odczyt stanu jest wyłącznie lokalny i read-only; GET-y dashboardu nie wykonują żądań HTTP do API gry.
