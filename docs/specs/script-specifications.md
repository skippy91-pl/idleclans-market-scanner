> **Status:** AKTUALNY  
> **Zakres:** Kontrakty wejść, CLI, wyjść i skutków ubocznych skryptów repozytorium.  
> **Ostatnia merytoryczna zmiana:** 2026-12-12
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Specyfikacja skryptów — IdleClans Market Suite

**Wersja dokumentacji:** 2026-12-12
**Zweryfikowany kod:** bazowy `main` `885cca7459211a953702684bce7720bcc543f63d`; aktualizacja zachowania Market Flipper/C-lite w Issue #154.
**Zakres:** wejścia, argumenty CLI, wyjścia, tryb sieciowy i skutki uboczne skryptów dostępnych w repozytorium.

To jest dokument techniczny interfejsów skryptów. Bieżący status, deployment i decyzje produkcyjne opisuje wyłącznie [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md). Oficjalny i kliencki kontrakt API opisuje [MARKET_API_CONTRACT.md](../api/market-api-contract.md).

## 1. Zasady wykonania i granice bezpieczeństwa

- Market Scanner i Trend Analyzer są utrzymywanymi procesami produkcyjnymi; nie zmieniać ich rankingu ani progu marży 8% bez odrębnej decyzji.
- Market Flipper oraz Crafting Arbitrage wykonują analizę danych i nie składają, nie edytują, nie anulują ani nie odbierają ofert w grze.
- Klient `idleclans_market_flipper.api` wykonuje wyłącznie GET do publicznego API rynku.
- POST do Discorda występuje wyłącznie w jawnie uruchomionych ścieżkach powiadomień (np. `--discord` lub `tools/run_crafting_alert.py` bez `--dry-run`). To nie jest operacja handlowa.
- Narzędzia opisane jako offline nie wykonują żądań HTTP i pracują na dostarczonych plikach.
- Nie commitować baz SQLite, logów, snapshotów, surowych odpowiedzi API, sekretów ani wygenerowanych archiwów.
- Pełna lista blokujących komend CI i reguły testów znajdują się w [AGENTS.md](../../AGENTS.md).

## 2. Główne programy

| Plik | Rola | Wejście i wyjście | Sieć / skutki uboczne |
|---|---|---|---|
| `market_scanner.py` | Utrzymaniowy skaner rynku i produkcyjny ranking | API rynku; zapis migawki i stanu w istniejącej bazie; raporty/powiadomienia | GET do API; opcjonalne powiadomienia Discord i Uptime Kuma; zapis do SQLite |
| `analyze_market_trends.py` | Utrzymaniowy analizator trendów cen | API rynku i historia lokalna; wykresy, raporty i zapis historii | GET do API; Discord/Uptime Kuma zgodnie z konfiguracją; zapis do SQLite |
| `tools/market_flipper.py` | CLI Market Flipper: skan i dziennik ręcznych ofert | JSON na stdout lub `--output`; lokalny SQLite journal/state | Skan GET-only; Discord POST tylko z `scan --discord`; journal offline |
| `tools/fetch_crafting_snapshot.py` | Jednorazowe pobranie ksiąg wymaganych przez katalog receptur | Katalog JSON → snapshot JSON `books` | GET-only; zapisuje wskazany plik, bez DB i webhooków |
| `tools/crafting_arbitrage.py` | Offline wycena receptur i ranking wariantów | Katalog JSON + snapshot JSON → tabela lub JSON | Offline; bez HTTP, DB i webhooków |
| `tools/run_crafting_alert.py` | Pipeline Crafting V3/V3.1 oraz raport głębokości wielopartiowej | Katalog + snapshot (lub fetch) → tekst V3.1 lub embedy Discord/stdout | GET, jeśli nie `--skip-fetch`/ `--dry-run`; Discord POST bez `--dry-run` |
| `tools/helm_dashboard.py` | Aplikacja FastAPI dashboardu HELM i wewnętrzne REST API | Lokalne bazy kont, skanów i ledgeru → JSON/HTML dashboardu | Lokalne SQLite; bez odpytywania API gry przy GET widoków |
| `tools/helm_dashboard_server.py` | Punkt wejścia serwera HELM | Konfiguracja bind/portu → proces Uvicorn | Nasłuch wyłącznie na poprawnym adresie Tailscale; odmowa startu przy braku bezpiecznego bindu |
| `tools/helm_dashboard_storage.py` | Trwały zapis kont, budżetów, slotów i wyników skanów | Dane dashboardu → osobna baza HELM | Lokalny zapis SQLite; odczyt telemetryczny cache/historii jest read-only |
| `tools/analyze_flipper_thresholds.py` | Offline analiza progów Market Flipper | Jedna lub wiele migawek → JSON/Markdown/CSV | Offline; nie otwiera DB ani sieci |
| `tools/replay_market_ranking.py` | Offline replay rankingu i eksperymentalnej analizy depth | Zamrożona migawka JSON → raport JSON | Offline; raport na stdout i opcjonalny plik |
| `tools/capture_market_depth_snapshot.py` | Zbieranie snapshotu rynku i depth do analizy | API rynku → katalog i ZIP z manifestem/odpowiedziami | GET-only; nie używa DB, nie wysyła alertów i nie składa ofert |
| `tools/analyze_market_depth_pilot.py` | Offline analiza zbioru snapshotów/pilotażu | JSON, katalog rozpakowany lub ZIP → raporty | Offline |
| `tools/probe_market_api_contract.py` | Diagnostyczny, read-only probe kontraktu API | Odpowiedzi API → JSON na stdout | GET-only; nie zapisuje plików, nie używa DB, nie wysyła webhooków |
| `tools/enrich_market_history_names.py` | Offline dodawanie nazw przedmiotów do CSV historii | Lokalny JSON metadanych + CSV/CSV.GZ → wzbogacone pliki i JSON | Offline |
| `tools/analyze_market_history_trends.py` | Offline analiza opisowa historii cen | Znormalizowany CSV/CSV.GZ → CSV/JSON/Markdown | Offline |
| `tools/audit_market_runtime_readonly.py` | Ograniczony audyt logów i archiwum historii | Lokalne logi/ZIP na hoście → podsumowania redagowane | Read-only; brak sieci, DB, zapisu plików i surowych rekordów |

