# Indeks dokumentacji — IdleClans Market Suite

> **Status:** AKTUALNY  
> **Zakres:** mapa dokumentacji repozytorium, jej kategorii, statusów i punktów wejścia.  
> **Ostatnia merytoryczna zmiana:** 2026-12-05  
> **Uwaga:** indeks ułatwia nawigację, ale nie zastępuje źródeł prawdy. Bieżący stan projektu opisuje wyłącznie [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md), a zasady pracy agentów [AGENTS.md](../AGENTS.md).

**Inwentaryzacja bazowa PR 1:** root zawiera 15 plików Markdown: 6 punktów wejścia/kontraktów i 9 raportów historycznych. Katalog `docs/` zawierał 25 plików (24 Markdown i 1 OpenAPI JSON); po dodaniu tego indeksu ma 26 plików. Nie ma 13 raportów w root ani 27 plików w `docs/`.

**Stan po PR 2:** katalog główny zawiera wyłącznie sześć punktów wejścia i kontraktów Markdown; raporty historyczne znajdują się w `docs/reports/`, a artefakty archiwalne w `docs/archive/`.

## 1. Punkty wejścia w root

| Plik | Rola |
|---|---|
| [AGENTS.md](../AGENTS.md) | Kontrakt operacyjny agentów, bezpieczeństwo, jakość i procedura startu sesji. |
| [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md) | Jedyny autorytatywny rejestr bieżącego stanu, CI, wdrożeń i decyzji produkcyjnych. |
| [PLAN_REALIZACJI.md](../PLAN_REALIZACJI.md) | Kierunki i kolejność dalszych prac; nie jest rejestrem bieżącego statusu. |
| [KNOWN_ISSUES.md](../KNOWN_ISSUES.md) | Potwierdzone usterki produkcyjne i uwagi UX. |
| [README.md](../README.md) | Krótki opis systemu i wejście do dokumentacji. |
| [ZASADY_PROJEKTU.md](../ZASADY_PROJEKTU.md) | Historyczny punkt wejścia zgodny wstecznie; przekierowuje do obowiązujących kontraktów. |

## 2. Jak czytać status dokumentu

- **AKTUALNY** — dokument jest autorytatywny w opisanym zakresie. Nie oznacza to, że każda liczba lub obserwacja runtime w treści jest automatycznie bieżąca.
- **HISTORYCZNY** — dokument zapisuje stan, eksperyment, audyt lub projekt z określonego okresu. Nie używaj go jako instrukcji bieżącej operacji ani źródła statusu.
- **ZASTĄPIONY** — dokument nie jest już właściwym punktem odniesienia; w indeksie wskazano jego następcę.

### Standard bannerów

Dokumenty specyfikacji, kontraktów, instrukcji i badań mają pełny banner:

```markdown
> **Status:** AKTUALNY
> **Zakres:** krótki opis zakresu dokumentu
> **Ostatnia merytoryczna zmiana:** YYYY-MM-DD
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).
```

Raporty i artefakty pilotaży mają skrócony banner z polem statusu, datą ostatniej merytorycznej zmiany i informacją, że materiał jest historyczny. Dla statusu **ZASTĄPIONY** banner musi wskazać następcę.

Pole **Ostatnia merytoryczna zmiana** odzwierciedla ostatnią zmianę treści wpływającą na znaczenie dokumentu, ustaloną na podstawie historii Git. Samo przeniesienie pliku, zmiana nazwy lub korekta linków nie zmienia tej daty. Nie wpisuj daty przeglądu, jeżeli przegląd faktycznie się nie odbył.

Pliki JSON/OpenAPI nie otrzymują bannerów Markdown. Ich status, zakres i data są deklarowane wyłącznie w tym indeksie.

## 3. Mapa dokumentów

### API i kontrakty

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [HELM_API.md](HELM_API.md) | AKTUALNY | Techniczny kontrakt prywatnego HTTP API dashboardu HELM. | 2026-12-05 |
| [HELM_API_BARNEY.md](HELM_API_BARNEY.md) | HISTORYCZNY | Przystępny przewodnik po prywatnym API HELM; szczegóły w kontrakcie technicznym. | 2026-12-03 |
| [MARKET_API_CONTRACT.md](MARKET_API_CONTRACT.md) | AKTUALNY | Kontrakt danych API rynku konsumowanych przez klientów repozytorium. | 2026-11-21 |
| [market-api-client-contract.openapi.json](market-api-client-contract.openapi.json) | AKTUALNY | Formalny, uzupełniający kontrakt konsumenta API; bez banneru Markdown. | 2026-11-21 |

