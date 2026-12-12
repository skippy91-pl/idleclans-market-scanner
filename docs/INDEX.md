# Indeks dokumentacji — IdleClans Market Suite

> **Status:** AKTUALNY  
> **Zakres:** jedyna mapa nawigacyjna dokumentacji repozytorium, jej kategorii, statusów i punktów wejścia.  
> **Ostatnia merytoryczna zmiana:** 2026-12-12  
> **Uwaga:** indeks służy nawigacji, nie zastępuje źródeł prawdy. Bieżący stan projektu opisuje [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md), a zasady pracy agentów [AGENTS.md](../AGENTS.md).

## 1. Punkty wejścia w root

| Plik | Rola |
|---|---|
| [AGENTS.md](../AGENTS.md) | Kontrakt operacyjny agentów, bezpieczeństwo, jakość i procedura startu sesji. |
| [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md) | Jedyny autorytatywny rejestr bieżącego stanu, CI, wdrożeń i decyzji produkcyjnych. |
| [PLAN_REALIZACJI.md](../PLAN_REALIZACJI.md) | Kierunki i kolejność dalszych prac; nie jest rejestrem bieżącego statusu. |
| [KNOWN_ISSUES.md](../KNOWN_ISSUES.md) | Potwierdzone usterki produkcyjne i uwagi UX. |
| [README.md](../README.md) | Krótki opis systemu i wejście do dokumentacji. |
| [ZASADY_PROJEKTU.md](../ZASADY_PROJEKTU.md) | Historyczny punkt wejścia zgodny wstecznie; przekierowuje do obowiązujących kontraktów. |

## 2. Struktura obszarów

- `docs/api/` — kontrakty API i specyfikacje integracji. OpenAPI JSON pozostaje pod stabilną ścieżką `docs/market-api-client-contract.openapi.json`, ponieważ istniejące testy konsumenckie odczytują ten plik bezpośrednio.
- `docs/specs/` — obowiązujące specyfikacje techniczne, instrukcje i kontrakty operacyjne komponentów.
- `docs/research/` — badania, analizy historyczne i kierunki rozwoju.
- `docs/pilots/` — pilotaże i eksperymenty; każdy ma własny podkatalog i README zbierające aktualne wnioski.
- `docs/reports/` — jednorazowe audyty, raporty i rekonstrukcje, grupowane chronologicznie.
- `docs/archive/` — dokumenty wycofane i zastąpione, zachowane dla pochodzenia historycznego.
- `docs/merry-band-of-pirates.md` — role, odpowiedzialności i Protokół Łączności.

## 3. Status dokumentu

- **AKTUALNY** — dokument jest obowiązującym opisem wskazanego zakresu; nie oznacza to, że każda liczba lub obserwacja runtime w treści jest bieżąca.
- **HISTORYCZNY** — dokument zapisuje stan, eksperyment, audyt lub projekt z określonego okresu. Nie używaj go jako źródła bieżącego statusu ani instrukcji operacyjnej.
- **ZASTĄPIONY** — dokument nie jest już właściwym punktem odniesienia; wskazuje następcę.

### Standard bannerów

Dokumenty specyfikacji, kontraktów, instrukcji i badań mają pełny banner:

```markdown
> **Status:** AKTUALNY
> **Zakres:** krótki opis zakresu dokumentu
> **Ostatnia merytoryczna zmiana:** YYYY-MM-DD
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).
```

Raporty i artefakty pilotaży mają skrócony banner ze statusem, datą ostatniej merytorycznej zmiany i informacją, że materiał jest historyczny. Dokument ZASTĄPIONY musi wskazać następcę. Pliki JSON/OpenAPI nie otrzymują bannerów Markdown; ich status jest deklarowany wyłącznie w tym indeksie.

Data **Ostatnia merytoryczna zmiana** pochodzi z historii Git i nie oznacza daty przeglądu. Przeniesienie, zmiana nazwy ani korekta linków nie zmienia tej daty.

