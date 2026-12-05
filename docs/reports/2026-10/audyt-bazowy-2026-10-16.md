> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-16  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Audyt punktu bazowego — 2026-10-16

## Zakres i ograniczenia

Audyt wykonano na podstawie odczytu crona, listy plików, sum SHA-256 skryptów, metadanych SQLite, schematów i liczby rekordów, porównania kluczy tabel oraz fragmentów logów przekazanych z VPS. Polecenia audytowe nie modyfikowały kodu, crona, baz ani plików stanu.

Wyniki opisują stan zaobserwowany 2026-10-16. Nie są ciągłym monitoringiem i nie dowodzą, że każdy przebieg cron zakończył się sukcesem.

## 1. Cron i aktywne skrypty rynkowe

Cron użytkownika `konto-serwerowe` zawiera:

| Zadanie | Polecenie | Harmonogram | Log |
|---|---|---|---|
| Trend Analyzer | `[ścieżka serwera pominięta] [ścieżka serwera pominięta]` | 08:00, 11:00, 14:00, 17:00, 20:00, 23:00 | `[ścieżka serwera pominięta]` |
| Market Scanner | `[ścieżka serwera pominięta] [ścieżka serwera pominięta]` | 09:30, 12:30, 15:30, 18:30, 21:30 | `[ścieżka serwera pominięta]` |

W odczytanym cronie nie znaleziono zadań dla `idleclans_trend_analyzer.py`, `milestone_whale_watcher.py` ani `my_character_stats.py`. Nie znaleziono też pasujących timerów systemd ani procesów o sprawdzonych nazwach w chwili wykonania poleceń. Nie wyklucza to uruchomień ręcznych lub innych mechanizmów.

Na VPS `market_trend_analyzer.py` i `analyze_market_trends.py` miały tę samą sumę SHA-256:

`[historyczny skrót SHA-256 pominięty]`

To potwierdza identyczność tych plików w chwili audytu.

## 2. Bazy SQLite

Obie bazy zwróciły `ok` w `PRAGMA integrity_check`.

### Baza projektu

Ścieżka: `[ścieżka serwera pominięta]`

| Tabela | Rekordy | Zakres timestamp z odczytu |
|---|---:|---|
| `price_history` | 3 778 | `2026-10-14T11:37:58.915719` – `2026-10-16T18:11:25.691638+00:00` |
| `market_snapshots` | 3 281 | Unix epoch: `1791999733` – `1792174022` |
| `processed_milestones` | 102 | Unix epoch: `1792001608` – `1792002102` |
| `character_snapshots` | 8 | Unix epoch: `1792003909` – `1792007610` |

### Baza w katalogu domowym

Ścieżka: `[ścieżka serwera pominięta]`

| Tabela | Rekordy | Zakres timestamp z odczytu |
|---|---:|---|
| `price_history` | 7 553 | `2026-10-14T15:30:04.188926` – `2026-10-16T16:30:02.911943+00:00` |
| `processed_milestones` | 288 | Unix epoch: `1792008903` – `1792174502` |

Baza domowa nie zawiera tabel `market_snapshots` ani `character_snapshots`. W obu tabelach `price_history` nie wykryto grup duplikatów po `item_id + timestamp`.

Porównanie kluczy zwróciło:

- wspólne klucze `price_history(item_id, timestamp)`: **0**;
- tylko baza projektu: **3 778** kluczy;
- tylko baza domowa: **7 553** kluczy;
- wspólne `processed_milestones.milestone_id`: **0**;
- tylko baza projektu: **102** identyfikatory milestone;
- tylko baza domowa: **288** identyfikatorów milestone.

Wyniki oznaczają, że sprawdzone zbiory kluczy są rozłączne. Nie rozstrzygają, dlaczego tak jest, czy rekordy są kompletne ani czy bazy opisują różne okresy/źródła. **Nie scalać ani nie usuwać baz na podstawie samej liczby rekordów.**

## 3. Ścieżki baz i stanu

Aktualne pliki w katalogu projektu definiują ścieżki względem lokalizacji skryptu:

- `market_scanner.py`: `PROJECT_DIR / "market_history.db"` i `PROJECT_DIR / "scanner_state.json"`;
- `analyze_market_trends.py` oraz `market_trend_analyzer.py`: `PROJECT_DIR / "market_history.db"`.

Znaleziono dwa pliki stanu:

- `[ścieżka serwera pominięta]` — 146 bajtów podczas audytu;
- `[ścieżka serwera pominięta]` — 245 bajtów podczas audytu.

Ich zawartość jest różna. Aktywny skaner wskazuje plik stanu w katalogu projektu. Pochodzenie i dalsze zastosowanie pliku w katalogu domowym pozostaje niepotwierdzone.

Na VPS znaleziono również starsze skrypty `idleclans_trend_analyzer.py`, `milestone_whale_watcher.py` i `my_character_stats.py`, które deklarują względną ścieżkę `DB_FILE = "market_history.db"`. Względna ścieżka jest rozwiązywana względem katalogu roboczego procesu, więc jej cel zależy od sposobu uruchomienia.

