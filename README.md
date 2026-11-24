# IdleClans Market Suite

> **FEATURE FREEZE — aktywne od 2026-11-24.** Nie inicjujemy ani nie wdrażamy nowych modułów funkcjonalnych do czasu pełnej stabilizacji, przejścia testów integracyjnych i potwierdzenia poprawnego działania istniejących usług w produkcji. Dozwolone są wyłącznie prace `fix/*` (błędy, telemetria, odczyt read-only), `test/*` (integracyjne cross-module) oraz `docs/*` (synchronizacja dokumentacji). Szczegóły i bieżący status: [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).

## Nawigacja dla agentów AI

Przed rozpoczęciem pracy przeczytaj dokumenty w kolejności:

1. [AGENTS.md](AGENTS.md) — obowiązkowy kontrakt operacyjny.
2. [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md) — jedyne źródło prawdy o bieżącym stanie i metrykach.
3. [PLAN_REALIZACJI.md](PLAN_REALIZACJI.md) — wyłącznie mapa dalszego rozwoju.
4. [docs/SCRIPT_SPECIFICATIONS.md](docs/SCRIPT_SPECIFICATIONS.md) — specyfikacja wejść, argumentów, wyjść i skutków ubocznych skryptów.
5. [docs/MERRY_BAND_OF_PIRATES.md](docs/MERRY_BAND_OF_PIRATES.md) — skład Bandy Wesołych Piratów, podział odpowiedzialności i Protokół Łączności.

## Status i źródło prawdy

Bieżący stan repozytorium, SHA `main`, wyniki CI, wdrożenia, otwarte PR-y i decyzje produkcyjne są utrzymywane wyłącznie w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Nie kopiuj tych zmiennych w czasie informacji do README.

Rejestr zweryfikowanych usterek produkcyjnych i uwag UX: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Architektura

Repozytorium zawiera niezależne moduły Market Scanner, Trend Analyzer, Market Flipper, Crafting Arbitrage i HELM:

- `market_scanner.py` — utrzymaniowy skaner rynku. Pobiera dane rynkowe, ocenia kandydatów, zapisuje migawki/stan i obsługuje skonfigurowane powiadomienia. Próg marży 8% i produkcyjny ranking pozostają niezmienione.
- `analyze_market_trends.py` — utrzymaniowy analizator historii cen i trendów, z raportowaniem Discord/Uptime Kuma i trwałym zapisem danych historycznych.
- `idleclans_market_flipper/` — niezależny, analityczny moduł Market Flipper. Klient API jest GET-only; rekomendacje nie są zleceniami i nie gwarantują realizacji.
- `data/crafting_recipes.json` — katalog Crafting Arbitrage z 168 recepturami; wyceny i skany pozostają analityczne.

### Market Flipper

- `api.py` — GET-only klient API z ograniczonym retry i normalizacją migawki.
- `core.py` — parsery, potencjał Top 1, sweep wielopoziomowy, widoczna wykonalność i `priority_passive`.
- `discord.py` — jawna wysyłka rekomendacji i ostrzeżeń o ograniczonej płynności.
- `notification_state.py` — deduplikacja, cooldown i stan powiadomień per `(item_id, quantity)`.
- `journal.py` — lokalny dziennik ręcznych ofert i rzeczywistych rozliczeń.
- `thresholds.py` — offline analiza zapisanych migawek i progów.

### Crafting Arbitrage

- `crafting_recipes.py` — modele receptur, walidacja grafu i zagregowane rozwijanie zapotrzebowania.
- `crafting_arbitrage.py` — wycena instant/passive i wybór niezależnej ścieżki `expanded` albo `direct`.
- `crafting_sensitivity.py` — pięć deterministycznych scenariuszy V3.1.
- `data/crafting_recipes.json` — katalog 168 receptur.
- `tools/fetch_crafting_snapshot.py`, `tools/crafting_arbitrage.py`, `tools/run_crafting_alert.py` — snapshot GET-only, analiza offline i opcjonalne powiadomienie Discord. Dokładne kontrakty CLI znajdują się w [specyfikacji skryptów](docs/SCRIPT_SPECIFICATIONS.md).

### HELM — Stage 4

- `tools/helm_dashboard.py` — lekki panel FastAPI i wewnętrzne REST API.
- `tools/helm_dashboard_server.py` — serwer ograniczony do adresu Tailscale i klientów z tailnetu.
- `tools/helm_dashboard_storage.py` — osobna baza wyników skanów, budżetów i slotów kont; odczyt telemetryczny cache oraz historii jest read-only.
- `tools/helm_inventory.py` — ręczna Ładownia zapasów, historia sprzedaży i doradca wyceny; moduł jest scalony na `main`, ale wdrożenie tej wersji nie jest jeszcze potwierdzone.
- `tools/helm.html` — responsywny, bezbundlowy interfejs mobilny.
- `deploy/helm-dashboard.service` — jednostka systemd; procedura instalacji i warunki aktywacji są opisane w [docs/HELM_DASHBOARD.md](docs/HELM_DASHBOARD.md).
- Widoki obejmują okazje i dobór ilości, ledger cykli, **Ładownię**, status/telemetry, konta/budżety oraz **Skarbiec Skippy'ego** z analityką zamkniętych cykli.
- C-lite dobiera `optimal_qty` na granicach głębokości rynku. Dla Craftingu punkty załamania księgi są mapowane na liczbę craftów bez liniowego przeglądania wszystkich ilości.