## 4. Mapa dokumentów

### Organizacja

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [merry-band-of-pirates.md](merry-band-of-pirates.md) | AKTUALNY | Role zespołu, odpowiedzialności i Protokół Łączności. | 2026-11-17 |

### API i kontrakty

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [helm-api.md](api/helm-api.md) | AKTUALNY | Techniczny kontrakt prywatnego HTTP API HELM. | 2026-12-08 |
| [helm-api-barney.md](api/helm-api-barney.md) | HISTORYCZNY | Przystępny przewodnik po prywatnym API HELM; szczegóły w kontrakcie technicznym. | 2026-12-03 |
| [market-api-contract.md](api/market-api-contract.md) | AKTUALNY | Kontrakt danych API rynku konsumowanych przez klientów repozytorium. | 2026-12-12 |
| [market-api-client-contract.openapi.json](market-api-client-contract.openapi.json) | AKTUALNY | Formalny, uzupełniający kontrakt konsumenta API; bez bannera Markdown. | 2026-11-21 |

### Specyfikacje i instrukcje

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [ci-test-runners.md](specs/ci-test-runners.md) | AKTUALNY | Kanoniczne runnery, raporty i bramki coverage zestawów testowych CI. | 2026-12-08 |
| [crafting-recipe-catalog.md](specs/crafting-recipe-catalog.md) | AKTUALNY | Źródła i reguły włączania receptur do katalogu Crafting Arbitrage. | 2026-11-15 |
| [helm-dashboard.md](specs/helm-dashboard.md) | AKTUALNY | Architektura, widoki, operacje i granice bezpieczeństwa HELM. | 2026-12-12 |
| [helm-telemetry-remediation-plan.md](specs/helm-telemetry-remediation-plan.md) | HISTORYCZNY | Diagnoza i plan naprawczy telemetrii HELM. | 2026-11-30 |
| [github-pull-request-management.md](specs/github-pull-request-management.md) | AKTUALNY | Zasady klasyfikowania, opisywania, przeglądu i odbioru GitHub Pull Requestów. | 2026-12-08 |
| [github-issue-management.md](specs/github-issue-management.md) | AKTUALNY | Zasady tworzenia, klasyfikowania, etykietowania i odbioru GitHub Issues. | 2026-12-08 |
| [market-flipper-design.md](specs/market-flipper-design.md) | HISTORYCZNY | Pierwotna specyfikacja projektowa Market Flippera. | 2026-11-21 |
| [market-flipper-quickstart.md](specs/market-flipper-quickstart.md) | AKTUALNY | Obsługa CLI Market Flippera, skanu GET-only, powiadomień i dziennika. | 2026-12-12 |
| [script-specifications.md](specs/script-specifications.md) | AKTUALNY | Wejścia, argumenty CLI, wyjścia i skutki uboczne skryptów repozytorium. | 2026-12-12 |
| [sqlite-storage.md](specs/sqlite-storage.md) | AKTUALNY | Polityka baz SQLite, WAL, migracji, dostępu i kopii zapasowych. | 2026-12-05 |

### Badania i kierunki rozwoju

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [economic-microstructure-roadmap.md](research/economic-microstructure-roadmap.md) | AKTUALNY | Kierunki badań ekonomicznych Market Flippera i Crafting Arbitrage. | 2026-11-23 |
| [market-depth-snapshot-collection.md](research/market-depth-snapshot-collection.md) | HISTORYCZNY | Mechanizm snapshotów głębokości rynku użyty w eksperymencie. | 2026-10-25 |
| [market-history-name-enrichment.md](research/market-history-name-enrichment.md) | AKTUALNY | Offline wzbogacanie raportów historii rynku o nazwy przedmiotów. | 2026-10-25 |
| [market-history-trend-analysis.md](research/market-history-trend-analysis.md) | AKTUALNY | Deterministyczna analiza trendów na lokalnych danych historii cen. | 2026-11-18 |\n| [market-history-tools-2026-12-12.md](research/market-history-tools-2026-12-12.md) | CZĘŚCIOWY | Publiczna historia rynku i porównanie narzędzi społeczności; API payloady i licencje wymagają dalszej weryfikacji. | 2026-12-12 |