### Specyfikacje i instrukcje

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [CI_TEST_RUNNERS.md](CI_TEST_RUNNERS.md) | AKTUALNY | Kanoniczne runnery i podział odpowiedzialności zestawów testowych CI. | 2026-12-01 |
| [HELM_DASHBOARD.md](HELM_DASHBOARD.md) | AKTUALNY | Architektura, widoki, operacje i granice bezpieczeństwa dashboardu HELM. | 2026-12-05 |
| [MARKET_FLIPPER_QUICKSTART.md](MARKET_FLIPPER_QUICKSTART.md) | AKTUALNY | Obsługa CLI Market Flipper, skanu GET-only, powiadomień i dziennika. | 2026-11-21 |
| [SCRIPT_SPECIFICATIONS.md](SCRIPT_SPECIFICATIONS.md) | AKTUALNY | Wejścia, argumenty CLI, wyjścia i skutki uboczne skryptów repozytorium. | 2026-12-03 |
| [SQLITE_STORAGE.md](SQLITE_STORAGE.md) | AKTUALNY | Polityka baz SQLite, WAL, migracji, dostępu i kopii zapasowych. | 2026-12-05 |
| [crafting-recipe-catalog.md](crafting-recipe-catalog.md) | AKTUALNY | Źródła i reguły włączania receptur do katalogu Crafting Arbitrage. | 2026-11-15 |
| [MERRY_BAND_OF_PIRATES.md](MERRY_BAND_OF_PIRATES.md) | AKTUALNY | Role zespołu, odpowiedzialności i Protokół Łączności. | 2026-11-17 |
| [MARKET_HISTORY_NAME_ENRICHMENT.md](MARKET_HISTORY_NAME_ENRICHMENT.md) | AKTUALNY | Offline wzbogacanie raportów historii rynku o nazwy przedmiotów. | 2026-10-25 |
| [MARKET_HISTORY_TREND_ANALYSIS.md](MARKET_HISTORY_TREND_ANALYSIS.md) | AKTUALNY | Deterministyczna analiza trendów na lokalnych danych historii cen. | 2026-11-18 |
| [HELM_TELEMETRY_REMEDIATION_PLAN.md](HELM_TELEMETRY_REMEDIATION_PLAN.md) | HISTORYCZNY | Diagnoza i plan naprawczy telemetrii HELM z etapu prac listopadowych. | 2026-11-30 |

### Badania i kierunki rozwoju

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [ECONOMIC_MICROSTRUCTURE_ROADMAP.md](ECONOMIC_MICROSTRUCTURE_ROADMAP.md) | AKTUALNY | Mapa kierunków badań ekonomicznych Market Flippera i Crafting Arbitrage. | 2026-11-23 |
| [MARKET_DEPTH_SNAPSHOT_COLLECTION.md](MARKET_DEPTH_SNAPSHOT_COLLECTION.md) | HISTORYCZNY | Opis mechanizmu snapshotów głębokości rynku użytego w eksperymencie. | 2026-10-25 |

### Pilotaże i eksperymenty

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [MARKET_DEPTH_PILOT.md](MARKET_DEPTH_PILOT.md) | HISTORYCZNY | Runbook zakończonego pilotażu market-depth; nie uruchamiać ponownie. | 2026-11-14 |
| [MARKET_DEPTH_PILOT_7D_2026-10-28.md](MARKET_DEPTH_PILOT_7D_2026-10-28.md) | HISTORYCZNY | Preregistracja i opis zakończonego siedmiodniowego pilotażu. | 2026-11-13 |
| [MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md](MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md) | HISTORYCZNY | Metodologia, pochodzenie i walidacja danych pilotażu. | 2026-11-13 |
| [MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md](MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md) | HISTORYCZNY | Końcowy raport audytu i wyników pilotażu market-depth. | 2026-11-13 |
| [MARKET_DEPTH_PILOT_STATUS_2026-10-27.md](MARKET_DEPTH_PILOT_STATUS_2026-10-27.md) | ZASTĄPIONY | Historyczny checkpoint; następcą jest raport końcowy pilotażu i bieżący status projektu. | 2026-10-27 |
| [MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md](MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md) | HISTORYCZNY | Protokół zakończonego eksperymentu offline progów ROI. | 2026-11-13 |
| [MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md](MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md) | HISTORYCZNY | Wyniki eksperymentu progów ROI; nie ustanawiają progu produkcyjnego. | 2026-11-13 |
| [MARKET_FLIPPER_DESIGN.md](MARKET_FLIPPER_DESIGN.md) | HISTORYCZNY | Pierwotna specyfikacja projektowa Market Flippera sprzed pełnej implementacji. | 2026-11-21 |

### Raporty historyczne

