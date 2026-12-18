> **Status:** AKTUALNY  
> **Zakres:** Techniczny kontrakt prywatnego HTTP API dashboardu HELM.  
> **Ostatnia merytoryczna zmiana:** 2026-12-18  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# HELM API — specyfikacja techniczna

> Prywatny kontrakt HTTP panelu HELM, implementowany w `tools/helm_dashboard.py`. To nie jest publiczne API gry IdleClans.  
> Stan bazowy audytu: `36f40a22b50b762bcaf31009707d62685c705426` (28.11.2026). Zmiany w tej gałęzi: ścisła walidacja całkowitych pól requestów i lokalne grupowanie dni Skarbca w `Europe/Warsaw`.

## 1. Architektura i zasady ogólne

HELM to prywatna aplikacja FastAPI serwowana przez Uvicorn z jednostki `helm-dashboard.service`. Start przebiega przez `tools/helm_dashboard_server.py`. Serwer wiąże socket wyłącznie z adresem tailnetu Tailscale, używa jednego workera i nie jest wystawiany na publicznym interfejsie. Frontend stanowi pojedynczy dokument `tools/helm.html`; komunikacja odbywa się same-origin.

Swagger UI, ReDoc oraz automatyczny endpoint OpenAPI są wyłączone przez `docs_url=None`, `redoc_url=None` i `openapi_url=None`. Ten dokument jest specyfikacją repozytoryjną, a nie publicznym discovery API.

### 1.1. Izolacja baz SQLite

| Zmienna | Odpowiedzialność | Tabele / dane HELM |
|---|---|---|
| `HELM_DB_PATH` | Konfiguracja kont, zapisane skany, Ładownia | `helm_accounts`, `helm_scan_runs`, `player_inventory`, `player_inventory_sales` |
| `HELM_JOURNAL_DB_PATH` | Ręczny Ledger | `helm_cycles`, `helm_buy_tranches` |
| `IDLECLANS_CACHE_DB` | Cache rynku, katalog, księgi, retry i podatek | `helm_market_settings`, `helm_item_catalog`, `helm_inventory_books`, `helm_inventory_history_state`, `helm_inventory_refresh_state` oraz wspólny cache |
| `MARKET_HISTORY_DB_PATH` | Historia cen i percentyle P25–P85 | `price_history`; HELM czyta read-only |

Bazy są odrębne. Nie należy traktować Ładowni jako części Ledgera ani odwrotnie. Analityka Skarbca i odczyt historii cen używają połączeń SQLite read-only. Inicjalizacja aplikacji tworzy/migruje tabele należące do HELM.

### 1.2. Format danych

- Kwoty GP, ROI, stawki, ceny, koszty, przychody i wyliczenia dziesiętne: **JSON string**, np. `"123456789.25"`. Backend używa `Decimal`; kwoty nie są wysyłane jako JSON number.
- Brak wartości: `null`. Nie zastępuj go tekstem `"null"`, pustym stringiem ani zerem.
- Liczba całkowita: JSON integer, np. `3`. Pola oznaczone jako strict odrzucają także `"3"` i `3.0`.
- Flagi: JSON boolean.
- Timestamp: ISO-8601 z jawnym offsetem. Ledger normalizuje czas wejściowy do UTC i przechowuje z sufiksem `Z`.
- Puste kolekcje: `[]`. To prawidłowy pusty wynik.
- `"0"` oznacza znaną wartość zero; `null` oznacza brak danych. To różne stany.

Każdy model Pydantic ustawia `ConfigDict(extra="forbid")`. Nieznany klucz requestu kończy się HTTP 422.

### 1.2.1. Polityka precyzji Decimal i kwot GP

- Kwoty GP w HELM są parsowane do Decimal z tekstowej reprezentacji wejścia i przechowywane/serializowane jako decimal string. API nie konwertuje pól kosztu, COGS, wpływów ani zapasu do JSON number.
- Audyt kontraktu upstream nie ustalił najmniejszej jednostki GP ani kwantum pieniężnego. Swagger deklaruje sellTaxPercentage jako number/float i ItemMetadata.baseValue jako integer/int32; odpowiedzi cenowe nie mają pełnych schematów 200. Fixture'y kontraktowe są syntetyczne. Żadne z tych źródeł nie uzasadnia kwantyzacji GP do dwóch miejsc ani innej skali.
- Nie kwantyzować kwot GP przy wejściu, zapisie BUY, alokacji COGS, korektach kosztu ani agregacji. Dzielenie proporcjonalne może dać okresowy wynik Decimal; zachowujemy bieżącą arytmetykę bez wymyślania jednostki pieniężnej. Pozostały koszt jest różnicą między potwierdzonym kosztem źródłowym a przypisanym COGS. Dla sold_quantity = 0 alokacja zwraca dokładne Decimal(0); dla sold_quantity = max_output_quantity zwraca dokładnie koszt źródłowy/zużyty, bez mnożenia i dzielenia. Tylko częściowa sprzedaż używa proporcji.
- Moduły journal/Dashboard korzystają z kontekstu Decimal Pythona: 28 cyfr znaczących i ROUND_HALF_EVEN dla operacji wymagających zaokrąglenia kontekstowego (np. dzielenia). crafting_arbitrage.py jawnie ustawia te same wartości przez getcontext().prec i getcontext().rounding. To precyzja obliczeniowa, nie reguła zaokrąglania waluty ani potwierdzona skala GP. Test kontraktowy pilnuje tych ustawień środowiska.
- Kwantyzacja do 0.01 dotyczy wyłącznie wskaźników prezentacyjnych/API, m.in. procentów, GP/slot-hour i średniego czasu cyklu. tools/helm.html pokazuje wartości pieniężne do dwóch miejsc w formatterze UI; to prezentacja, nie zmiana wartości ledgeru.
- Podatek Crafting pozostaje osobnym kontraktem: crafting_depth.tax() stosuje ROUND_HALF_UP do całych GP w trybie aggregate/per_level. Ujednolicenie podatku V3/V3.1 należy do odrębnego Issue #153 i nie jest zmieniane przez #173.
- compute_gp_per_hour() w module wyceny Craftingu zwraca historyczny typ float dla GP/hour; nie jest to kwota ledgeru ani pole COGS. Nie rozszerzać tej granicy kompatybilności w ramach hardeningu.

### 1.3. Pola integer po audycie

| Model / pole | Typ JSON | Walidacja |
|---|---|---|
| `AccountUpdate.max_slots` | integer / null | strict, zakres 1–100 |
| `AccountUpdate.free_slots` | integer / null | strict, `ge=0`; pole legacy/deprecated, nie ustala wolnych slotów |
| `OpportunityQuote.quantity` | integer | strict, `>0` |
| `CycleCreate.quantity` | integer | strict, `>0` |
| `CycleCreate.reserved_slots` | integer | strict, `>0`, domyślnie 1 |
| `CycleClose.sold_quantity` | integer / null | strict, `ge=0` |
| `CycleClosedEdit.filled_quantity`, `sold_quantity`, `sell_quantity` | integer / null | strict, `ge=0` |
| `PartialFill.quantity` | integer | strict, `>0` |
| `PartialFill.ingredient_item_id` | integer / null | strict, `ge=0` |
| `PartialSell.quantity` | integer | strict, `>0` |
| `CycleSell.quantity` | integer | strict, `>0` |
| `InventoryUpsert.item_id`, `quantity` | integer | strict, `ge=0` |
| `InventorySale.item_id`, `quantity_sold` | integer | strict, odpowiednio `ge=0` / `>0` |
| `InventoryUndoSale.sale_id` | integer | strict, `>0` |

Kwoty wejściowe są decimal stringami walidowanymi wzorcem `^\d+(?:\.\d+)?$`; zasady domenowe dodatkowo ograniczają wartości. Dodatkowe pola są zabronione.

## 2. Statusy HTTP i obsługa błędów

| Status | Znaczenie |
|---:|---|
| 200 | Odczyt lub zapis zakończony powodzeniem |
| 202 | Przyjęto asynchroniczne odświeżanie skanerów |
| 403 | Klient spoza dozwolonej granicy Tailscale |
| 404 | Brak wskazanego konta, okazji lub rekordu |
| 409 | Konflikt CAS edycji zamkniętego cyklu albo już działający skan |
| 422 | Błąd Pydantic, nieznane pole, niepoprawny typ lub stan domenowy |
| 429 | Cooldown odświeżania; odpowiedź zawiera nagłówek `Retry-After` |
| 500 | Nieoczekiwany wyjątek aplikacji / frameworka |
| 503 | Wymagana baza lub usługa lokalna jest niedostępna |