### Pilotaże i eksperymenty

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [market-depth/README.md](pilots/market-depth/README.md) | AKTUALNY | Kanoniczne podsumowanie zakończonego pilotażu market-depth i decyzji NO-GO. | 2026-12-06 |
| [market-depth/pilot-2026-10-27.md](pilots/market-depth/pilot-2026-10-27.md) | HISTORYCZNY | Runbook i interpretacja pierwszego, ograniczonego pilotażu. | 2026-11-14 |
| [market-depth/pilot-7d-2026-10-28.md](pilots/market-depth/pilot-7d-2026-10-28.md) | HISTORYCZNY | Prerejestracja i opis zakończonego siedmiodniowego pilotażu. | 2026-11-13 |
| [market-depth/methodology-2026-11-05.md](pilots/market-depth/methodology-2026-11-05.md) | HISTORYCZNY | Metodologia, pochodzenie i walidacja danych pilotażu. | 2026-11-13 |
| [market-depth/results-2026-11-05.md](pilots/market-depth/results-2026-11-05.md) | HISTORYCZNY | Końcowy raport audytu i wyników pilotażu market-depth. | 2026-11-13 |
| [flipper-thresholds/README.md](pilots/flipper-thresholds/README.md) | AKTUALNY | Kanoniczne podsumowanie zakończonego eksperymentu progów Flippera. | 2026-12-06 |
| [flipper-thresholds/experiment.md](pilots/flipper-thresholds/experiment.md) | HISTORYCZNY | Protokół zakończonego eksperymentu offline progów ROI. | 2026-11-13 |
| [flipper-thresholds/results-2026-11-12.md](pilots/flipper-thresholds/results-2026-11-12.md) | HISTORYCZNY | Wyniki eksperymentu progów ROI; nie ustanawiają progu produkcyjnego. | 2026-11-13 |

### Raporty historyczne

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [audyt-bazowy-2026-10-16.md](reports/2026-10/audyt-bazowy-2026-10-16.md) | HISTORYCZNY | Audyt punktu bazowego projektu i środowiska. | 2026-10-16 |
| [audyt-odczytowy-2026-10-27.md](reports/2026-10/audyt-odczytowy-2026-10-27.md) | HISTORYCZNY | Powdrożeniowy audyt VPS wyłącznie do odczytu. | 2026-10-27 |
| [audyt-testow-i-punkt-startowy-2026-10-17.md](reports/2026-10/audyt-testow-i-punkt-startowy-2026-10-17.md) | HISTORYCZNY | Audyt testów i punkt startowy ulepszeń skanera. | 2026-10-17 |
| [audyt-uzupelniajacy-2026-10-17.md](reports/2026-10/audyt-uzupelniajacy-2026-10-17.md) | HISTORYCZNY | Uzupełnienie audytu produkcji dotyczące pliku stanu. | 2026-10-17 |
| [postep-prac-2026-10-17.md](reports/2026-10/postep-prac-2026-10-17.md) | HISTORYCZNY | Raport postępu i punkt przekazania prac. | 2026-10-20 |
| [raport-testow-i-plan-replay-2026-10-17.md](reports/2026-10/raport-testow-i-plan-replay-2026-10-17.md) | HISTORYCZNY | Wyniki testów i plan replay historycznego. | 2026-10-17 |
| [strategia-naprawy-2026-10-25.md](reports/2026-10/strategia-naprawy-2026-10-25.md) | HISTORYCZNY | Archiwalna strategia naprawy i punkt przekazania. | 2026-10-25 |
| [testy-izolacji-skanera-2026-10-17.md](reports/2026-10/testy-izolacji-skanera-2026-10-17.md) | HISTORYCZNY | Testy izolacji przepływu skanera. | 2026-10-17 |
| [recon-78-impl-stage1.md](reports/2026-11/recon-78-impl-stage1.md) | HISTORYCZNY | Rekonstrukcja realizacji PR #76. | 2026-11-18 |
| [2026-12-06-helm-d3-stage-5-regression-matrix.md](reports/2026-12-06-helm-d3-stage-5-regression-matrix.md) | AKTUALNY | Macierz 40 przypadków regresji HELM D3 / Issue #172; mapowanie wymagań do testów i ujawnionych luk. | 2026-12-06 |
| [2026-12-06-helm-issue-173-regression-matrix.md](reports/2026-12-06-helm-issue-173-regression-matrix.md) | AKTUALNY | Crosswalk 40 wymagań integracyjnych Issue #173, kontrakt Decimal i uzasadnione wyjątki względem D3. | 2026-12-06 |

