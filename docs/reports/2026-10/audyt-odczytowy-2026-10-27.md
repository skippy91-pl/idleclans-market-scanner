> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-27  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Audyt powdrożeniowy VPS — 2026-10-27

**Rodzaj:** audyt zdalny tylko do odczytu. Nie wdrażano kodu, nie modyfikowano bazy, stanu ani crona.
**Workflow:** [GitHub Actions #40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053)
**Commit sprawdzony na `main`:** `[historyczny SHA pominięty]`.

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
| `market_scanner.py` | `[historyczny skrót SHA-256 pominięty]` | MATCH | OK |
| `analyze_market_trends.py` | `[historyczny skrót SHA-256 pominięty]` | MATCH | OK |
| `market_trend_analyzer.py` | `[historyczny skrót SHA-256 pominięty]` | MATCH | OK |

Audyt struktury źródła oznaczył wszystkie trzy porównania jako `IDENTICAL`. Oba pliki analizatora mają ten sam hash; kopia wskazywana przez cron jest zgodna z `analyze_market_trends.py` w repozytorium.

## Cron i procesy

- Trend Analyzer: `0 8,11,14,17,20,23 * * *`, uruchamia `market_trend_analyzer.py`.
- Market Scanner: `30 9,12,15,18,21 * * *`, uruchamia `market_scanner.py`.
- W chwili audytu skan procesów nie wykazał działającego procesu skanera ani analizatora. To pojedyncza obserwacja, nie dowód ciągłej dostępności.
- Nie zmieniano crona.

## Pliki stanu

- Aktywny `[ścieżka serwera pominięta]`: istnieje, 309 bajtów, tryb `0664`, SHA-256: `[historyczny skrót pliku pominięty]`.
- `[ścieżka serwera pominięta]`: nie istnieje.
- Audyt nie odczytywał i nie ujawniał treści pliku stanu.
- Tryb `0664` oznacza zapis dla grupy; należy potwierdzić, czy to zamierzone. Nie zmieniano uprawnień.

## Aktywna baza i kopie zapasowe

Aktywna baza `[ścieżka serwera pominięta]` ma 3 612 672 bajty i przechodzi `integrity_check = ok`. Audyt odczytał schemat i liczbę rekordów, bez modyfikacji danych.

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

## Uzupełniająca diagnostyka logów i archiwum — 2026-10-27

**Workflow:** [#40560022646](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40560022646). Zaliczył 113 testów i kompilację; job audytu read-only także zakończył się sukcesem. Deploy, osobny SSH smoke test i osobny audyt stanu zostały pominięte. Nie wykonano zmian na VPS.

### Logi

| Log | Rozmiar | Wiersze | Dopasowania błędów sieciowych | Ostatni zapis pliku (UTC) |
|---|---:|---:|---:|---|
| market_scanner.log | 17 010 B | 302 | 39 | 2026-10-27 17:30:04Z |
| market_analyzer.log | 36 460 B | 392 | 46 | 2026-10-27 16:00:07Z |

- W żadnym z badanych wierszy nie znaleziono znacznika czasu w obsługiwanych formatach. To oznacza brak rozpoznawalnych timestampów na poziomie wpisów, a nie możliwość przypisania błędu do konkretnego uruchomienia. Czas modyfikacji pliku to tylko przybliżenie ostatniego zapisu logu.
- Próbki z market_scanner.log pokazują powtarzające się timeouty podczas wysyłania PUSH do Uptime Kuma (URLError: timed out).
- Próbki z market_analyzer.log pokazują przekroczenie liczby prób połączenia z endpointem PUSH Uptime Kuma, związane z ConnectTimeoutError.
- Liczby 39 i 46 są liczbami wierszy sklasyfikowanych przez wzorzec błędów sieciowych, nie liczbą potwierdzonych, odrębnych incydentów. Oba moduły wymagają sprawdzenia łączności i konfiguracji integracji Uptime Kuma. Brak dowodu, że te błędy same w sobie oznaczają niepowodzenie wysyłki alertów Discord.
- Nowa diagnostyka wybiera próbki błędów zamiast zwykłych komunikatów o udanym powiadomieniu i maskuje tokeny PUSH w względnych ścieżkach.

### Archiwum eksportu historii

- Plik: idleclans-history-export-an34_tmu.zip.
- Rozmiar: 944 602 bajty; liczba członków ZIP: 3; suma rozmiarów po rozpakowaniu: 3 805 771 bajtów.
- SHA-256 archiwum: [historyczny skrót SHA-256 pominięty].
- Kontrola CRC ZIP: OK. Manifest wewnątrz eksportu deklaruje źródło o nazwie market_history.db, tryb SQLite tylko do odczytu z PRAGMA query_only=ON, integralność bazy jako OK oraz czas eksportu 2026-10-25T22:41:51.044785+00:00. To potwierdza metadane zapisane w samym eksporcie, ale nie jest niezależnym dowodem jego pochodzenia.

| Członek archiwum | Rekordy / zakres | Pola i braki |
|---|---|---|
| price_history.csv | 33 346 wierszy; 640 różnych ID | Kolumny: id, item_id, timestamp, lowest_sell, avg_24h, volume_24h. Kolumny średniej 7d i podatku nie ma. Część wierszy ma puste wartości ceny/średniej/wolumenu. |
| market_snapshots.csv | 30 410 wierszy; 587 różnych ID | Kolumny: id, timestamp, item_id, volume, first_price, last_price, avg_24h_price, net_margin_pct. Nie ma jawnej historii średniej 7d ani stawki podatku; parser nie rozpoznał formatu wartości timestamp. |
| manifest.json | 1 212 bajtów | Zawiera deklarowane metadane źródła, trybu dostępu, integralności i eksportu. |

W price_history.csv timestampy mają mieszany zapis: wartości bez strefy czasowej mieszczą się między 2026-10-14T11:37:58.915719 a 2026-10-14T21:54:15.705092; wartości ze strefą UTC mieszczą się między 2026-10-15T18:11:54.297437+00:00 a 2026-10-25T20:30:03.003233+00:00. Nie należy automatycznie przypisywać strefy do wartości bez offsetu ani łączyć obu zakresów bez ustalenia semantyki czasu. W market_snapshots.csv kolumna timestamp istnieje, ale obecna diagnostyka nie rozpoznała jej formatu.

### Ocena przydatności do replayu

Archiwum jest technicznie czytelne i ma poprawną integralność ZIP, jednak nie nadaje się do wiernego odtworzenia całego obecnego rankingu. Brakuje w nim historycznej średniej ceny 7d i podatku, a część pól wymaganych do obliczeń jest pusta. Nie zdefiniowano też osobnego kandydującego rankingu do porównania old-vs-new. Archiwum nadaje się do ograniczonej analizy opisowej lub eksploracji, z jawnym opisem ograniczeń, ale nie jest zatwierdzonym kompletnym fixture do backtestu rentowności.

### Uwaga bezpieczeństwa

W pierwszym przebiegu diagnostycznym redakcja nie zamaskowała jednego tokena z względnej ścieżki PUSH w próbce logu. Kolejny przebieg poprawił redakcję i maskuje tę postać tokena. Wartość nie została dodana do dokumentacji ani kodu źródłowego, ale pojawiła się w logu wcześniejszego runu Actions. Należy potraktować token Uptime Kuma PUSH jako ujawniony i go zrotować; należy również ograniczyć dostęp do logu wcześniejszego runu lub usunąć ten run, jeżeli interfejs repozytorium na to pozwala. Audyt nie zmieniał konfiguracji produkcyjnej ani nie rotował tokena.

### Zalecane następne działania

1. Zrotować token Uptime Kuma PUSH i zaktualizować przechowywany adres po stronie właściciela; potem sprawdzić łączność z usługą.
2. Dodać timestamp do wpisów logów, aby przyszłe błędy dało się powiązać z konkretnymi uruchomieniami.
3. Ustalić format timestampów w market_snapshots.csv oraz semantykę wartości bez strefy w price_history.csv.
4. Nie uzupełniać brakującej średniej 7d ani podatku przez zgadywanie. Pełny replay pozostaje zablokowany do pozyskania wystarczającego zbioru i zdefiniowania kandydata rankingu.
5. Przed kolejnym wdrożeniem zaktualizować webfactory/ssh-agent do wersji zgodnej z Node.js 24.