Błędy FastAPI mają zwykle postać `{"detail":"..."}`; walidacja Pydantic zwraca listę szczegółów w `detail`. Frontendowy helper `api()` sprawdza `response.ok`, zachowuje `status` wyjątku i zamienia nie-JSON-owe body na pusty obiekt. Loadery Dashboardu, Ładowni i Skarbca przechwytują własne błędy. Status 500 jest awarią nieoczekiwaną, a nie normalnym wynikiem walidacji. Dla znanych awarii baz używane jest w wybranych trasach 503.

## 3. Katalog endpointów — sześć modułów

## 3.1. 🔭 Radar Okazji i sizing

### `POST /api/opportunities/quote`

Ponownie wycenia wybraną ilość na podstawie ostatniego skanu i aktualnych limitów C-lite. Nie rezerwuje slotu ani nie tworzy cyklu.

**Request — `OpportunityQuote`**

| Pole | Typ | Reguła |
|---|---|---|
| `opportunity_id` | string | 1–200 znaków |
| `account_id` | string | 1–32 znaki |
| `quantity` | integer | strict, `>0` |

**Przykład requestu**

```json
{
  "opportunity_id": "flipper:42:example",
  "account_id": "main",
  "quantity": 3
}
```

**Response 200 — przykład**

```json
{
  "opportunity_id": "flipper:42:example",
  "account_id": "main",
  "quantity": 3,
  "quantity_kind": "units",
  "output_quantity": 3,
  "required_capital_gp": "300",
  "total_input_cost_gp": "300",
  "net_revenue_gp": "330.75",
  "net_profit_gp": "30.75",
  "buy_unit_cost_gp": "100",
  "sell_unit_price_gp": "115.25",
  "max_qty": 12
}
```

Dla Craftingu `quantity_kind` ma wartość `crafts`; odpowiedź może zawierać `shopping_list`. Pola cenowe mogą być `null`, jeśli nie można ich wyznaczyć.

**Statusy:** 200; 404 — okazja zniknęła lub konto nie istnieje; 422 — brak slotu, budżetu, głębokości albo rentownej wyceny; 503 — niedostępny Ledger slotów; 500 — nieoczekiwany błąd.

**SQLite:** odczyt ostatnich okazji ze `helm_scan_runs` / `HELM_DB_PATH`, konfiguracji `helm_accounts` i aktywnych rezerwacji z `helm_cycles`. Brak zapisu i brak rezerwacji.

Frontend wysyła ilość jako JSON integer. Flipper jest wyceniany po widocznych poziomach BID/ASK z uwzględnieniem podatku; Crafting wycenia wejścia receptury. Wynik nie gwarantuje realizacji zlecenia.

## 3.2. 📒 Ledger cykli

Wspólny kształt odpowiedzi cyklu pochodzi z `_cycle_payload()`.

| Pole | Typ odpowiedzi | Znaczenie |
|---|---|---|
| `cycle_id`, `account_id`, `opportunity_id`, `scanner`, `item_name` | string | Tożsamość cyklu |
| `item_id` | integer / null | ID przedmiotu |
| `quantity`, `filled_quantity`, `reserved_slots`, `sold_quantity` | integer | Ilości i rezerwacja |
| `status` | string | ACTIVE, CLOSED_FULL, CLOSED_PARTIAL, SKIPPED |
| `phase` | string | BUY albo SELL |
| `started_at`, `phase_changed_at`, `closed_at` | ISO string / null | Timestampy; zapis UTC |
| `predicted_cost_gp`, `actual_cost_gp`, `actual_received_net_gp`, `realized_profit_gp`, `cogs_gp` | string / null | Kwoty GP |
| `buy_unit_price_gp`, `sell_unit_price_gp`, `break_even_sell_unit_gp` | string / null | Ceny jednostkowe |
| `ingredients` | array / null | Postęp zakupów składników Craftingu |
| `purchases_total_gp`, `cogs_consumed_gp`, `cogs_sold_gp`, `component_inventory_gp`, `finished_goods_inventory_gp`, `inventory_left_gp` | string / null | Rozliczenie COGS i pozostałego zapasu |

### `GET /api/cycles`

Bez parametrów. Zwraca `{"cycles":[...]}`, maksymalnie 200 pozycji. Pusty Ledger to `{"cycles":[]}`.

**Statusy:** 200; 500 — nieoczekiwany błąd odczytu.  
**SQLite:** odczyt `helm_cycles` i `helm_buy_tranches` z `HELM_JOURNAL_DB_PATH`; bez mutacji.

**Przykład response 200** (skrót wspólnego obiektu cyklu):
```json
{
  "cycles": [
    {
      "cycle_id":"cycle-example",
      "account_id":"main",
      "opportunity_id":"flipper:42:example",
      "scanner":"flipper",
      "item_id":42,
      "item_name":"Iron ore",
      "quantity":2,
      "filled_quantity":0,
      "reserved_slots":1,
      "status":"ACTIVE",
      "phase":"BUY",
      "started_at":"2026-11-28T09:00:00Z",
      "phase_changed_at":"2026-11-28T09:00:00Z",
      "closed_at":null,
      "predicted_cost_gp":"200",
      "predicted_profit_gp":"20",
      "actual_cost_gp":null,
      "actual_received_net_gp":null,
      "sold_quantity":0,
      "buy_unit_price_gp":null,
      "sell_unit_price_gp":null,
      "break_even_sell_unit_gp":null,
      "ingredients":null
    }
  ]
}
```

### `POST /api/cycles`

Tworzy aktywny cykl z okazji ostatniego skanu. Serwer ponownie sprawdza C-lite i wylicza prognozę.

**Request — `CycleCreate`**

| Pole | Typ | Reguła |
|---|---|---|
| `opportunity_id` | string | 1–200 znaków |
| `account_id` | string | 1–32 znaki |
| `quantity` | integer | strict, `>0` |
| `reserved_slots` | integer | strict, `>0`, domyślnie 1 |

**Request example**

```json
{"opportunity_id":"crafting:recipe:42","account_id":"main","quantity":2,"reserved_slots":1}
```

**Response 200:** obiekt cyklu opisany wyżej, z `status="ACTIVE"`, `phase="BUY"` i `filled_quantity=0`.

**Statusy:** 200; 404 — nieznana okazja lub konto; 422 — aktualna wycena, sloty, budżet, głębokość lub rentowność nie pozwalają na utworzenie; 500 — nieoczekiwany błąd.

**SQLite:** INSERT do `helm_cycles` i zapis definicji składników dla Craftingu. Nie wykonuje zakupu i nie zapisuje nic do Ładowni.

### `POST /api/cycles/{cycle_id}/edit-buy-plan`

Koryguje docelową ilość wyłącznie dla cyklu ze statusem `ACTIVE` i fazą `BUY`. Żądanie musi przekazać bieżącą ilość jako `expected_quantity`; serwer używa jej jako warunku compare-and-swap, aby odrzucić zapis oparty na nieaktualnym widoku.

**Request — `CycleBuyPlanEdit`**

```json
{"expected_quantity":101190,"quantity":5000}
```

Oba pola są strict integer `>0`. `quantity` nie może być mniejsze od już zrealizowanej ilości BUY. Dla Craftingu serwer przelicza `ingredients_json[].required_qty` z zapisanych proporcji `qty_per_craft` przy użyciu `Decimal` i zaokrągla wymagane jednostki w górę. Korekta jest odrzucana, jeśli nowy plan wymagałby mniej składników, niż już kupiono, albo jeśli zapisane proporcje są niespójne z bieżącym planem.

**Response 200:** zaktualizowany obiekt cyklu. Prognozowany koszt i zysk są skalowane proporcjonalnie do nowej ilości. Rzeczywisty koszt BUY, zarejestrowane fille/transze oraz rezerwacja slotów pozostają zachowane; dla Craftingu aktualizowana jest wyliczona ilość możliwa do wykonania na podstawie zakupionych składników.

**Statusy:** 200; 409 — cykl zmienił się od odczytu albo nie jest już aktywny w fazie BUY; 422 — nieprawidłowa ilość, redukcja poniżej zrealizowanego BUY, nadmiar już kupionych składników względem nowego planu lub niespójne metadane składników; 500 — nieoczekiwany błąd.