## 3. Market Flipper

### 3.1 Moduły

| Moduł | Odpowiedzialność |
|---|---|
| `api.py` | GET-only klient do market-settings, metadata, summary i comprehensive depth; timeout 15 s; maks. 3 próby dla timeout/connection i HTTP 429/500/502/503/504; respektuje numeryczny `Retry-After` do 10 s |
| `core.py` | Walidacja i normalizacja danych, Top 1, sweep wielopoziomowy, `execution_feasibility`, `priority_passive` |
| `discord.py` | Budowa i jawna wysyłka raportu rekomendacji/ostrzeżeń; nie składa ofert |
| `notification_state.py` | Stan powiadomień i deduplikacja per `(item_id, quantity)`; cooldown/baseline aktualizowane po skutecznym dostarczeniu |
| `journal.py` | Lokalny SQLite ręcznych ofert, zdarzeń, rozliczeń i raportu cykli |
| `thresholds.py` | Offline analiza wielu snapshotów, ilości i progów ROI |

### 3.2 CLI: `tools/market_flipper.py`

Skan:

```bash
python tools/market_flipper.py scan [opcje]
```

| Argument | Domyślnie | Znaczenie |
|---|---:|---|
| `--base-url` | `https://query.idleclans.com` | Bazowy adres API |
| `--limit` | 20 | Maksymalna liczba comprehensive-depth GET; zakres 1–100 |
| `--timeout` | 15 s | Timeout żądania |
| `--quantities` | `1,5,10` | Unikalne dodatnie ilości do wyceny |
| `--undercut-ticks` | 1 | Przesunięcie ceny priorytetowej; 0 wyłącza `priority_passive` |
| `--output` | stdout | Opcjonalna ścieżka JSON |
| `--discord` | wyłączone | Jawne włączenie powiadomienia Discord |
| `--discord-quantity` | 1000 | Ilość niezależnie śledzona przez stan powiadomień |
| `--discord-max-items` | 5 | Liczba pozycji Discord, zakres 1–10 |
| `--discord-state-db` | ścieżka domyślna modułu | Niezależny SQLite stanu powiadomień |
| `--discord-change-threshold-pct` | 5% | Minimalna zmiana zysku względem ostatniego skutecznego alertu |
| `--discord-cooldown-minutes` | 120 | Cooldown dla rekomendacji |

