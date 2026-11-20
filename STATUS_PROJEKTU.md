# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-20  
**Kod `main` po merge PR #82:** `b7fcfee2a5503e35b91b26bc3c2e493b3f30507d`  
**Ostatni potwierdzony CI:** PR #82, run #628 — success; 552 unittest, pytest, coverage 97%.  
**Ostatnie wdrożenie zgłoszone przez operatora:** SHA `888a8413a6eee36cacb53f9bd007658935a46aad`, 2026-11-20 18:18; według raportu operatora deploy pominął pliki HELM. Poprawka pipeline'u jest scalona, ale po PR #82 nie wykonano kolejnego deployu.  
**Źródło prawdy:** wyłącznie ten dokument. Szczegóły interfejsów i zachowania skryptów znajdują się w [specyfikacji skryptów](docs/SCRIPT_SPECIFICATIONS.md).

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| HEAD kodu po PR #82 | `b7fcfee2a5503e35b91b26bc3c2e493b3f30507d` |
| Commit | `fix(deploy): include HELM dashboard assets and runtime (#82)` |
| Otwarte Pull Requesty | 0 po merge PR #82, sprawdzono 2026-11-20 |
| PR #71 | Scalony squash |
| PR #72 | Scalony squash |
| PR #80 | Scalony squash — Actionable TOP-5 Crafting Alert, wspólny cache WAL i limiter 45 req/min |
| PR #81 | Scalony squash — prywatny dashboard HELM, konta 6+3+3, ledger i telemetry; merge `888a8413a6eee36cacb53f9bd007658935a46aad` |
| PR #82 | Scalony squash — pipeline synchronizuje pliki HELM, instaluje zależności do venv i dopasowuje jednostkę systemd; merge `b7fcfee2a5503e35b91b26bc3c2e493b3f30507d` |
| Aktywne branche | 8, lista poniżej |

### Ostatnie scalenia