**SQLite:** pojedynczy warunkowy `UPDATE helm_cycles` z predykatem CAS obejmującym status, fazę, ilość, postęp BUY i wartości planu. `quantity`, `filled_quantity`, prognozy i `ingredients_json` są zapisywane razem; nie są modyfikowane źródłowe rekordy ledgeru BUY. Konflikt CAS nie pozostawia częściowej aktualizacji.

### `POST /api/cycles/{cycle_id}/partial-fill`

Księguje faktyczny BUY. Flipper zapisuje osobne zdarzenie `OBSERVED_FILL` i aktualizuje agregaty cyklu atomowo; Crafting nadal zapisuje transzę konkretnego składnika.

**Request — `PartialFill`**

```json
{"quantity":2,"total_cost_gp":"175.50","occurred_at":"2026-12-01T11:00:00+01:00","idempotency_key":"flipper-buy-001"}
```

`quantity` to strict integer `>0`; `total_cost_gp` to decimal string. Dla Flippera koszt jest nieujemny (jawne zero jest dozwolone); dla Craftingu zachowany jest dotychczasowy wymóg kosztu dodatniego. `ingredient_item_id` to strict integer `ge=0` lub null i służy wyłącznie do wskazania składnika Craftingu. `occurred_at` jest opcjonalnym ISO-8601 z jawnym offsetem; jego brak oznacza czas rejestracji. Czas zdarzenia nie może poprzedzać rozpoczęcia cyklu ani być z przyszłości. `idempotency_key` jest opcjonalnym ciągiem 1–128 znaków. Klient powinien zachować ten sam klucz przy ponawianiu identycznego żądania; serwer generuje awaryjny klucz, gdy pole pominięto.

Dla Flippera unikalność klucza obejmuje cykl i źródło zdarzenia. Powtórzenie identycznego żądania nie księguje drugi raz. Ten sam klucz z inną ilością, kosztem lub jawnym czasem zdarzenia zwraca konflikt. Klucz po stronie formularza pozostaje zachowany po błędzie żądania i jest usuwany po potwierdzonym zapisie.

**Response 200:** zaktualizowany obiekt cyklu.  
**Statusy:** 200; 409 — konflikt idempotencji, CAS lub nierozpoznana historia legacy; 422 — nieistniejący cykl, niewłaściwy status/faza, przekroczona ilość, koszt, timestamp lub błędna transza; 500 — nieoczekiwany błąd.  
**SQLite:** dla Flippera INSERT do `helm_flipper_buy_fills` i CAS UPDATE `helm_cycles` (`filled_quantity`, `actual_cost_gp`, `cost_source`) w jednej transakcji `BEGIN IMMEDIATE`; dla Craftingu INSERT do `helm_buy_tranches` i dotychczasowa aktualizacja agregatu. Każdy błąd wycofuje całą transakcję.

### `POST /api/cycles/{cycle_id}/manual-buy`

Księguje ręcznie potwierdzony zakup wyłącznie w aktywnym cyklu Flippera w fazie BUY.

**Request — `ManualBuy`**

```json
{
  "quantity": 2,
  "total_cost_gp": "0",
  "occurred_at": "2026-12-01T11:00:00+01:00",
  "reason": "Recovered receipt confirms the operator-entered BUY.",
  "idempotency_key": "manual-buy-001"
}
```

Wymagane są: strict integer `quantity > 0`, nieujemny decimal string `total_cost_gp` (jawne zero jest prawidłowe), ISO-8601 `occurred_at` z jawnym offsetem, niepusty `reason` i niepusty klucz idempotencji 1–128 znaków. Czas nie może poprzedzać rozpoczęcia cyklu ani być późniejszy niż czas rejestracji. Endpoint odrzuca Crafting, cykle nieaktywne, fazę SELL i ilość przekraczającą pozostałą ilość planu.

Zdarzenie otrzymuje `event_source=MANUAL_ENTRY`. Dla normalnego BUY Flippera czas zdarzenia jest sprawdzany względem startu cyklu i chwili rejestracji. Zapis zdarzenia i CAS agregatów `filled_quantity`, `actual_cost_gp`, `cost_source` są atomowe. Samodzielne wpisy ręczne dają `cost_source=MANUAL_BUY`; połączenie z `OBSERVED_FILL` daje `MIXED`.

Identyczny retry z tym samym kluczem i payloadem jest no-op. Ponowne użycie klucza z innym payloadem zwraca konflikt.

**Response 200:** zaktualizowany obiekt cyklu.  
**Statusy:** 200; 409 — konflikt idempotencji lub równoległa zmiana cyklu; 422 — nieprawidłowe pola, nie-Flipper, niewłaściwy stan/faza albo przekroczenie ilości; 500 — nieoczekiwany błąd.  
**SQLite:** INSERT do append-only `helm_flipper_buy_fills` i CAS UPDATE `helm_cycles` w jednej transakcji `BEGIN IMMEDIATE`; błąd wycofuje obie operacje.

### `POST /api/cycles/{cycle_id}/reconcile-buy`

Jest to jawna operacja operatora do odtworzenia historycznego BUY w cyklu o `cost_source=UNKNOWN`. Nie szacuje ani nie uzupełnia danych automatycznie.

**Request — Flipper**

```json
{
  "quantity": 2,
  "total_cost_gp": "175.50",
  "occurred_at": null,
  "reason": "Reconstructed from the archived purchase receipt.",
  "evidence": "receipt archive, document 42",
  "idempotency_key": "reconcile-flipper-001",
  "complete": false
}
```

**Request — Crafting**

```json
{
  "quantity": 4,
  "total_cost_gp": "30.00",
  "ingredient_item_id": 8,
  "occurred_at": null,
  "reason": "Reconstructed from the ingredient receipt.",
  "evidence": "receipt archive, document 43",
  "idempotency_key": "reconcile-crafting-001",
  "complete": false
}
```

Wymagane są strict integer `quantity > 0`, nieujemny decimal string kosztu, niepuste `reason`, `evidence` i `idempotency_key` (1–128 znaków) oraz boolean `complete`. `occurred_at` jest opcjonalny; jeżeli jest znany, musi być ISO-8601 z jawnym offsetem. Brak czasu zdarzenia jest przechowywany jako SQL `NULL`, nigdy zastępowany czasem rejestracji. `recorded_at` nadaje serwer w UTC podczas transakcji. Czas zdarzenia uzgodnienia może poprzedzać `started_at`, ponieważ jest to rekonstrukcja historyczna; nie może jednak wybiegać w przyszłość względem chwili rejestracji.

Dla Flippera `ingredient_item_id` jest zabroniony, a zdarzenie otrzymuje `event_source=LEGACY_RECONCILIATION`. Rekonstrukcja częściowa (`complete=false`) pozostawia agregaty i `cost_source=UNKNOWN`. Przy `complete=true` suma ilości z ledgeru musi dokładnie odpowiadać historycznemu `filled_quantity`; gdy historyczny koszt jest znany, suma Decimal musi być z nim zgodna. Dopiero wtedy operacja atomowo ustawia koszt z ledgeru i wyprowadza źródło kosztu z typów zdarzeń. Operację można wykonać dla aktywnych i wcześniej zamkniętych cykli. Dla zamkniętego cyklu wymagany jest już zapisany `actual_cost_gp` zgodny z ledgerem; reconcile nie zmienia zamkniętych metryk PnL. Zamkniętego cyklu bez zapisanego kosztu nie można tą operacją finalizować.

Dla Craftingu wymagany jest `ingredient_item_id` należący do konkretnej receptury cyklu. Każde żądanie zapisuje osobną transzę z `provenance=LEGACY_RECONCILIATION`, źródłem dowodu, uzasadnieniem, kluczem idempotencji, czasem rejestracji UTC oraz opcjonalnym czasem zdarzenia. Nieprzypisany do składnika koszt nie może zostać zaksięgowany. Przy `complete=true` ilości komponentów muszą wspierać dokładnie historyczną liczbę wyprodukowanych craftów, a suma kosztów — zgadzać się z historycznym agregatem, jeżeli był zapisany. Częściowy reconcile nie odblokowuje zamknięcia.

