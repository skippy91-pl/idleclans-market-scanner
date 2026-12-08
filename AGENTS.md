# AGENTS.md — kontrakt operacyjny agenta

Ten plik definiuje obowiązkowy sposób pracy każdej sesji AI w repozytorium. Nie zastępuje przeglądu kodu, CI ani jawnych decyzji operatora.

## 1. Protokół startu sesji

Przed analizą zadania, edycją plików lub proponowaniem zmian agent musi wykonać kolejno:

1. Przeczytać ten plik: `AGENTS.md`.
2. Przeczytać `STATUS_PROJEKTU.md`. To jedyne źródło prawdy o bieżącym stanie, decyzjach i metrykach.
3. Przeczytać `PLAN_REALIZACJI.md`. To mapa dalszego rozwoju, a nie drugi rejestr statusu.
4. Przeczytać `docs/INDEX.md` — jedyną mapę szczegółowej dokumentacji. Na jej podstawie dobrać dokumenty właściwe dla zadania.
5. Zweryfikować lokalny stan repozytorium: bieżący branch, `HEAD`, czystość working tree i zmiany nieprzekazane do commita.
6. Zweryfikować aktualny SHA `main` bezpośrednio w GitHub oraz listę wszystkich otwartych PR-ów. Sprawdzić, czy inna gałąź lub PR nie realizuje już tego samego zadania.
7. Dopiero po tych kontrolach określić bazę pracy, zakres zmian i sposób weryfikacji. Nie zakładać, że zapamiętany SHA, status lokalnego checkoutu lub opis w Issue jest aktualny.

W tym projekcie lokalny sandbox agenta nie ma dostępu do sieci ani DNS. Odczyt aktualnego stanu GitHub wykonuj przez dostępne narzędzia GitHub/connector. Nie próbuj obchodzić ograniczenia przez lokalne klienty sieciowe. Jeżeli nie da się potwierdzić aktualnego `main` lub otwartych PR-ów, wstrzymaj zmiany wymagające tej wiedzy i jawnie opisz blokadę.

## 2. Niezmienniki projektu

### Market Scanner i Trend Analyzer

- `market_scanner.py` oraz `analyze_market_trends.py` są w trybie utrzymaniowym.
- Zabronione jest zmienianie produkcyjnego rankingu, filtrów wpływających na ranking lub progu marży `8%` bez wyraźnej, odrębnej decyzji operatora.
- Wynik 7-dniowego pilotażu market-depth to **NO-GO** dla zmian produkcyjnych. Nie wyciągaj z tego wyniku zgody na kolejny pilot ani na zmianę progów.

### Kontrakt modułu Market Flipper

- `idleclans_market_flipper/api.py` pozostaje klientem GET-only. Nie dodawaj mutujących operacji rynku ani automatycznego handlu.
- `core.py` oddziela pasywny potencjał referencyjny Top 1 (`reference_prices`) od oceny widocznej głębokości i marketable sweepu (`execution_feasibility`). Status widocznej płynności nie jest prognozą fillu, FIFO, ETA ani realizacją.
- Wariant `quantity_scenarios[*].priority_passive` jest odrębny od `reference_prices`: stosuje `best_bid + undercut_ticks` i `best_ask - undercut_ticks`, domyślnie ±1 tick; `undercut_ticks == 0` go wyłącza, a spread zbyt wąski/niepełna księga nie otrzymują wyliczonego PnL. `viable` i `profitable` są odrębnymi flagami.
- PnL sweepu pozostaje nieznany, gdy widoczna głębokość nie pokrywa pełnej ilości po obu stronach. Nie imputuj brakujących poziomów ani wartości.
- `discord.py` nie może traktować ograniczonych lub niekompletnych ksiąg jako rekomendacji realizacji; zachowuj zgodność ze starszym schematem raportu.
- `journal.py` zapisuje ręczne zdarzenia i rzeczywiste zmiany złota, a nie symulowane fille. Zmiany modelu i stanu powiadomień wymagają deterministycznych testów offline.

### Kontrakt głębokości rynku

Zachowuj kontrakt `get_comprehensive_depth_and_capital()` w `analyze_market_trends.py`:

- błąd transportu, niepowodzenie HTTP, błąd JSON lub nieprawidłowy kształt odpowiedzi oznacza brak wiarygodnych danych: funkcja zwraca `None`, a prezentacja wyniku używa `n/d`;
- prawidłowa odpowiedź z pustymi listami ofert oznacza prawidłowo pustą księgę i zwraca metryki równe `0`;
- nigdy nie zamieniaj błędu pobrania lub błędnej odpowiedzi na zera. Zero i brak danych mają różne znaczenie biznesowe.