HELM nie jest wymagany do pracy CLI. Odświeżenie skanów uruchamia dotychczasowe skrypty z opcjonalnym `--helm-store`; zwykły GET dashboardu nie odpytuje API gry. Wewnętrzne `GET /api/analytics` agreguje dane ledgeru, nie udostępnia historii transakcji gry. HELM nie zmienia produkcyjnego rankingu ani progu 8% i nie automatyzuje handlu. Stan aktywacji usługi w środowisku produkcyjnym jest prowadzony w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).

W produkcyjnej konfiguracji HELM `market_history.db` jest w katalogu projektu tylko do odczytu; `helm.sqlite` i `cache.sqlite` znajdują się w `/var/lib/idleclans`; `market_flipper.db` i `notifications.db` są w `~/.idleclans-market-flipper`. Szczegóły i rozdział odpowiedzialności baz: [docs/SQLITE_STORAGE.md](docs/SQLITE_STORAGE.md).

Szczegółowa mapa badań nad modelami ekonomicznymi, kalibracją prognoz, ryzykiem i rotacją kapitału znajduje się w [mapie dalszego rozwoju ekonomicznego](docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md).

## Najważniejsze narzędzia CLI

- `python tools/market_flipper.py scan` — GET-only skan Market Flippera; opcjonalnie `--discord`.
- `python tools/market_flipper.py journal ...` — lokalny dziennik ręcznych ofert.
- `python tools/fetch_crafting_snapshot.py` — pobranie ksiąg potrzebnych do katalogu receptur.
- `python tools/crafting_arbitrage.py --snapshot SNAPSHOT.json` — offline ranking receptur, opcjonalnie `--sensitivity` i `--json`.
- `python tools/run_crafting_alert.py` — analiza V3.1 i jawny raport Discord; `--dry-run` nie wykonuje HTTP ani webhooka.
- `python tools/analyze_flipper_thresholds.py` — offline analiza wielu migawek Market Flippera.
- `python tools/analyze_market_history_trends.py --input HISTORY.csv.gz --output-dir REPORT` — offline analiza historii; opcjonalny Polars instalowany przez `pip install -r requirements-offline.txt`.
- `python tools/replay_market_ranking.py` — offline replay rankingu i eksperymentalna analiza głębokości.
- `python tools/capture_market_depth_snapshot.py` / `python tools/analyze_market_depth_pilot.py` — zbieranie i offline analiza snapshotów depth.

Pełny wykaz pozostałych skryptów (replay, probe API, enrichment CSV, analiza historii i audyt read-only) opisuje [docs/SCRIPT_SPECIFICATIONS.md](docs/SCRIPT_SPECIFICATIONS.md).

Handel pozostaje ręczny. Widoczna księga jest pojedynczą obserwacją, a nie gwarancją fillu. Wynik 7-dniowego pilotażu market-depth pozostaje **NO-GO** dla zmian produkcyjnego rankingu i progu 8%.

## Zmienne środowiskowe

Dokumentacja wymienia wyłącznie nazwy; wartości webhooków i URL-i push pozostają poza repozytorium:

- `DISCORD_WEBHOOK_URL`
- `DISCORD_CRAFTING_WEBHOOK_URL`
- `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`
- `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`
- `MIN_PROFIT_MARGIN_PCT`
- `MIN_BUY_PRICE`
- `MIN_DAILY_VOLUME`
- `MEGA_FLIP_MARGIN_PCT`

## Testy i jakość

Podstawowa komenda regresji:

```bash
python -m unittest discover -s tests -v
```

Aktualny wynik wykonania CI, coverage i stan bramek są raportowane w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Pełne bramki, wersje narzędzi i ograniczenia formatowania opisuje [AGENTS.md](AGENTS.md).

```bash
python -m unittest discover -s tests -v
ruff check --output-format=github .
ruff check --extend-select S,SIM,C4 idleclans_market_flipper tools
ruff check --extend-select SIM,C4 tests
mypy --ignore-missing-imports idleclans_market_flipper tools
vulture idleclans_market_flipper tools --min-confidence 80
xenon --max-absolute C --max-modules B --max-average B idleclans_market_flipper tools/market_flipper.py
pip-audit -r requirements.txt
coverage run --branch -m unittest discover -s tests -v
coverage report --include="idleclans_market_flipper/*" --fail-under=90
python -m py_compile market_scanner.py analyze_market_trends.py tools/market_flipper.py idleclans_market_flipper/*.py
```
