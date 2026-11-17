# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-17  
**Aktualny `main`:** `09fce9fba50645894614a4d92a60cc2eab7f617b`  
**Wdrożenie tego SHA:** potwierdzone przez GitHub Actions run [#455](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43955809299)  
**Źródło prawdy:** wyłącznie ten dokument. Szczegóły interfejsów i zachowania skryptów znajdują się w [specyfikacji skryptów](docs/SCRIPT_SPECIFICATIONS.md).

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| HEAD | `09fce9fba50645894614a4d92a60cc2eab7f617b` |
| Commit | `feat(crafting): compare expanded and direct arbitrage paths (#72)` |
| Otwarte Pull Requesty | 0, stan sprawdzony 2026-11-17 |
| PR #71 | Scalony squash |
| PR #72 | Scalony squash |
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
main
```

## 2. CI i wdrożenie

### CI dla nowego `main`

- [Run #454](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43954901894), zdarzenie `push`.
- SHA: `09fce9fba50645894614a4d92a60cc2eab7f617b`.
- Wynik: **success**.
- Testy: **388 unittest**.
- Coverage pakietu `idleclans_market_flipper/*`: **96%**.
- Wszystkie aktywne bramki: pip-audit, Ruff, rozszerzone Ruff S/SIM/C4, mypy, vulture, Xenon, unittest, coverage i py_compile — PASS.

### Potwierdzenie wdrożenia

[Run #455](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43955809299), uruchomiony przez `workflow_dispatch` dla tego samego SHA, zakończył się **success** 2026-11-16.

Wszystkie joby zakończyły się sukcesem:

- `Lint, tests and syntax` — 388 testów, coverage 96%;
- `Safe SSH connectivity test`;
- `Deploy tested main to VPS`;
- `Read-only scanner state audit`;
- `Read-only post-deploy and historical-data audit`.

Log deployu potwierdza instalację przetestowanego skanera, analizatora, pakietu Market Flipper oraz czterech plików runtime Crafting (trzy skrypty z `tools/` i katalog receptur). Mechanizm wdrożenia tworzy backup kodu i bazy SQLite do audytu; wdrożenie nie zapisuje ani nie odtwarza zawartości aktywnej bazy. Szczegóły implementacji pozostają w workflow, który jest chronionym elementem operacyjnym.

### Obserwacje z audytu read-only

Joby audytowe zakończyły się sukcesem, ale analiza istniejących logów wykazała wpisy błędów sieciowych dotyczących PUSH do Uptime Kuma: 49 wpisów kategorii `error_network` w logu skanera oraz 46 w logu analizatora; dodatkowo wykryto 10 ostrzeżeń w logu analizatora. Analizator nie rozpoznał timestampów w badanych liniach. Są to wpisy z logów zastanych podczas audytu, a nie potwierdzenie bieżącej awarii po wdrożeniu. Wymagają osobnej obserwacji łączności i kolejnych logów.

Kontrola stanu skanera nie zaobserwowała pasującego procesu w chwili próbkowania; kontrola tożsamości użytkownika cron przeszła. Brak procesu w pojedynczej chwili nie jest samodzielnym dowodem awarii zadania cyklicznego.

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

- Ostatni pełny zestaw: **388 testów unittest**, coverage **96%** pakietu `idleclans_market_flipper/*`.
- Blokujące narzędzia CI: `pip-audit`, Ruff, Ruff S/SIM/C4, `mypy`, `vulture`, `xenon`, `unittest`, Coverage.py i `py_compile`.
- Coverage CI egzekwuje minimum 90% dla `idleclans_market_flipper/*`.
- Ruff format check jest raportem informacyjnym; nie uruchamiać globalnego formatowania bez osobnej zgody.
- Zależności produkcyjne znajdują się w `requirements.txt`; narzędzia deweloperskie CI są instalowane osobno.
- Nazwy zmiennych środowiskowych rozpoznawanych przez projekt: `DISCORD_WEBHOOK_URL`, `DISCORD_CRAFTING_WEBHOOK_URL`, `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`, `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`, `MIN_PROFIT_MARGIN_PCT`, `MIN_BUY_PRICE`, `MIN_DAILY_VOLUME`, `MEGA_FLIP_MARGIN_PCT`. Dokumentacja nie zawiera wartości sekretów.

Podstawowa komenda regresji: `python -m unittest discover -s tests -v`. Pełny zestaw komend CI znajduje się w [AGENTS.md](AGENTS.md).

## 7. Następny punkt pracy

1. Monitorować kolejne logi PUSH do Uptime Kuma i rozstrzygnąć, czy wpisy z audytu #455 były przejściowe czy nadal występują.
2. Rozwijać analizę ręcznie rejestrowanych cykli BUY → SELL w Market Flipperze; wnioski o czasie i rotacji wyciągać wyłącznie z kompletnych zdarzeń.
3. Rozwijać raportowanie Crafting Arbitrage (bogatszy format Discord i obsługa wielu wielkości partii) bez automatycznego handlu.
4. Nie zmieniać rankingu produkcyjnego ani progu 8% bez nowego eksperymentu i osobnej zgody operatora.

## 8. Dokumenty referencyjne

- [Kontrakt operacyjny agenta](AGENTS.md)
- [Plan dalszej realizacji](PLAN_REALIZACJI.md)
- [Specyfikacja skryptów](docs/SCRIPT_SPECIFICATIONS.md)
- [Instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md)
- [Projekt i ograniczenia Market Flipper](docs/MARKET_FLIPPER_DESIGN.md)
- [Kontrakt API rynku](docs/MARKET_API_CONTRACT.md)
- [Katalog receptur](docs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)
