# SQLite storage policy

## Produkcyjna mapa baz HELM i skanerów

Jednostka `deploy/helm-dashboard.service` używa `ProtectSystem=strict` i
`ReadOnlyPaths` dla katalogu aplikacji. `StateDirectory=idleclans` zapewnia
usłudze dedykowany, zapisywalny katalog stanu. Nie należy rozszerzać zapisu
HELM na cały katalog kodu tylko po to, aby SQLite mogła obsłużyć pliki WAL.

| Baza | Lokalizacja | Kontrakt dostępu |
|---|---|---|
| Historia rynku | Lokalnie: `<project_dir>/market_history.db`; produkcyjnie: wspólna ścieżka w `StateDirectory`, ustawiona przez `MARKET_HISTORY_DB_PATH`. | Market Scanner i Trend Analyzer zapisują; HELM odczytuje przez `mode=ro`. |
| Stan HELM | `HELM_DB_PATH`, domyślnie w `StateDirectory`. | Zapis dashboardu: snapshoty skanów, konta, zapas Ładowni i sprzedaże Ładowni. |
| Wspólny cache | `IDLECLANS_CACHE_DB`, domyślnie w `StateDirectory`. | Cache ksiąg, metadanych i ustawień rynku współdzielony przez skrypty i HELM. |
| Ledger Flipper/Craftingu | `HELM_JOURNAL_DB_PATH` / `~/.idleclans-market-flipper/market_flipper.db`. | Osobny zapis ręcznych cykli i transakcji; nie jest księgą Ładowni. |
| Stan powiadomień | `~/.idleclans-market-flipper/notifications.db`. | Deduplikacja i cooldown powiadomień Market Flippera. |

### Wspólna ścieżka historii rynku

`MARKET_HISTORY_DB_PATH` jest wspólnym ustawieniem odczytywanym przez
`market_scanner.py`, `analyze_market_trends.py` i HELM. Wszystkie trzy procesy
muszą wskazywać dokładnie ten sam plik. W produkcji ustaw tę zmienną na
bezwzględną ścieżkę wewnątrz zapisywalnego `StateDirectory=idleclans`.
Domyślna ścieżka zakotwiczona w katalogu projektu pozostaje zachowana dla
lokalnego developmentu i testów.

To rozwiązuje konflikt uprawnień bez luzowania `ReadOnlyPaths` dla katalogu
aplikacji. SQLite w trybie WAL może potrzebować plików `-wal` i `-shm` obok
głównej bazy, również podczas zwykłego odczytu. Umieszczenie wspólnej bazy
poza katalogiem tylko do odczytu pozwala writerowi i HELM korzystać z normalnej
koordynacji blokad SQLite.

**Nie używaj `immutable=1` dla aktywnej bazy.** Ten tryb wyłącza zwykłą
koordynację blokad i wykrywanie zmian; nie jest zamiennikiem dla poprawnej
lokalizacji plików WAL/SHM.

Zmiana lokalizacji produkcyjnej wymaga osobnej operacji operatora:
1. Utworzyć spójną kopię bazy do nowej lokalizacji przez SQLite Backup API.
2. Nie kopiować samego pliku `.db`, gdy writer może utrzymywać aktywne WAL.
3. Ustawić tę samą wartość `MARKET_HISTORY_DB_PATH` w środowisku HELM,
   Market Scanner i Trend Analyzer.
4. Przed wdrożeniem uzgodnić z konfiguracją CI ścieżkę bazy: aktualny workflow
   ma jeszcze legacy ścieżkę projektu w audycie read-only i kopii przed deployem.
   Nie uznawać tego snapshotu za backup nowej lokalizacji.
5. Potwierdzić, że użytkownik uruchamiający zaplanowane skany ma odczyt i zapis
   w tym samym katalogu stanu; nie zakładać zgodności konta systemd z cronem.
6. Po osobno autoryzowanym przełączeniu zweryfikować odczyt HELM oraz zapis
   skanera. Zachować dotychczasową bazę jako kopię rollback do czasu odbioru.

Ładownia nie dopisuje sprzedaży ani kosztu alternatywnego do `helm_cycles`.
Odczyt historii rynku przez HELM nie może zmieniać journal mode, zakładać tabel
ani wykonywać zapisów do bazy źródłowej.

Wszystkie aplikacyjne połączenia zapisujące SQLite w skanerze i Market
Flipperze korzystają z `idleclans_market_flipper.sqlite_utils.connect_sqlite`.

- WAL journal mode, `synchronous=NORMAL`, cache 64 MiB i timeout co najmniej 30 s.
- Nowa baza oraz istniejąca baza migrowana jest do `auto_vacuum=INCREMENTAL`.
- Przy pierwszym otwarciu starszej bazy zmiana trybu wymaga jednorazowego
  `VACUUM`. Operacja przebudowuje plik bazy, ale zachowuje tabele i rekordy.
- Po operacjach retencji stosowane są `PRAGMA incremental_vacuum(5000)` oraz
  `PRAGMA wal_checkpoint(TRUNCATE)`, zamiast okresowego pełnego `VACUUM`.

Migracja `auto_vacuum` jest wykonywana automatycznie przy pierwszym połączeniu
z bazą. Przed pierwszym uruchomieniem z nową wersją aplikacji zalecana jest
standardowa kopia zapasowa. Nie należy wykonywać tych operacji na produkcyjnej
bazie w ramach testów regresyjnych.
