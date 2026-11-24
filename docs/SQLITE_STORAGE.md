# SQLite storage policy

## Produkcyjna mapa baz HELM i skanerów

W jednostce `deploy/helm-dashboard.service` katalog projektu jest tylko do
odczytu (`ProtectSystem=strict`, `ReadOnlyPaths=/home/ubuntu/my_project`), a
`StateDirectory=idleclans` wskazuje systemd katalog stanu `/var/lib/idleclans`.
Wartości z `.env` mogą nadpisać ścieżki domyślne, więc przed operacją na VPS
należy je weryfikować bez ujawniania pozostałych zmiennych środowiskowych.

| Baza | Ścieżka produkcyjna | Kontrakt dostępu |
|---|---|---|
| Historia rynku | `/home/ubuntu/my_project/market_history.db` | HELM wyłącznie odczytuje; skaner utrzymuje historię. |
| Stan HELM | `/var/lib/idleclans/helm.sqlite` | Zapis dashboardu: snapshoty skanów, konta, zapas Ładowni i sprzedaże Ładowni. |
| Wspólny cache | `/var/lib/idleclans/cache.sqlite` | Cache ksiąg, metadanych i ustawień rynku współdzielony przez skrypty i HELM. |
| Ledger Flipper/Craftingu | `~/.idleclans-market-flipper/market_flipper.db` | Osobny zapis ręcznych cykli i transakcji; nie jest księgą Ładowni. |
| Stan powiadomień | `~/.idleclans-market-flipper/notifications.db` | Deduplikacja i cooldown powiadomień Market Flippera. |

Ładownia nie dopisuje sprzedaży ani kosztu alternatywnego do `helm_cycles`.
Odczyt `market_history.db` nie może zmieniać journal mode, zakładać tabel ani
zapisów/plików obok bazy.

Wszystkie aplikacyjne połączenia SQLite w skanerze i Market Flipperze korzystają
z `idleclans_market_flipper.sqlite_utils.connect_sqlite`.

- WAL journal mode, `synchronous=NORMAL`, cache 64 MiB i timeout co najmniej 30 s.
- Nowa baza oraz istniejąca baza migrowana jest do `auto_vacuum=INCREMENTAL`.
- Przy pierwszym otwarciu starszej bazy zmiana trybu wymaga jednorazowego `VACUUM`.
  Operacja przebudowuje plik bazy, ale zachowuje tabele i rekordy; loguje rozpoczęcie
  i zakończenie migracji.
- Po operacjach retencji stosowane są `PRAGMA incremental_vacuum(5000)` oraz
  `PRAGMA wal_checkpoint(TRUNCATE)`, zamiast okresowego pełnego `VACUUM`.

Migracja jest wykonywana automatycznie przy pierwszym połączeniu z bazą. Przed
pierwszym uruchomieniem z nową wersją aplikacji zalecana jest standardowa kopia
zapasowa pliku bazy. Nie należy kopiować aktywnej bazy WAL samym plikiem `.db`;
należy użyć SQLite backup API albo zatrzymać procesy i uwzględnić pliki `-wal`
oraz `-shm`.
