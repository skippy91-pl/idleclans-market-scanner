> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-18  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# 78/RECON — Etap 1: depth-first Decimal + C-lite market-settings

**PR:** #76 — https://github.com/skippy91-pl/idleclans-market-scanner/pull/76  
**Branch:** `feat/multi-batch-depth-stage1` → `main`  
**Zakres:** rozkaz 78/IMPL-STAGE1; specyfikacja 77/NAGATHA-SPEC; audyt 77/YUKI-AUDIT

## 1. Zrealizowany zakres

### C-lite: snapshot i podatek live
- `tools/fetch_crafting_snapshot.py` pobiera `/api/Configuration/market-settings` przez istniejący `parse_market_settings()`.
- Snapshot zapisuje `market_settings.sellTaxPercentage`, `maxOfferSlotsFree`, `maxOfferSlotsPremium` i `fetched_at`.
- Każda pobrana księga zawiera również metadane `item_id`, `tradeable`, `discontinued`; komplet metadanych jest dodatkowo zachowany w `item_metadata`.
- Poprawna odpowiedź API z pustymi tablicami pozostaje jawną pustą księgą. Błąd transportowy nie jest sztucznie zamieniany na HTTP 200 z pustą księgą.
- `tools/run_crafting_alert.py` bierze stawkę z snapshotu i konwertuje ją przez `Decimal(str(sellTaxPercentage)) / Decimal("100")`. `--tax-rate` jest jawnym override; brak stawki i brak override kończy się błędem, nie cichym hardcode 1%.

### Rdzeń matematyczny
- `craft_time_seconds` i `crafting_fee` są parsowane do `Decimal`; kontekst globalny ma precision 28 i `ROUND_HALF_EVEN`.
- Nowy `idleclans_market_flipper/crafting_depth.py` zawiera sweep ASK/BID, `cost_and_fill`, `revenue_instant`, konfigurowalny `tax` (aggregate/per-level, ROUND_HALF_UP domyślnie), direct/expanded q-max, flagi GREEN/YELLOW/RED, bottleneck i bezpieczne GP/h przy czasie zero.
- `q_max_buy_expanded` wykorzystuje wyszukiwanie po monotonicznym planie DAG z wyszukiwaniem granicy, bez liniowej aproksymacji zużycia liści.
- `evaluate_recipes_multi_batch(...)` obsługuje domyślną siatkę `(1, 10, 50, 100, 500)` na przekazanym snapshotcie. Nie odpytuje API. Wynik zawiera oddzielne czasy direct/expanded i `expanded_leaf_requirements`.
- Nowe pola `CraftingArbitrageResult` mają wartości domyślne `None`; dotychczasowy `evaluate_recipes` zachowuje istniejącą ścieżkę wywołań.

### Diagnostyka offline
- `tools/benchmark_crafting_depth.py --snapshot SNAPSHOT.json` jest narzędziem read-only/offline i nie wysyła powiadomień.
- Raportuje 10 receptur benchmarkowych, dla każdej partii osobno direct i expanded: q-max, status, bottleneck, `C_depth`, `C_top1`, `Delta`; dla expanded zapisuje także czas i liście DAG. Na katalogu liczy metryki B/M/S i GO/NO-GO.
- `n_typ=50`, próg Delta 2%, próg GO B(50) ≥20% lub M(50) ≥2%; metryki expanded pozostają rozdzielone od direct.

## 2. Testy i bramki jakości

Testy dodane w `tests/test_crafting_depth.py`, rozszerzenia testów snapshotu i alert runnera:
- sweep pełny/częściowy i zero wolumenu;
- agregatowy/per-level podatek oraz tryby zaokrąglania;
- q-max direct/expanded i wąskie gardła;
- output_qty=1000 (astronomical arrow);
- zero czasu direct i DAG expanded (silver precision ring);
- DAG potion of ascension i diamond otherworldly platebody;
- citadel platebody: NO_BOOK/nontradeable;
- równoważność klasyfikacji flag dla 1000 deterministycznych losowań q;
- niepoprawne księgi, błędne stawki, brak księgi, zerowy kapitał i puste receptury.

**Wynik pełnego CI run #498 (SHA `0878b6ddd7d36d143f8d2f1bd78a77585063c92a`):**
- unittest: 423 testy, PASS;
- package coverage z branch coverage: **96%**;
- `crafting_depth.py`: **97%**;
- Ruff, Ruff security/simplification, Mypy, Vulture, Xenon, pip-audit i py_compile: PASS.
- Wszystkie joby SSH/VPS/deploy w PR są pominięte; brak operacji zdalnych.

W następnym przebiegu CI dodano także jawny `pytest` jako osobną bramkę, obok istniejącego `unittest`. Wynik tego przebiegu będzie widoczny w statusach PR.

## 3. Otwarte punkty do decyzji Nagathy

1. **Empiryczna agregacja podatku:** w przekazanych plikach nie ma dziennika transakcji. Domyślnie pozostawiono rekomendowane przez 77/NAGATHA-SPEC `aggregate` oraz `ROUND_HALF_UP`; tryby są konfigurowalne. Potwierdzenie na 5 transakcjach silver precision ring i 5 astronomical arrow pozostaje ręcznym blokerem walidacji empirycznej.
2. **Oficjalny pomiar na pełnym katalogu 168:** skrypt jest gotowy, ale nie wygenerowano tutaj aktualnej pełnej migawki ksiąg. Wynik pre-testu Yuki (10 receptur, B(50)=44,4%, M(50)=0%, S(50)=0%) pozostaje materiałem orientacyjnym, a nie wynikiem nowego uruchomienia 168/168.
3. **Interpretacja statusu NO_BOOK:** wpis obecny z HTTP 200 i pustymi stronami jest rozpoznawany jako NO_BOOK; `tradeable=false` ma pierwszeństwo i daje jawny powód `nontradeable:<item>`.

## 4. Bezpieczeństwo wdrożenia i kompatybilność

- Zmiany są wyłącznie na `feat/multi-batch-depth-stage1`; PR celuje do `main`.
- Nie wykonano pushu bezpośrednio do `main`, merge, SSH, deployu ani operacji na VPS.
- Nie zmieniono domyślnego formatu ani harmonogramu produkcyjnych powiadomień Discorda. Nowy benchmark działa oddzielnie; nowe pola wyniku są opcjonalne.
- Raport jest przeznaczony do przeglądu matematycznego Nagathy przed scaleniem.