Identyczny retry jest no-op; ten sam klucz z innymi danymi zdarzenia/transzy zwraca konflikt. Pole `complete` jest dyrektywą finalizacji całego ledgeru, a nie częścią fingerprintu zapisywanego zdarzenia/transzy. Można więc ponowić identyczny wpis pod tym samym kluczem z `complete=true` po dopisaniu pozostałych zdarzeń/transz: retry nie tworzy duplikatu, lecz ponawia walidację i finalizację kompletnego ledgeru. Zmiana danych wpisu przy użytym kluczu nadal powoduje konflikt. Błąd finalizacji lub CAS wycofuje również nową transzę/zdarzenie. Reconcile nie jest ograniczone do fazy BUY; musi jednak pozostać w granicach ilości rzeczywiście zapisanej jako kupiona/wyprodukowana.

**Response 200:** zaktualizowany obiekt cyklu, w Craftingu także szczegóły transz BUY.  
**Statusy:** 200; 409 — konflikt idempotencji albo źródło kosztu nie jest już UNKNOWN; 422 — niepełne/niezgodne dane, nieznany składnik, nieprzypisywalny koszt lub błędna rekonstrukcja; 500 — nieoczekiwany błąd.  
**SQLite:** wszystkie wpisy i ewentualna promocja `cost_source` są wykonywane w jednej transakcji `BEGIN IMMEDIATE`.

### `POST /api/cycles/{cycle_id}/sell`

Przenosi aktywny cykl z fazy BUY do SELL. Zapisuje docelową ilość i cenę SELL; nie zamyka jeszcze cyklu.

**Request — `CycleSell`**

```json
{"quantity":2,"sell_price_gp":"120.00","allow_partial":false}
```

`quantity` to strict integer `>0`; cena to decimal string; `allow_partial` to boolean.

**Response 200:** obiekt cyklu z `phase="SELL"`.  
**Statusy:** 200; 422 — brak BUY fill, ilość poza dostępnym outputem, niewłaściwy stan albo niepotwierdzone niepełne składniki; 500 — nieoczekiwany błąd.  
**SQLite:** UPDATE `helm_cycles` (`phase`, `phase_changed_at`, `sell_price_gp`, `sell_quantity`); bez zapisu do tabel sprzedaży Ładowni.

### `POST /api/cycles/{cycle_id}/record-sale`

Rejestruje faktyczną transzę SELL w jednym kroku. Jeśli cykl jest jeszcze w fazie BUY, serwer atomowo przełącza go do SELL i ustala docelową ilość na podstawie potwierdzonego BUY. Operator przekazuje wyłącznie sprzedaną ilość, łączny wpływ netto GP i klucz idempotencji. Cena jednostkowa, COGS, pozostały koszt, wynik i ROI są wyliczane przez HELM. Po sprzedaży całej dostępnej ilości cykl jest automatycznie zamykany w tej samej transakcji SQLite.

**Request — `CycleSale`**

```json
{"quantity":3,"total_revenue_gp":"375.50","idempotency_key":"sale-001"}
```

**Statusy:** 200; 404 — nieznany cykl; 409 — ponowne użycie klucza z innymi danymi lub konflikt cyklu; 422 — niepotwierdzony BUY, niewłaściwy stan, ilość lub kwota. Identyczny retry jest no-op.

**SQLite:** `BEGIN IMMEDIATE`; append-only INSERT do `helm_sell_fills`, CAS aktualizacja ilości i wpływów, a przy osiągnięciu celu automatyczne zamknięcie i alokacja COGS. Wpis SELL oraz projekcja cyklu są atomowe; błąd wycofuje całą operację.

### `POST /api/cycles/{cycle_id}/partial-sell`

Endpoint zachowany jako kompatybilny alias do nowego rejestratora SELL. Opcjonalne `idempotency_key` zapewnia bezpieczne ponowienie; dla starszych klientów bez klucza serwer generuje identyfikator operacji. Nowy frontend używa `POST /api/cycles/{cycle_id}/record-sale`.

Księguje faktyczny przychód netto części sprzedaży.

**Request — `PartialSell`**

```json
{"quantity":1,"total_revenue_gp":"118.75"}
```

`quantity` to strict integer `>0`; `total_revenue_gp` decimal string.

**Response 200:** zaktualizowany obiekt cyklu.  
**Statusy:** 200; 422 — błędna ilość, przychód, cykl lub faza; 500 — nieoczekiwany błąd.  
**SQLite:** zapis faktycznego partial SELL w Ledgerze; bez mutacji `player_inventory_sales`.

### `POST /api/cycles/{cycle_id}/skip`

Ręcznie pomija aktywny cykl. Endpoint nie przyjmuje body; potwierdzenie decyzji jest wykonywane w interfejsie HELM przed wysłaniem żądania.

**Response 200:** cykl ze statusem `SKIPPED`, czasem `closed_at` i powodem `skip_reason="manually skipped by operator"`.

**Statusy:** 200; 404 — nieznany cykl; 409 — cykl nie jest już `ACTIVE` lub zmienił się równolegle; 500 — nieoczekiwany błąd.

**SQLite:** atomowe przejście `ACTIVE -> SKIPPED` w `helm_cycles`. Operacja zachowuje plan, postęp BUY/SELL, rzeczywiste kwoty i zapisane transze zakupów składników. Czyści wyłącznie pochodne metryki realizacji (COGS, zysk, ROI, czas slotów i odchylenie prognozy), aby pominięty cykl nie przedstawiał częściowego wyniku jako zamkniętego PnL. Status `SKIPPED` zwalnia rezerwację slotów i pozostaje poza zrealizowanymi KPI. Nie istnieje automatyczny limit wieku cyklu.

### `POST /api/cycles/{cycle_id}/close`

Zamyka cykl na podstawie faktycznego przychodu netto oraz kosztu rzeczywistego. Wejściowe `status` przyjmuje `FULL` lub `PARTIAL`; odpowiedź zawiera `CLOSED_FULL` lub `CLOSED_PARTIAL`. Prognozowany `predicted_cost_gp` nie jest fallbackiem dla kosztu rzeczywistego.

**Request — `CycleClose`**

```json
{"actual_received_net_gp":"245.50","actual_cost_gp":"200.00","status":"FULL","sold_quantity":2}
```

`actual_received_net_gp` to wymagany decimal string; `actual_cost_gp` jest opcjonalnym decimal string/null pełniącym wyłącznie rolę asercji; `sold_quantity` strict integer `ge=0` lub null. Rzeczywisty koszt jest pobierany wyłącznie z potwierdzonego ledgeru: dla Flippera z `helm_flipper_buy_fills`, a dla Craftingu z kompletnych transz `helm_buy_tranches`. Brak potwierdzonego ledgeru, `cost_source=UNKNOWN`, niekompletna proweniencja albo niespójne agregaty blokują zamknięcie HTTP 422. Jeżeli `actual_cost_gp` zostało podane i różni się od sumy ledgeru, API zwraca HTTP 422 i wycofuje całą transakcję.

**Response 200:** zamknięty obiekt cyklu z metrykami zrealizowanymi.

**Statusy:** 200; 422 — cykl nie jest ACTIVE, brak rzeczywistego kosztu BUY, koszt Craftingu różni się od sumy transz albo ilość/status/przychód są niespójne; 500 — nieoczekiwany błąd.

**SQLite:** atomowa transakcja `BEGIN IMMEDIATE`; koszt jest wyliczany wyłącznie z potwierdzonych zdarzeń/transz, a żądany koszt — jeśli podano — jest asercją. Rozbieżność lub błąd walidacji powoduje rollback całej operacji. Prognozowany koszt nigdy nie jest zapisywany jako `actual_cost_gp`.

### `POST /api/cycles/{cycle_id}/reopen`

Ponownie otwiera cykl zamknięty statusem `CLOSED_FULL` lub `CLOSED_PARTIAL`.
Endpoint nie przyjmuje body; dashboard wymaga jawnego potwierdzenia operatora.

**Response 200:** cykl ze statusem `ACTIVE` i fazą `BUY`. Historia BUY/SELL,
dotychczasowe `filled_quantity`, `sold_quantity`, `actual_received_net_gp`
oraz potwierdzony koszt BUY pozostają zachowane. HELM czyści wyłącznie
pochodne metryki zamknięcia, resetuje cel SELL i przywraca rezerwację slotów.
Operator może dopisać kolejne BUY, a następnie SELL; nowe wpływy sumują się
z zachowanymi wpływami wcześniejszych transz.

**Statusy:** 200; 404 — nieznany cykl; 409 — cykl nie jest zamknięty jako
`CLOSED_FULL`/`CLOSED_PARTIAL` albo ma historię korekt kosztu; 422 —
niepoprawny zapisany timestamp zamknięcia cyklu; 500 — nieoczekiwany błąd.

