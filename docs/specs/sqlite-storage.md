> **Status:** AKTUALNY  
> **Zakres:** Polityka i kontrakty dostępu do baz SQLite, WAL, migracji i kopii zapasowych.  
> **Ostatnia merytoryczna zmiana:** 2026-12-05  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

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


## HELM ledger schema migration and cost provenance

The HELM cycle ledger maintains its own version in `helm_schema_versions`
(`schema_name = 'helm_ledger'`). This version is intentionally separate from
SQLite `PRAGMA user_version`, which is used by the offer journal schema.

Version 2 adds `helm_cycles.cost_source` as a non-null `TEXT` column with
default `UNKNOWN` and a CHECK constraint. Version 3 adds the append-only
Flipper BUY event ledger `helm_flipper_buy_fills`. Version 4 adds
`helm_flipper_buy_fills.evidence` and rebuilds the Crafting
`helm_buy_tranches` table with separate event/record timestamps and
reconciliation provenance. Version 5 adds the append-only, cycle-level
`helm_cost_adjustments` ledger. Version 6 adds the append-only `helm_sell_fills`
ledger with a unique per-cycle idempotency key and immutable event triggers. Each
SELL fill records the sold quantity, total net proceeds and event timestamp. Each adjustment records the old/new effective
cost and COGS, signed cost delta, reason, source, operation identity and the
serialized `expected_state` compare-and-swap snapshot. Unique
`(cycle_id, operation_type, operation_id)` identity prevents duplicate
operations; UPDATE and DELETE triggers make adjustment events immutable.
Migration and integrity checks verify the foreign key, uniqueness constraint,
required columns and immutable triggers. During adjustment replay, HELM parses
each expected_state snapshot and validates its closed status, BUY quantity,
sold/output quantities, cost source, phase, prior effective cost and prior COGS.
The stored old/new COGS must match the source BUY allocation plus the cumulative
adjustment deltas at the snapshot's sold/output ratio. The current cycle
projection is then checked against the same source-plus-adjustments model;
inconsistent snapshots or projections fail closed. Version 5 does not change
SQLite `PRAGMA user_version`. Allowed `cost_source` values are:

- `FLIPPER_BUY_FILLS`
- `CRAFTING_BUY_TRANCHES`
- `MANUAL_BUY`
- `MIXED`
- `UNKNOWN`

The migrations run under a short `BEGIN IMMEDIATE` transaction and update the
HELM schema version atomically with the schema change. Version 4 does not change
SQLite `PRAGMA user_version`. It preserves existing Crafting tranche IDs,
component IDs, quantities and Decimal costs. Because the old `bought_at`
column was populated at application write time and does not prove the actual
historical purchase time, migration copies its value to `recorded_at` and
sets the new `bought_at` to SQL `NULL`; no event time is fabricated.

### Kontrola wersji, rollback i współbieżna inicjalizacja

Przed migracją inicjalizacja wykonuje kontrolny odczyt istniejącego schematu.
Jeżeli wersja HELM jest już równa wspieranej wersji, a kolumna `cost_source`
istnieje, kończy się bez uzyskiwania blokady writer przez `BEGIN IMMEDIATE`.
Pełna migracja nadal rozpoczyna się od `BEGIN IMMEDIATE`; równoległe próby
inicjalizacji są serializowane przez blokadę SQLite.

Wartość `helm_schema_versions.version` musi być przechowywana jako rzeczywista
liczba całkowita SQLite. Wartości typu TEXT, REAL lub NULL są traktowane jako
uszkodzone metadane i powodują kontrolowany `RuntimeError`; nie wolno
normalizować ich przez konwersję `int()`, która mogłaby obciąć część ułamkową.

Regresje migracji sprawdzają wymuszony błąd podczas backfillu i potwierdzają,
że rollback cofa również DDL oraz zapis wersji. Osobny test inicjalizuje tę
samą bazę legacy z dwóch wątków i weryfikuje końcową wersję schematu oraz
integralność bazy.

Legacy rows remain `UNKNOWN`, except Crafting cycles for which at least one
`helm_buy_tranches` record exists, every tranche cost is a finite non-negative
Decimal, `actual_cost_gp` is present and non-negative, and the exact Decimal
sum of tranche costs equals the stored aggregate. Legacy Flipper rows are not
backfilled from `filled_quantity` or `actual_cost_gp` alone.