### Bezpieczeństwo danych i środowiska

- Nie commituj surowych danych runtime: plików `*.db`, logów, snapshotów, zrzutów API ani wygenerowanych artefaktów runtime.
- Nie commituj sekretów, wartości tokenów, webhooków, adresów IP, nazw kont serwerowych ani wewnętrznych ścieżek serwera/VPS.
- Pliki środowiskowe i konfiguracja produkcyjna nie są materiałem do publikacji. W dokumentacji wolno wymieniać nazwy zmiennych, nigdy ich wartości.
- Nie modyfikuj `.github/workflows/ci-deploy.yml`, reguł wdrożenia ani konfiguracji deployu bez jawnego polecenia operatora.
- Nie uruchamiaj wdrożenia, ręcznego `workflow_dispatch`, testu SSH ani połączenia z VPS bez jawnego polecenia operatora. Sam merge PR-a nie jest zgodą na wdrożenie.
- Nie wykonuj operacji na produkcyjnych bazach, plikach stanu, harmonogramach ani webhookach. Testy muszą używać atrap, fixture'ów lub zasobów tymczasowych.

## 3. Wymagania jakościowe

- Wersja lintera w CI jest przypięta do `ruff==0.17.5`.
- Globalny zestaw reguł Ruff obejmuje kategorie `E/F/I/B/UP`; aktywny kod `idleclans_market_flipper/` i `tools/` podlega dodatkowo `S/SIM/C4`, a `tests/` `SIM/C4` (bez `S101`). Nie zmieniaj konfiguracji reguł bez uzasadnienia i testów.
- CI statycznie sprawdza aktywne moduły poleceniem `mypy --ignore-missing-imports idleclans_market_flipper tools` oraz wykrywa martwy kod przez `vulture idleclans_market_flipper tools --min-confidence 80`. Świadome punkty wejścia i dynamiczne użycia należy obsługiwać przez precyzyjną whitelistę, a nie usuwać używany kod.
- CI instaluje `hypothesis`, `xenon` i `pip-audit` poza `requirements.txt`. `requirements-test.txt` dołącza `requirements.txt` i przypina testową zależność Playwright; ten manifest jest używany wyłącznie w CI i nie zmienia zależności produkcyjnych. `pip-audit -r requirements-test.txt` audytuje pełny graf zależności produkcyjnych i testowych. `xenon --max-absolute C --max-modules B --max-average B idleclans_market_flipper tools/market_flipper.py` egzekwuje limity złożoności wyłącznie pakietu `idleclans_market_flipper/` oraz aktywnego CLI `tools/market_flipper.py`; pozostałe skrypty w `tools/` są archiwalne/audytowe i pozostają poza zakresem Xenon. `hypothesis` wspiera testy własnościowe silnika.
- Bieżący SHA `main`, ostatni potwierdzony run CI i wynik jego jobów są rejestrowane wyłącznie w `STATUS_PROJEKTU.md`; nie utrwalaj numerów runów ani liczby testów w tym kontrakcie. Workflow CI uruchamia pełny zestaw `pytest` pod Coverage.py; testy własnościowe w `tests/test_market_flipper_properties.py` używają `hypothesis`. Każda zmiana wymaga pełnego CI na dokładnym SHA.
- CI publikuje informacyjny wynik `ruff format --check .` w GitHub Step Summary. To baseline, nie blokująca bramka i nie polecenie do automatycznego przepisywania plików.
- Wynik informacyjnego `ruff format --check .` jest mierzony w każdym przebiegu CI i może się zmieniać wraz z repozytorium. To nieblokujący raport, nie nakaz masowego formatowania. Nie uruchamiaj globalnego `ruff format` bez osobnej zgody.
- CI uruchamia jeden pełny przebieg `coverage run --branch -m pytest -q` i z tego samego pomiaru raportuje statement/branch coverage. Dla `idleclans_market_flipper/*` egzekwuje branch coverage ≥93% oraz combined coverage ≥96%. Dodatkowe bramki combined obejmują Market Scanner ≥81,4%, Trend Analyzer ≥70,5% i HELM ≥79,2%; raporty obejmują wyłącznie wskazane moduły produkcyjne. Statement/branch pozostają osobnymi metrykami raportowymi. Baseline, formułę progów i zakresy opisuje `docs/specs/ci-test-runners.md`. Zmiany workflow i progów wymagają odrębnej autoryzacji.
- Baseline jakości po PR #55 (2026-11-13): `core.py` ma 100% branch coverage (216 instrukcji, 96 gałęzi, 0 niepokrytych ani częściowo pokrytych gałęzi); `discord.py` ma 91% Cover (184 instrukcje, 84 gałęzie), a `tools/market_flipper.py` 98% Cover (143 instrukcje, 38 gałęzi) według Coverage.py (kolumna Cover łączy pokrycie instrukcji i gałęzi). Pełny zestaw regresyjny liczy 307 testów `unittest`, w tym 11 testów wariantu priorytetowego dodanych w PR #55. `ruff check` przechodzi; informacyjny `ruff format --check .` wskazuje 25 historycznie nieformatowanych plików w repozytorium. Nie poprawiaj masowo formatowania w ramach niezwiązanego zadania.
- Lokalny sandbox nie ma dostępu do sieci/DNS. Lokalna weryfikacja zależności zewnętrznych jest ograniczona; instalację i weryfikację zależności oraz pełne bramki wykonuje GitHub Actions CI.