**SQLite:** jedna transakcja `BEGIN IMMEDIATE` dopisuje niezmienny wpis
`helm_cycle_reopen_events` i porównawczo aktualizuje projekcję
`helm_cycles`. Źródłowe BUY, SELL i wcześniejsze wpływy nie są edytowane.
W czasie slotów uwzględniane są wyłącznie aktywne okresy przed i po ponownym
otwarciu. Cykli z wpisami `helm_cost_adjustments` nie można obecnie otworzyć,
ponieważ ich snapshoty oczekiwanego stanu są związane z zamkniętym cyklem.

### `POST /api/cycles/{cycle_id}/edit-closed`

Koryguje cykl zamknięty lub `SKIPPED`. Obsługiwane klucze: `filled_quantity`,
`actual_cost_gp`, `sold_quantity`, `sell_quantity`,
`actual_received_net_gp`, `sell_price_gp`, `closed_at`, `status`.
Co najmniej jeden klucz musi być obecny.

**Request — przykład**

```json
{
  "sold_quantity": 2,
  "actual_received_net_gp": "180.00",
  "status": "CLOSED_FULL"
}
```

Kwoty są decimal string/null; ilości są strict integer/null. `closed_at`
musi być ISO-8601 z offsetem. `status` to `CLOSED_FULL`,
`CLOSED_PARTIAL` lub `SKIPPED`.

**Semantyka kosztu:** `actual_cost_gp` jest w tym endpointcie wyłącznie
asercją zgodności. Wysłanie wartości różnej od aktualnego kosztu efektywnego,
w tym jawnego `null` dla istniejącego kosztu, zwraca HTTP 409. Kosztu nie
można zmieniać ani czyścić przez `edit-closed`; służy do tego wyłącznie
`POST /api/cycles/{cycle_id}/adjust-cost`. Przy istniejącej historii korekt
`filled_quantity` pozostaje zgodne z potwierdzonym ledgerem BUY i nie może
zostać dowolnie zmienione. Oryginalne BUY fills i transze Craftingu nigdy
nie są modyfikowane.

Jeżeli cykl ma wpisy `helm_cost_adjustments`, edycje pól pozakosztowych
pozostają dostępne. Zmiana `sold_quantity` wymaga ponownego wyliczenia COGS
z niezmiennego źródłowego BUY oraz sumy korekt kosztu, z zastosowaniem
aktualnego udziału sprzedanego outputu. Pozostałe metryki realizacji są
przeliczane atomowo. Każda niespójność łańcucha korekt, snapshotu
`expected_state` lub projekcji kosztu blokuje edycję fail-closed.
Konflikt CAS zwraca HTTP 409.

**Response 200:** skorygowany obiekt cyklu.

**Statusy:** 200; **409** — cykl nadal ACTIVE, konflikt CAS, próba zmiany
`actual_cost_gp` przez legacy endpoint albo niespójny stan korekt;
**422** — błędna data, ilość, kwota, status lub niedozwolone pole;
500 — nieoczekiwany błąd lub uszkodzony ledger.

**SQLite:** atomowa transakcja `BEGIN IMMEDIATE` aktualizuje projekcję
`helm_cycles`. Rejestr korekt i źródłowe BUY pozostają niezmienne.
Przy przejściu do `SKIPPED` metryki realizacji są czyszczone, ale efektywny
koszt i historia korekt pozostają. Powrót do statusu realizowanego odbudowuje
COGS z ledgeru źródłowego i korekt. `reserved_slots` nie jest zmieniane;
Ładownia pozostaje bez zmian.

### `POST /api/cycles/{cycle_id}/adjust-cost`

Dopisuje korektę efektywnego kosztu całego zamkniętego cyklu. Endpoint
obsługuje Flipper i Crafting, ale wymaga kompletnego, potwierdzonego źródła
BUY. Nie edytuje ani nie usuwa pierwotnych zdarzeń BUY/transz.

**Request — `CycleCostAdjustment`**

```json
{
  "expected_actual_cost_gp": "100.00",
  "new_actual_cost_gp": "120.00",
  "reason": "Corrected purchase receipt.",
  "idempotency_key": "cycle-adjustment-001",
  "source": "OPERATOR"
}
```

`expected_actual_cost_gp` musi odpowiadać bieżącemu kosztowi efektywnemu;
`new_actual_cost_gp` musi być nieujemną kwotą różną od wartości oczekiwanej.
`reason`, `idempotency_key` i `source` są wymagane logicznie
(`source` domyślnie `OPERATOR`). Koszt efektywny to suma potwierdzonego
źródłowego BUY oraz wszystkich `cost_delta_gp` z ledgeru korekt.
COGS zmienia się o `cost_delta_gp × sold_quantity / max_output_quantity`;
w Craftingu zachowana jest zatwierdzona alokacja źródłowego kosztu składników.

Identyczny retry z tym samym kluczem i payloadem jest no-op. Ponowne użycie
klucza z innymi danymi zwraca HTTP 409. Stary koszt niezgodny z aktualnym
stanem, brak potwierdzonego BUY, ujemny COGS albo konflikt CAS
blokują operację. Zapis wpisu audytowego i aktualizacja projekcji cyklu
odbywają się atomowo w `BEGIN IMMEDIATE`; błąd wycofuje obie operacje.

**Response 200:** zaktualizowany obiekt cyklu.

**Statusy:** 200; **409** — niezgodny `expected_actual_cost_gp`,
konflikt idempotencji/CAS lub niekompatybilny stan cyklu; **422** —
brak reason, niepoprawne kwoty, koszt równy wartości oczekiwanej albo
ujemny COGS; 404 — nieznany cykl; 500 — nieoczekiwany błąd.

**SQLite:** INSERT do append-only `helm_cost_adjustments` i CAS UPDATE
`helm_cycles` w jednej transakcji. `expected_state` jest weryfikowany
przed insertem i używany do odtworzenia poprawności historycznej alokacji.

## 3.3. 🩺 Zdrowie statku i odświeżanie

### `GET /`

Zwraca dokument HTML dashboardu.

**Statusy:** 200; 503 — brak pliku UI; 403 — żądanie spoza Tailscale.  
**SQLite:** brak bezpośredniego zapisu.

**Request:** bez body.

**Response 200:** `text/html` (skrót przykładowego dokumentu):
```html
<!doctype html>
<html lang="pl">
  <head><title>HELM</title></head>
  <body><!-- pojedynczy dokument dashboardu --></body>
</html>
```

### `GET /api/dashboard`

Snapshot dla Okazji, Ledgera, Statusu i Kont. Odpowiedź zawiera `accounts`, `opportunities`, `cycles` (do 50), `scan_runs`, `last_scan_at`, `cache`, `market_history`, `services`, `refresh`, `process_rss_mb` i `process_rss_target_mb`. Kolekcje są tablicami, a niedostępne pomiary mogą być null.

**Przykład kształtu**

```json
{
  "accounts":[],
  "opportunities":[],
  "cycles":[],
  "scan_runs":[],
  "last_scan_at":null,
  "cache":{},
  "market_history":{},
  "services":[],
  "refresh":{},
  "process_rss_mb":null,
  "process_rss_target_mb":60
}
```

**Statusy:** 200; 503 — niedostępny Ledger rezerwacji slotów; 500 — nieoczekiwany błąd.

**SQLite:** endpoint wykonuje wyłącznie odczyty danych HELM, Ledgera, cache i historii. Nie zmienia statusów cykli ani rezerwacji.

### `GET /api/status`

Telemetria: `cache`, `market_history`, `services`, `scan_runs`, `refresh`, `process_rss_mb` i docelowy limit pamięci. Niedostępne metryki mogą być null.

**Statusy:** 200; 500 — nieoczekiwany błąd.  
**SQLite:** odczyt `helm_scan_runs`, cache limitera i metadanych historii cen. Bez zapisu cykli.

**Przykład response 200** (telemetria zależy od hosta):
```json
{
  "cache": {},
  "market_history": {},
  "services": [],
  "scan_runs": [],
  "refresh": {
    "state": "idle",
    "job_id": null,
    "started_at": null,
    "finished_at": null,
    "message": null,
    "scanners": [],
    "completed_scanners": [],
    "cooldown_until": null,
    "retry_after_seconds": 0
  },
  "process_rss_mb": null,
  "process_rss_target_mb": 60
}
```