| PR | Zakres | Stan | Commit scalający |
|---|---|---|---|
| [#71](https://github.com/skippy91-pl/idleclans-market-scanner/pull/71) | Poprawki audytu Crafting Arbitrage: walidacja, Decimal, cache, walidacja parametrów | Scalony 2026-11-16 | `3e1e4bd50966b77772792b2bc16451e9d73d7d7f` |
| [#72](https://github.com/skippy91-pl/idleclans-market-scanner/pull/72) | Niezależna wycena ścieżek produkcji `expanded` i `direct`, wybór ścieżki, agregacja grafu DAG | Scalony 2026-11-16 | `09fce9fba50645894614a4d92a60cc2eab7f617b` |

Po scaleniu usunięto branche `fix/crafting-arbitrage-audit` i `feat/value-add-path-comparison`.

### Aktywne branche sprawdzone na GitHub

```text
docs/api-contract-and-fixtures-2026-10-25
docs/status-sync-and-repair-strategy-2026-10-25
feat/full-crafting-recipe-catalog
feat/full-verified-crafting-catalog
feat/market-api-contract-2026-10-25
feat/offline-economic-report-2026-10-28
fix/deploy-rollback-guard
feat/stage4-helm-dashboard
main
```

## 2. CI i wdrożenie

### CI dla aktualnego kodu

- Bazowy `main` po scaleniu PR #82: `b7fcfee2a5503e35b91b26bc3c2e493b3f30507d`.
- PR #81: [run #623](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44771917664) — success; 552 unittest, pytest, statyczne bramki, coverage 97%.
- PR #82: [run #628](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44783427768) — success; 552 unittest, pytest, Ruff/security, mypy, vulture, Xenon, pip-audit, coverage 97%, py_compile.
- Wdrożenie zgłoszone na 2026-11-20 18:18 dotyczyło wcześniejszego kodu `888a841` i według raportu operatora pominęło pliki HELM przez selektywną listę ścieżek.
- PR #82 uzupełnia stage, backup, instalację, rollback i zależności. Deploy po scaleniu PR #82 **nie został uruchomiony**; job `deploy` wymaga jawnego `workflow_dispatch` z potwierdzeniem operatora.
- W ramach tej poprawki nie wykonano SSH ani zdalnej inspekcji `.env`, właściciela `/var/lib/idleclans` lub stanu systemd.

### HELM — stan po scaleniu

- PR #81 jest scalony. Dashboard, moduły `tools/helm_dashboard*.py`, `tools/helm.html`, rozszerzenia ledgeru w pakiecie oraz `deploy/helm-dashboard.service` znajdują się na `main`.
- PR #82 jest scalony. Jawny deploy synchronizuje pliki HELM i `requirements.txt`, instaluje wymagania do istniejącego `/home/ubuntu/my_project/venv` i wykonuje import-smoke-test bez uruchamiania serwera.
- Jednostka używa katalogu projektu, istniejącego venv i `/home/ubuntu/my_project/.env`. Pipeline tylko kopiuje jednostkę do `deploy/`; nie instaluje jej do systemd i nie uruchamia.
- Weryfikacja wartości produkcyjnego `.env` oraz właściciela `/var/lib/idleclans` pozostaje do wykonania na VPS przed aktywacją usługi.
- Nie zmieniono UFW, Oracle Security List, Tailscale ACL, crona, baz danych ani istniejących usług.
### Ostatnie potwierdzone wdrożenie — historyczne

Run #455 (2026-11-16) zakończył się sukcesem dla SHA `09fce9fba50645894614a4d92a60cc2eab7f617b`. Potwierdzenie obejmowało testy, bezpieczny test SSH, wdrożenie, audyt stanu skanera i audyt danych historycznych. To potwierdzenie nie obejmuje późniejszych zmian z PR #80.

## 3. Architektura i decyzje produkcyjne

Repozytorium zawiera trzy główne obszary:

1. **Market Scanner** — `market_scanner.py`, tryb utrzymaniowy. Ranking produkcyjny i próg marży **8%** pozostają bez zmian.
2. **Trend Analyzer** — `analyze_market_trends.py`, tryb utrzymaniowy; analizuje historię cen i publikuje raporty.
3. **Market Flipper** — niezależny pakiet `idleclans_market_flipper/`, skan GET-only, analiza głębokości, opcjonalne powiadomienia oraz lokalny dziennik ręcznych ofert.

Handel pozostaje ręczny. Żaden moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert w grze.

### Niezmienne ograniczenia

- Nie zmieniać rankingu produkcyjnego ani progu marży 8% bez odrębnej, jawnej decyzji operatora.
- 7-dniowy pilotaż market-depth ma werdykt **NO-GO** dla zmian produkcyjnego rankingu/progów. Samo scalenie narzędzi eksperymentalnych nie odwraca tego werdyktu.
- Dane księgi są pojedynczą obserwacją. Nie są gwarancją fillu, kolejki FIFO, ETA ani prawdopodobieństwa realizacji.
- `idleclans_market_flipper/api.py` pozostaje GET-only.
- Nie commitować baz SQLite, logów, snapshotów, surowych odpowiedzi API, sekretów ani artefaktów runtime.

## 4. Crafting Arbitrage — bieżąca implementacja na main

### Katalog receptur

`data/crafting_recipes.json` ma `schema_version: 1` i zawiera **168 receptur** z sześciu grup:

| Grupa | Liczba |
|---|---:|
| Carpentry | 11 |
| Smithing | 74 |
| Crafting | 34 |
| Brewing | 11 |
| Cooking | 26 |
| ItemCreation | 12 |
| **Razem** | **168** |

Pochodzenie danych, reguły kwalifikacji i ograniczenia katalogu opisuje [docs/crafting-recipe-catalog.md](docs/crafting-recipe-catalog.md).

### Model wyceny V3 / V3.1 oraz ścieżki produkcji

- `crafting_recipes.py` definiuje niemutowalne modele receptur, waliduje unikalność ID i nazw wyników, wartości wejść oraz acykliczność grafu receptur.
- `_expanded_recipe_plan` buduje plan osiągalnego grafu DAG. Zapotrzebowanie wspólnych półproduktów i powtarzających się pozycji jest agregowane przed zaokrągleniem liczby craftów; każdy węzeł pośredni jest zaokrąglany do pełnej partii po zebraniu zapotrzebowania od wszystkich rodziców.
- **expanded** kupuje wyłącznie surowe liście grafu. Czas i opłaty są sumowane dla wszystkich etapów, z uwzględnieniem wielkości partii oraz `output_qty`.
- **direct** kupuje bezpośrednie składniki końcowej receptury (w tym półprodukty jako gotowe towary). Czas i opłaty obejmują tylko końcowy etap.
- Każda ścieżka ma niezależne wymagania, sweep ASK/BID i limit widocznej płynności. Model nie tworzy ścieżki hybrydowej.
- `path_mode="auto"` porównuje wykonalne ścieżki instant według GP/h, a następnie zysku netto. `expanded` i `direct` wymuszają pojedynczą ścieżkę. Parametr `expand_intermediates` w trybie auto rozstrzyga wyłącznie dokładny remis.
- `CraftingArbitrageResult.feasible` oznacza pełne pokrycie koszyka wejściowego i produktu wyjściowego przez widoczną księgę. Nie oznacza dodatniego zysku.
- Dla czasu craftingu równego zero GP/h pozostaje `None` (`n/d`), a nie nieskończonością.
- V3.1 używa pięciu scenariuszy: baza, ASK składników +5%, ASK składników +10%, produkt −10%, stres łączony (+10% wejścia / −10% wyjścia). Receptura jest odporna tylko wtedy, gdy wszystkie scenariusze są wykonalne i mają dodatni zysk netto.

Publiczne funkcje `evaluate_recipe(...)` i `evaluate_recipes(...)` udostępniają `path_mode`. Obecne CLI `tools/crafting_arbitrage.py` nie ma flagi `--path-mode`; jego `--mode` wybiera wariant wykonania `instant`/ `passive`/ `both`, a nie ścieżkę produkcji.

### Moduły i skrypty

Pełne argumenty, formaty wejścia/wyjścia, tryby sieciowe i przykłady komend są w [docs/SCRIPT_SPECIFICATIONS.md](docs/SCRIPT_SPECIFICATIONS.md).

## 5. Kontrakty Market Flipper

- `api.py` pobiera ustawienia rynku, metadane przedmiotów, aktywność i głębokość księgi żądaniami GET.
- `core.py` rozdziela `reference_prices` (potencjał pasywny Top 1) od `execution_feasibility` (pokrycie ilości przez widoczne poziomy).
- `priority_passive` przesuwa BUY do `best_bid + undercut_ticks` i SELL do `best_ask - undercut_ticks`, o ile poziom pozostaje pasywny i nie przecina spreadu. Domyślne CLI to 1 tick; 0 wyłącza ten wariant.
- PnL sweepu jest nieznany, jeżeli widoczna głębokość nie pokrywa pełnej ilości po obu stronach. Nie imputować brakujących poziomów.
- `discord.py` wysyła tylko jawnie uruchomione rekomendacje/ostrzeżenia, nie zlecenia.
- `notification_state.py` przechowuje stan deduplikacji niezależnie per `(item_id, quantity)`. Cooldown i baseline przesuwają się dopiero po skutecznym POST.
- `journal.py` zapisuje ręcznie obserwowane oferty, partial fille, zmiany, anulowania, zakończenia i faktyczne rozliczenie złota. Nie zapisuje symulowanych filli.

## 6. Jakość, testy i konfiguracja

- Ostatni znany baseline przed PR #80: **388 testów unittest**, coverage **96%**. Zmiany PR #80 miały osobny przebieg CI #605 zakończony sukcesem; nie przypisujemy starej liczby testów nowemu SHA bez raportu z tego runu.
- Blokujące narzędzia CI: `pip-audit`, Ruff, Ruff S/SIM/C4, `mypy`, `vulture`, `xenon`, `unittest`, Coverage.py i `py_compile`.
- Coverage CI egzekwuje minimum 90% dla `idleclans_market_flipper/*`.
- Ruff format check jest raportem informacyjnym; nie uruchamiać globalnego formatowania bez osobnej zgody.
- Zależności produkcyjne znajdują się w `requirements.txt`; narzędzia deweloperskie CI są instalowane osobno.
- Nazwy zmiennych środowiskowych rozpoznawanych przez projekt: `DISCORD_WEBHOOK_URL`, `DISCORD_CRAFTING_WEBHOOK_URL`, `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`, `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`, `MIN_PROFIT_MARGIN_PCT`, `MIN_BUY_PRICE`, `MIN_DAILY_VOLUME`, `MEGA_FLIP_MARGIN_PCT`. Dokumentacja nie zawiera wartości sekretów.

Podstawowa komenda regresji: `python -m unittest discover -s tests -v`. Pełny zestaw komend CI znajduje się w [AGENTS.md](AGENTS.md).

## 7. Następny punkt pracy

1. **HELM — deploy i aktywacja:** po scaleniu PR #82 uruchomić jawny deploy `workflow_dispatch` z potwierdzeniem operatora, aby zsynchronizować pliki i wymagania. Następnie sprawdzić `.env`, właściciela `/var/lib/idleclans` i aktywność Tailscale, zainstalować jednostkę oraz wykonać `systemctl enable --now helm-dashboard.service`.
2. Potwierdzić lokalny RSS procesu HELM (cel <60 MB) i dostęp z urządzenia operatora w tailnecie.
3. Utrzymać działanie CLI Crafting Alert i Market Flipper niezależnie od procesu dashboardu.
4. Nie zmieniać rankingu produkcyjnego ani progu 8% bez nowego eksperymentu i osobnej zgody operatora.
## 8. Dokumenty referencyjne

- [Kontrakt operacyjny agenta](AGENTS.md)
- [Plan dalszej realizacji](PLAN_REALIZACJI.md)
- [Specyfikacja skryptów](docs/SCRIPT_SPECIFICATIONS.md)
- [Instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md)
- [Projekt i ograniczenia Market Flipper](docs/MARKET_FLIPPER_DESIGN.md)
- [Kontrakt API rynku](docs/MARKET_API_CONTRACT.md)
- [HELM — dashboard i operacje](docs/HELM_DASHBOARD.md)
- [Katalog receptur](docs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)