Podstawowe komendy:

```bash
python -m unittest discover -s tests -v
ruff check --output-format=github .
ruff check --extend-select S,SIM,C4 idleclans_market_flipper tools
ruff check --extend-select SIM,C4 tests
mypy --ignore-missing-imports idleclans_market_flipper tools
vulture idleclans_market_flipper tools --min-confidence 80
xenon --max-absolute C --max-modules B --max-average B idleclans_market_flipper tools/market_flipper.py
pip-audit -r requirements.txt
ruff format --check .
coverage run --branch -m pytest -q
coverage report --include="idleclans_market_flipper/*" --show-missing --fail-under=96
python -m py_compile market_scanner.py analyze_market_trends.py tools/market_flipper.py idleclans_market_flipper/*.py
```

Nie uruchamiaj `ruff format` bez `--check` jako części niezwiązanego zadania. Nie maskuj błędów regresji jako błędów środowiska.

## 4. Zasady zmian i dokumentacji

- Preferuj małe, tematyczne branche i Pull Requesty.
- Przed commitem sprawdź diff i listę zmienionych plików. W zadaniach dokumentacyjnych PR ma zawierać wyłącznie pliki Markdown.
- Nie zmieniaj kodu, testów ani workflowu, gdy zadanie dotyczy dokumentacji.
- Nie kopiuj statusu projektu do README, planu ani dokumentów technicznych. `STATUS_PROJEKTU.md` jest jedynym źródłem prawdy o stanie.
- `PLAN_REALIZACJI.md` opisuje kierunki i niezależne zadania. Dokumenty w `docs/` mają być raportami, specyfikacjami lub instrukcjami, bez konkurencyjnych checkpointów statusu.
- Każdy link względny do pliku Markdown musi wskazywać istniejący plik. Sprawdź linki po każdej konsolidacji.
- Każdy dokument Markdown w `docs/` oraz każdy historyczny raport Markdown pozostawiony w root musi rozpoczynać się ujednoliconym bannerem statusu i datą `Ostatnia merytoryczna zmiana`.
- Nowy dokument lub zmiana jego statusu wymaga równoczesnej aktualizacji `docs/INDEX.md`. Datę zmieniaj wyłącznie po zmianie merytorycznej; mechaniczne przeniesienie pliku lub sama korekta linków jej nie aktualizuje.
- Dokumenty JSON/OpenAPI nie otrzymują bannerów Markdown; ich status i opis muszą być ujęte w `docs/INDEX.md`.
- W raporcie końcowym podaj bazowy i końcowy SHA, listę zmienionych plików, zakres weryfikacji oraz wynik CI. Nie deklaruj sukcesu, którego nie potwierdza GitHub Actions.

## 5. Hierarchia dokumentów

1. `AGENTS.md` — stały kontrakt operacyjny agenta.
2. `STATUS_PROJEKTU.md` — bieżący i jedyny autorytatywny status.
3. `PLAN_REALIZACJI.md` — mapa dalszego rozwoju.
4. `README.md` — krótki opis architektury, modułów, nazw zmiennych środowiskowych i komend.
5. `docs/INDEX.md` — jedyna mapa nawigacyjna po szczegółowej dokumentacji.
6. `docs/` — szczegółowe specyfikacje, instrukcje, badania, pilotaże i raporty źródłowe.

`ZASADY_PROJEKTU.md` pozostaje zgodnym wstecznie stubem-redirectem; nie utrzymuj w nim kopii kontraktów ani mapy dokumentacji.

W razie konfliktu starszy dokument historyczny nie nadpisuje decyzji zapisanej w `STATUS_PROJEKTU.md` ani niezmienników z tego kontraktu.