### `GET /api/refresh`

Zwraca stan procesu odświeżania: `state`, `job_id`, `started_at` i `finished_at` (Unix epoch), `message`, `scanners`, `completed_scanners`, `cooldown_until` i `retry_after_seconds`. Przed uruchomieniem część pól jest null.

**Statusy:** 200; 500 — nieoczekiwany błąd.  
**SQLite:** brak bezpośredniej mutacji.

**Przykład response 200** w stanie początkowym:
```json
{
  "state":"idle",
  "job_id":null,
  "started_at":null,
  "finished_at":null,
  "message":null,
  "scanners":[],
  "completed_scanners":[],
  "cooldown_until":null,
  "retry_after_seconds":0
}
```

### `POST /api/refresh`

Uruchamia asynchronicznie Crafting i/lub Flipper.

**Request — `RefreshRequest`**

```json
{"scanners":["crafting","flipper"]}
```

`scanners` to tablica nazw; dozwolone wartości to `crafting` i `flipper`. Brak pola ustawia obie. Pusta lista lub nieznana nazwa zwraca 422. Dodatkowe klucze są zabronione.

**Response 202**

```json
{"job_id":"<uuid>","state":"running"}
```

**Statusy:** 202 — zadanie przyjęte; 409 — skan już działa; 422 — zła lista; 429 — cooldown i `Retry-After`; 500 — nieoczekiwany błąd.

**SQLite:** worker uruchamia istniejące skanery; zapisane wyniki są persystowane w `helm_scan_runs` w `HELM_DB_PATH`. Endpoint nie tworzy cykli.

## 3.4. 🏦 Konta i budżety

### `GET /api/accounts`

Zwraca `{"accounts":[...]}`. Konto zawiera `account_id`, `label`, `max_slots`, `budget_gp`, `occupied_slots`, `available_slots`, `free_slots` i `free_budget_gp`. Sloty są integerami, kwoty stringami.

**Statusy:** 200; 503 — Ledger rezerwacji niedostępny; 500 — nieoczekiwany błąd.  
**SQLite:** read `helm_accounts` z `HELM_DB_PATH` i aktywnych rezerwacji `helm_cycles` z Ledgera.

**Przykład response 200**
```json
{
  "accounts": [
    {
      "account_id":"main",
      "label":"Konto główne",
      "max_slots":6,
      "budget_gp":"2500000",
      "occupied_slots":1,
      "available_slots":5,
      "free_slots":5,
      "free_budget_gp":"2495000",
      "free_budget_label":"2.5M"
    }
  ]
}
```

### `PUT /api/accounts/{account_id}`

Aktualizuje budżet oraz opcjonalny limit maksymalnej liczby slotów.

**Request — `AccountUpdate`**

```json
{"budget_gp":"2500000.00","max_slots":6}
```

`budget_gp` to wymagany decimal string. `max_slots` to strict integer 1–100 albo null/brak (zachowuje obecny limit). `free_slots` jest polem legacy/deprecated, strict integer `ge=0`, ale nie steruje wyliczaniem wolnej dostępności. Inne pola są zabronione.

**Response 200:** zaktualizowany obiekt konta z obliczonymi slotami i `free_budget_gp`.

**Statusy:** 200; 404 — konto nie istnieje; 422 — zły budżet lub limit; 503 — brak Ledgera rezerwacji; 500 — nieoczekiwany błąd.

**SQLite:** UPDATE `helm_accounts`. Wolne sloty są obliczane jako limit minus aktywne rezerwacje `reserved_slots` z Ledgera; nie są osobnym źródłem prawdy.

## 3.5. 💰 Skarbiec Skippy'ego

### `GET /api/analytics?period=30d&account_id=all`

Parametry query:

| Parametr | Typ | Wartości | Domyślnie |
|---|---|---|---|
| `period` | string | 7d, 30d, 90d, all | 30d |
| `account_id` | string | all, main, alt1, alt2 i rozpoznawane aliasy kont | all |

**Response 200 — shape**

```json
{
  "period":"30d",
  "account_id":"all",
  "kpi":{
    "total_net_profit_gp":"125.50",
    "total_cost_gp":"500",
    "total_revenue_gp":"580",
    "total_net_proceeds_gp":"625.50",
    "costed_net_proceeds_gp":"580",
    "uncosted_net_proceeds_gp":"45.50",
    "weighted_roi_pct":"25.10",
    "roi_eligible_cycles_count":3,
    "zero_cogs_cycles_count":1,
    "avg_gp_per_slot_hour":"12.55",
    "slot_hours_eligible_cycles_count":3,
    "slot_hours_missing_cycles_count":1,
    "gp_per_slot_hour_sample_complete":false,
    "avg_cycle_hours":"3.25",
    "closed_count":4,
    "costed_cycles_count":4,
    "uncosted_cycles_count":1,
    "missing_proceeds_count":2,
    "total_closed_count":7,
    "cost_coverage_by_count_pct":"57.14",
    "cost_coverage_by_proceeds_pct":"92.73",
    "win_rate_pct":"75.00",
    "forecast_accuracy_pct":"101.20"
  },
  "operational_counts":{"open_count":1,"skipped_count":0,"forecast_only_count":1},
  "daily_series":[
    {
      "date":"2026-11-28",
      "daily_net_gp":"25.50",
      "cumulative_net_gp":"125.50",
      "cumulative_expected_gp":"124",
      "cycles_count":1,
      "daily_net_proceeds_gp":"80",
      "cumulative_net_proceeds_gp":"625.50",
      "daily_costed_net_proceeds_gp":"60",
      "cumulative_costed_net_proceeds_gp":"580",
      "daily_uncosted_net_proceeds_gp":"20",
      "cumulative_uncosted_net_proceeds_gp":"45.50",
      "total_closed_count":2,
      "costed_cycles_count":1,
      "uncosted_cycles_count":1,
      "missing_proceeds_count":0
    }
  ],
  "by_source":{"CRAFTING":{},"FLIPPER":{}},
  "by_account":[],
  "top_items":[]
}
```

`avg_gp_per_slot_hour` jest liczone wyłącznie z cykli mających nie-null `slot_hours`: zysk tych samych cykli tworzy licznik, a ich czasy tworzą mianownik. `slot_hours=NULL` oznacza brak danych; zysk takiego cyklu nie trafia do GP/slot-hour, ale pozostaje w pozostałych KPI PnL/ROI. Znane `slot_hours=0` jest wartością kwalifikującą się, a nie brakiem: cykl zwiększa `slot_hours_eligible_cycles_count` i jego zysk trafia do licznika, natomiast do sumy czasu wnosi zero. Jeżeli łączna suma `slot_hours` jest nie-dodatnia, `avg_gp_per_slot_hour` pozostaje `null`, nawet gdy próba jest kompletna. `slot_hours_missing_cycles_count` zlicza kosztowane cykle z nieznanym czasem, a `slot_hours_eligible_cycles_count` zlicza cykle z nie-null czasem. `gp_per_slot_hour_sample_complete` jest `true` wyłącznie dla niepustej próby bez brakujących czasów. Te same trzy pola są dostępne w `by_source`, `by_account` i `top_items`. Pozostałe KPI zysku/ROI nadal obejmują cykle kosztowane niezależnie od kompletności `slot_hours`.

Kwoty i wskaźniki dziesiętne to stringi; pola coverage i ROI mogą być null, gdy ich mianownik wynosi zero; liczniki są integerami; kolekcje mogą być puste. `roi_eligible_cycles_count` liczy cykle z dodatnim COGS uwzględniane w ważonym ROI, a `zero_cogs_cycles_count` liczy cykle z potwierdzonym COGS równym zero. Zerowy COGS pozostaje znanym kosztem dla coverage i PnL, ale nie wnosi zysku do licznika ROI ani kosztu do jego mianownika. `daily_series[].date` to kalendarzowa data Europe/Warsaw. Czas trwania cyklu nadal liczony jest na timestampach UTC.

Do rzeczywistych metryk finansowych wchodzą wyłącznie zamknięte cykle (`CLOSED_FULL` i `CLOSED_PARTIAL`) z nie-null `actual_received_net_gp` oraz nie-null `cogs_gp`. Wartość `cogs_gp="0"` jest znanym kosztem zerowym. **`actual_cost_gp` nie jest fallbackiem dla COGS**, a `predicted_cost_gp` nigdy nie jest podstawą PnL ani ROI. Zrealizowany PnL jest liczony jako `actual_received_net_gp - cogs_gp`.