Raporty przeniesione z katalogu głównego zachowują status HISTORYCZNY. Daty w bannerach odzwierciedlają ostatnią merytoryczną zmianę, nie datę migracji.

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [audyt-bazowy-2026-10-16.md](reports/2026-10/audyt-bazowy-2026-10-16.md) | HISTORYCZNY | Audyt punktu bazowego projektu i środowiska z 2026-10-16. | 2026-10-16 |
| [audyt-testow-i-punkt-startowy-2026-10-17.md](reports/2026-10/audyt-testow-i-punkt-startowy-2026-10-17.md) | HISTORYCZNY | Audyt testów i punkt startowy ulepszeń skanera. | 2026-10-17 |
| [audyt-uzupelniajacy-2026-10-17.md](reports/2026-10/audyt-uzupelniajacy-2026-10-17.md) | HISTORYCZNY | Uzupełnienie audytu produkcji dotyczące pliku stanu skanera. | 2026-10-17 |
| [audyt-odczytowy-2026-10-27.md](reports/2026-10/audyt-odczytowy-2026-10-27.md) | HISTORYCZNY | Powdrożeniowy audyt VPS wyłącznie do odczytu. | 2026-10-27 |
| [postep-prac-2026-10-17.md](reports/2026-10/postep-prac-2026-10-17.md) | HISTORYCZNY | Raport postępu i punkt przekazania prac z października. | 2026-10-20 |
| [raport-testow-i-plan-replay-2026-10-17.md](reports/2026-10/raport-testow-i-plan-replay-2026-10-17.md) | HISTORYCZNY | Wyniki testów i plan replay historycznego. | 2026-10-17 |
| [testy-izolacji-skanera-2026-10-17.md](reports/2026-10/testy-izolacji-skanera-2026-10-17.md) | HISTORYCZNY | Opis testów izolacji przepływu skanera. | 2026-10-17 |
| [strategia-naprawy-2026-10-25.md](reports/2026-10/strategia-naprawy-2026-10-25.md) | HISTORYCZNY | Archiwalna strategia naprawy i punkt przekazania. | 2026-10-25 |
| [recon-78-impl-stage1.md](reports/2026-11/recon-78-impl-stage1.md) | HISTORYCZNY | Rekonstrukcja realizacji PR #76; katalog miesiąca wynika z daty merge 2026-11-18. | 2026-11-18 |

### Archiwum

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [diff-v3-2026-10.md](archive/diff-v3-2026-10.md) | HISTORYCZNY | Zachowany diff historycznych zmian modułu; artefakt archiwalny. | 2026-11-22 |

## 4. Typowe zadanie → dokument startowy

| Szukam informacji o… | Zacznij od |
|---|---|
| Zasadach pracy agenta, uprawnieniach i bezpieczeństwie | [AGENTS.md](../AGENTS.md) |
| Bieżącym stanie, CI, deployu i decyzjach produkcyjnych | [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md) |
| Kolejnych zadaniach i kierunkach rozwoju | [PLAN_REALIZACJI.md](../PLAN_REALIZACJI.md) |
| API rynku IdleClans | [MARKET_API_CONTRACT.md](MARKET_API_CONTRACT.md) |
| Prywatnym API HELM | [HELM_API.md](HELM_API.md) |
| Obsłudze CLI i kontraktach skryptów | [SCRIPT_SPECIFICATIONS.md](SCRIPT_SPECIFICATIONS.md) |
| Market Flipper | [MARKET_FLIPPER_QUICKSTART.md](MARKET_FLIPPER_QUICKSTART.md) |
| Crafting Arbitrage i recepturach | [crafting-recipe-catalog.md](crafting-recipe-catalog.md) |
| Bazach SQLite, WAL i migracjach | [SQLITE_STORAGE.md](SQLITE_STORAGE.md) |
| Test runnerach i bramkach CI | [CI_TEST_RUNNERS.md](CI_TEST_RUNNERS.md) |
| Analizie historii cen | [MARKET_HISTORY_TREND_ANALYSIS.md](MARKET_HISTORY_TREND_ANALYSIS.md) |
| Wyniku pilotażu market-depth | [MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md](MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md) |
| Eksperymencie progów Market Flippera | [MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md](MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md) |

## 5. Zasady dodawania i utrzymania dokumentacji

1. Każdy nowy dokument dodaj do właściwej kategorii i wpisz do tego indeksu w tym samym PR.
2. Każdy dokument Markdown w `docs/` otrzymuje banner statusu. Historyczne raporty Markdown w root również otrzymują banner do czasu migracji w PR 2.
3. Dla specyfikacji, kontraktów i instrukcji stosuj pełny banner; dla raportów i materiałów pilotażowych skrócony. JSON/OpenAPI jest wyjątkiem i ma wpis w indeksie.
4. Używaj statusów **AKTUALNY**, **HISTORYCZNY** albo **ZASTĄPIONY** zgodnie z definicjami powyżej.
5. Datę `Ostatnia merytoryczna zmiana` aktualizuj tylko po zmianie znaczenia lub treści dokumentu. Sama migracja ścieżki i korekta linków nie zmienia daty.
6. Nazwy nowych dokumentów w `docs/` zapisuj w `kebab-case`. Normalizacja istniejących nazw nastąpi etapami w PR 2 i PR 3.
7. Nie kopiuj tu bieżącego statusu, metryk CI ani backlogu. Wskaż właściwe źródło zamiast tworzyć jego drugą wersję.
8. README i AGENTS wskazują ten indeks jako jedyną mapę szczegółowej dokumentacji. Nie dodawaj do nich osobnych list dokumentów historycznych.