For new Crafting cycles, `cost_source` remains `UNKNOWN` until the first
component BUY tranche is recorded. That write updates the tranche, aggregate
quantity/cost and provenance in the same transaction. Crafting continues to
use `helm_buy_tranches`; its rows are not copied into the Flipper ledger.

Version 3 creates `helm_flipper_buy_fills` with a unique fill ID, a restrictive
foreign key to `helm_cycles`, positive integer quantity, Decimal text cost,
event time, UTC recording time, event source, optional reason and
cycle/source-scoped idempotency key. Supported event sources are
`OBSERVED_FILL`, `MANUAL_ENTRY` and `LEGACY_RECONCILIATION`. Manual events
require a non-empty reason; reconciliation events require both a non-empty
reason and evidence. A Flipper-only insert trigger and immutable UPDATE/DELETE
triggers protect the event history.

The existing Flipper `POST /api/cycles/{cycle_id}/partial-fill` path writes
one `OBSERVED_FILL` event and updates `filled_quantity`, `actual_cost_gp`
and `cost_source` in the same `BEGIN IMMEDIATE` transaction. The update
retains a compare-and-swap predicate over the cycle state. A failed insert,
aggregate update or CAS rolls back the entire operation. Exact Decimal
summation from event rows is checked against the compatibility aggregates
before another fill is accepted. A duplicate idempotency key with the same
payload is a no-op; reusing it with different data is a conflict.

A brand-new Flipper cycle can record a zero-cost event; the ledger then proves
that zero is a known value. A legacy Flipper cycle with pre-existing
aggregates but no event rows remains `UNKNOWN` and is not backfilled from
those aggregates. Further partial fills are rejected until the later explicit
reconciliation stage establishes event-level evidence. A plain aggregate zero
does not establish provenance.

A stored zero is not treated as missing data. A zero-cost Crafting cycle is
classified as `CRAFTING_BUY_TRANCHES` only when actual tranche records exist
and their sum is exactly zero. `NULL`, numeric zero and `UNKNOWN` remain
distinct states.

Migration tests must use temporary databases, cover an empty schema and a
representative legacy schema, verify repeat execution, and confirm that the
offer journal's `PRAGMA user_version` remains unchanged.

## HELM D3 Stage 3 — manual BUY and legacy reconciliation

A Flipper `MANUAL_BUY` is stored as one immutable
`helm_flipper_buy_fills` row with `event_source=MANUAL_ENTRY`, explicit
ISO-8601 event time, UTC `recorded_at`, mandatory reason and a required
cycle/source-scoped idempotency key. Its aggregate quantity, Decimal cost and
`cost_source` are updated under the same `BEGIN IMMEDIATE` transaction with
a compare-and-swap predicate. Zero is a valid known cost; NULL and UNKNOWN
remain distinct.

The reconciliation API is an explicit operator action. Flipper history is
appended as `LEGACY_RECONCILIATION` events. Crafting history is appended as
ingredient-scoped `helm_buy_tranches` rows with
`provenance=LEGACY_RECONCILIATION`. Both shapes retain reason, evidence,
idempotency and UTC registration time separately from the optional event time.
When the event time is unknown it remains SQL `NULL`.

Partial reconciliation never promotes `cost_source` and never authorizes
cycle closure. A final request with `complete=true` promotes provenance only
after reconstructed quantity and Decimal cost match the historical cycle
aggregates; Crafting component quantities must also support the recorded
output quantity. Reconciliation may be applied to active or previously closed
cycles. For a closed cycle, the existing `actual_cost_gp` must already be
present and equal to the reconstructed ledger total; the operation changes
only provenance and does not rewrite the closed cycle's PnL metrics. A closed
cycle with a NULL actual cost cannot be finalized by this operation. Historical
event time may predate cycle start but cannot postdate UTC `recorded_at`.
All writes and the final provenance update are one transaction. Exact retries
are no-ops; changed payloads using the same key are conflicts.

Cycle close derives actual cost only from a confirmed Flipper event ledger or
a complete Crafting tranche ledger. A request-provided cost is an assertion
only. UNKNOWN/incomplete provenance or an assertion mismatch aborts the close
with HTTP 422 and rolls back the transaction.
