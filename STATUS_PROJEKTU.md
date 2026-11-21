# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-21  
**Kod `main`:** `044301072ff4bfc6c05b706c306755631bd93aaf`  
**Ostatni potwierdzony CI i deploy:** workflow [#647](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44838166497), SUCCESS; 565 testów unittest, pytest, coverage pakietu Market Flipper 97%, wszystkie bramki statyczne i składniowe zakończone sukcesem.  
**Wdrożony SHA:** `044301072ff4bfc6c05b706c306755631bd93aaf`; job wdrożeniowy oraz audyty read-only zakończone sukcesem.  
**HELM systemd:** pliki dashboardu i jednostki zostały wdrożone/skopiowane, ale jednostka `helm-dashboard.service` została wyłącznie przygotowana w katalogu projektu. Workflow jawnie nie instalował jej w systemd ani nie uruchamiał. Aktywność usługi, dostęp z tailnetu i RSS pozostają niepotwierdzone.  
**Otwarte Pull Requesty:** 0 (sprawdzone 2026-11-21).  
**Źródło prawdy:** wyłącznie ten dokument. Szczegóły interfejsów i zachowania skryptów znajdują się w [specyfikacji skryptów](docs/SCRIPT_SPECIFICATIONS.md).

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| Aktualny HEAD | `044301072ff4bfc6c05b706c306755631bd93aaf` |
| Ostatni commit | `hotfix(helm): bound crafting C-lite optimization to depth breakpoints (#86)` |
| Otwarte Pull Requesty | 0 |
| Ostatni scalony PR | #86 |
| Ostatni deploy potwierdzony w GitHub Actions | run #647, SHA zgodny z aktualnym `main` |

### Ostatnie scalenia

| PR | Zakres | Stan / commit |
|---|---|---|
| [#80](https://github.com/skippy91-pl/idleclans-market-scanner/pull/80) | Actionable TOP-5 Crafting Alert, wspólny szybki skan i cache WAL, limiter żądań | Scalony; `9c981d3096b693d105005d7f6dceaa35a4219ccf` |
| [#81](https://github.com/skippy91-pl/idleclans-market-scanner/pull/81) | Prywatny dashboard HELM, konta 6+3+3, ledger i telemetry | Scalony; `888a8413a6eee36cacb53f9bd007658935a46aad` |
| [#82](https://github.com/skippy91-pl/idleclans-market-scanner/pull/82) | Naprawa pipeline'u wdrożeniowego: pliki HELM, zależności runtime, rollback i synchronizacja jednostki | Scalony; `b7fcfee2a5503e35b91b26bc3c2e493b3f30507d` |
| [#83](https://github.com/skippy91-pl/idleclans-market-scanner/pull/83) | Rzeczywisty koszt zakupu w ledgerze, addytywna migracja SQLite, kolejność kart i telemetria czasu skanu | Scalony; `6d521dcd1b828217e914974710f79e60df470b6d` |
| [#84](https://github.com/skippy91-pl/idleclans-market-scanner/pull/84) | Dobór optymalnej, rentownej ilości dla kart okazji | Scalony; `499e941f0d34fa4772317d363af7426e820ef802` |
| [#85](https://github.com/skippy91-pl/idleclans-market-scanner/pull/85) | Zakładka Skarbiec Skippy'ego i endpoint analityki zamkniętych cykli | Scalony; `a440d03ee651eb88809d4bb5161b189e8dd29bc5` |
| [#86](https://github.com/skippy91-pl/idleclans-market-scanner/pull/86) | Optymalizacja C-lite przez granice głębokości rynku zamiast liniowego sweepu ilości | Scalony; `044301072ff4bfc6c05b706c306755631bd93aaf` |

Listę starych branchy pominięto celowo: nie jest źródłem bieżącego statusu i szybko się dezaktualizuje.

## 2. CI i wdrożenie

### Ostatni potwierdzony przebieg

Workflow [#647](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44838166497) uruchomiono przez `workflow_dispatch` dla `main` i SHA `044301072ff4bfc6c05b706c306755631bd93aaf`. Zakończył się sukcesem 2026-11-20 23:41 UTC (2026-11-21 00:41 CET).

Wszystkie pięć jobów zakończyło się sukcesem:

1. **Lint, tests and syntax** — pip-audit, Ruff, kontrole bezpieczeństwa i uproszczeń, mypy, vulture, Xenon, testy unittest, pytest, coverage i py_compile.
2. **Safe SSH connectivity test** — potwierdzono bezpieczne połączenie i katalog projektu, bez zmian na serwerze w tym jobie.
3. **Read-only post-deploy and historical-data audit** — kontrola źródeł po wdrożeniu i audyt danych historycznych wyłącznie do odczytu.
4. **Read-only scanner state audit** — kontrola metadanych stanu bez ujawniania wartości i bez zapisu.
5. **Deploy tested main to VPS** — przygotowanie release'u, backup i instalacja kodu z mechanizmem rollbacku.

Wyniki bramek CI:

- `unittest`: **565 testów**, wynik OK;
- `pytest`: SUCCESS;
- coverage pakietu `idleclans_market_flipper/*`: **97%** (wymagane minimum 90%);
- Ruff, dodatkowe kontrole S/SIM/C4, mypy, vulture, Xenon, pip-audit i py_compile: SUCCESS.

### Zakres wdrożenia i ograniczenia

- Wdrożono kod skanera, analizatora, pakiet Market Flipper, narzędzia Crafting, zależności z `requirements.txt`, moduły HELM, `tools/helm.html` oraz plik jednostki `deploy/helm-dashboard.service`.
- Zależności runtime zainstalowano w istniejącym środowisku projektu.
- Kontrola po wdrożeniu i audyty read-only zakończyły się sukcesem.
- **Jednostka systemd HELM nie została zainstalowana ani uruchomiona.** Log wdrożenia jawnie raportuje, że plik jednostki został tylko przygotowany w katalogu projektu.
- Przed aktywacją HELM operator musi sprawdzić konfigurację środowiska, prawa dostępu do lokalnych baz i katalogów oraz poprawność adresu Tailscale. Dopiero potem może osobno zainstalować jednostkę i uruchomić usługę.
- Nie ma potwierdzonego pomiaru RSS procesu HELM ani testu dostępności dashboardu z urządzenia operatora.
- Workflow wykonał backup bazy i kontrolę integralności SQLite; wdrożeniowy skrypt nie modyfikuje aktywnej bazy aplikacyjnej.
- Nie zmieniono UFW, Oracle Security List, Tailscale ACL, crona ani istniejących jednostek systemd.

### Dodatkowa automatyzacja market-depth

Workflow [Market depth pilot run #438](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44878261341) zakończył się sukcesem 2026-11-21. Jest to wynik wykonania automatyzacji, a nie nowy raport końcowy eksperymentu. Wiążący wynik siedmiodniowego pilotażu nadal pozostaje **NO-GO** dla zmian produkcyjnego rankingu i progów; szczegóły są w [raporcie końcowym](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md).

## 3. Architektura i decyzje produkcyjne

Repozytorium zawiera cztery współpracujące, ale logicznie odseparowane obszary:

1. **Market Scanner** — `market_scanner.py`, tryb utrzymaniowy. Produkcyjny ranking i próg marży **8%** pozostają bez zmian.
2. **Trend Analyzer** — `analyze_market_trends.py`, tryb utrzymaniowy; analizuje historię cen i publikuje raporty.
3. **Market Flipper i Crafting Arbitrage** — niezależne narzędzia analityczne w `idleclans_market_flipper/`, skan GET-only, analiza głębokości, Crafting V3/V3.1, opcjonalne powiadomienia i lokalny dziennik ręcznych ofert.
4. **HELM** — prywatny dashboard FastAPI, lokalny ledger cykli, konta/budżety, dane skanów i telemetry oraz analityka zrealizowanych transakcji.

Handel pozostaje ręczny. Żaden moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert w grze.

### Niezmienne ograniczenia

- Nie zmieniać produkcyjnego rankingu ani progu marży 8% bez odrębnej, jawnej decyzji operatora.
- Siedmiodniowy pilotaż market-depth ma werdykt **NO-GO** dla zmian produkcyjnego rankingu i progów. Samo scalenie narzędzi eksperymentalnych ani kolejny udany run automatyzacji nie odwracają tego werdyktu.
- Dane księgi są pojedynczą obserwacją. Nie są gwarancją fillu, kolejki FIFO, ETA ani prawdopodobieństwa realizacji.
- `idleclans_market_flipper/api.py` pozostaje GET-only.
- Powiadomienia Discord są osobną, jawną akcją; nie są operacją handlową.
- Nie commitować baz SQLite, logów, snapshotów, surowych odpowiedzi API, sekretów ani artefaktów runtime.

## 4. HELM — stan funkcjonalny

### Funkcje scalone na main

- Prywatny, jednoprocesowy dashboard FastAPI z responsywnym interfejsem HTML/CSS/JS, bez Node.js, bundlera i CDN.
- Bind serwera i kontrola klienta ograniczone do adresów tailnetu Tailscale. Sam adres tailnetu nie zastępuje ACL.
- Widoki **Okazje & sizing**, **Ledger cykli**, **Status & telemetry**, **Konta & budżety** i **Skarbiec Skippy'ego**.
- Osobny zapis wyników skanów, budżetów i slotów kont; odczyt telemetryczny cache i historii jest read-only.
- Ręczne tworzenie i zamykanie cykli z faktycznym przychodem netto oraz faktycznym kosztem zakupu.
- Skarbiec Skippy'ego korzysta z `GET /api/analytics`, filtrów okresu i konta, agreguje zamknięte cykle `CLOSED_FULL` i `CLOSED_PARTIAL`, a stany `ACTIVE` i `SKIPPED` raportuje oddzielnie.
- Finansowe agregacje endpointu analitycznego używają `Decimal`; wykresy są renderowane lokalnie jako inline SVG.
- Karty mogą pokazywać `max_qty` (największą ilość mieszczącą się w budżecie i widocznej głębokości) oraz `optimal_qty` (ilość z najwyższym ściśle dodatnim zyskiem netto po podatku). Gdy brak rentownej ilości, optimum wynosi 0 i rezerwacja jest wyłączona.
- C-lite dla Market Flipper szuka optimum na granicach poziomów ASK/BID. C-lite dla Craftingu używa granic skumulowanej głębokości wejść i wyjścia; progi ilości składników mapuje na liczbę craftów przez wyszukiwanie binarne, z uwzględnieniem zaokrągleń pośrednich ścieżki `expanded`. Zamiast liniowo przeliczać każdą ilość, ocenia punkty załamania. Test dla ilości 150 000 potwierdza optimum na granicy księgi i maksymalnie 24 wywołania quote.
- Zwykły GET dashboardu i polling nie odpytują API gry. Ręczne odświeżenie uruchamia istniejące programy CLI, sekwencyjnie, z limitem wspólnych żądań i bez automatycznego handlu.

### Granice wdrożenia

Kod HELM znajduje się na `main` i został uwzględniony w deployu run #647. **Nie oznacza to aktywnej usługi systemd.** Workflow skopiował plik jednostki do katalogu projektu, ale nie instalował go do systemd i nie uruchamiał. Weryfikacja konfiguracji hosta, Tailscale ACL, uprawnień do baz, aktywacji jednostki i pomiaru RSS pozostaje zadaniem operatora.

Szczegóły architektury, endpointów i konfiguracji są w [docs/HELM_DASHBOARD.md](docs/HELM_DASHBOARD.md).

## 5. Crafting Arbitrage — implementacja na main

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
- C-lite HELM korzysta z tych samych ścieżek wyceny, ale dobór kandydatów do optymalizacji ilości jest ograniczony do punktów załamania widocznej głębokości.

Publiczne funkcje `evaluate_recipe(...)` i `evaluate_recipes(...)` udostępniają `path_mode`. Obecne CLI `tools/crafting_arbitrage.py` nie ma flagi `--path-mode`; jego `--mode` wybiera wariant wykonania `instant`/ `passive`/ `both`, a nie ścieżkę produkcji.

## 6. Kontrakty Market Flipper

- `api.py` pobiera ustawienia rynku, metadane przedmiotów, aktywność i głębokość księgi żądaniami GET.
- `core.py` rozdziela `reference_prices` (potencjał pasywny Top 1) od `execution_feasibility` (pokrycie ilości przez widoczne poziomy).
- `priority_passive` przesuwa BUY do `best_bid + undercut_ticks` i SELL do `best_ask - undercut_ticks`, o ile poziom pozostaje pasywny i nie przecina spreadu. Domyślne CLI to 1 tick; 0 wyłącza ten wariant.
- PnL sweepu jest nieznany, jeżeli widoczna głębokość nie pokrywa pełnej ilości po obu stronach. Nie imputować brakujących poziomów.
- `discord.py` wysyła tylko jawnie uruchomione rekomendacje/ostrzeżenia, nie zlecenia.
- `notification_state.py` przechowuje stan deduplikacji niezależnie per `(item_id, quantity)`. Cooldown i baseline przesuwają się dopiero po skutecznym POST.
- `journal.py` zapisuje ręcznie obserwowane oferty, partial fille, zmiany, anulowania, zakończenia i faktyczne rozliczenie złota. Nie zapisuje symulowanych filli.

## 7. Jakość, testy i konfiguracja

- Ostatni potwierdzony pełny przebieg CI to run #647: 565 testów unittest, pytest SUCCESS, 97% coverage pakietu `idleclans_market_flipper/*`.
- Blokujące narzędzia CI: `pip-audit`, Ruff, Ruff S/SIM/C4, `mypy`, `vulture`, `xenon`, `unittest`, Coverage.py i `py_compile`.
- Coverage CI egzekwuje minimum 90% dla `idleclans_market_flipper/*`.
- Ruff format check jest raportem informacyjnym; nie uruchamiać globalnego formatowania bez osobnej zgody.
- Zależności produkcyjne znajdują się w `requirements.txt`; narzędzia deweloperskie CI są instalowane osobno.
- Nazwy zmiennych środowiskowych rozpoznawanych przez skanery: `DISCORD_WEBHOOK_URL`, `DISCORD_CRAFTING_WEBHOOK_URL`, `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`, `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`, `MIN_PROFIT_MARGIN_PCT`, `MIN_BUY_PRICE`, `MIN_DAILY_VOLUME`, `MEGA_FLIP_MARGIN_PCT`.
- HELM rozpoznaje: `HELM_BIND_HOST`, `HELM_PORT`, `HELM_BASE_URL`, `HELM_DB_PATH`, `HELM_JOURNAL_DB_PATH`, `IDLECLANS_CACHE_DB`, `MARKET_HISTORY_DB_PATH`, `HELM_SKIP_AFTER_HOURS`, `HELM_SYSTEMD_UNITS`.
- Dokumentacja wymienia nazwy zmiennych, nigdy ich wartości.

Podstawowa komenda regresji: `python -m unittest discover -s tests -v`. Pełny zestaw komend CI znajduje się w [AGENTS.md](AGENTS.md).

## 8. Następny punkt pracy

1. **HELM — aktywacja i odbiór operacyjny:** operator weryfikuje docelowy plik środowiskowy, uprawnienia do katalogów/baz, Tailscale ACL i konfigurację jednostki. Następnie osobno instaluje i uruchamia usługę. Po aktywacji sprawdzić dostęp z urządzenia operatora oraz zmierzyć RSS; limit <60 MB jest celem projektowym, nie zmierzonym wynikiem.
2. **Market Flipper — walidacja realizacji:** uzupełniać kompletne ręcznie rejestrowane cykle BUY → SELL, w tym partial fille, zmianę ceny, anulowania, faktyczny koszt zakupu i wpływ netto. Obliczenia PnL i czasu slotów opierać na zamkniętych, zbilansowanych cyklach.
3. **Crafting Arbitrage — raporty:** rozważyć dalsze ulepszenia embedu Discord oraz raportowanie wielu wielkości partii; zachować wycenę na rzeczywistych poziomach i oznaczanie niekompletnej płynności.
4. **Uptime Kuma:** kontynuować obserwację logów PUSH/timeout. Historyczne wpisy z wcześniejszych audytów nie są same w sobie dowodem aktualnej awarii.
5. Nie zmieniać rankingu produkcyjnego ani progu 8% bez prerejestrowanego eksperymentu, niezależnej oceny i osobnej zgody operatora.

## 9. Dokumenty referencyjne

- [Kontrakt operacyjny agenta](AGENTS.md)
- [Plan dalszej realizacji](PLAN_REALIZACJI.md)
- [Specyfikacja skryptów](docs/SCRIPT_SPECIFICATIONS.md)
- [HELM — dashboard i operacje](docs/HELM_DASHBOARD.md)
- [Instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md)
- [Projekt i ograniczenia Market Flipper](docs/MARKET_FLIPPER_DESIGN.md)
- [Kontrakt API rynku](docs/MARKET_API_CONTRACT.md)
- [Katalog receptur](docs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)