Skan pobiera ustawienia rynku, metadata, summary 1d oraz comprehensive depth dla wybranych kandydatów. `tradeVolume` w summary `1d` oznacza liczbę sztuk będących przedmiotem obrotu w ostatnich 24 godzinach. Jednostkę potwierdza live weryfikacja opisana w [DATA-PROVENANCE Dee IdleClans Market](https://github.com/letiendat1002/dee-idleclans-market/blob/6c0abc4607b79a34c6d1f87de5deeefefa6e39c1/docs/DATA-PROVENANCE.md); próbka API z 2026-12-12 potwierdziła sumę kubełków `volumes` dla wszystkich 569 zwróconych przedmiotów. Kandydaci są wybierani malejąco według tego wolumenu. HELM C-lite używa go jako limitu 15% ilości dla pojedynczego cyklu, obok budżetu i widocznej głębokości. Nie jest to prognoza fillu ani ETA; brak lub nieznana jednostka nie zasila limitu.

Bez `--discord` skrypt nie wykonuje POST do Discorda. Z `--discord` wymagany jest `DISCORD_WEBHOOK_URL`. Dodatkowa ilość `--discord-quantity` trafia do scenariuszy snapshotu i stanu.

Dziennik:

```bash
python tools/market_flipper.py journal --db journal.db init
python tools/market_flipper.py journal --db journal.db add-offer --offer-id ID --cycle-id CYCLE --item-id 42 --side BUY --price 100 --quantity 5
python tools/market_flipper.py journal --db journal.db event --offer-id ID --type PARTIAL_FILL --fill-quantity 2 --actual-gold-delta -200
python tools/market_flipper.py journal --db journal.db report
```

- `init` tworzy schemat SQLite.
- `add-offer` zapisuje ręcznie wystawioną ofertę BUY/SELL.
- `event` przyjmuje `PARTIAL_FILL`, `PRICE_CHANGED`, `CANCELLED`, `COMPLETED` lub `COLLECTED`. `--actual-gold-delta` ma opisywać faktyczny ruch złota; wpływ sprzedawcy powinien być po podatku.
- `report` agreguje zakończone cykle i zrealizowaną efektywność slotów.
- Dziennik jest oddzielony od produkcyjnej bazy skanera i od bazy stanu powiadomień.

## 4. Crafting Arbitrage

### 4.1 Katalog receptur

Plik `data/crafting_recipes.json` ma:

- `schema_version: 1`;
- niepuste pole `source`;
- listę `recipes`.

Każdy rekord receptury zawiera `recipe_id`, `output_name`, `craft_time_seconds` i listę `inputs`. Każdy składnik ma `name`, dodatnie `qty` i opcjonalne `item_id`. Pola dodatkowe: `output_qty` (domyślnie 1), `crafting_fee` (0), `save_rate` (0), `output_item_id`, `skill`, `level_requirement`.

Walidator wymaga unikalnego `recipe_id` i `output_name`, dodatnich ilości, skończonego nieujemnego czasu i fee oraz acyklicznego grafu. Poprawny identyfikator przedmiotu `0` jest dozwolony. Katalog zawiera 168 rekordów: Carpentry 11, Smithing 74, Crafting 34, Brewing 11, Cooking 26, ItemCreation 12. Pochodzenie i kryteria włączenia są w [crafting-recipe-catalog.md](crafting-recipe-catalog.md).

### 4.2 Snapshot ksiąg

Snapshot jest obiektem JSON z polami `captured_at_utc`, `source` i `books`. `books` mapuje nazwę przedmiotu na:

```json
{
  "Example item": {
    "sell_levels": [{"price": 10.0, "quantity": 25.0}],
    "buy_levels": [{"price": 12.0, "quantity": 20.0}]
  }
}
```

Wartości są przykładowe, nie są aktualnymi cenami gry. Brak strony lub poziomów pozostaje brakiem danych, a nie zerową ofertą.

### 4.3 Silnik `crafting_recipes.py` i `crafting_arbitrage.py`

- `RecipeIngredient` i `CraftingRecipe` są niemutowalnymi modelami.
- `_expanded_recipe_plan` przechodzi osiągalny DAG topologicznie. Wspólne i powtarzane wymagania półproduktu są agregowane przed zaokrągleniem liczby craftów pośrednich do `output_qty`; zapobiega to wielokrotnemu zaokrąglaniu tej samej zależności.
- **expanded**: wyłącznie surowe liście są kupowane z ASK; czas i `crafting_fee` sumują wszystkie operacje pośrednie i końcową.
- **direct**: z rynku kupowane są bezpośrednie składniki końcowej receptury; czas i fee dotyczą wyłącznie końcowej receptury.
- Ścieżki nie łączą częściowych zakupów między sobą. Każda ma własny basket wejściowy, koszt, limit płynności i quote.
- Obie ścieżki liczą natychmiastowy wariant przez sweep ASK dla składników i BID dla produktu końcowego oraz pasywny wariant przez `best_bid + ticks` dla wejść i `best_ask - ticks` dla produktu, jeżeli quote nie przecina spreadu.
- `path_mode` jest argumentem programowym `evaluate_recipe`/ `evaluate_recipes`: `auto`, `expanded`, `direct`. Auto wybiera spośród wykonalnych ścieżek instant według GP/h, następnie zysku netto. `expand_intermediates` w auto jest preferencją wyłącznie na dokładny remis.
- `feasible=True` oznacza pokrycie pełnego koszyka ASK i pełnej ilości wyjściowej na BID. Nie oznacza dodatniego zysku.
- `max_producible_crafts` jest limitem diagnostycznym wybranej ścieżki. Jeśli czas wykonania wynosi 0, GP/h ma wartość `None`.

### 4.4 CLI offline: `tools/crafting_arbitrage.py`

```bash
python tools/crafting_arbitrage.py --snapshot /tmp/ic_crafting_snapshot.json
```

| Argument | Domyślnie | Znaczenie |
|---|---:|---|
| `--recipes` | `data/crafting_recipes.json` | Katalog receptur |
| `--snapshot` | wymagany | Snapshot JSON |
| `--crafts` | 1 | Dodatnia wielkość partii |
| `--tax-rate` | 0.01 | Ułamek podatku (1% = 0.01), zakres 0–1 |
| `--mode` | `both` | Quote `instant`, `passive` lub `both` |
| `--sensitivity` | wyłączone | Uruchom analizę V3.1 |
| `--json` | wyłączone | Zwróć strukturę JSON zamiast tabeli |

**Uwaga o nazwach:** `--mode` wybiera rodzaj wykonania (`instant`/ `passive`), a nie ścieżkę produkcji. CLI obecnie nie wystawia `--path-mode`; wymuszenie `expanded`/ `direct` jest dostępne przez API programowe.

### 4.5 V3.1: `crafting_sensitivity.py`

Domyślne scenariusze na niezmutowanej kopii snapshotu:

| Scenariusz | ASK składników | BID/ASK produktu |
|---|---:|---:|
| `base` | bez zmiany | bez zmiany |
| `inputs_plus_5pct` | +5% | bez zmiany |
| `inputs_plus_10pct` | +10% | bez zmiany |
| `output_minus_10pct` | bez zmiany | −10% |
| `combined_stress` | +10% | −10% |

Receptura jest `resilient` tylko wtedy, gdy wszystkie scenariusze są wykonalne i mają dodatni zysk netto. Raport zapisuje wyniki scenariuszy, worst-case net profit i worst-case GP/hour.

### 4.6 Capture GET-only: `tools/fetch_crafting_snapshot.py`

```bash
python tools/fetch_crafting_snapshot.py
python tools/fetch_crafting_snapshot.py --recipes data/crafting_recipes.json --output /tmp/crafting.json
```

- `--recipes`: katalog receptur; domyślnie `data/crafting_recipes.json`.
- `--output`: plik snapshotu; domyślnie `/tmp/ic_crafting_snapshot.json`.
- `--request-delay`: opóźnienie end-to-start między zakończeniem poprzedniej odpowiedzi HTTP a wysłaniem następnego żądania; domyślnie `1.35` s. Wartość `0` jest dozwolona wyłącznie do testów i wypisuje jawne ostrzeżenie o wyłączeniu rate limitingu.
- `--request-jitter`: losowy rozrzut opóźnienia; domyślnie `0.10`, czyli przedział `[delay × 0.9, delay × 1.1]`.
- `--batch-size`: maksymalna liczba unikalnych ksiąg w partii; domyślnie `24`. Kandydaci są grupowani według kompletnego zbioru węzłów ich grafu DAG (ścieżki `direct` i `expanded` nie są rozcinane między partie); pojedyncza receptura z większym grafem otrzymuje własną partię.
- Pobiera `GET /api/Items/metadata`, rozwiązuje ID przedmiotów najpierw po jawnych ID katalogowych, potem po jednoznacznej znormalizowanej nazwie, odrzuca pozycje non-tradeable/discontinued i pobiera comprehensive books dla rozwiązanych ID.
- Jeden `_RequestPacer` i jeden współdzielony cache/limiter są używane przez preflight oraz wszystkie partie. Domyślne `45` żądań w ruchomym oknie `60` sekund oraz pacing `1.35` s ±10% pozostają niezmienione; granice partii nie zerują limitera ani opóźnienia.
- Po pobraniu partii pipeline alertu natychmiast wycenia jej receptury, zanim pobieranie przejdzie do kolejnej partii. Każda wycena ponownie sprawdza wiek wszystkich ksiąg (`<=180` s); brak znacznika czasu, brak księgi lub przekroczenie limitu blokuje ścieżkę fail-closed. Późniejszy odczyt wcześniej zapisanego snapshotu weryfikuje świeżość ponownie względem bieżącego czasu.
- Domyślny timeout: 15 s. HTTP 429 ma maksymalnie 5 prób łącznie (pierwsze żądanie i do 4 retry), z wykładniczym backoffem `1, 2, 4, 8` s między tymi próbami. Pozostałe przejściowe błędy sieciowe mają do 3 prób.
- Po wyczerpaniu prób lub błędzie parsowania księgi skrypt przerywa zapis snapshotu i zgłasza wszystkie niepobrane `item_id`; błąd transportu nie jest pomijany ani zamieniany w pustą księgę. Pozycje nierozwiązane w metadata są raportowane osobno, ponieważ nie mają ID do odpytania.
- Wyjście zachowuje zgodną wstecznie mapę `books` oraz dodaje `batches[]` (księgi i receptury każdej partii, czas jej zakończenia i czas wyboru) oraz `telemetry.batch_diagnostics[]` (liczba ksiąg/receptur, czas partii, HTTP, cache hits, 429 i świeżość). `telemetry.book_freshness` agreguje obserwacje wieku w chwili selekcji poszczególnych partii, a nie wieku całego snapshotu po jego zakończeniu. Skrypt nie zapisuje do DB ani nie wysyła webhooka.

### 4.7 Benchmark offline: `tools/benchmark_crafting_depth.py`

```bash
python tools/benchmark_crafting_depth.py \
  --snapshot /tmp/ic_crafting_snapshot_full284.json \
  --json-out /tmp/crafting-depth-benchmark.json \
  --csv-out /tmp/crafting-depth-benchmark.csv
```

- Narzędzie diagnostyczne offline do ręcznego uruchamiania przez operatora; wymaga ręcznie wgranego snapshotu JSON. Nie wykonuje HTTP ani nie wysyła powiadomień.
- Domyślnie wykorzystuje pełny `data/crafting_recipes.json` i liczy partie `n = 50, 100, 500`.
- `direct_feasible(n)` wymaga dla każdego bezpośredniego składnika statusu `tradeable=true`, niepustej strony ASK oraz wystarczającej łącznej podaży ASK na pełne `n`.
- `expanded_wins(n)` wymaga wykonalnej ścieżki expanded (`flag != RED`) i oszczędności względem pełnego kosztu direct co najmniej 2%. `B(n) = expanded_wins(n) / direct_feasible(n)`; werdykt GO wymaga `B(50) >= 20%`.
- `--json-out` zapisuje metadane, podsumowania i kompletną listę per `recipe_id/n`; `--csv-out` zapisuje kolumny `recipe_id`, `n`, `direct_feasible`, `cost_direct`, `expanded_feasible`, `cost_expanded`, `savings_pct`, `expanded_win`. Koszty i procent oszczędności pozostają serializowane z wartości Decimal.
- Skrypt jest kopiowany do katalogu `tools/` podczas deployu, ale nie wchodzi w skład harmonogramu produkcyjnego: nie dodawać go do cron ani systemd.

### 4.8 Pipeline alertu: `tools/run_crafting_alert.py`

```bash
python tools/run_crafting_alert.py --dry-run
python tools/run_crafting_alert.py --skip-fetch --snapshot /tmp/ic_crafting_snapshot.json
```

| Argument | Domyślnie | Znaczenie |
|---|---:|---|
| `--recipes` | katalog 168 receptur | Katalog wejściowy |
| `--snapshot` | `/tmp/ic_crafting_snapshot.json` | Snapshot |
| `--skip-fetch` | wyłączone | Czytaj istniejący snapshot bez pobierania; świeżość jest sprawdzana względem czasu tej wyceny |
| `--batch-size` | 24 | Maksymalna liczba unikalnych ksiąg w partii pobierania |
| `--skip-discord` | wyłączone | Wykonaj capture, wycenę i opcjonalny zapis HELM, ale nie wysyłaj Discord POST |
| `--crafts` | 10 | Dodatnia partia |
| `--mode` | `both` | `instant`, `passive` lub `both` |
| `--tax-rate` | 0.01 | Ułamek podatku |
| `--top` | 8 | Limit pozycji w wiadomości |
| `--min-gph` | 0.0 | Minimalne GP/h |
| `--skip-empty` | wyłączone | Nie wysyłaj pustego raportu |
| `--dry-run` | wyłączone | Użyj istniejącego snapshotu, nie wykonuj HTTP ani webhooka |

Domyślny pipeline pobiera i wycenia każdą partię natychmiast, z zachowaniem freshness guard 180 s. Kandydaci są rankowani łącznie po GP/h i zysku netto; dodatni zysk, głębokość i limity ilości pozostają bez zmian. `--skip-discord` umożliwia użycie pełnego pipeline w HELM bez POST do webhooka. Ścieżka offline (`--skip-fetch`) ponownie sprawdza świeżość w chwili bieżącej wyceny i nie ufa historycznemu `selection_at_epoch`. Preferuje `DISCORD_CRAFTING_WEBHOOK_URL`, z fallbackiem do `DISCORD_WEBHOOK_URL`. Bez `--dry-run` i bez webhooka kończy błędem. `--skip-fetch` sam w sobie nie wyłącza POST; do testu bez skutków sieciowych użyj `--dry-run`.

#### Raport głębokości 50/100/500 — embedy Discord

Nowy tryb jest jawnie opt-in; dotychczasowy raport tekstowy V3.1 pozostaje zachowaniem domyślnym:

```bash
python tools/run_crafting_alert.py \
  --skip-fetch \
  --snapshot /tmp/ic_crafting_snapshot.json \
  --depth-embeds \
  --dry-run

python tools/run_crafting_alert.py \
  --skip-fetch \
  --snapshot /tmp/ic_crafting_snapshot.json \
  --depth-embeds
```

- `--depth-embeds` wycenia pełny katalog niezależnie dla partii `50`, `100` i `500` przez `evaluate_recipes_multi_batch()`, na tej samej migawce i stawce podatku. Nie wywołuje ponownie API dla poszczególnych partii.
- Wyniki są prezentowane w sekcjach statusu `GREEN`, `YELLOW`, `RED`. Ranking wewnątrz statusu jest deterministyczny: GREEN według GP/h i zysku netto, YELLOW według natychmiastowego limitu i `net_profit_instant`, RED według limitów wykonalności.
- **GREEN**: pokazuje ścieżkę, `net_profit`, GP/h, ROI, limity BUY/SELL/instant i bottleneck. Przy czasie craftingu równym zero GP/h jest jawnie prezentowane jako `n/d (instant_craft)`.
- **YELLOW**: pokazuje wyłącznie `gross_instant`, `net_profit_instant`, limity BUY/SELL/instant i bottleneck. Nie publikuje głównego `net_profit` ani `gp_per_hour`, ponieważ sprzedaż całej partii po widocznych BID nie jest wykonalna.
- **RED**: pokazuje przyczynę, bottleneck i limity BUY/SELL/instant. Nie publikuje wartości zysku, przychodu ani GP/h.
- Formatery `_format_gp`, `_format_pct`, `_format_qty` zachowują rozróżnienie wartości nieobecnej od zera. Niepoprawny lub nieznany status jest prezentowany fail-closed jako RED.
- `_chunk_embeds(..., max_per_embed=12)` domyślnie tworzy maksymalnie 12 pól receptur na embed. Walidacja obejmuje limity nazwy pola (256), wartości pola (1024), tytułu (256), opisu (4096), stopki (2048), 25 pól/embed, 10 embedów/wiadomość i 6000 znaków łącznie na wiadomość.
- Wyniki dłuższe niż jedna wiadomość są dzielone na kolejne payloady. Wysyłka jest sekwencyjna i zatrzymuje się po pierwszym błędzie. `allowed_mentions` jest wyłączone.
- `--dry-run` w tym trybie wypisuje komplet payloadów JSON i nie wykonuje GET ani POST. Bez `--dry-run` wysyłka wymaga `DISCORD_CRAFTING_WEBHOOK_URL` lub fallbacku `DISCORD_WEBHOOK_URL`. Samo `--skip-fetch` nie wyłącza POST.
- Tryb pozostaje raportem diagnostycznym. Nie składa ofert, nie zapisuje do SQLite i nie zmienia rankingu produkcyjnego.

### 4.9 HELM — dashboard i analityka cykli

Uruchomienie ręczne z katalogu repozytorium po instalacji zależności:

```bash
python -m tools.helm_dashboard_server
```

Serwer wymaga prawidłowego adresu bind należącego do tailnetu Tailscale. Nie używać `0.0.0.0`, loopback ani publicznego adresu. Szczegóły walidacji bindu, wymaganych zmiennych środowiskowych, bazy ledgeru i granic dostępu opisuje [HELM_DASHBOARD.md](helm-dashboard.md).

Wewnętrzne endpointy dashboardu obejmują:

- `GET /`, `GET /api/dashboard` — interfejs i dane widoku;
- `GET /api/analytics` — agregaty zamkniętych cykli, filtrowane przez `period=7d|30d|90d|all` i `account_id=all|main|alt1|alt2`;
- `GET /api/accounts`, `PUT /api/accounts/{account_id}` — lokalne konta i budżety;
- `GET /api/cycles`, `POST /api/cycles`, `POST /api/cycles/{cycle_id}/close` — ręczny ledger cykli;
- `GET /api/status`, `GET /api/refresh`, `POST /api/refresh` — status i ręczne odświeżenie skanów.

Wszystkie endpointy są ograniczone do klientów z tailnetu. `GET /api/analytics` odczytuje ledger w SQLite read-only i liczy wartości finansowe przez `Decimal`. Ręczne `POST /api/refresh` uruchamia istniejące CLI sekwencyjnie; nie składa ofert ani nie wykonuje transakcji w grze.

Plik `deploy/helm-dashboard.service` jest dostarczany w repozytorium. Pipeline wdrożeniowy kopiuje go jako artefakt projektu, ale nie instaluje jednostki do systemd i nie uruchamia usługi. Instalacja, aktywacja i pomiar RSS wymagają osobnej weryfikacji operatora. Bieżący stan wdrożenia znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

#### Zmiany HELM scalone w PR #91–#93

- **PR #91 — kierunek wyceny Flippera:** C-lite kupuje po stronie BID i sprzedaje po stronie ASK, odejmując podatek od przychodu. Wspólny helper zapewnia ten sam sposób wyceny przy sizingu oraz tworzeniu cyklu.
- **PR #92 — polling Ledgeru:** draft formularza zamknięcia cyklu jest przechowywany per `cycle_id`, przywracany po odświeżeniu widoku i usuwany dopiero po udanym `POST /api/cycles/{cycle_id}/close`.
- **PR #93 — limit i ceny jednostkowe:** ilość pojedynczego cyklu jest ograniczana minimum z budżetu konta, widocznej płynności dwóch pierwszych poziomów BID/ASK oraz 15% dziennego obrotu (minimum 1 sztuka przy dodatnim obrocie). `buy_unit_price_gp` i `sell_unit_price_gp` są cenami średnimi ważonymi dla optymalnej ilości konta; ASK jest ceną brutto przed podatkiem. Surowy wolumen pozostaje oznaczony jako jednostka niezweryfikowana.
- **PR #93 — Skarbiec Skippy'ego:** kafelki kont są deduplikowane po kanonicznym `account_id`; dla duplikatów zachowywany jest ostatni rekord.

## 5. Narzędzia analizy i diagnostyki

### Offline

| Skrypt | CLI / domyślne parametry | Pliki wynikowe |
|---|---|---|
| `tools/analyze_flipper_thresholds.py` | Powtarzane `--input SNAPSHOT.json` (wymagane), `--thresholds 5,10,15`, `--quantities 100,250,500,1000`, wymagane `--output-prefix` | `.json`, `.md`, `.csv` |
| `tools/replay_market_ranking.py` | `--input` (domyślny syntetyczny fixture), `--output` opcjonalne, `--quantities 1,5,10`, `--max-snapshot-skew-seconds 30`, `--max-data-age-seconds` opcjonalne | JSON stdout i opcjonalny JSON plik |
| `tools/analyze_market_depth_pilot.py` | Wymagane `--input` (jeden lub wiele JSON/katalogów/ZIP), `--output-dir market-depth-pilot-report`, `--quantities 1,5,10` | `market_depth_pilot_report.json`, CSV transakcji i porównania rankingu (gdy są dane), Markdown |
| `tools/analyze_market_history_trends.py` | Wymagane `--input` CSV/CSV.GZ i `--output-dir` | `market_history_trends_by_item.csv`, `market_history_trends_summary.json`, `market_history_trends_report.md` |
| `tools/enrich_market_history_names.py` | Wymagane `--metadata`, powtarzane `--input` CSV/CSV.GZ, wymagane `--output-dir`, opcjonalne `--report` | Wzbogacone CSV/CSV.GZ i JSON raport z hashami, liczbą rekordów i unmatched IDs |

### Sieciowe, tylko do odczytu / GET-only

| Skrypt | Argumenty główne | Działanie |
|---|---|---|
| `tools/capture_market_depth_snapshot.py` | `--base-url`, `--timeout 15`, `--max-depth-requests 20`, `--top-n 5`, `--include-item-ids 946,367,446,54,226`, `--output-dir` | Pobiera ustawienia, metadata, ceny, wolumen, historię 7d i wybrane depth; tworzy katalog, manifest, raw responses, znormalizowany snapshot i ZIP. Przy częściowym niepowodzeniu zachowuje ZIP z `capture_errors.json`. Nie używa DB i nie wysyła alertów; uruchamiany ręcznie. |
| `tools/probe_market_api_contract.py` | `--base-url`, `--timeout 15`, opcjonalne `--item-id` | Sprawdza market-settings, metadata, latest prices, summary 1d, history 7d i comprehensive depth; drukuje podsumowanie kształtu odpowiedzi na stdout, bez plików/DB/webhooka. |

Workflow `.github/workflows/market-depth-pilot.yml` zachowuje wyłącznie `workflow_dispatch`; harmonogram cykliczny został usunięty po zakończeniu siedmiodniowego okna (2026-11-04 23:17 UTC). Ręczny dispatch omija historyczną bramkę dat pilota. Skrypt capture i jego testy regresyjne pozostają bez zmian.

### Read-only audit

`tools/audit_market_runtime_readonly.py` jest narzędziem audytowym uruchamianym przez workflow po stronie hosta. Czyta ograniczony fragment logów skanera/analityzatora i przegląda wskazane archiwum historii. Redaguje próbki, ogranicza liczbę linii/rekordów i nie wypisuje surowych rekordów rynku. Nie wykonuje sieci, nie otwiera SQLite i nie zapisuje plików. Konfiguracja lokalizacji wejściowych używa nazw zmiennych `IDLECLANS_PROJECT_DIR` i `IDLECLANS_HOME_DIR`; ścieżki hosta i wartości środowiskowe nie są dokumentowane.

## 6. Kontrakt API używany przez skrypty

Domyślny adres API: `https://query.idleclans.com`. Moduły Market Flipper i skrypty Crafting snapshot używają GET do:

- `GET /api/Configuration/market-settings`;
- `GET /api/Items/metadata`;
- `GET /api/PlayerMarket/items/prices/summary?period=1d`;
- `GET /api/PlayerMarket/items/prices/history?period=7d` (w zależności od skryptu);
- `GET /api/PlayerMarket/items/prices/latest?includeAveragePrice=true` (w zależności od skryptu);
- `GET /api/PlayerMarket/items/prices/latest/comprehensive/{itemId}`.

Fakty o oczekiwanych polach, rozróżnieniu braku danych od pustej księgi i ograniczeniach schematu są w [MARKET_API_CONTRACT.md](../api/market-api-contract.md). Przekazany OpenAPI jest specyfikacją upstream, a `market-api-client-contract.openapi.json` jest rozszerzeniem kontraktu konsumenta; nie należy utożsamiać obu dokumentów.

## 7. Konfiguracja środowiska

Dokumentacja może wymieniać nazwy, nigdy wartości:

- `DISCORD_WEBHOOK_URL` — webhook ogólny;
- `DISCORD_CRAFTING_WEBHOOK_URL` — preferowany webhook Crafting z fallbackiem do ogólnego;
- `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`;
- `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`;
- `MIN_PROFIT_MARGIN_PCT`, `MIN_BUY_PRICE`, `MIN_DAILY_VOLUME`, `MEGA_FLIP_MARGIN_PCT`;
- `IDLECLANS_PROJECT_DIR`, `IDLECLANS_HOME_DIR` — lokalizacje wejściowe wyłącznie skryptu audytu read-only;
- `HELM_BIND_HOST`, `HELM_PORT`, `HELM_BASE_URL` — adres bind, port i bazowy URL dashboardu;
- `HELM_DB_PATH`, `HELM_JOURNAL_DB_PATH`, `IDLECLANS_CACHE_DB`, `MARKET_HISTORY_DB_PATH` — lokalizacje baz odczytu/zapisu HELM;
- `HELM_SYSTEMD_UNITS` — jawna lista jednostek telemetrycznych.

Skrypty `tools/market_flipper.py` i `tools/run_crafting_alert.py` ładują lokalny `.env` bez nadpisywania już ustawionych zmiennych procesu. Nie commitować `.env` ani nie kopiować wartości do logów.

## 8. Weryfikacja wydania

Specyfikacja została sprawdzona względem bazowego `main` po scaleniu PR #91–#93, SHA `bd3b96f21bbe1f65b4284d5a561e7533317ed31f`. Workflow [#677](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44915289395) zakończył się sukcesem dla tego SHA: wszystkie joby testowe, audyty read-only, test SSH i deploy zakończyły się SUCCESS. Weryfikacja PR #93, [run #675](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44914120283), wykazała 571 testów unittest, pytest SUCCESS i 97% coverage (workflow egzekwuje minimum 96%). Deploy skopiował pliki HELM, ale nie instalował ani nie uruchamiał jednostki systemd. Harmonogram market-depth jest wyłączany w tym housekeeping PR; ręczny workflow i skrypt capture pozostają. Bieżący stan opisuje [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).