### Archiwum

| Dokument | Status | Zakres | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| [diff-v3-2026-10.md](archive/diff-v3-2026-10.md) | HISTORYCZNY | Zachowany diff historycznych zmian modułu. | 2026-11-22 |
| [market-depth-pilot-status-2026-10-27.md](archive/market-depth-pilot-status-2026-10-27.md) | ZASTĄPIONY | Historyczny checkpoint; następcą jest [README pilotażu](pilots/market-depth/README.md). | 2026-10-27 |

## 5. Typowe zadanie → dokument startowy

| Szukam informacji o… | Zacznij od |
|---|---|
| Zasadach pracy agenta i bezpieczeństwie | [AGENTS.md](../AGENTS.md) |
| Bieżącym stanie, CI, deployu i decyzjach produkcyjnych | [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md) |
| API rynku IdleClans | [market-api-contract.md](api/market-api-contract.md) |
| Prywatnym API HELM | [helm-api.md](api/helm-api.md) |
| Architekturze i obsłudze HELM | [helm-dashboard.md](specs/helm-dashboard.md) |
| Obsłudze CLI Market Flippera | [market-flipper-quickstart.md](specs/market-flipper-quickstart.md) |
| Tworzeniu Issues i przypisywaniu etykiet GitHub | [github-issue-management.md](specs/github-issue-management.md) |
| Tworzeniu PR, etykietowaniu, review i odbiorze | [github-pull-request-management.md](specs/github-pull-request-management.md) |
| Bazach SQLite, WAL i migracjach | [sqlite-storage.md](specs/sqlite-storage.md) |
| Test runnerach i bramkach CI | [ci-test-runners.md](specs/ci-test-runners.md) |
| Analizie historii cen | [market-history-trend-analysis.md](research/market-history-trend-analysis.md) |
| Wyniku pilotażu market-depth | [README pilotażu](pilots/market-depth/README.md) |
| Eksperymencie progów Market Flippera | [README eksperymentu](pilots/flipper-thresholds/README.md) |

## 6. Zasady utrzymania

1. Każdy nowy dokument dodaj do właściwej kategorii i wpisz do tego indeksu w tym samym PR.
2. Każdy Markdown w `docs/` ma banner statusu. Dla specyfikacji, kontraktów i instrukcji stosuj banner pełny; dla raportów i materiałów pilotażowych skrócony.
3. Używaj statusów AKTUALNY, HISTORYCZNY albo ZASTĄPIONY zgodnie z definicjami powyżej.
4. Aktualizuj datę `Ostatnia merytoryczna zmiana` wyłącznie przy zmianie znaczenia lub treści dokumentu. Sama migracja ścieżki i korekta linków nie zmienia daty.
5. Nazwy nowych plików w `docs/` zapisuj w `kebab-case`. Daty w nazwach stosuj dla raportów i załączników pilotaży.
6. README i AGENTS wskazują ten indeks jako jedyną mapę szczegółowej dokumentacji; nie dodawaj do nich osobnych list dokumentów historycznych.