Znane `actual_received_net_gp` jest raportowane jako wpływy netto niezależnie od kompletności COGS. `total_net_proceeds_gp` jest nową, kanoniczną sumą wszystkich znanych wpływów. Istniejące `total_revenue_gp` zachowuje dotychczasową semantykę costed-only i jest równoważne `costed_net_proceeds_gp`; nie zmieniać jej po cichu. `uncosted_net_proceeds_gp` obejmuje wpływy z cykli bez COGS. Suma `costed_net_proceeds_gp + uncosted_net_proceeds_gp` uzgadnia się z `total_net_proceeds_gp`. Rekordy z nieznanym wpływem trafiają do `missing_proceeds_count` i nie wnoszą wpływów ani PnL.

`closed_count` oraz grupowe `cycles_count` zachowują dotychczasową semantykę liczby cykli kosztowanych. `costed_cycles_count` jest jawnym aliasem; `uncosted_cycles_count` liczy cykle ze znanym wpływem, ale bez COGS; `total_closed_count` liczy wszystkie zamknięte cykle w zakresie; `missing_proceeds_count` liczy zamknięte cykle bez znanego wpływu. `operational_counts.forecast_only_count` pozostaje kompatybilnym, przestarzałym aliasem `uncosted_cycles_count`.

`cost_coverage_by_count_pct` = kosztowane cykle / wszystkie zamknięte cykle × 100. `cost_coverage_by_proceeds_pct` = wpływy z cykli kosztowanych / wszystkie znane wpływy netto × 100. Oba pola są null przy zerowym mianowniku. PnL, koszt, ROI, win rate, GP/slot-hour, średni czas cyklu i forecast accuracy są liczone wyłącznie na populacji kosztowanej. W `daily_series`, `by_source`, `by_account` i `top_items` pola wpływów oraz liczniki kompletności obejmują całą populację zamkniętych cykli, a PnL i ROI pozostają costed-only.

`actual_received_net_gp` oznacza faktyczny wpływ netto/proceeds w HELM, a nie deklarację księgowego przychodu zgodnego z IFRS. `ACTIVE` i `SKIPPED` pozostają poza populacją zrealizowanych cykli.

**Statusy:** 200; 422 — nieznany okres/konto; 503 — Ledger niedostępny; 500 — nieoczekiwany błąd.  
**SQLite:** read-only SELECT z `helm_cycles` w `HELM_JOURNAL_DB_PATH`; bez zapisów.

## 3.6. 📦 Ładownia

### `GET /api/inventory`

Zwraca stan pozycji, katalog, cache ksiąg BID i kubełki historii cen, podatek, sumy, lidera oraz wolne sloty. Parametr `profile` przyjmuje `FAST CASH`, `BALANCED` lub `PATIENT`; domyślnie `BALANCED`, nieznana wartość daje 422. Profile wpływają na rekomendację, nie na źródłowe dane ani księgę.

Wycena szybkiej likwidacji sumuje widoczne poziomy BID do ilości zapasu i pokazuje pokrytą część netto po podatku. Nie oznacza gwarantowanego fillu. Osobno `historical_bucket_mean_gross_gp` i `historical_bucket_mean_net_gp` pokazują średnią ważoną wolumenem z agregowanych kubełków historii. `estimated_patient_net_gp` skaluje tę referencyjną średnią przez stan pozycji; jest szacunkiem referencyjnym, nie prognozą realizacji. `observed_competitive_ask_gp` pochodzi z ostatniej świeżej księgi ASK i opisuje aktualną konkurencję sprzedających; nie jest ceną transakcji ani automatycznym celem listingu. Wolumen i relacja zapasu do wolumenu nie implikują czasu sprzedaży. Żadne z tych pól nie jest percentylem transakcji.

Każda pozycja zawiera `recommended_action`: `SELL_NOW`, `LIST_AND_WAIT`, `HOLD` lub `INSUFFICIENT_DATA`, a także `recommended_quantity`, `decision_quality`, `reason_codes`, `trend_status`, `trend_change_pct` i `history_coverage_days`. Decyzja jest deterministyczną heurystyką profilu opartą o BID netto, bieżący ASK i średnią ważoną wolumenem z kubełków: nie jest prawdopodobieństwem ani prognozą sprzedaży. `bid_unit_net_gp` i `listing_quote_gross_gp` pozwalają porównać opcję szybkiej sprzedaży z aktualną konkurencją; `listing_quote_net_gp` jest jedynie wartością przy bieżącym ASK dla całego stanu, nie oczekiwanym wpływem. Kierunek trendu porównuje kubełki z ostatniej doby z wcześniejszymi kubełkami do 7 dni; po wdrożeniu cache zbiera okna `1d` przez kolejne odświeżenia, więc początkowo może zwracać `WARMING_UP`.

Pojedynczy element zawiera m.in. `recommended_action`, `recommended_quantity`, `decision_quality`, `reason_codes`, `trend_status`, `trend_change_pct`, `history_coverage_days`, `recent_bucket_mean_gross_gp`, `prior_bucket_mean_gross_gp`, `bid_unit_net_gp`, `listing_quote_gross_gp`, `listing_quote_net_gp`, `coverage_ratio`, `covered_quantity`, `uncovered_quantity`, `quick_liquidation_covered_net_gp`, `history_status`, `liquidity_status`, zgodnościowe pole `recommendation`, `data_status`, `trade_volume_1d`, `stock_to_daily_volume`, `observed_competitive_ask_gp`, `history_fetched_at`, `limitations`, `book_status`, `book_captured_at`, `book_age_seconds`, `refresh_status.book`, `refresh_status.history` oraz dane pozycji. Każdy stan zasobu w `refresh_status` zawiera `status`, `consecutive_failures`, `last_attempt_at`, `next_retry_at` i bezpieczny `error_type`; surowe wyjątki nie są zwracane. Odpowiedź zawiera również `refresh_telemetry` z `last_run_at`, `duration_seconds`, `pending`, `refreshed`, `skipped_backoff`, `failed`, `batch_size` i `batch_limit`. Agregaty to `quick_liquidation_covered_net_gp`, `quick_liquidation_complete`, `estimated_patient_net_gp`, `stock_quantity`, `covered_quantity`, `unpriced_items` i `net_sales_receipts_gp`. Pole `realized_gp` pozostaje zgodnościowym aliasem wpływów netto ze sprzedaży; nie oznacza zysku. Pola P75, `patience_gp` i percentyle nie należą do nowego kontraktu.

**Przykładowy kształt**

```json
{
  "profile":"BALANCED",
  "items":[{
    "item_id":42,
    "item_name":"Iron ore",
    "quantity":5,
    "tradeable":true,
    "catalog_known":true,
    "profile":"BALANCED",
    "recommendation":"NO_DATA",
    "recommended_action":"INSUFFICIENT_DATA",
    "recommended_quantity":null,
    "decision_quality":"LOW",
    "reason_codes":["FRESH_TRADEABLE_BOOK_AND_TAX_REQUIRED"],
    "trend_status":"WARMING_UP",
    "trend_change_pct":null,
    "history_coverage_days":"0",
    "recent_bucket_mean_gross_gp":"12",
    "prior_bucket_mean_gross_gp":null,
    "bid_unit_net_gp":null,
    "listing_quote_gross_gp":null,
    "listing_quote_net_gp":null,
    "coverage_ratio":"0",
    "liquidity_status":"UNKNOWN",
    "data_quality":"OK",
    "history_status":"OK",
    "samples":48,
    "covered_quantity":null,
    "uncovered_quantity":null,
    "quick_liquidation_covered_net_gp":null,
    "historical_bucket_mean_gross_gp":"12",
    "historical_bucket_mean_net_gp":"11.4",
    "estimated_patient_net_gp":"57",
    "observed_competitive_ask_gp":null,
    "trade_volume_1d":"1200",
    "stock_to_daily_volume":"0.004166666666666666666666666667",
    "bids":[],
    "book_status":"missing",
    "book_captured_at":"2026-11-28T09:00:00Z",
    "book_age_seconds":60,
    "last_alert_at":null
  }],
  "catalog":[],
  "tax_rate":"5",
  "tax_source":"api_cache",
  "tax_source_reason":null,
  "tax_fetched_at":"2026-11-28T09:00:00Z",
  "net_now_gp":null,
  "quick_liquidation_covered_net_gp":"0",
  "quick_liquidation_complete":false,
  "stock_quantity":5,
  "covered_quantity":0,
  "estimated_patient_net_gp":"57",
  "net_sales_receipts_gp":"0",
  "realized_gp":"0",
  "leader":{"item_id":42,"item_name":"Iron ore","net_now_gp":"50"},
  "slots":{"slots_unavailable":false,"accounts":[]},
  "book_ttl_seconds":300
}
```

