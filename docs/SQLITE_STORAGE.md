# SQLite storage policy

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