## 4. Logi i wdrożenie

W ostatnich fragmentach `market_analyzer.log` widoczne były raporty zakończone komunikatem o sukcesie oraz sygnały PUSH Uptime Kuma. W `market_scanner.log` widoczne były zapisy migawek, potwierdzenia Discorda i sygnały PUSH. W ostatnich fragmentach logów nie znaleziono dopasowań do sprawdzonych wzorców błędów. To nie potwierdza sukcesu każdego historycznego uruchomienia.

Log wdrożenia GitHub Actions z 2026-10-16 wskazywał, że workflow kopiuje `market_scanner.py` i `analyze_market_trends.py`, a plik analizatora instaluje także pod nazwą `market_trend_analyzer.py`. Workflow deklarował, że nie zmienia bazy, pliku stanu ani crona. W katalogu projektu znaleziono kopie bazy w katalogu `.deploy-backups`.

## 5. Wnioski i działania blokowane

### Potwierdzone

- Harmonogram dwóch głównych zadań rynkowych.
- Identyczność dwóch plików analizatora według SHA-256 w chwili audytu.
- Poprawność strukturalna obu baz SQLite.
- Różne schematy i rozłączne klucze w badanych tabelach.
- Różna zawartość dwóch plików stanu.
- Główne skrypty rynkowe wskazują ścieżki baz i stanu względem katalogu projektu.

### Nadal nieustalone

- Pochodzenie i historyczne przeznaczenie bazy w katalogu domowym.
- Pochodzenie drugiego pliku stanu.
- Czy starsze skrypty są uruchamiane ręcznie lub przez mechanizmy spoza sprawdzonego crona i timerów.
- Czy testy oraz replay historyczny są całkowicie odizolowane od prawdziwego API i webhooków.
- Pełna kompletność i jakość danych historycznych.

### Bezpieczna kolejność dalszych prac

1. Zachować obie bazy, oba pliki stanu i istniejące kopie bez zmian.
2. Ustalić pochodzenie bazy domowej i pliku stanu, analizując historię wdrożeń, kopie i ewentualne pozostałe wywołania.
3. Dopiero potem zaprojektować migrację na kopiach tymczasowych, z porównaniem schematów, kluczy, stref czasowych i duplikatów.
4. Dodać testy niezależności od katalogu roboczego oraz testy migracji.
5. Wszelkie zmiany produkcyjne wykonywać dopiero po osobnej zgodzie, kopii zapasowej i planie rollbacku.

**W czasie tego audytu nie zmieniono kodu na VPS, crona, baz danych ani plików stanu.**

## 6. Sprzątanie po audycie — potwierdzenie właściciela (2026-10-16)

Ta sekcja aktualizuje stan operacyjny po historycznym audycie opisanym powyżej. Nie zmienia wyników pomiarów wykonanych przed sprzątaniem.

Właściciel wykonał na VPS następujące działania i przekazał wyniki weryfikacji:

- usunięto `[ścieżka serwera pominięta]`;
- usunięto `[ścieżka serwera pominięta]`, `milestone_whale_watcher.py` i `my_character_stats.py`;
- wpis crona uruchamiający `idleclans_trend_analyzer.py` został zakomentowany; pozostałe widoczne zadania cron pozostały aktywne;
- sprawdzenie obecności plików potwierdziło, że wskazane cztery ścieżki nie istnieją;
- logi skanera i analizatora zawierały ostatnie komunikaty o zapisach/analizie zakończonych sukcesem oraz sygnały Uptime Kuma.

### Stan głównej bazy po sprzątaniu

Ścieżka: `[ścieżka serwera pominięta]`

Kontrola przez moduł `sqlite3` biblioteki standardowej Pythona, w trybie tylko do odczytu, zwróciła `PRAGMA integrity_check = ok`.

| Tabela | Liczba rekordów po sprzątaniu |
|---|---:|
| `price_history` | 4 410 |
| `market_snapshots` | 3 281 |
| `character_snapshots` | 8 |
| `processed_milestones` | 102 |

### Skutek dla historii danych

Baza domowa zawierała w pomiarze przed usunięciem 7 553 rekordy `price_history` i 288 rekordów `processed_milestones`. Właściciel zdecydował o usunięciu pliku bez scalania tych rekordów z bazą projektu. Nie należy przedstawiać tych danych jako zmigrowanych ani dostępnych w aktywnej bazie. Ten dokument zachowuje ich historyczne pomiary wyłącznie jako zapis audytu.

Podczas końcowej kontroli nie znaleziono w cronie aktywnego polecenia dla usuniętego analizatora; linia pozostaje jako komentarz. Nie ma potwierdzenia, że stan pliku `[ścieżka serwera pominięta]` został po sprzątaniu ponownie sprawdzony.

### Zakres potwierdzenia

Potwierdzenie opiera się na wynikach poleceń przekazanych przez właściciela. Nie stanowi niezależnego połączenia ani ciągłego monitoringu VPS. Nie wykonano tutaj zmian w produkcji ani wdrożenia z GitHuba.
