# Audyt powdrożeniowy VPS — 2026-10-27

**Rodzaj:** audyt zdalny tylko do odczytu. Nie wdrażano kodu, nie modyfikowano bazy, stanu ani crona.
**Workflow:** [GitHub Actions #40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053)
**Commit sprawdzony na `main`:** `711e364ce03c5e9c5a2a94cc073b75b0189156ef`.

## Wynik ogólny

Kod produkcyjny jest bajtowo zgodny z wersją `main` sprawdzoną w tym przebiegu. Aktywna baza SQLite i wszystkie sprawdzone kopie zapasowe przechodzą `PRAGMA integrity_check = ok`. Harmonogram crona zachowuje oba niezależne zadania. Nie stwierdzono zewnętrznego pliku stanu w katalogu domowym.

Do dalszej weryfikacji pozostają logi, ponieważ prosty filtr znalazł liczne pasujące wiersze, ale nie rozpoznał formatu timestampów. Zidentyfikowano też archiwum historii jako kandydata do sprawdzenia, a nie jako zatwierdzony dataset.

## GitHub Actions

| Zadanie | Wynik | Uwagi |
|---|---|---|
| Tests and syntax | Sukces | 108 testów zaliczonych; `py_compile` zakończone sukcesem. |
| Read-only post-deploy and historical-data audit | Sukces | Porównanie kodu, metadane stanu, cron, integralność baz, skróty zdrowia logów i spis kandydatów archiwalnych. |
| Deploy tested main to VPS | Pominięto | Ten przebieg był audytem, a nie wdrożeniem. |
| Safe SSH connectivity test | Pominięto | Osobny job; audyt read-only sam połączył się z VPS. |
| Read-only scanner state audit | Pominięto | Metadane stanu zostały mimo to sprawdzone w głównym jobie audytu. |

W logu pojawiło się również ostrzeżenie, że `webfactory/ssh-agent@v0.9.0` wskazuje Node.js 20, a runner wymusza Node.js 24. Nie przerwało to audytu, ale akcję należy zaktualizować przed kolejnym wdrożeniem.

## Zgodność plików na VPS z repozytorium

| Plik na VPS | SHA-256 | Porównanie | Składnia |
|---|---|---|---|
| `market_scanner.py` | `53707124c5ab26a06c31837e7b48946266a6aacaa9120004e8802cc957fc448f` | MATCH | OK |
| `analyze_market_trends.py` | `d76986836c988335cf6bdc531e2ed7d86a68529ece37ecbc282b2400411dae69` | MATCH | OK |
| `market_trend_analyzer.py` | `d76986836c988335cf6bdc531e2ed7d86a68529ece37ecbc282b2400411dae69` | MATCH | OK |

Audyt struktury źródła oznaczył wszystkie trzy porównania jako `IDENTICAL`. Oba pliki analizatora mają ten sam hash; kopia wskazywana przez cron jest zgodna z `analyze_market_trends.py` w repozytorium.

## Cron i procesy

- Trend Analyzer: `0 8,11,14,17,20,23 * * *`, uruchamia `market_trend_analyzer.py`.
- Market Scanner: `30 9,12,15,18,21 * * *`, uruchamia `market_scanner.py`.
- W chwili audytu skan procesów nie wykazał działającego procesu skanera ani analizatora. To pojedyncza obserwacja, nie dowód ciągłej dostępności.
- Nie zmieniano crona.

## Pliki stanu

- Aktywny `/home/ubuntu/my_project/scanner_state.json`: istnieje, 309 bajtów, tryb `0664`, SHA-256 `5e8bdbfef3b7157857911cfff7013ecfc4332ba5decb1f035437094e9d58aaf1`.
- `/home/ubuntu/scanner_state.json`: nie istnieje.
- Audyt nie odczytywał i nie ujawniał treści pliku stanu.
- Tryb `0664` oznacza zapis dla grupy; należy potwierdzić, czy to zamierzone. Nie zmieniano uprawnień.

## Aktywna baza i kopie zapasowe

Aktywna baza `/home/ubuntu/my_project/market_history.db` ma 3 612 672 bajty i przechodzi `integrity_check = ok`. Audyt odczytał schemat i liczbę rekordów, bez modyfikacji danych.

| Tabela | Rekordy | Znaczenie dla dalszych prac |
|---|---:|---|
| `price_history` | 39 630 | Zakres timestampów: `2026-10-14T11:37:58.915719` – `2026-10-27T17:30:03.409535+00:00`; kolumny nie obejmują historycznej średniej 7d ani podatku. |
| `market_snapshots` | 36 745 | Zawiera zagregowane snapshoty rynku, m.in. średnią 24h i marżę netto; nie zastępuje pełnego zestawu wejść rankingu. |
| `market_depth_snapshots` | 50 | Zawiera `avg_7d_price` i `tax_pct`, ale obejmuje tylko zapisane snapshoty kandydatów, a nie pełny szereg wszystkich przedmiotów. |
| `character_snapshots` | 8 | Dane modułu analizatora. |
| `processed_milestones` | 102 | Stan przetworzonych kamieni milowych. |

Wszystkie sprawdzone kopie baz w katalogu backupów również zwróciły `integrity_check = ok`. Nowsza kopia z 26 października zawiera tabelę `market_depth_snapshots`; starsze kopie utworzone przed dodaniem tej funkcji jej nie mają.

### Co to oznacza dla replayu

Produkcja ma obecnie około 13 dni wpisów w `price_history`, ale ta tabela nie zachowuje historycznego podatku ani średniej 7-dniowej. Tabela głębokości ma tylko 50 rekordów z tymi polami. To może pozwolić na ograniczoną analizę zapisanych kandydatów, ale nie wystarcza do uczciwego porównania starego i nowego rankingu dla całego rynku. Nie należy uzupełniać brakujących wartości przez zgadywanie ani kopiować produkcyjnej bazy do repozytorium.

## Logi

| Log | Rozmiar | Wiersze przeskanowane | Wiersze pasujące do wzorca błędu |
|---|---:|---:|---:|
| `market_scanner.log` | 17 010 B | 302 | 39 |
| `market_analyzer.log` | 36 460 B | 392 | 46 |

Liczby 39 i 46 oznaczają wiersze pasujące do prostego wyrażenia regularnego obejmującego m.in. `error`, `exception`, `traceback`, `failed`, `błąd` i `przerwan`. **Nie są potwierdzoną liczbą awarii.** Parser audytu nie rozpoznał formatu timestampów (`last_timestamp_prefix=not-detected`), a raport nie wypisał przykładów tych wierszy, więc nie można na tej podstawie ocenić aktualnej kondycji skryptów.

Następny krok diagnostyczny to odczytowy przegląd zredagowanych przykładów pasujących wierszy oraz poprawa parsera dat, tak aby odróżnić błędy rzeczywiste od kontrolowanych błędów w testach lub komunikatów ostrzegawczych.

## Archiwum potencjalnych danych historycznych

Spis nazw i metadanych wykazał archiwum `idleclans-history-export-an34_tmu.zip` o rozmiarze 944 602 bajtów. Audyt nie otwierał archiwum ani nie potwierdzał jego pochodzenia, kompletności czy uprawnień do wykorzystania. To wyłącznie kandydat do kolejnego sprawdzenia, nie zatwierdzony materiał do replayu. Przed użyciem należy potwierdzić źródło, zawartość i schemat, policzyć SHA-256 oraz przygotować osobny zamrożony dataset poza repozytorium.

## Wnioski i następne kroki

1. Przygotować bezpieczny raport z przykładami pasujących linii logów i poprawić detekcję timestampów; nie zmieniać logów ani skryptów produkcyjnych.
2. Zweryfikować pochodzenie i zawartość archiwum eksportu historii. Nie publikować jego danych w repozytorium bez osobnej oceny.
3. Ocenić, czy dane z archiwum wraz z dostępnymi snapshotami pozwolą na wiarygodny replay; jawnie opisać braki podatku, średniej 7d, pokrycia i ograniczenia obserwacji.
4. Dopiero potem zdefiniować kandydujący ranking i porównać go z obecną logiką na identycznym, zamrożonym zbiorze.
5. Przed kolejnym deployem zaktualizować akcję `webfactory/ssh-agent` do wersji zgodnej z Node.js 24.

Audyt zakończył się bez zmian w produkcji. Wynik potwierdza zgodność aktualnych skryptów i integralność sprawdzonych baz, ale nie stanowi pełnego monitoringu długoterminowej dostępności ani backtestu rentowności.