Historia jest odświeżana w tle maksymalnie co 6 godzin; błędna odpowiedź nie usuwa ostatnich kompletnych wierszy, ale jej status nie pozwala traktować ich jako aktualnej referencji. `items=[]` jest poprawną pustą Ładownią; sumy wycen wynoszą `"0"`. Jeśli brakuje świeżej księgi lub podatku, szybka wycena nie jest uznawana za kompletne znane saldo. `net_sales_receipts_gp` zawiera wyłącznie znane ręcznie zarejestrowane wpływy netto i nie jest COGS, ROI ani PnL.

**Statusy:** 200; 503 — baza HELM lub cache niedostępne; 500 — nieoczekiwany błąd.  
**SQLite:** read-only `player_inventory`, `player_inventory_sales`, `helm_item_catalog`, `helm_inventory_books`, `helm_inventory_history_state`, `helm_inventory_refresh_state` i rezerwacje Ledgera. Odczyt endpointu nie wykonuje zapytań do zewnętrznego API. Osobny worker wykonuje wyłącznie GET i używa wspólnego limitera 45 żądań / 60 s. Worker sprawdza cache co 60 s, zachowuje TTL księgi 300 s i historii 6 h oraz przetwarza maksymalnie 4 pozycje na przebieg. Kolejka preferuje uzbrojone alerty, następnie najstarsze dane i `item_id`. Błędy księgi/historii są ponawiane po 1, 2, 5, 10 i maksymalnie 15 minutach; `Retry-After` dla 429 może wydłużyć opóźnienie do limitu 15 minut. Udany odczyt zeruje licznik błędów. Błędna próba nie przesuwa czasu ostatniej poprawnej migawki, a dane pozostają fail-closed.

### `POST /api/inventory/upsert`

Dodaje przedmiot albo ustawia dokładny stan.

**Request — `InventoryUpsert`**

```json
{"item_id":42,"item_name":"Iron ore","quantity":5}
```

`item_id` i `quantity` to strict integer `ge=0`; `item_name` ma 1–200 znaków.

**Response 200:** `{"ok":true,"item_id":42}`.  
**Statusy:** 200; 422 — walidacja, błąd SQLite lub ilość niedozwolona; 500 — nieoczekiwany błąd.  
**SQLite:** UPSERT `player_inventory`. **`quantity=0` usuwa wiersz** z `player_inventory`; nie tworzy rekordu sprzedaży i nie zmienia `realized_gp`.

### `POST /api/inventory/sell`

Zapisuje rzeczywistą sprzedaż.

**Request — `InventorySale`**

```json
{"item_id":42,"quantity_sold":2,"net_total_gp":"23.75"}
```

`item_id` i `quantity_sold` są strict integerami; ilość sprzedana musi być dodatnia. `net_total_gp` to decimal string `ge=0`.

**Response 200:** `{"ok":true,"sale_id":123}`.  
**Statusy:** 200; 422 — brak itemu, zbyt mały stan lub błąd danych/SQLite; 500 — nieoczekiwany błąd.  
**SQLite:** transakcja `BEGIN IMMEDIATE` zmniejsza `player_inventory.quantity` (wiersz pozostaje, także przy wartości 0), a następnie dodaje rekord do `player_inventory_sales` z kwotą netto, podatkiem i UTC timestampem. Sprzedaż zwiększa `realized_gp`.

### `POST /api/inventory/undo-sale`

Cofa konkretną sprzedaż.

**Request — `InventoryUndoSale`**

```json
{"sale_id":123}
```

`sale_id` to strict integer `>0`.

**Response 200**

```json
{"ok":true,"sale_id":123,"undone":true}
```

Powtórne Undo daje `undone=false`; nieznany identyfikator to 404.

**Statusy:** 200; 404 — sprzedaż nie istnieje; 503 — baza Ładowni niedostępna; 500 — nieoczekiwany błąd.

**SQLite:** transakcja ustawia `player_inventory_sales.undone_at` i dodaje sprzedaną ilość do aktualnego stanu albo odtwarza brakujący wiersz `player_inventory`. Sprzedaż z `undone_at IS NOT NULL` wypada z sumy `realized_gp`. Undo nie odtwarza historycznej migawki całej Ładowni i nie cofa ręcznego upsertu.

## 4. Synchronizacja stref czasowych

1. Warstwa Ledgera waliduje ISO-8601 z offsetem i normalizuje zapis do UTC/`Z`. Timestamp bez offsetu jest odrzucany przez formularz edycji zamkniętego cyklu.
2. `started_at`, `phase_changed_at` i `closed_at` są przechowywane jako UTC. Obliczanie elapsed hours i wieku pozycji opiera się na czasie bezwzględnym i nie dodaje godzin przy zmianie DST.
3. Formularz zamkniętego cyklu konwertuje UTC do lokalnego `datetime-local` przeglądarki; zapis dodaje bieżący offset przeglądarki. Backend normalizuje timestamp ponownie do UTC.
4. Skarbiec wyznacza granice okresów i klucze dzienne w kalendarzu `Europe/Warsaw`. `daily_series[].date` jest datą lokalną, nie datą UTC.
5. Alarm wieku aktywnej pozycji `>24h` jest wyznaczany z różnicy epoch milliseconds i jest niezależny od renderowania czasu ściennego.

## 5. Wyniki audytu stanów brzegowych

| Przypadek | Zachowanie UI / API | Dowód |
|---|---|---|
| `null` | Formatery pokazują `n/d`; nullable P75 nie dostaje sufiksu GP; brak wartości pozostaje nullable | `fmt`, `fmt2`, `renderInventoryStats`, DOM Vault |
| `"0"` | Zero pozostaje poprawną kwotą i nie jest utożsamiane z null | test pustej Ładowni; formatery |
| Kwoty >100M GP | Kwoty pozostają decimal string; formatery pieniężne korzystają z BigInt; 100M jest bezpieczne dla Number używanego do geometrii SVG | `fmt2`, `compactGpAmount`, kod osi wykresu |
| `[]` | Puste listy renderują puste stany i nie przerywają renderera | renderery Dashboardu, Ledgera, Skarbca i Ładowni |
| HTTP 409 | Konflikt CAS i zajęty refresh są przechwytywane; Ledger pokazuje komunikat operatora | `cycleEditErrorMessage` i test DOM 409 |
| HTTP 422 | Zachowany status i komunikat; formularze nie usuwają draftu przy błędzie | wspólny `api()`, testy Ledger/Ładowni |
| HTTP 500 | Helper odrzuca non-OK; loadery Dashboardu, Ładowni i Skarbca przechwytują wyjątek | `load()`, `loadInventory()`, `loadVault()` |
| Polling 15 s | Każdy loader jest oddzielny; focus i drafty formularzy mają osłony przed rerenderem | `setInterval`, DOM Ledger i Vault |

**Granica dowodu:** repozytorium ma testy 409/422 i regresje pollingu, ale nie ma osobnego testu integracyjnego 500 dla każdej kombinacji endpoint × zakładka. Potwierdzono wspólny helper i lokalne `try/catch`; nie opisujemy tego jako pełnej macierzy 6×500.

## 6. Granice odpowiedzialności

- HELM wycenia i zapisuje lokalne dane operatora. Nie wykonuje automatycznych zakupów ani sprzedaży.
- Ledger zapisuje ręczne fakty BUY/SELL. Nie aktualizuje automatycznie Ładowni.
- Ładownia i Ledger są osobnymi domenami i tabelami. Undo sprzedaży z Ładowni nie cofa transakcji Ledgera.
- `GET /api/dashboard` wykonuje wyłącznie odczyty i nie zmienia statusów cykli ani rezerwacji.
- Cykl `ACTIVE` pozostaje aktywny niezależnie od wieku; pominięcie wymaga jawnego wywołania `POST /api/cycles/{cycle_id}/skip` przez operatora.
- W aktywnej aplikacji istnieje 20 tras. Nie ma tras HTTP PATCH ani DELETE.
