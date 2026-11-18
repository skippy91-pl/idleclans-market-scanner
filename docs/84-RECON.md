# 84/RECON — Warunek F1: regresja mianownika benchmarku

**Status:** `BLOCKED — F1 NOT CLOSED`  
**Data weryfikacji:** 2026-11-18  
**Repozytorium:** `skippy91-pl/idleclans-market-scanner`  
**Baza:** `main` @ `001bef72a94481ec7928c6e9c3d724795b90a791`  
**Oficjalne narzędzie:** `tools/benchmark_crafting_depth.py`  
**Blob SHA narzędzia:** `ddb55e680462ab03b9e5dca5b9c493a4a6ab94d8`

## 1. Wynik kontroli F1

Nie można rzetelnie podać wymaganych wartości `B(n)` dla `n ∈ {50, 100, 500}`. Oficjalny benchmark na bazowym `main` nie implementuje metryki zatwierdzonej w rozkazie 84, a jego aktualny mianownik jest sprzeczny z regułą W3 wskazaną w tym rozkazie. Dodatkowo w repozytorium ani w plikach przekazanych do tej sesji nie ma snapshotu ksiąg rynku; jedynym dostarczonym plikiem jest `swagger.json`, który nie zawiera danych rynkowych.

**Nie uruchomiono benchmarku na danych syntetycznych ani nie podstawiono liczb orientacyjnych.** To nie byłby dowód F1.

## 2. Regresja mianownika — W3

W `7cafd491d25cb8a1e72bd108f1a21d5bb7fbae3c` zmieniono `_direct_tradeable()` tak, aby wejściowa księga bez `sell_levels` była wyłączana z mianownika. W końcowym drzewie `main` @ `001bef72` logika jest inna: receptura pozostaje kwalifikowana, gdy księga wejściowa ma dowolną z niepustych stron (`sell_levels` **lub** `buy_levels`).

Test `LiquidityAndFlagTests.test_zero_ask_depth_remains_in_direct_feasible_denominator` w `tests/test_crafting_depth.py` utrwala dokładnie to zachowanie: książka BID-only z zerową głębokością ASK jest liczona jako `eligible_direct_recipes = 1`, a następnie podnosi `B_pct` do `100.0` i decyzję do `GO`.

To jest sprzeczne z warunkiem 84: brakująca lub niewystarczająca strona ASK nie może powiększać `direct_feasible(n)`. Co więcej, obecne `_direct_tradeable()` nie otrzymuje `batch_size` i nie porównuje sumy wolumenu ASK z wymaganym wolumenem składników dla `n`; sama obecność jakiejkolwiek strony księgi nie dowodzi wykonalności zakupu partii.

## 3. Regresja definicji licznika B(n)

Obecne `_metrics()` nie liczy zwycięstw ścieżki `expanded` nad `direct`. Liczy `binding`, gdy `batch_size > direct_q_max_buy` albo `direct_delta_pct >= 2.0`, a następnie zwraca `B_pct = binding / denominator * 100`. `direct_delta_pct` jest odchyleniem kosztu depth od Top-1 na ścieżce direct, nie oszczędnością expanded względem direct.

Wymagana metryka jest inna:

- mianownik: wszystkie receptury z pełną, dostępną stroną ASK dla bezpośrednich składników partii `n`;
- licznik: spośród tego mianownika receptury, dla których kompletna ścieżka `expanded` obniża koszt względem kompletnej ścieżki `direct` o co najmniej `Delta = 2%`;
- `B(n) = expanded_wins(n) / direct_feasible(n)`.

Wartość `DELTA_THRESHOLD_PCT = 2.0` istnieje w kodzie, lecz obecnie jest używana w starej metryce `direct_delta_pct`; nie potwierdza poprawności nowego licznika.

## 4. Brak kompletnego surowego wyjścia

`_benchmark_rows()` serializuje wyłącznie receptury wymienione w stałej `BENCHMARK_RECIPES` (10 przykładów). `run_benchmark()` ocenia katalog, ale pole `benchmark_recipes` w JSON nie zawiera kompletnej listy wyników wszystkich receptur dla `n = 50, 100, 500`. Obecny zrzut JSON nie spełnia więc wymogu niezależnej kontroli pełnego mianownika i licznika per receptura.

## 5. Tabela F1

| n | `direct_feasible(n)` | `expanded_wins(n)` | `B(n)` | `Delta` |
|---:|---:|---:|---:|---:|
| 50 | NOT RUN — denominator regression | NOT RUN | n/a | 2% configured; comparison not implemented |
| 100 | NOT RUN — denominator regression | NOT RUN | n/a | 2% configured; comparison not implemented |
| 500 | NOT RUN — denominator regression | NOT RUN | n/a | 2% configured; comparison not implemented |

`B(50) >= 20.0%`: **NOT EVALUATED**. Warunek wejścia do Fazy 1 nie został wykazany.

## 6. Warunki wznowienia

1. Przywrócić i przetestować W3 dla każdego `n`: sprawdzać istnienie tradable ASK dla każdego wejściowego przedmiotu oraz czy suma wolumenu ASK pokrywa pełne zapotrzebowanie direct na partię `n`. Brak BID-only i niedostateczny ASK muszą być wykluczone z mianownika.
2. Zaimplementować licznik `expanded_wins(n)` jako porównanie pełnych kosztów `expanded` i `direct`; próg `Delta = 2%` musi dotyczyć oszczędności expanded względem direct.
3. Rozszerzyć JSON/CSV o wszystkie receptury katalogu dla `n = 50, 100, 500`, wraz ze statusem kwalifikacji, powodem wykluczenia oraz kosztami obu ścieżek.
4. W środowisku z dostępem do API uruchomić oficjalny `tools/fetch_crafting_snapshot.py`, a następnie oficjalny `tools/benchmark_crafting_depth.py` na tym samym zapisanym snapshotcie. Do raportu dołączyć pełny surowy JSON/CSV.
5. Dopiero po potwierdzeniu `B(50) >= 20.0%` zamknąć F1 i utworzyć branch implementacyjny `feat/depth-discord-stage2`.

## 7. Zakres wykonanych operacji

- Zweryfikowano `main` i bazowy commit `001bef72` oraz zawartość oficjalnego benchmarku i testów mianownika.
- Sprawdzono historię poprawki W3 `7cafd491` i końcowe zachowanie utrwalone testem regresyjnym.
- Nie utworzono brancha implementacyjnego `feat/depth-discord-stage2`.
- Nie zmieniono kodu produkcyjnego, `crafting_depth.py`, `_ranking_key`, schematu SQLite, cron, systemd ani VPS.
- Nie wykonano snapshotu ani benchmarku liczbowego: brak dostarczonego snapshotu oraz brak dostępu sieciowego do API w środowisku wykonawczym.

**Decyzja:** zatrzymać realizację na F1. Publikacja tego raportu dokumentuje regresję; nie jest zamknięciem warunku Nagathy.
