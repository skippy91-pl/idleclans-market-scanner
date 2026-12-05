> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-12-03  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# HELM API po Barney'owemu 🦕

> [!NOTE]
> Ten przewodnik opowiada o prywatnym API HELM. To nie jest publiczne API gry. HELM jest dostępny przez Tailscale, a Swagger/ReDoc/OpenAPI są wyłączone. Nie każdy musi oglądać drzwi do maszynowni.

## Spis treści

- [Mapa okrętu](#mapa-okretu)
- [Trzy różne przyciski Ładowni](#trzy-rozne-przyciski-ladowni)
- [🩺 Zdrowie statku](#-zdrowie-statku)
- [🔭 Radar Okazji](#-radar-okazji)
- [📒 Ledger cykli](#-ledger-cykli)
- [🏦 Konta i budżety](#-konta-i-budzety)
- [💰 Skarbiec Skippy'ego](#-skarbiec-skippyego)
- [📦 Ładownia](#-ladownia)
- [Ściąga typów i błędów](#sciaga-typow-i-bledow)

## Mapa okrętu

Telefon niesie wiadomość przez prywatną bramę Tailscale. FastAPI kieruje ją do odpowiednich drzwi, a Pydantic pilnuje, czy paczka ma prawidłową etykietę. Jeśli ktoś wpisze trzy i pół miecza w pole na liczbę całkowitą, strażnik odeśle paczkę z 422.

```mermaid
flowchart TD
    A["📱 Telefon / przeglądarka"] --> B["🔐 Tailscale — prywatna brama"]
    B --> C["🚪 Uvicorn + FastAPI"]
    C --> D{"🛡️ Strażnik Pydantic<br/>typy, zakresy, extra=forbid"}
    D -->|"Nie pasuje"| E["⛔ HTTP 422"]
    D -->|"Paczka prawidłowa"| F{"🧭 Router endpointu"}
    F --> G["🗃️ HELM_DB_PATH<br/>konta, skany, Ładownia"]
    F --> H["📒 HELM_JOURNAL_DB_PATH<br/>cykle i transze BUY"]
    F --> I["📚 IDLECLANS_CACHE_DB<br/>katalog, księgi, podatek"]
    F --> J["🕰️ MARKET_HISTORY_DB_PATH<br/>percentyle — tylko odczyt"]
    H --> K["📦 Odpowiedź JSON"]
    G --> K
    I --> K
    J --> K
    classDef gate fill:#172554,stroke:#60a5fa,color:#eff6ff,stroke-width:2px
    classDef bad fill:#450a0a,stroke:#f87171,color:#fee2e2
    classDef db fill:#052e16,stroke:#4ade80,color:#dcfce7
    class D gate
    class E bad
    class G,H,I,J db
```

> [!IMPORTANT]
> Kwoty GP i ROI podróżują jako tekst, np. `"123.45"`. Tak działa dokładny zapis dziesiętny `Decimal`. Nie wysyłaj kwot jako JSON number. Pieniądze wolą matematykę, nie wróżenie.

> [!TIP]
> `null` to „nie znam wartości”, `"0"` to „znam wartość i wynosi zero”, a `[]` to „lista jest pusta”. Trzy różne pudełka. Nie wrzucamy ich do jednego worka.

## Trzy różne przyciski Ładowni

Na ekranie wyglądają podobnie, ale robią zupełnie inne rzeczy. Oto mały dramat w trzech aktach.

```mermaid
flowchart TD
    A["✍️ Korekta stanu: ustaw 0"] --> B["DELETE wiersza player_inventory"]
    C["💰 Sprzedaż: sprzedaj sztuki"] --> D["Zmniejsz ilość + INSERT player_inventory_sales"]
    D --> E["↩️ Undo sprzedaży"]
    E --> F["undone_at + dodaj sztuki do bieżącego stanu"]
    B --> G["Brak wpisu sprzedaży<br/>realized_gp bez zmian"]
    F --> H["Sprzedaż wypada z realized_gp"]
    classDef manual fill:#1e3a8a,stroke:#93c5fd,color:#eff6ff
    classDef sale fill:#14532d,stroke:#86efac,color:#ecfdf5
    classDef undo fill:#713f12,stroke:#fcd34d,color:#fffbeb
    class A,B,G manual
    class C,D sale
    class E,F,H undo
```

> [!WARNING]
> **Undo cofa sprzedaż, a nie ręczną korektę.** Przy sprzedaży wraca ilość zapisana w rekordzie sprzedaży, dodana do aktualnego stanu. System nie przywraca migawki całej Ładowni. Korekta `upsert quantity=0` usuwa wiersz i nie tworzy sprzedaży.

## 🩺 Zdrowie statku

To tablica rozdzielcza i sonar. `GET /api/dashboard` wykonuje wyłącznie odczyty: nie zmienia statusów cykli ani rezerwacji. Stary cykl pozostaje `ACTIVE` niezależnie od wieku, dopóki operator nie pominie go jawnie przez `POST /api/cycles/{cycle_id}/skip`.

| Przycisk / Drzwi | Adres API | Co robi chochlik w środku? | Kiedy strażnik mówi STOP? |
|---|---|---|---|
| Otwórz panel | `GET /` | Oddaje HTML HELM | 503, gdy brakuje pliku UI; 403 poza tailnetem |
| Snapshot wspólny | `GET /api/dashboard` | Konta, okazje, Ledger, status, cache i RSS | 503, gdy Ledger slotów jest niedostępny |
| Status | `GET /api/status` | Telemetria cache, skanów, usług i pamięci | 500 przy nieoczekiwanej awarii |
| Stan odświeżania | `GET /api/refresh` | Pokazuje stan i czasy zadania | 500 przy nieoczekiwanej awarii |
| Uruchom skan | `POST /api/refresh` | Startuje Crafting i/lub Flipper w tle | 409: skan już trwa; 422: zła lista; 429: cooldown |

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — odczyt dashboardu</summary>

**Żądanie:** `GET /api/dashboard` bez body.

**Odpowiedź (kształt skrócony):**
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

Puste kolekcje to `[]`; pomiar, którego nie ma, to `null`. Dashboard nie zmienia statusu cyklu przy odczycie. `ACTIVE` pozostaje bezterminowo; pominięcie wymaga ręcznej akcji operatora przez `POST /api/cycles/{cycle_id}/skip`.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — uruchom skaner</summary>

**Żądanie:** `POST /api/refresh`

```json
{"scanners":["crafting","flipper"]}
```

**Odpowiedź 202:**
```json
{"job_id":"<uuid>","state":"running"}
```

Jeśli zadanie już działa, przyjdzie 409. Jeśli serwer odpoczywa po poprzednim skanie, przyjdzie 429 z `Retry-After`.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — otwarcie panelu</summary>

**Żądanie:** `GET /`, bez body.

**Odpowiedź 200:** HTMLResponse, `Content-Type: text/html`.
```html
<!doctype html>
<html lang="pl"><head><title>HELM</title></head><body>…</body></html>
```

Brak pliku interfejsu daje 503.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — status systemu</summary>

**Żądanie:** `GET /api/status`, bez body.

**Odpowiedź 200:**
```json
{
  "cache": {},
  "market_history": {},
  "services": [],
  "scan_runs": [],
  "refresh": {"state":"idle","retry_after_seconds":0},
  "process_rss_mb": 32.5,
  "process_rss_target_mb": 60
}
```

Wartości telemetryczne zależą od hosta i konfiguracji usług.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — stan odświeżania</summary>

**Żądanie:** `GET /api/refresh`, bez body.

**Odpowiedź 200 w stanie początkowym:**
```json
{
  "state":"idle","job_id":null,"started_at":null,"finished_at":null,
  "message":null,"scanners":[],"completed_scanners":[],
  "cooldown_until":null,"retry_after_seconds":0
}
```
</details>


## 🔭 Radar Okazji

Radar nie kupuje przedmiotów. Liczy, czy ilość mieści się w budżecie, slotach i widocznej głębokości księgi. To kalkulator, nie robot handlowy.

| Przycisk / Drzwi | Adres API | Co robi chochlik w środku? | Kiedy strażnik mówi STOP? |
|---|---|---|---|
| Przelicz ilość | `POST /api/opportunities/quote` | Wycena C-lite dla konta i ilości | 404: okazja/konto zniknęło; 422: brak slotów, budżetu lub głębokości |

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — wycena</summary>

**Żądanie:**
```json
{"opportunity_id":"flipper:42:example","account_id":"main","quantity":3}
```

**Odpowiedź 200:**
```json
{
  "quantity":3,
  "quantity_kind":"units",
  "output_quantity":3,
  "required_capital_gp":"300",
  "total_input_cost_gp":"300",
  "net_revenue_gp":"330.75",
  "net_profit_gp":"30.75",
  "buy_unit_cost_gp":"100",
  "sell_unit_price_gp":"115.25",
  "max_qty":12
}
```

Kwoty są stringami. Dla Craftingu `quantity_kind="crafts"` i odpowiedź może zawierać `shopping_list`.
</details>

## 📒 Ledger cykli

Ledger to zeszyt prawdziwych zdarzeń BUY i SELL. Prognoza może podpowiedzieć, co robić, ale do zeszytu trafiają fakty.

| Przycisk / Drzwi | Adres API | Co robi chochlik w środku? | Kiedy strażnik mówi STOP? |
|---|---|---|---|
| Lista cykli | `GET /api/cycles` | Zwraca do 200 cykli | 500 przy awarii odczytu |
| Przyjmij okazję | `POST /api/cycles` | Tworzy cykl ACTIVE w fazie BUY | 404: brak okazji/konta; 422: sizing/sloty nie pozwalają |
| Partial BUY | `POST /api/cycles/{cycle_id}/partial-fill` | Księguje rzeczywisty zakup / transzę składnika | 422: zła faza, ilość lub cykl |
| Przejdź do SELL | `POST /api/cycles/{cycle_id}/sell` | Ustawia fazę SELL i cel ilościowy | 422: brak BUY fill albo zły stan |
| Partial SELL | `POST /api/cycles/{cycle_id}/partial-sell` | Dopisuje faktyczny przychód netto | 422: zła ilość/faza |
| Zamknij cykl | `POST /api/cycles/{cycle_id}/close` | Zapisuje koszt, wpływ i wynik | 422: niespójny koszt, ilość lub status |
| Popraw zamknięty cykl | `POST /api/cycles/{cycle_id}/edit-closed` | Atomowo koryguje rozliczenie | 409: CAS / cykl aktywny; 422: błędne dane |

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — utworzenie cyklu</summary>

**Żądanie:**
```json
{"opportunity_id":"crafting:recipe:42","account_id":"main","quantity":2,"reserved_slots":1}
```

**Odpowiedź 200:** obiekt cyklu z `status="ACTIVE"`, `phase="BUY"` i `filled_quantity=0`. Kwoty prognozy są stringami.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — partial BUY i przejście do SELL</summary>

**Partial BUY — `POST /api/cycles/{cycle_id}/partial-fill`:**
```json
{"quantity":2,"total_cost_gp":"175.50","ingredient_item_id":123}
```

**SELL — `POST /api/cycles/{cycle_id}/sell`:**
```json
{"quantity":2,"sell_price_gp":"120.00","allow_partial":false}
```

Oba endpointy zwracają zaktualizowany cykl. W Craftingu `ingredient_item_id` wskazuje składnik; w zwykłym Flipperze pomiń pole.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — partial SELL i zamknięcie</summary>

**Partial SELL — `POST /api/cycles/{cycle_id}/partial-sell`:**
```json
{"quantity":1,"total_revenue_gp":"118.75"}
```

**Zamknięcie — `POST /api/cycles/{cycle_id}/close`:**
```json
{"actual_received_net_gp":"245.50","actual_cost_gp":"200.00","status":"FULL","sold_quantity":2}
```

Status wejściowy to `FULL` lub `PARTIAL`. `actual_received_net_gp` to wpływ netto, a nie cena wystawienia.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — korekta zamkniętego cyklu</summary>

**Żądanie:** `POST /api/cycles/{cycle_id}/edit-closed`

```json
{
  "actual_cost_gp":"205.00",
  "actual_received_net_gp":"252.50",
  "closed_at":"2026-11-28T00:30:00+01:00",
  "status":"CLOSED_FULL"
}
```

**Odpowiedź 200:** skorygowany obiekt cyklu. Konflikt CAS daje 409, walidacja 422. Koszt Craftingu zmienia zapisane transze BUY; rezerwacja slotów się nie zmienia.
</details>

> [!WARNING]
> Wiek pozycji pokazuje ostrzeżenia po 24 h, 48 h i 7 dniach. Nie zamykają one cyklu; status `ACTIVE` utrzymuje się do ręcznego pominięcia lub normalnego zamknięcia.

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — lista cykli</summary>

**Żądanie:** `GET /api/cycles`, bez body.

**Odpowiedź 200:**
```json
{
  "cycles": [
    {
      "cycle_id":"cycle-example","account_id":"main",
      "opportunity_id":"flipper:42:example","scanner":"flipper",
      "item_id":42,"item_name":"Iron ore","quantity":2,
      "filled_quantity":0,"reserved_slots":1,"status":"ACTIVE","phase":"BUY",
      "started_at":"2026-11-28T09:00:00Z",
      "phase_changed_at":"2026-11-28T09:00:00Z","closed_at":null,
      "predicted_cost_gp":"200","predicted_profit_gp":"20",
      "actual_cost_gp":null,"actual_received_net_gp":null,
      "sold_quantity":0,"ingredients":null
    }
  ]
}
```

Brak wpisów daje `{"cycles":[]}`.
</details>


## 🏦 Konta i budżety

Konto ma budżet i limit slotów. Wolne sloty nie są wpisywane ręcznie. System oblicza je z aktywnych rezerwacji Ledgera.

| Przycisk / Drzwi | Adres API | Co robi chochlik w środku? | Kiedy strażnik mówi STOP? |
|---|---|---|---|
| Lista kont | `GET /api/accounts` | Budżet, limit, zajęte i wolne sloty | 503: Ledger slotów niedostępny |
| Zapisz budżet i limit | `PUT /api/accounts/{account_id}` | Aktualizuje budżet GP i opcjonalnie max_slots | 404: konto nie istnieje; 422: błędna kwota/limit |

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — zmiana budżetu</summary>

**Żądanie:**
```json
{"budget_gp":"2500000.00","max_slots":6}
```

**Odpowiedź 200:** obiekt konta z `account_id`, `budget_gp`, `max_slots`, `occupied_slots`, `available_slots` i `free_budget_gp`. Kwoty pozostają tekstem.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — lista kont i wolnych slotów</summary>

**Żądanie:** `GET /api/accounts`, bez body.

**Odpowiedź 200:**
```json
{
  "accounts": [
    {
      "account_id":"main","label":"Konto główne",
      "max_slots":6,"budget_gp":"2500000",
      "occupied_slots":1,"available_slots":5,"free_slots":5,
      "free_budget_gp":"2495000","free_budget_label":"2.5M"
    }
  ]
}
```

Wolne sloty są wyliczane z aktywnych rezerwacji Ledgera.
</details>


## 💰 Skarbiec Skippy'ego

Skarbiec czyta zamknięte cykle. Nie bierze prognozy za zysk, nie dolicza aktywnego cyklu do zrealizowanego PnL i nie udaje, że `SKIPPED` to udana transakcja.

| Przycisk / Drzwi | Adres API | Co robi chochlik w środku? | Kiedy strażnik mówi STOP? |
|---|---|---|---|
| Filtr okresu i konta | `GET /api/analytics?period=30d&account_id=all` | KPI, szeregi dzienne, porównanie źródeł i kont | 422: okres/konto nieznane; 503: Ledger niedostępny |

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — Skarbiec</summary>

**Żądanie:** `GET /api/analytics?period=7d&account_id=main`

**Odpowiedź 200 (wycinek):**
```json
{
  "period":"7d",
  "account_id":"main",
  "kpi":{
    "total_net_profit_gp":"125.50",
    "total_cost_gp":"500",
    "total_revenue_gp":"625.50",
    "weighted_roi_pct":"25.10",
    "avg_cycle_hours":"3.25",
    "closed_count":4
  },
  "operational_counts":{"open_count":1,"skipped_count":0},
  "daily_series":[
    {"date":"2026-11-28","daily_net_gp":"25.50","cumulative_net_gp":"125.50","cumulative_expected_gp":"124","cycles_count":1}
  ],
  "by_source":{},
  "by_account":[],
  "top_items":[]
}
```

Daty `daily_series.date` są dniami kalendarzowymi `Europe/Warsaw`. Timestampy SQLite nadal są w UTC. Dwa zegary, jeden porządek.
</details>

> [!TIP]
> Gdy nie ma cykli, Skarbiec pokaże zera i puste listy. Gdy nie ma konkretnej metryki, będzie `null` / `n/d`. Nie dopisujemy fikcyjnej historii dla ładniejszego wykresu.

## 📦 Ładownia

Tu mieszkają ilości, książka BID, percentyle i faktyczne sprzedaże. P75 działa fail-closed: gdy choć jeden aktywny przedmiot nie ma wiarygodnego P75, potencjał całej Ładowni jest nieznany (`null`), a nie zmyślony.

| Przycisk / Drzwi | Adres API | Co robi chochlik w środku? | Kiedy strażnik mówi STOP? |
|---|---|---|---|
| Pokaż ładownię | `GET /api/inventory` | Lista przedmiotów, wyceny, historia i suma | 503: baza Ładowni/cache niedostępna |
| Ustaw stan | `POST /api/inventory/upsert` | Ustawia dokładną ilość, 0 usuwa wiersz | 422: ujemna lub niecałkowita ilość |
| Zarejestruj sprzedaż | `POST /api/inventory/sell` | Odejmuje ilość i zapisuje kwotę netto | 422: brak stanu lub ilość za duża |
| Cofnij sprzedaż | `POST /api/inventory/undo-sale` | Oznacza sprzedaż jako cofniętą i przywraca sztuki | 404: brak sale_id; 503: baza niedostępna |

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — ustaw stan</summary>

**Żądanie:**
```json
{"item_id":42,"item_name":"Iron ore","quantity":5}
```

**Odpowiedź 200:**
```json
{"ok":true,"item_id":42}
```

`quantity=0` usuwa rekord `player_inventory`. Nie tworzy sprzedaży.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — sprzedaż</summary>

**Żądanie:**
```json
{"item_id":42,"quantity_sold":2,"net_total_gp":"23.75"}
```

**Odpowiedź 200:**
```json
{"ok":true,"sale_id":123}
```

Sprzedaż zmniejsza ilość, a jej historia trafia do `player_inventory_sales`. Gdy sprzedaż ostatniej sztuki wyzeruje stan, wiersz pozostaje z ilością 0.
</details>

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — Undo</summary>

**Żądanie:**
```json
{"sale_id":123}
```

**Odpowiedź 200:**
```json
{"ok":true,"sale_id":123,"undone":true}
```

Sprzedaż dostaje `undone_at`, wypada z `realized_gp`, a jej sztuki wracają do aktualnego stanu. Powtórne Undo zwraca `undone=false`.
</details>

> [!IMPORTANT]
> Ładownia i Ledger to dwa osobne zeszyty. Zamknięcie cyklu nie aktualizuje automatycznie stanu przedmiotu, a sprzedaż w Ładowni nie zamyka cyklu w Ledgerze.

<details>
<summary>👀 Podgląd tajnej paczuszki JSON — odczyt Ładowni</summary>

**Żądanie:** `GET /api/inventory`, bez body.

**Odpowiedź 200 (pusta Ładownia):**
```json
{
  "items": [],
  "catalog": [],
  "tax_rate": "5",
  "tax_source": "api_cache",
  "tax_source_reason": null,
  "tax_fetched_at": "2026-11-28T09:00:00Z",
  "net_now_gp": "0",
  "potential_p75_gp": "0",
  "patience_gp": "0",
  "realized_gp": "0",
  "leader": null,
  "slots": {"slots_unavailable":false,"accounts":[]},
  "book_ttl_seconds": 300
}
```

Jeśli aktywny item nie ma wiarygodnego P75, potencjał i cierpliwość są `null`.
</details>


## Ściąga typów i błędów

| Co wysyłasz | Jak |
|---|---|
| GP / ROI | `"1250.75"` jako string |
| Ilość / ID / slot | `3` jako JSON integer, nie `"3"` ani `3.0` |
| Brak wartości | `null` |
| Pusta kolekcja | `[]` |
| Nieznane pole | 422 (`extra=forbid`) |
| Konflikt zapisu | 409 |
| Błąd walidacji | 422 |
| Cooldown refresh | 429 + `Retry-After` |
| Niedostępna baza | 503 |
| Awaria nieoczekiwana | 500 |

W API aktywnych jest 20 tras. Nie ma HTTP PATCH ani DELETE. Pełny kontrakt znajduje się w [HELM_API.md](../helm-api.md).
